import 'dart:async';

import 'package:flutter/material.dart';

import '../models/terminal_command_model.dart';
import '../models/terminal_session_model.dart';
import '../repositories/connection_repository.dart';
import '../services/terminal_service.dart';
import '../services/websocket_service.dart';
import '../widgets/connection_badge.dart';
import '../widgets/terminal_output_panel.dart';

class TerminalManagerScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final TerminalService? terminalService;

  const TerminalManagerScreen({
    super.key,
    required this.repository,
    this.terminalService,
  });

  @override
  State<TerminalManagerScreen> createState() => _TerminalManagerScreenState();
}

class _TerminalManagerScreenState extends State<TerminalManagerScreen> {
  late final TerminalService _service;
  final TextEditingController _cmdController = TextEditingController();

  List<TerminalDirectoryModel> _directories = const [];
  List<TerminalSessionModel> _sessions = const [];
  List<TerminalCommandModel> _commands = const [];

  String? _selectedDirectoryId;
  String? _activeSessionId;
  String? _selectedCommandId;

  bool _loading = false;
  bool _submitting = false;
  String? _error;
  Timer? _pollTimer;
  int _reqCounter = 0;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.terminalService ??
        TerminalService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    if (_isConnected) {
      _initialize();
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    widget.repository.removeListener(_onRepoChanged);
    _cmdController.dispose();
    _service.closeSocket();
    super.dispose();
  }

  void _onRepoChanged() {
    if (!mounted) return;
    if (_isConnected && _directories.isEmpty && !_loading) {
      _initialize();
    } else if (!_isConnected) {
      _pollTimer?.cancel();
      _service.closeSocket();
      setState(() {});
    } else {
      setState(() {});
    }
  }

  Future<void> _initialize() async {
    await _refreshAll();
    await _connectSocket();
  }

