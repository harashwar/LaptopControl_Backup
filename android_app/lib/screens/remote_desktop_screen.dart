import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/touchpad_settings.dart';
import '../repositories/connection_repository.dart';
import '../services/remote_control_service.dart';
import '../services/screen_stream_service.dart';
import '../services/websocket_service.dart';
import '../widgets/connection_badge.dart';
import '../widgets/remote_keyboard_panel.dart';

enum RemoteDesktopUiState {
  idle,
  requestingApproval,
  connectingStream,
  streaming,
  rejected,
  error,
}

enum RemoteControlUiState {
  viewOnly,
  requestingApproval,
  connecting,
  active,
  rejected,
  error,
}

enum _InputTab { mouse, keyboard }

class RemoteDesktopScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final ScreenStreamService? streamService;
  final RemoteControlService? controlService;

  const RemoteDesktopScreen({
    super.key,
    required this.repository,
    this.streamService,
    this.controlService,
  });

  @override
  State<RemoteDesktopScreen> createState() => _RemoteDesktopScreenState();
}

class _RemoteDesktopScreenState extends State<RemoteDesktopScreen>
    with WidgetsBindingObserver {
  late final ScreenStreamService _service;
  late final RemoteControlService _controlService;
  final ValueNotifier<DecodedFrame?> _frameNotifier = ValueNotifier(null);

  RemoteDesktopUiState _uiState = RemoteDesktopUiState.idle;
  String? _streamId;
  String? _errorMessage;
  bool _isFullscreen = false;
  bool _disposed = false;

  RemoteControlUiState _controlState = RemoteControlUiState.viewOnly;
  String? _controlId;
  String? _controlError;
  Timer? _controlPollTimer;
  bool _controlPollInFlight = false;
  bool _dragHoldActive = false;
  bool _showSettings = false;
  TouchpadSettings _settings = const TouchpadSettings();

  RemoteControlUiState _keyboardState = RemoteControlUiState.viewOnly;
  String? _keyboardId;
  String? _keyboardError;
  Timer? _keyboardPollTimer;
  bool _keyboardPollInFlight = false;
  _InputTab _activeInputTab = _InputTab.mouse;

  Timer? _approvalPollTimer;
  bool _approvalPollInFlight = false;
  Timer? _fpsTimer;
  int _framesInWindow = 0;
  double _measuredFps = 0.0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _service = widget.streamService ??
        ScreenStreamService(crypto: widget.repository.cryptoService);
    _controlService = widget.controlService ??
        RemoteControlService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    _loadTouchpadSettings();
    _fpsTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      if (_uiState == RemoteDesktopUiState.streaming) {
        setState(() {
          _measuredFps = _framesInWindow.toDouble();
          _framesInWindow = 0;
        });
      }
    });
  }

  @override
  void dispose() {
    _disposed = true;
    WidgetsBinding.instance.removeObserver(this);
    widget.repository.removeListener(_onRepoChanged);
    _approvalPollTimer?.cancel();
    _controlPollTimer?.cancel();
    _keyboardPollTimer?.cancel();
    _fpsTimer?.cancel();
    _stopKeyboard(silent: true);
    _stopControl(silent: true);
    _stopViewing(silent: true);
    _frameNotifier.dispose();
    _restoreOrientation();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.detached) {
      if (_keyboardState != RemoteControlUiState.viewOnly) {
        _stopKeyboard(silent: true);
      }
      if (_controlState != RemoteControlUiState.viewOnly) {
        _stopControl(silent: true);
      }
      if (_uiState == RemoteDesktopUiState.streaming ||
          _uiState == RemoteDesktopUiState.requestingApproval) {
        _stopViewing(silent: true);
      }
    }
  }

  Future<void> _loadTouchpadSettings() async {
    final loaded = await TouchpadSettings.load();
    if (!mounted) return;
    setState(() => _settings = loaded);
  }

  void _updateSettings(TouchpadSettings next) {
    setState(() => _settings = next);
    unawaited(next.save());
  }

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  void _onRepoChanged() {
    if (!mounted) return;
    if (!_isConnected) {
      if (_controlState != RemoteControlUiState.viewOnly ||
          _keyboardState != RemoteControlUiState.viewOnly) {
        _controlPollTimer?.cancel();
        _keyboardPollTimer?.cancel();
        _controlService.closeSocket();
      }
      if (_uiState == RemoteDesktopUiState.streaming ||
          _uiState == RemoteDesktopUiState.requestingApproval ||
          _uiState == RemoteDesktopUiState.connectingStream) {
        _approvalPollTimer?.cancel();
        _service.closeSocket();
      }
      setState(() {
        _uiState = RemoteDesktopUiState.idle;
        _controlState = RemoteControlUiState.viewOnly;
        _keyboardState = RemoteControlUiState.viewOnly;
        _dragHoldActive = false;
        _frameNotifier.value = null;
      });
    } else {
      setState(() {});
    }
  }

  Future<void> _requestScreenSharing() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _uiState = RemoteDesktopUiState.requestingApproval;
      _errorMessage = null;
      _frameNotifier.value = null;
    });

    try {
      final info = await _service.requestStream(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;
      _streamId = info.streamId;
      if (info.status == 'approved') {
        await _startFrameStream(info.streamId);
      } else {
        _startApprovalPolling(info.streamId);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _uiState = RemoteDesktopUiState.error;
        _errorMessage = e.toString();
      });
    }
  }

  void _startApprovalPolling(String streamId) {
    _approvalPollTimer?.cancel();
    _approvalPollInFlight = false;
    _approvalPollTimer = Timer.periodic(const Duration(seconds: 1), (_) async {
      if (!mounted ||
          _uiState != RemoteDesktopUiState.requestingApproval ||
          _approvalPollInFlight) {
        if (!mounted || _uiState != RemoteDesktopUiState.requestingApproval) {
          _approvalPollTimer?.cancel();
        }
        return;
      }
      final laptop = widget.repository.pairedLaptop;
      final sessionId = widget.repository.currentSessionId;
      if (laptop == null || sessionId == null) {
        _approvalPollTimer?.cancel();
        return;
      }
      _approvalPollInFlight = true;
      try {
        final info = await _service.getStreamStatus(
          laptop: laptop,
          sessionId: sessionId,
          streamId: streamId,
        );
        if (!mounted) return;
        if (info.status == 'approved') {
          _approvalPollTimer?.cancel();
          await _startFrameStream(streamId);
        } else if (info.status == 'rejected' || info.status == 'expired') {
          _approvalPollTimer?.cancel();
          setState(() {
            _uiState = RemoteDesktopUiState.rejected;
            _errorMessage = info.status == 'rejected'
                ? 'Windows user declined screen-sharing access.'
                : 'Screen-sharing approval timed out on Windows.';
          });
        } else if (info.status == 'stopped') {
          _approvalPollTimer?.cancel();
          setState(() => _uiState = RemoteDesktopUiState.idle);
        }
      } catch (e) {
        _approvalPollTimer?.cancel();
        if (!mounted) return;
        setState(() {
          _uiState = RemoteDesktopUiState.error;
          _errorMessage = e.toString();
        });
      } finally {
        _approvalPollInFlight = false;
      }
    });
  }

  Future<void> _startFrameStream(String streamId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _uiState = RemoteDesktopUiState.connectingStream;
      _framesInWindow = 0;
      _measuredFps = 0.0;
    });

    try {
      await _service.connectFrameStream(
        laptop: laptop,
        sessionId: sessionId,
        streamId: streamId,
        onFrame: (frame) {
          if (_disposed || !mounted) return;
          _framesInWindow += 1;
          _frameNotifier.value = frame;
          if (_uiState != RemoteDesktopUiState.streaming) {
            setState(() => _uiState = RemoteDesktopUiState.streaming);
          }
        },
        onError: (msg) {
          if (_disposed || !mounted) return;
          setState(() {
            _uiState = RemoteDesktopUiState.error;
            _errorMessage = msg;
          });
        },
        onDone: () {
          if (_disposed || !mounted) return;
          if (_uiState == RemoteDesktopUiState.connectingStream &&
              _frameNotifier.value == null) {
            setState(() {
              _uiState = RemoteDesktopUiState.error;
              _errorMessage = 'Stream closed before any frames were received.';
            });
          } else if (_uiState == RemoteDesktopUiState.streaming ||
              _uiState == RemoteDesktopUiState.connectingStream) {
            setState(() {
              _uiState = RemoteDesktopUiState.idle;
            });
          }
        },
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _uiState = RemoteDesktopUiState.error;
        _errorMessage = e.toString();
      });
    }
  }

  Future<void> _stopViewing({bool silent = false}) async {
    _approvalPollTimer?.cancel();
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final streamId = _streamId;
    _streamId = null;

    if (laptop != null && sessionId != null && streamId != null) {
      try {
        await _service.stopStream(
          laptop: laptop,
          sessionId: sessionId,
          streamId: streamId,
        );
      } catch (_) {}
    } else {
      await _service.closeSocket();
    }

    if (!silent && mounted) {
      final wasFullscreen = _isFullscreen;
      setState(() {
        _uiState = RemoteDesktopUiState.idle;
        _frameNotifier.value = null;
        _isFullscreen = false;
      });
      if (wasFullscreen) {
        unawaited(_restoreOrientation());
      }
    }
  }

  Future<void> _requestRemoteControl() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _controlState = RemoteControlUiState.requestingApproval;
      _controlError = null;
      _dragHoldActive = false;
    });

    try {
      final info = await _controlService.requestControl(
        laptop: laptop,
        sessionId: sessionId,
      );
      if (!mounted) return;
      _controlId = info.controlId;
      if (info.status == 'approved') {
        await _connectInputSocket(info.controlId);
      } else {
        _startControlPolling(info.controlId);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _controlState = RemoteControlUiState.error;
        _controlError = e.toString();
      });
    }
  }

  void _startControlPolling(String controlId) {
    _controlPollTimer?.cancel();
    _controlPollInFlight = false;
    _controlPollTimer = Timer.periodic(const Duration(seconds: 1), (_) async {
      if (!mounted ||
          _controlState != RemoteControlUiState.requestingApproval ||
          _controlPollInFlight) {
        if (!mounted || _controlState != RemoteControlUiState.requestingApproval) {
          _controlPollTimer?.cancel();
        }
        return;
      }
      final laptop = widget.repository.pairedLaptop;
      final sessionId = widget.repository.currentSessionId;
      if (laptop == null || sessionId == null) {
        _controlPollTimer?.cancel();
        return;
      }
      _controlPollInFlight = true;
      try {
        final info = await _controlService.getControlStatus(
          laptop: laptop,
          sessionId: sessionId,
          controlId: controlId,
        );
        if (!mounted) return;
        if (info.status == 'approved') {
          _controlPollTimer?.cancel();
          await _connectInputSocket(controlId);
        } else if (info.status == 'rejected' || info.status == 'expired') {
          _controlPollTimer?.cancel();
          setState(() {
            _controlState = RemoteControlUiState.rejected;
            _controlError = info.status == 'rejected'
                ? 'Windows user declined remote mouse control.'
                : 'Remote control approval timed out on Windows.';
          });
        } else if (info.status == 'stopped') {
          _controlPollTimer?.cancel();
          setState(() => _controlState = RemoteControlUiState.viewOnly);
        }
      } catch (e) {
        _controlPollTimer?.cancel();
        if (!mounted) return;
        setState(() {
          _controlState = RemoteControlUiState.error;
          _controlError = e.toString();
        });
      } finally {
        _controlPollInFlight = false;
      }
    });
  }

  Future<void> _connectInputSocket(String controlId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() => _controlState = RemoteControlUiState.connecting);
    try {
      await _controlService.connectInputSocket(
        laptop: laptop,
        sessionId: sessionId,
        controlId: controlId,
        onReady: () {
          if (_disposed || !mounted) return;
          setState(() {
            _controlState = RemoteControlUiState.active;
            _activeInputTab = _InputTab.mouse;
            _dragHoldActive = _settings.dragModeDefault;
          });
          if (_settings.dragModeDefault) {
            _controlService.sendButtonDown('left');
          }
        },
        onError: (msg) {
          if (_disposed || !mounted) return;
          setState(() {
            _controlState = RemoteControlUiState.error;
            _controlError = msg;
            _dragHoldActive = false;
          });
        },
        onDone: () {
          if (_disposed || !mounted) return;
          if (_controlState == RemoteControlUiState.active ||
              _controlState == RemoteControlUiState.connecting) {
            setState(() {
              _controlState = RemoteControlUiState.viewOnly;
              _dragHoldActive = false;
            });
          }
        },
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _controlState = RemoteControlUiState.error;
        _controlError = e.toString();
      });
    }
  }

  Future<void> _stopControl({bool silent = false}) async {
    _controlPollTimer?.cancel();
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final controlId = _controlId;
    _controlId = null;

    if (laptop != null && sessionId != null && controlId != null) {
      try {
        await _controlService.stopControl(
          laptop: laptop,
          sessionId: sessionId,
          controlId: controlId,
          closeSocketIfUnused: _keyboardState != RemoteControlUiState.active,
        );
      } catch (_) {}
    } else if (_keyboardState != RemoteControlUiState.active) {
      await _controlService.closeSocket();
    }

    if (!silent && mounted) {
      setState(() {
        _controlState = RemoteControlUiState.viewOnly;
        _dragHoldActive = false;
        _controlError = null;
      });
    }
  }

  Future<void> _requestKeyboardControl() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _keyboardState = RemoteControlUiState.requestingApproval;
      _keyboardError = null;
    });

    try {
      final info = await _controlService.requestKeyboard(
        laptop: laptop,
        sessionId: sessionId,
      );
      if (!mounted) return;
      _keyboardId = info.controlId;
      if (info.status == 'approved') {
        await _connectKeyboardSocket(info.controlId);
      } else {
        _startKeyboardPolling(info.controlId);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _keyboardState = RemoteControlUiState.error;
        _keyboardError = e.toString();
      });
    }
  }

  void _startKeyboardPolling(String keyboardId) {
    _keyboardPollTimer?.cancel();
    _keyboardPollInFlight = false;
    _keyboardPollTimer = Timer.periodic(const Duration(seconds: 1), (_) async {
      if (!mounted ||
          _keyboardState != RemoteControlUiState.requestingApproval ||
          _keyboardPollInFlight) {
        if (!mounted || _keyboardState != RemoteControlUiState.requestingApproval) {
          _keyboardPollTimer?.cancel();
        }
        return;
      }
      final laptop = widget.repository.pairedLaptop;
      final sessionId = widget.repository.currentSessionId;
      if (laptop == null || sessionId == null) {
        _keyboardPollTimer?.cancel();
        return;
      }
      _keyboardPollInFlight = true;
      try {
        final info = await _controlService.getKeyboardStatus(
          laptop: laptop,
          sessionId: sessionId,
          keyboardId: keyboardId,
        );
        if (!mounted) return;
        if (info.status == 'approved') {
          _keyboardPollTimer?.cancel();
          await _connectKeyboardSocket(keyboardId);
        } else if (info.status == 'rejected' || info.status == 'expired') {
          _keyboardPollTimer?.cancel();
          setState(() {
            _keyboardState = RemoteControlUiState.rejected;
            _keyboardError = info.status == 'rejected'
                ? 'Windows user declined remote keyboard control.'
                : 'Keyboard control approval timed out on Windows.';
          });
        } else if (info.status == 'stopped') {
          _keyboardPollTimer?.cancel();
          setState(() => _keyboardState = RemoteControlUiState.viewOnly);
        }
      } catch (e) {
        _keyboardPollTimer?.cancel();
        if (!mounted) return;
        setState(() {
          _keyboardState = RemoteControlUiState.error;
          _keyboardError = e.toString();
        });
      } finally {
        _keyboardPollInFlight = false;
      }
    });
  }

  Future<void> _connectKeyboardSocket(String keyboardId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() => _keyboardState = RemoteControlUiState.connecting);
    try {
      await _controlService.connectKeyboardSocket(
        laptop: laptop,
        sessionId: sessionId,
        keyboardId: keyboardId,
        onReady: () {
          if (_disposed || !mounted) return;
          setState(() {
            _keyboardState = RemoteControlUiState.active;
            _activeInputTab = _InputTab.keyboard;
          });
        },
        onError: (msg) {
          if (_disposed || !mounted) return;
          setState(() {
            _keyboardState = RemoteControlUiState.error;
            _keyboardError = msg;
          });
        },
        onDone: () {
          if (_disposed || !mounted) return;
          if (_keyboardState == RemoteControlUiState.active ||
              _keyboardState == RemoteControlUiState.connecting) {
            setState(() => _keyboardState = RemoteControlUiState.viewOnly);
          }
        },
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _keyboardState = RemoteControlUiState.error;
        _keyboardError = e.toString();
      });
    }
  }

  Future<void> _stopKeyboard({bool silent = false}) async {
    _keyboardPollTimer?.cancel();
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final keyboardId = _keyboardId;
    _keyboardId = null;

    if (laptop != null && sessionId != null && keyboardId != null) {
      try {
        await _controlService.stopKeyboard(
          laptop: laptop,
          sessionId: sessionId,
          keyboardId: keyboardId,
          closeSocketIfUnused: _controlState != RemoteControlUiState.active,
        );
      } catch (_) {}
    } else if (_controlState != RemoteControlUiState.active) {
      await _controlService.closeSocket();
    }

    if (!silent && mounted) {
      setState(() {
        _keyboardState = RemoteControlUiState.viewOnly;
        _keyboardError = null;
      });
    }
  }

  Future<void> _toggleFullscreen() async {
    if (_isFullscreen) {
      await _restoreOrientation();
      if (mounted) setState(() => _isFullscreen = false);
    } else {
      await SystemChrome.setPreferredOrientations([
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ]);
      await SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
      if (mounted) setState(() => _isFullscreen = true);
    }
  }

  Future<void> _restoreOrientation() async {
    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    await SystemChrome.setPreferredOrientations([
      DeviceOrientation.portraitUp,
      DeviceOrientation.portraitDown,
      DeviceOrientation.landscapeLeft,
      DeviceOrientation.landscapeRight,
    ]);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: _isFullscreen
          ? null
          : AppBar(
              title: const Text('Remote Desktop'),
              actions: [
                Padding(
                  padding: const EdgeInsets.only(right: 16),
                  child: ConnectionBadge(state: widget.repository.connectionState),
                ),
              ],
            ),
      body: !_isConnected ? _buildDisconnectedView() : _buildBody(),
    );
  }

  Widget _buildDisconnectedView() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.desktop_access_disabled, size: 56, color: Color(0xFFF87171)),
            const SizedBox(height: 16),
            const Text(
              'Laptop Disconnected',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Reconnect to your paired Windows laptop to view the desktop.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Color(0xFF94A3B8)),
            ),
            const SizedBox(height: 20),
            ElevatedButton.icon(
              onPressed: widget.repository.pairedLaptop == null
                  ? null
                  : widget.repository.reconnect,
              icon: const Icon(Icons.refresh),
              label: const Text('Reconnect'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildBody() {
    switch (_uiState) {
      case RemoteDesktopUiState.idle:
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.desktop_windows, size: 64, color: Color(0xFF38BDF8)),
                const SizedBox(height: 16),
                const Text(
                  'Live Desktop Viewing',
                  style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Request screen-sharing access. You will need to approve the request on your Windows laptop.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF94A3B8)),
                ),
                const SizedBox(height: 24),
                ElevatedButton.icon(
                  onPressed: _requestScreenSharing,
                  icon: const Icon(Icons.cast),
                  label: const Text('Request Screen Sharing'),
                ),
              ],
            ),
          ),
        );

      case RemoteDesktopUiState.requestingApproval:
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const CircularProgressIndicator(),
                const SizedBox(height: 20),
                const Text(
                  'Waiting for Windows Approval',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Click Yes on the confirmation prompt in LaptopControl on your laptop.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF94A3B8)),
                ),
                const SizedBox(height: 20),
                OutlinedButton(
                  onPressed: () => _stopViewing(),
                  child: const Text('Cancel'),
                ),
              ],
            ),
          ),
        );

      case RemoteDesktopUiState.connectingStream:
      case RemoteDesktopUiState.streaming:
        return Column(
          children: [
            Expanded(
              child: Container(
                color: Colors.black,
                width: double.infinity,
                child: ValueListenableBuilder<DecodedFrame?>(
                  valueListenable: _frameNotifier,
                  builder: (context, frame, _) {
                    if (frame == null) {
                      return const Center(child: CircularProgressIndicator());
                    }
                    return InteractiveViewer(
                      minScale: 1.0,
                      maxScale: 4.0,
                      child: Center(
                        child: AspectRatio(
                          aspectRatio: frame.width / frame.height,
                          child: Image.memory(
                            frame.jpegBytes,
                            gaplessPlayback: true,
                            filterQuality: FilterQuality.medium,
                            fit: BoxFit.contain,
                          ),
                        ),
                      ),
                    );
                  },
                ),
              ),
            ),
            if (_controlState == RemoteControlUiState.active &&
                _keyboardState == RemoteControlUiState.active)
              Container(
                color: const Color(0xFF0F172A),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                child: Row(
                  children: [
                    ChoiceChip(
                      label: const Text('Mouse', style: TextStyle(fontSize: 12)),
                      selected: _activeInputTab == _InputTab.mouse,
                      onSelected: (_) => setState(() => _activeInputTab = _InputTab.mouse),
                    ),
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: const Text('Keyboard', style: TextStyle(fontSize: 12)),
                      selected: _activeInputTab == _InputTab.keyboard,
                      onSelected: (_) => setState(() => _activeInputTab = _InputTab.keyboard),
                    ),
                  ],
                ),
              ),
            if (_controlState == RemoteControlUiState.active &&
                (_keyboardState != RemoteControlUiState.active ||
                    _activeInputTab == _InputTab.mouse))
              _buildTouchpadPanel(),
            if (_keyboardState == RemoteControlUiState.active &&
                (_controlState != RemoteControlUiState.active ||
                    _activeInputTab == _InputTab.keyboard))
              RemoteKeyboardPanel(
                controlService: _controlService,
                onStopKeyboard: () => _stopKeyboard(),
              ),
            if (_controlState == RemoteControlUiState.requestingApproval ||
                _controlState == RemoteControlUiState.connecting ||
                _controlState == RemoteControlUiState.rejected ||
                _controlState == RemoteControlUiState.error)
              _buildControlStatusBanner(),
            if (_keyboardState == RemoteControlUiState.requestingApproval ||
                _keyboardState == RemoteControlUiState.connecting ||
                _keyboardState == RemoteControlUiState.rejected ||
                _keyboardState == RemoteControlUiState.error)
              _buildKeyboardStatusBanner(),
            Container(
              color: const Color(0xFF0B0F17),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    ValueListenableBuilder<DecodedFrame?>(
                      valueListenable: _frameNotifier,
                      builder: (_, frame, __) {
                        final res = frame != null ? '${frame.width}x${frame.height}' : '-';
                        return Text(
                          '$res • ${_measuredFps.toStringAsFixed(0)} FPS',
                          style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
                        );
                      },
                    ),
                    const SizedBox(width: 8),
                    if (_controlState == RemoteControlUiState.active)
                      OutlinedButton.icon(
                        onPressed: () => _stopControl(),
                        icon: const Icon(Icons.pan_tool, size: 16),
                        label: const Text('Stop Control'),
                      )
                    else
                      OutlinedButton.icon(
                        onPressed: _controlState == RemoteControlUiState.requestingApproval ||
                                _controlState == RemoteControlUiState.connecting
                            ? null
                            : _requestRemoteControl,
                        icon: const Icon(Icons.mouse, size: 16),
                        label: const Text('Request Remote Control'),
                      ),
                    const SizedBox(width: 6),
                    if (_keyboardState == RemoteControlUiState.active)
                      OutlinedButton.icon(
                        onPressed: () => _stopKeyboard(),
                        icon: const Icon(Icons.keyboard_hide, size: 16),
                        label: const Text('Stop Keyboard'),
                      )
                    else
                      OutlinedButton.icon(
                        onPressed: _keyboardState == RemoteControlUiState.requestingApproval ||
                                _keyboardState == RemoteControlUiState.connecting
                            ? null
                            : _requestKeyboardControl,
                        icon: const Icon(Icons.keyboard, size: 16),
                        label: const Text('Request Keyboard Control'),
                      ),
                    IconButton(
                      tooltip: _isFullscreen ? 'Exit Fullscreen' : 'Landscape Fullscreen',
                      onPressed: _toggleFullscreen,
                      icon: Icon(_isFullscreen ? Icons.fullscreen_exit : Icons.fullscreen),
                    ),
                    ElevatedButton.icon(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFFDC2626),
                        foregroundColor: Colors.white,
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                      ),
                      onPressed: () => _stopViewing(),
                      icon: const Icon(Icons.stop, size: 18),
                      label: const Text('Stop Viewing'),
                    ),
                  ],
                ),
              ),
            ),
          ],
        );

      case RemoteDesktopUiState.rejected:
      case RemoteDesktopUiState.error:
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.error_outline, size: 56, color: Color(0xFFF87171)),
                const SizedBox(height: 16),
                Text(
                  _uiState == RemoteDesktopUiState.rejected
                      ? 'Screen Sharing Not Approved'
                      : 'Stream Error',
                  style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 8),
                Text(
                  _errorMessage ?? 'Unable to stream desktop.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: Color(0xFF94A3B8)),
                ),
                const SizedBox(height: 20),
                ElevatedButton.icon(
                  onPressed: _requestScreenSharing,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Request Again'),
                ),
              ],
            ),
          ),
        );
    }
  }

  Widget _buildControlStatusBanner() {
    String text;
    Color bg;
    if (_controlState == RemoteControlUiState.requestingApproval) {
      text = 'Waiting for Windows approval for Remote Mouse Control...';
      bg = const Color(0xFF1E293B);
    } else if (_controlState == RemoteControlUiState.connecting) {
      text = 'Connecting remote control channel...';
      bg = const Color(0xFF1E293B);
    } else {
      text = _controlError ?? 'Remote control unavailable';
      bg = const Color(0xFF451A1A);
    }
    return Container(
      width: double.infinity,
      color: bg,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      child: Row(
        children: [
          Expanded(
            child: Text(text, style: const TextStyle(fontSize: 12)),
          ),
          TextButton(
            onPressed: () => _stopControl(),
            child: const Text('Dismiss'),
          ),
        ],
      ),
    );
  }

  Widget _buildKeyboardStatusBanner() {
    String text;
    Color bg;
    if (_keyboardState == RemoteControlUiState.requestingApproval) {
      text = 'Waiting for Windows approval for Remote Keyboard Control...';
      bg = const Color(0xFF1E293B);
    } else if (_keyboardState == RemoteControlUiState.connecting) {
      text = 'Connecting remote keyboard channel...';
      bg = const Color(0xFF1E293B);
    } else {
      text = _keyboardError ?? 'Remote keyboard unavailable';
      bg = const Color(0xFF451A1A);
    }
    return Container(
      width: double.infinity,
      color: bg,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      child: Row(
        children: [
          Expanded(
            child: Text(text, style: const TextStyle(fontSize: 12)),
          ),
          TextButton(
            onPressed: () => _stopKeyboard(),
            child: const Text('Dismiss'),
          ),
        ],
      ),
    );
  }

  Widget _buildTouchpadPanel() {
    final isLandscape =
        MediaQuery.of(context).orientation == Orientation.landscape;
    final deckMaxHeight = isLandscape ? 150.0 : 210.0;

    return ConstrainedBox(
      constraints: BoxConstraints(maxHeight: deckMaxHeight),
      child: Container(
        color: const Color(0xFF121826),
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              // Mode & Settings header
              Row(
                children: [
                  const Icon(Icons.mouse, size: 15, color: Color(0xFFFBBF24)),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      _dragHoldActive
                          ? 'Remote Control Active (Dragging)'
                          : 'Remote Control Active',
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: Color(0xFFFBBF24),
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Touchpad Settings',
                    visualDensity: VisualDensity.compact,
                    onPressed: () => setState(() => _showSettings = !_showSettings),
                    icon: Icon(
                      _showSettings ? Icons.settings : Icons.settings_outlined,
                      size: 18,
                      color: _showSettings ? const Color(0xFF38BDF8) : const Color(0xFF94A3B8),
                    ),
                  ),
                ],
              ),
              if (_showSettings) _buildSettingsCard(),
              const SizedBox(height: 6),
              // Dedicated Touchpad
              _TouchpadSurface(
                controlService: _controlService,
                settings: _settings,
                onDragHoldChanged: (held) {
                  if (mounted) setState(() => _dragHoldActive = held);
                },
              ),
              const SizedBox(height: 8),
              // Dedicated Mouse Buttons (Left, Middle, Right)
              Row(
                children: [
                  Expanded(
                    flex: 3,
                    child: _MouseButtonTile(
                      label: 'Left',
                      onTap: () => _controlService.sendClick('left'),
                      onHoldStart: () => _controlService.sendButtonDown('left'),
                      onHoldEnd: () => _controlService.sendButtonUp('left'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    flex: 2,
                    child: _MouseButtonTile(
                      label: 'Middle',
                      onTap: () => _controlService.sendClick('middle'),
                      onHoldStart: () => _controlService.sendButtonDown('middle'),
                      onHoldEnd: () => _controlService.sendButtonUp('middle'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    flex: 3,
                    child: _MouseButtonTile(
                      label: 'Right',
                      onTap: () => _controlService.sendClick('right'),
                      onHoldStart: () => _controlService.sendButtonDown('right'),
                      onHoldEnd: () => _controlService.sendButtonUp('right'),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSettingsCard() {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Material(
        color: const Color(0xFF0B0F17),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(10),
          side: const BorderSide(color: Color(0xFF1E293B)),
        ),
        child: Padding(
          padding: const EdgeInsets.all(10),
          child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('Pointer Speed', style: TextStyle(fontSize: 11, color: Color(0xFF94A3B8))),
              const Spacer(),
              _sensitivitySegment(
                current: _settings.pointerSensitivity,
                onChanged: (v) => _updateSettings(_settings.copyWith(pointerSensitivity: v)),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              const Text('Scroll Speed', style: TextStyle(fontSize: 11, color: Color(0xFF94A3B8))),
              const Spacer(),
              _sensitivitySegment(
                current: _settings.scrollSensitivity,
                onChanged: (v) => _updateSettings(_settings.copyWith(scrollSensitivity: v)),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              const Text('Double-Click', style: TextStyle(fontSize: 11, color: Color(0xFF94A3B8))),
              const Spacer(),
              SegmentedButton<DoubleClickSpeed>(
                showSelectedIcon: false,
                style: const ButtonStyle(
                  visualDensity: VisualDensity.compact,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                segments: const [
                  ButtonSegment(value: DoubleClickSpeed.fast, label: Text('Fast', style: TextStyle(fontSize: 10))),
                  ButtonSegment(value: DoubleClickSpeed.normal, label: Text('Normal', style: TextStyle(fontSize: 10))),
                  ButtonSegment(value: DoubleClickSpeed.slow, label: Text('Slow', style: TextStyle(fontSize: 10))),
                ],
                selected: {_settings.doubleClickSpeed},
                onSelectionChanged: (s) => _updateSettings(_settings.copyWith(doubleClickSpeed: s.first)),
              ),
            ],
          ),
          SwitchListTile.adaptive(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('Tap-to-Click', style: TextStyle(fontSize: 12)),
            value: _settings.tapToClickEnabled,
            onChanged: (v) => _updateSettings(_settings.copyWith(tapToClickEnabled: v)),
          ),
          SwitchListTile.adaptive(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('2-Finger Scroll & Right-Tap', style: TextStyle(fontSize: 12)),
            value: _settings.gesturesEnabled,
            onChanged: (v) => _updateSettings(_settings.copyWith(gesturesEnabled: v)),
          ),
          SwitchListTile.adaptive(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('Start in Drag Mode', style: TextStyle(fontSize: 12)),
            value: _settings.dragModeDefault,
            onChanged: (v) => _updateSettings(_settings.copyWith(dragModeDefault: v)),
          ),
        ],
      ),
        ),
      ),
    );
  }

  Widget _sensitivitySegment({
    required SensitivityLevel current,
    required ValueChanged<SensitivityLevel> onChanged,
  }) {
    return SegmentedButton<SensitivityLevel>(
      showSelectedIcon: false,
      style: const ButtonStyle(
        visualDensity: VisualDensity.compact,
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ),
      segments: const [
        ButtonSegment(value: SensitivityLevel.low, label: Text('Low', style: TextStyle(fontSize: 10))),
        ButtonSegment(value: SensitivityLevel.medium, label: Text('Med', style: TextStyle(fontSize: 10))),
        ButtonSegment(value: SensitivityLevel.high, label: Text('High', style: TextStyle(fontSize: 10))),
      ],
      selected: {current},
      onSelectionChanged: (s) => onChanged(s.first),
    );
  }
}

class _MouseButtonTile extends StatefulWidget {
  final String label;
  final VoidCallback onTap;
  final VoidCallback onHoldStart;
  final VoidCallback onHoldEnd;

  const _MouseButtonTile({
    required this.label,
    required this.onTap,
    required this.onHoldStart,
    required this.onHoldEnd,
  });

  @override
  State<_MouseButtonTile> createState() => _MouseButtonTileState();
}

class _MouseButtonTileState extends State<_MouseButtonTile> {
  bool _held = false;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: widget.onTap,
      onLongPressStart: (_) {
        setState(() => _held = true);
        widget.onHoldStart();
      },
      onLongPressEnd: (_) {
        setState(() => _held = false);
        widget.onHoldEnd();
      },
      onLongPressCancel: () {
        if (_held) {
          setState(() => _held = false);
          widget.onHoldEnd();
        }
      },
      child: Container(
        height: 40,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: _held ? const Color(0xFF0369A1) : const Color(0xFF1E293B),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(
            color: _held ? const Color(0xFF38BDF8) : const Color(0xFF334155),
          ),
        ),
        child: Text(
          _held ? '${widget.label} (Held)' : widget.label,
          style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
        ),
      ),
    );
  }
}

class _TouchpadSurface extends StatefulWidget {
  final RemoteControlService controlService;
  final TouchpadSettings settings;
  final void Function(bool held) onDragHoldChanged;

  const _TouchpadSurface({
    required this.controlService,
    required this.settings,
    required this.onDragHoldChanged,
  });

  @override
  State<_TouchpadSurface> createState() => _TouchpadSurfaceState();
}

class _TouchpadSurfaceState extends State<_TouchpadSurface> {
  final Map<int, Offset> _pointers = {};
  int _maxPointers = 0;
  double _totalMoveDist = 0.0;
  DateTime? _downTime;
  DateTime? _lastTapTime;
  Timer? _longPressTimer;
  bool _longPressActive = false;
  bool _touchActive = false;
  double _pendingDx = 0.0;
  double _pendingDy = 0.0;
  DateTime _lastMoveSent = DateTime.fromMillisecondsSinceEpoch(0);
  double _pendingScrollDy = 0.0;
  double _pendingScrollDx = 0.0;
  DateTime _lastScrollSent = DateTime.fromMillisecondsSinceEpoch(0);

  @override
  void dispose() {
    _longPressTimer?.cancel();
    super.dispose();
  }

  void _flushMove({bool force = false}) {
    if (_pendingDx == 0.0 && _pendingDy == 0.0) return;
    final now = DateTime.now();
    if (!force && now.difference(_lastMoveSent).inMilliseconds < 25) {
      return;
    }
    widget.controlService.sendPointerMoveDelta(_pendingDx, _pendingDy);
    _pendingDx = 0.0;
    _pendingDy = 0.0;
    _lastMoveSent = now;
  }

  void _flushScroll({bool force = false}) {
    if (_pendingScrollDy == 0.0 && _pendingScrollDx == 0.0) return;
    final now = DateTime.now();
    if (!force && now.difference(_lastScrollSent).inMilliseconds < 30) {
      return;
    }
    widget.controlService.sendScroll(_pendingScrollDy, scrollDx: _pendingScrollDx);
    _pendingScrollDy = 0.0;
    _pendingScrollDx = 0.0;
    _lastScrollSent = now;
  }

  @override
  Widget build(BuildContext context) {
    final height = MediaQuery.of(context).orientation == Orientation.landscape ? 96.0 : 145.0;
    return LayoutBuilder(
      builder: (context, constraints) {
        final w = constraints.maxWidth > 0 ? constraints.maxWidth : 300.0;
        return Listener(
          behavior: HitTestBehavior.opaque,
          onPointerDown: (e) {
            setState(() => _touchActive = true);
            _pointers[e.pointer] = e.localPosition;
            if (_pointers.length > _maxPointers) {
              _maxPointers = _pointers.length;
            }
            if (_pointers.length == 1) {
              _totalMoveDist = 0.0;
              _downTime = DateTime.now();
              _longPressActive = false;
              _longPressTimer?.cancel();
              _longPressTimer = Timer(const Duration(milliseconds: 450), () {
                if (_pointers.length == 1 && _totalMoveDist < 10.0) {
                  _longPressActive = true;
                  widget.controlService.sendButtonDown('left');
                  widget.onDragHoldChanged(true);
                }
              });
            } else {
              _longPressTimer?.cancel();
            }
          },
          onPointerMove: (e) {
            final prev = _pointers[e.pointer];
            _pointers[e.pointer] = e.localPosition;
            if (prev == null) return;
            final delta = e.localPosition - prev;
            _totalMoveDist += delta.distance;
            if (_totalMoveDist >= 10.0) {
              _longPressTimer?.cancel();
            }
            if (_pointers.length == 1) {
              final mult = widget.settings.pointerMultiplier;
              _pendingDx += (delta.dx / w) * mult;
              _pendingDy += (delta.dy / height) * mult;
              _flushMove();
            } else if (_pointers.length == 2 && widget.settings.gesturesEnabled) {
              final div = widget.settings.scrollDivisor;
              // Average across both pointers & scale cleanly for Win32 WHEEL_DELTA
              _pendingScrollDy += (delta.dy / div) * 1.6;
              _pendingScrollDx += (-delta.dx / div) * 1.6;
              _flushScroll();
            }
          },
          onPointerUp: (e) {
            _flushMove(force: true);
            _flushScroll(force: true);
            _pointers.remove(e.pointer);
            _longPressTimer?.cancel();
            if (_pointers.isEmpty) {
              setState(() => _touchActive = false);
              if (_longPressActive) {
                widget.controlService.sendButtonUp('left');
                widget.onDragHoldChanged(false);
                _longPressActive = false;
              } else if (_totalMoveDist < 12.0 &&
                  _downTime != null &&
                  DateTime.now().difference(_downTime!).inMilliseconds < 350) {
                if (_maxPointers >= 2 && widget.settings.gesturesEnabled) {
                  widget.controlService.sendClick('right');
                } else if (widget.settings.tapToClickEnabled) {
                  final now = DateTime.now();
                  if (_lastTapTime != null &&
                      now.difference(_lastTapTime!).inMilliseconds <
                          widget.settings.doubleClickWindowMs) {
                    widget.controlService.sendDoubleClick();
                    _lastTapTime = null;
                  } else {
                    widget.controlService.sendClick('left');
                    _lastTapTime = now;
                  }
                }
              }
              _maxPointers = 0;
            }
          },
          onPointerCancel: (e) {
            _pointers.remove(e.pointer);
            _longPressTimer?.cancel();
            if (_longPressActive) {
              widget.controlService.sendButtonUp('left');
              widget.onDragHoldChanged(false);
              _longPressActive = false;
            }
            if (_pointers.isEmpty) {
              _maxPointers = 0;
              setState(() => _touchActive = false);
            }
          },
          child: Container(
            height: height,
            width: double.infinity,
            decoration: BoxDecoration(
              color: _touchActive ? const Color(0xFF0F172A) : const Color(0xFF0B0F17),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: _touchActive ? const Color(0xFF38BDF8) : const Color(0xFF334155),
                width: _touchActive ? 1.5 : 1.0,
              ),
            ),
            child: Center(
              child: Text(
                _touchActive ? 'Moving Pointer' : 'Touchpad Area',
                style: TextStyle(
                  color: _touchActive ? const Color(0xFF38BDF8) : const Color(0xFF64748B),
                  fontSize: 13,
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
