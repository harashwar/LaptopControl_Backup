import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:video_player/video_player.dart';

import '../../../models/pairing_models.dart';
import '../models/media_model.dart';
import '../services/media_service.dart';

class MediaViewerScreen extends StatefulWidget {
  final MediaItemModel item;
  final PairedLaptopRecord laptop;
  final String sessionId;
  final MediaService mediaService;
  final VoidCallback onDeleted;

  const MediaViewerScreen({
    super.key,
    required this.item,
    required this.laptop,
    required this.sessionId,
    required this.mediaService,
    required this.onDeleted,
  });

  @override
  State<MediaViewerScreen> createState() => _MediaViewerScreenState();
}

class _MediaViewerScreenState extends State<MediaViewerScreen> {
  Map<String, String>? _authHeaders;
  VideoPlayerController? _videoController;
  bool _loadingVideo = false;
  String? _videoError;
  bool _fullscreen = false;

  bool _downloading = false;
  double _downloadProgress = 0.0;
  MediaDownloadCancelToken? _cancelToken;
  String? _savedPath;
  String? _actionError;

  @override
  void initState() {
    super.initState();
    _initMedia();
  }

  @override
  void dispose() {
    _cancelToken?.cancel();
    _videoController?.dispose();
    if (_fullscreen) {
      SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    }
    super.dispose();
  }

  Future<void> _initMedia() async {
    final path = '/api/v1/media/${widget.item.id}/download';
    final headers = await widget.mediaService.authHeaders(
      method: 'GET',
      path: path,
      laptop: widget.laptop,
      sessionId: widget.sessionId,
    );
    if (!mounted) return;
    setState(() => _authHeaders = headers);

    if (widget.item.mediaType == 'recording') {
      setState(() => _loadingVideo = true);
      final uri = Uri(
        scheme: 'http',
        host: widget.laptop.host,
        port: widget.laptop.port,
        path: path,
      );
      final ctrl = VideoPlayerController.networkUrl(uri, httpHeaders: headers);
      _videoController = ctrl;
      try {
        await ctrl.initialize();
        ctrl.addListener(() {
          if (mounted) setState(() {});
        });
      } catch (e) {
        if (mounted) setState(() => _videoError = 'Playback failed: $e');
      } finally {
        if (mounted) setState(() => _loadingVideo = false);
      }
    }
  }