  Future<void> _connectSocket() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    await _service.connectSocket(
      laptop: laptop,
      sessionId: sessionId,
      onOutput: (commandId, channel, chunk) {
        if (!mounted) return;
        setState(() {
          _commands = _commands.map((c) {
            if (c.commandId != commandId) return c;
            if (channel == 'stderr') {
              return c.copyWith(stderrPreview: c.stderrPreview + chunk);
            }
            return c.copyWith(stdoutPreview: c.stdoutPreview + chunk);
          }).toList();
        });
      },
      onCommandStatus: (updated) {
        if (!mounted) return;
        setState(() {
          final idx = _commands.indexWhere((c) => c.commandId == updated.commandId);
          if (idx >= 0) {
            final prev = _commands[idx];
            _commands[idx] = updated.copyWith(
              stdoutPreview: updated.stdoutPreview.isNotEmpty
                  ? updated.stdoutPreview
                  : prev.stdoutPreview,
              stderrPreview: updated.stderrPreview.isNotEmpty
                  ? updated.stderrPreview
                  : prev.stderrPreview,
            );
          } else {
            _commands = [updated, ..._commands];
          }
          _selectedCommandId ??= updated.commandId;
        });
      },
      onSessionStatus: (updated) {
        if (!mounted) return;
        setState(() {
          _sessions = _sessions
              .map((s) => s.sessionId == updated.sessionId ? updated : s)
              .toList();
        });
      },
      onError: (err) {
        if (!mounted) return;
        setState(() => _error = err);
      },
      onDone: () {},
    );
  }

  Future<void> _refreshAll() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final dirs = await _service.listDirectories(laptop: laptop, sessionId: sessionId);
      final sessions = await _service.listSessions(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;

      String? nextDirId = _selectedDirectoryId;
      if (nextDirId == null || !dirs.any((d) => d.id == nextDirId)) {
        nextDirId = dirs.isNotEmpty ? dirs.first.id : null;
      }

      String? nextSessionId = _activeSessionId;
      if (nextSessionId == null || !sessions.any((s) => s.sessionId == nextSessionId)) {
        final active = sessions.where((s) => s.status == 'active').toList();
        nextSessionId = active.isNotEmpty
            ? active.first.sessionId
            : (sessions.isNotEmpty ? sessions.first.sessionId : null);
      }

      setState(() {
        _directories = dirs;
        _sessions = sessions;
        _selectedDirectoryId = nextDirId;
        _activeSessionId = nextSessionId;
      });

      if (nextSessionId != null) {
        await _loadSessionDetail(nextSessionId);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _loadSessionDetail(String terminalSessionId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    final detail = await _service.getSessionDetail(
      laptop: laptop,
      sessionId: sessionId,
      terminalSessionId: terminalSessionId,
    );
    if (!mounted) return;
    setState(() {
      _commands = detail.commands;
      if (_commands.isNotEmpty &&
          (_selectedCommandId == null ||
              !_commands.any((c) => c.commandId == _selectedCommandId))) {
        _selectedCommandId = _commands.first.commandId;
      }
    });
  }

  Future<void> _createSession() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final dirId = _selectedDirectoryId;
    if (laptop == null || sessionId == null || dirId == null) return;

    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final created = await _service.createSession(
        laptop: laptop,
        sessionId: sessionId,
        directoryId: dirId,
      );
      if (!mounted) return;
      setState(() {
        _sessions = [created, ..._sessions];
        _activeSessionId = created.sessionId;
        _commands = const [];
        _selectedCommandId = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _submitCommand() async {
    if (_submitting) return;
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final termSid = _activeSessionId;
    final text = _cmdController.text.trim();
    if (laptop == null || sessionId == null || termSid == null || text.isEmpty) {
      return;
    }

    setState(() {
      _submitting = true;
      _error = null;
    });
    try {
      _reqCounter += 1;
      final reqId = 'android-${DateTime.now().millisecondsSinceEpoch}-$_reqCounter';
      final cmd = await _service.submitCommand(
        laptop: laptop,
        sessionId: sessionId,
        terminalSessionId: termSid,
        command: text,
        clientRequestId: reqId,
      );
      if (!mounted) return;
      _cmdController.clear();
      setState(() {
        _commands = [cmd, ..._commands];
        _selectedCommandId = cmd.commandId;
      });
      _startCommandPolling(cmd.commandId);
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  void _startCommandPolling(String commandId) {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(seconds: 2), (_) async {
      final termSid = _activeSessionId;
      if (!mounted || !_isConnected || termSid == null) {
        _pollTimer?.cancel();
        return;
      }
      try {
        await _loadSessionDetail(termSid);
        final match = _commands.where((c) => c.commandId == commandId).toList();
        if (match.isNotEmpty && match.first.isTerminal) {
          _pollTimer?.cancel();
        }
      } catch (_) {}
    });
  }

  Future<void> _stopSelectedCommand() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final cmdId = _selectedCommandId;
    if (laptop == null || sessionId == null || cmdId == null) return;
    try {
      final updated = await _service.stopCommand(
        laptop: laptop,
        sessionId: sessionId,
        commandId: cmdId,
      );
      if (!mounted) return;
      setState(() {
        _commands = _commands
            .map((c) => c.commandId == updated.commandId ? updated : c)
            .toList();
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    }
  }

  Future<void> _closeActiveSession() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final termSid = _activeSessionId;
    if (laptop == null || sessionId == null || termSid == null) return;
    try {
      final closed = await _service.closeSession(
        laptop: laptop,
        sessionId: sessionId,
        terminalSessionId: termSid,
      );
      if (!mounted) return;
      setState(() {
        _sessions = _sessions
            .map((s) => s.sessionId == closed.sessionId ? closed : s)
            .toList();
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Terminal Manager'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            onPressed: _isConnected && !_loading ? _refreshAll : null,
            icon: const Icon(Icons.refresh),
          ),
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
            const Icon(Icons.terminal, size: 56, color: Color(0xFFF87171)),
            const SizedBox(height: 16),
            const Text(
              'Laptop Disconnected',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Reconnect to your paired Windows laptop to manage terminal sessions.',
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
    TerminalSessionModel? activeSession;
    for (final s in _sessions) {
      if (s.sessionId == _activeSessionId) {
        activeSession = s;
        break;
      }
    }

    TerminalCommandModel? selectedCommand;
    for (final c in _commands) {
      if (c.commandId == _selectedCommandId) {
        selectedCommand = c;
        break;
      }
    }

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        if (_loading) const LinearProgressIndicator(),
        if (_error != null)
          Card(
            color: const Color(0xFF451A1A),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(_error!, style: const TextStyle(fontSize: 13)),
            ),
          ),
        // Directory selection + New Session
        Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Approved Working Directory',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
                if (_directories.isEmpty)
                  const Text(
                    'No approved directories configured on Windows. Add one in the Windows Agent Terminal Manager tab.',
                    style: TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
                  )
                else
                  Row(
                    children: [
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          initialValue: _selectedDirectoryId,
                          isExpanded: true,
                          decoration: const InputDecoration(
                            isDense: true,
                            border: OutlineInputBorder(),
                          ),
                          items: _directories
                              .map(
                                (d) => DropdownMenuItem(
                                  value: d.id,
                                  child: Text(
                                    '${d.label} (${d.path})',
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(fontSize: 13),
                                  ),
                                ),
                              )
                              .toList(),
                          onChanged: (v) => setState(() => _selectedDirectoryId = v),
                        ),
                      ),
                      const SizedBox(width: 8),
                      ElevatedButton.icon(
                        onPressed: _loading ? null : _createSession,
                        icon: const Icon(Icons.add, size: 18),
                        label: const Text('New Session'),
                      ),
                    ],
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 10),
        // Active session selector + Close button
        if (_sessions.isNotEmpty)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                children: [
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: _activeSessionId,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'Terminal Session',
                        isDense: true,
                        border: OutlineInputBorder(),
                      ),
                      items: _sessions
                          .map(
                            (s) => DropdownMenuItem(
                              value: s.sessionId,
                              child: Text(
                                '${s.workingDir} [${s.status}]',
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(fontSize: 13),
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: (v) {
                        if (v == null) return;
                        setState(() {
                          _activeSessionId = v;
                          _selectedCommandId = null;
                        });
                        _loadSessionDetail(v);
                      },
                    ),
                  ),
                  const SizedBox(width: 8),
                  if (activeSession?.status == 'active')
                    OutlinedButton(
                      onPressed: _closeActiveSession,
                      child: const Text('Close'),
                    ),
                ],
              ),
            ),
          ),
        const SizedBox(height: 10),
        // Command submission
        if (activeSession != null && activeSession.status == 'active')
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _cmdController,
                  minLines: 1,
                  maxLines: 6,
                  keyboardType: TextInputType.multiline,
                  decoration: const InputDecoration(
                    hintText: 'Enter PowerShell command (multiline supported)...',
                    isDense: true,
                    border: OutlineInputBorder(),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton.icon(
                onPressed: _submitting ? null : _submitCommand,
                icon: const Icon(Icons.play_arrow, size: 18),
                label: const Text('Run'),
              ),
            ],
          ),
        const SizedBox(height: 12),
        TerminalOutputPanel(
          command: selectedCommand,
          onStopCommand: _stopSelectedCommand,
        ),
        if (_commands.length > 1) ...[
          const SizedBox(height: 12),
          const Text(
            'Recent Commands',
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 6),
          for (final cmd in _commands)
            ListTile(
              dense: true,
              selected: cmd.commandId == _selectedCommandId,
              title: Text(
                cmd.commandText,
                style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                overflow: TextOverflow.ellipsis,
              ),
              subtitle: Text(
                '${cmd.status} • exit=${cmd.exitCode ?? "-"}',
                style: const TextStyle(fontSize: 11),
              ),
              onTap: () => setState(() => _selectedCommandId = cmd.commandId),
            ),
        ],
      ],
    );
  }
}
