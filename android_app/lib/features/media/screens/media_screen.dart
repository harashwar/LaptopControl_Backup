import 'dart:async';

import 'package:flutter/material.dart';

import '../../../repositories/connection_repository.dart';
import '../../../services/websocket_service.dart';
import '../../../widgets/connection_badge.dart';
import '../models/media_model.dart';
import '../services/media_service.dart';
import '../widgets/recording_card.dart';
import '../widgets/screenshot_grid.dart';
import 'media_viewer_screen.dart';

class MediaScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final MediaService? mediaService;

  const MediaScreen({
    super.key,
    required this.repository,
    this.mediaService,
  });

  @override
  State<MediaScreen> createState() => _MediaScreenState();
}

class _MediaScreenState extends State<MediaScreen> {
  late final MediaService _service;

  List<MediaItemModel> _items = const [];
  RecordingStatusModel _recStatus = const RecordingStatusModel(status: 'idle');
  MediaStorageUsageModel? _storage;

  bool _loading = false;
  bool _capturing = false;
  String? _error;
  Timer? _recPollTimer;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.mediaService ??
        MediaService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    if (_isConnected) {
      _initialize();
    }
  }

  @override
  void dispose() {
    _recPollTimer?.cancel();
    widget.repository.removeListener(_onRepoChanged);
    _service.closeSocket();
    super.dispose();
  }

  void _onRepoChanged() {
    if (!mounted) return;
    if (_isConnected && _items.isEmpty && !_loading) {
      _initialize();
    } else if (!_isConnected) {
      _recPollTimer?.cancel();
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
      onRecordingStatus: (st) {
        if (!mounted) return;
        setState(() => _recStatus = st);
        if (st.status == 'approved' && st.recordingId != null) {
          _startApprovedRecording(st.recordingId!);
        }
      },
      onItemAdded: (item) {
        if (!mounted) return;
        setState(() {
          _items = [item, ..._items.where((e) => e.id != item.id)];
        });
      },
      onError: (err) {
        if (mounted) setState(() => _error = err);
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
      final listRes = await _service.listMedia(laptop: laptop, sessionId: sessionId);
      final stRes = await _service.getRecordingStatus(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;
      setState(() {
        _items = listRes.items;
        _storage = listRes.storage ?? stRes.storage;
        _recStatus = stRes.status;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _captureScreenshot() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null || _capturing) return;
    setState(() {
      _capturing = true;
      _error = null;
    });
    try {
      final item = await _service.captureScreenshot(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;
      setState(() {
        _items = [item, ..._items.where((e) => e.id != item.id)];
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _capturing = false);
    }
  }

  Future<void> _requestRecording() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    setState(() => _error = null);
    try {
      final st = await _service.requestRecording(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;
      setState(() => _recStatus = st);
      if (st.status == 'approved' && st.recordingId != null) {
        await _startApprovedRecording(st.recordingId!);
      } else {
        _startRecordingPolling();
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  void _startRecordingPolling() {
    _recPollTimer?.cancel();
    _recPollTimer = Timer.periodic(const Duration(seconds: 1), (_) async {
      final laptop = widget.repository.pairedLaptop;
      final sessionId = widget.repository.currentSessionId;
      if (!mounted || laptop == null || sessionId == null) {
        _recPollTimer?.cancel();
        return;
      }
      try {
        final res = await _service.getRecordingStatus(laptop: laptop, sessionId: sessionId);
        if (!mounted) return;
        setState(() => _recStatus = res.status);
        if (res.status.status == 'approved' && res.status.recordingId != null) {
          _recPollTimer?.cancel();
          await _startApprovedRecording(res.status.recordingId!);
        } else if (res.status.status == 'rejected' ||
            res.status.status == 'failed' ||
            res.status.status == 'ready' ||
            res.status.status == 'idle') {
          _recPollTimer?.cancel();
          await _refreshAll();
        }
      } catch (_) {}
    });
  }

  Future<void> _startApprovedRecording(String recordingId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    try {
      final st = await _service.startRecording(
        laptop: laptop,
        sessionId: sessionId,
        recordingId: recordingId,
      );
      if (mounted) {
        setState(() => _recStatus = st);
        _startRecordingPolling();
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _stopRecording() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    _recPollTimer?.cancel();
    try {
      final st = await _service.stopRecording(
        laptop: laptop,
        sessionId: sessionId,
        recordingId: _recStatus.recordingId,
      );
      if (!mounted) return;
      setState(() => _recStatus = st);
      await _refreshAll();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  void _openViewer(MediaItemModel item) {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => MediaViewerScreen(
          item: item,
          laptop: laptop,
          sessionId: sessionId,
          mediaService: _service,
          onDeleted: _refreshAll,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Media & Recordings'),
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
            const Icon(Icons.perm_media, size: 56, color: Color(0xFFF87171)),
            const SizedBox(height: 16),
            const Text(
              'Laptop Disconnected',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Reconnect to your paired Windows laptop to capture screenshots and recordings.',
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
    final screenshots = _items.where((e) => e.mediaType == 'screenshot').toList();
    final recordings = _items.where((e) => e.mediaType == 'recording').toList();
    final isRecording = _recStatus.status == 'recording';
    final isPending = _recStatus.status == 'pending_approval';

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
        // Capture & Recording Controls
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: ElevatedButton.icon(
                        onPressed: _capturing ? null : _captureScreenshot,
                        icon: const Icon(Icons.camera_alt, size: 18),
                        label: Text(_capturing ? 'Capturing...' : 'Capture Screenshot'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: isRecording || isPending
                          ? ElevatedButton.icon(
                              style: ElevatedButton.styleFrom(
                                backgroundColor: const Color(0xFFDC2626),
                                foregroundColor: Colors.white,
                              ),
                              onPressed: _stopRecording,
                              icon: const Icon(Icons.stop, size: 18),
                              label: const Text('Stop Recording'),
                            )
                          : ElevatedButton.icon(
                              onPressed: _requestRecording,
                              icon: const Icon(Icons.fiber_manual_record, size: 18),
                              label: const Text('Start Recording'),
                            ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                Text(
                  isRecording
                      ? 'Recording Active • ${_recStatus.durationSeconds.toStringAsFixed(1)}s (${_recStatus.fps} FPS)'
                      : (isPending
                          ? 'Waiting for Windows recording approval...'
                          : 'Recording Status: ${_recStatus.status}'),
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: isRecording
                        ? const Color(0xFFF87171)
                        : (isPending ? const Color(0xFFFBBF24) : const Color(0xFF94A3B8)),
                  ),
                ),
                if (_storage != null && _storage!.warning)
                  const Padding(
                    padding: EdgeInsets.only(top: 4),
                    child: Text(
                      'Warning: Windows media storage is nearing its configured limit.',
                      style: TextStyle(fontSize: 11, color: Color(0xFFFBBF24)),
                    ),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        const Text(
          'Screenshots',
          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        ScreenshotGrid(screenshots: screenshots, onTap: _openViewer),
        const SizedBox(height: 14),
        const Text(
          'Screen Recordings',
          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        if (recordings.isEmpty)
          const Card(
            child: Padding(
              padding: EdgeInsets.all(16),
              child: Text(
                'No screen recordings yet.',
                style: TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
              ),
            ),
          )
        else
          for (final rec in recordings)
            RecordingCard(recording: rec, onTap: () => _openViewer(rec)),
      ],
    );
  }
}