  Future<void> _downloadToPhone() async {
    if (_downloading) return;
    final token = MediaDownloadCancelToken();
    setState(() {
      _downloading = true;
      _downloadProgress = 0.0;
      _cancelToken = token;
      _actionError = null;
    });
    try {
      final file = await widget.mediaService.downloadMedia(
        laptop: widget.laptop,
        sessionId: widget.sessionId,
        item: widget.item,
        cancelToken: token,
        onProgress: (rec, tot) {
          if (!mounted) return;
          setState(() {
            _downloadProgress = tot > 0 ? (rec / tot).clamp(0.0, 1.0) : 0.0;
          });
        },
      );
      if (!mounted) return;
      setState(() => _savedPath = file.path);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Saved & SHA-256 verified: ${widget.item.filename}')),
      );
    } catch (e) {
      if (mounted) setState(() => _actionError = e.toString());
    } finally {
      if (mounted) {
        setState(() {
          _downloading = false;
          _cancelToken = null;
        });
      }
    }
  }

  Future<void> _confirmDelete() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete Media'),
        content: Text('Delete "${widget.item.filename}" from Windows laptop?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: const Color(0xFFDC2626)),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await widget.mediaService.deleteMedia(
        laptop: widget.laptop,
        sessionId: widget.sessionId,
        mediaId: widget.item.id,
      );
      widget.onDeleted();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) setState(() => _actionError = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final downloadUri = Uri(
      scheme: 'http',
      host: widget.laptop.host,
      port: widget.laptop.port,
      path: '/api/v1/media/${item.id}/download',
    );

    return Scaffold(
      appBar: _fullscreen
          ? null
          : AppBar(
              title: Text(item.filename, overflow: TextOverflow.ellipsis),
              actions: [
                IconButton(
                  tooltip: 'Save to Phone',
                  onPressed: _downloading ? null : _downloadToPhone,
                  icon: const Icon(Icons.download),
                ),
                IconButton(
                  tooltip: 'Delete',
                  onPressed: _confirmDelete,
                  icon: const Icon(Icons.delete_outline, color: Color(0xFFF87171)),
                ),
              ],
            ),
      body: Column(
        children: [
          Expanded(
            child: Container(
              color: Colors.black,
              width: double.infinity,
              child: item.mediaType == 'screenshot'
                  ? (_authHeaders == null
                      ? const Center(child: CircularProgressIndicator())
                      : InteractiveViewer(
                          minScale: 1.0,
                          maxScale: 5.0,
                          child: Center(
                            child: Image.network(
                              downloadUri.toString(),
                              headers: _authHeaders,
                              fit: BoxFit.contain,
                              errorBuilder: (_, e, __) => Center(
                                child: Text('Failed to load image: $e'),
                              ),
                            ),
                          ),
                        ))
                  : _buildVideoPlayer(),
            ),
          ),
          if (_downloading)
            Padding(
              padding: const EdgeInsets.all(10),
              child: Row(
                children: [
                  Expanded(child: LinearProgressIndicator(value: _downloadProgress)),
                  const SizedBox(width: 10),
                  Text('${(_downloadProgress * 100).toStringAsFixed(0)}%'),
                  TextButton(
                    onPressed: () => _cancelToken?.cancel(),
                    child: const Text('Cancel'),
                  ),
                ],
              ),
            ),
          if (_actionError != null)
            Padding(
              padding: const EdgeInsets.all(8),
              child: Text(_actionError!, style: const TextStyle(color: Color(0xFFF87171), fontSize: 12)),
            ),
          if (!_fullscreen)
            Container(
              width: double.infinity,
              color: const Color(0xFF0F172A),
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${item.width}x${item.height} • ${(item.fileSize / 1024).toStringAsFixed(1)} KB'
                    '${item.mediaType == "recording" ? " • ${item.durationSeconds.toStringAsFixed(1)}s" : ""}',
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                  Text(
                    'SHA-256: ${item.sha256.isNotEmpty ? item.sha256.substring(0, 16) : "-"}...',
                    style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
                  ),
                  if (_savedPath != null)
                    Text(
                      'Saved: $_savedPath',
                      style: const TextStyle(fontSize: 11, color: Color(0xFF34D399)),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildVideoPlayer() {
    if (_loadingVideo) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_videoError != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Text(_videoError!, style: const TextStyle(color: Color(0xFFF87171))),
        ),
      );
    }
    final ctrl = _videoController;
    if (ctrl == null || !ctrl.value.isInitialized) {
      return const Center(child: Text('Video unavailable'));
    }

    final pos = ctrl.value.position;
    final dur = ctrl.value.duration;
    final maxMs = dur.inMilliseconds > 0 ? dur.inMilliseconds.toDouble() : 1.0;

    return Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        Expanded(
          child: Center(
            child: AspectRatio(
              aspectRatio: ctrl.value.aspectRatio,
              child: VideoPlayer(ctrl),
            ),
          ),
        ),
        Container(
          color: const Color(0xFF0B0F17),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
          child: Row(
            children: [
              IconButton(
                onPressed: () {
                  setState(() {
                    ctrl.value.isPlaying ? ctrl.pause() : ctrl.play();
                  });
                },
                icon: Icon(ctrl.value.isPlaying ? Icons.pause : Icons.play_arrow),
              ),
              Expanded(
                child: Slider(
                  value: pos.inMilliseconds.toDouble().clamp(0.0, maxMs),
                  max: maxMs,
                  onChanged: (v) => ctrl.seekTo(Duration(milliseconds: v.toInt())),
                ),
              ),
              Text(
                '${pos.inSeconds}s / ${dur.inSeconds}s',
                style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
              ),
              IconButton(
                onPressed: () async {
                  setState(() => _fullscreen = !_fullscreen);
                  if (_fullscreen) {
                    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
                  } else {
                    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
                  }
                },
                icon: Icon(_fullscreen ? Icons.fullscreen_exit : Icons.fullscreen),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
