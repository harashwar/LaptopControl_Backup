import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cryptography/cryptography.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../../../models/pairing_models.dart';
import '../../../services/crypto_service.dart';
import '../models/media_model.dart';

class MediaServiceException implements Exception {
  final String message;
  const MediaServiceException(this.message);
  @override
  String toString() => message;
}

class MediaDownloadCancelToken {
  bool cancelled = false;
  void cancel() => cancelled = true;
}

class MediaService {
  final CryptoService _crypto;
  final http.Client _client;
  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;

  MediaService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Future<Map<String, String>> authHeaders({
    required String method,
    required String path,
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    final timestamp = DateTime.now().toUtc().toIso8601String();
    final sig = await _crypto.signUtf8Base64(
      '$method|$path|$timestamp|$sessionId',
    );
    return {
      'Accept': 'application/json',
      'Content-Type': 'application/json',
      'X-Device-Id': laptop.deviceId,
      'X-Session-Id': sessionId,
      'X-Timestamp': timestamp,
      'X-Signature': sig,
    };
  }

  Map<String, dynamic> _decodeOrThrow(http.Response resp) {
    final body = resp.body.isNotEmpty
        ? jsonDecode(resp.body) as Map<String, dynamic>
        : <String, dynamic>{};
    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      return body;
    }
    final err = body['error'] as Map<String, dynamic>?;
    final detail = body['detail'] as Map<String, dynamic>?;
    final msg = err?['message'] as String? ??
        detail?['message'] as String? ??
        'Request failed (${resp.statusCode})';
    throw MediaServiceException(msg);
  }

  Future<MediaItemModel> captureScreenshot({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String format = 'jpeg',
    int quality = 88,
  }) async {
    const path = '/api/v1/media/screenshot';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(uri, headers: headers, body: jsonEncode({'format': format, 'quality': quality}))
        .timeout(const Duration(seconds: 15));
    final data = _decodeOrThrow(resp);
    return MediaItemModel.fromJson(data['item'] as Map<String, dynamic>);
  }

  Future<RecordingStatusModel> requestRecording({
    required PairedLaptopRecord laptop,
    required String sessionId,
    int fps = 15,
  }) async {
    const path = '/api/v1/media/recording/request';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(uri, headers: headers, body: jsonEncode({'fps': fps}))
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return RecordingStatusModel.fromJson(data['status'] as Map<String, dynamic>);
  }

  Future<RecordingStatusModel> startRecording({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String recordingId,
  }) async {
    const path = '/api/v1/media/recording/start';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(uri, headers: headers, body: jsonEncode({'recording_id': recordingId}))
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return RecordingStatusModel.fromJson(data['status'] as Map<String, dynamic>);
  }

  Future<RecordingStatusModel> stopRecording({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? recordingId,
  }) async {
    const path = '/api/v1/media/recording/stop';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          uri,
          headers: headers,
          body: jsonEncode(recordingId == null ? {} : {'recording_id': recordingId}),
        )
        .timeout(const Duration(seconds: 20));
    final data = _decodeOrThrow(resp);
    return RecordingStatusModel.fromJson(data['status'] as Map<String, dynamic>);
  }

  Future<({RecordingStatusModel status, MediaStorageUsageModel? storage})> getRecordingStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/media/recording/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return (
      status: RecordingStatusModel.fromJson(data['status'] as Map<String, dynamic>),
      storage: data['storage'] != null
          ? MediaStorageUsageModel.fromJson(data['storage'] as Map<String, dynamic>)
          : null,
    );
  }

  Future<({List<MediaItemModel> items, MediaStorageUsageModel? storage})> listMedia({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/media/list';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    final raw = (data['items'] as List<dynamic>?) ?? const [];
    return (
      items: raw.map((e) => MediaItemModel.fromJson(e as Map<String, dynamic>)).toList(),
      storage: data['storage'] != null
          ? MediaStorageUsageModel.fromJson(data['storage'] as Map<String, dynamic>)
          : null,
    );
  }

  Future<void> deleteMedia({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String mediaId,
  }) async {
    final path = '/api/v1/media/$mediaId/delete';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 10));
    _decodeOrThrow(resp);
  }

  Future<File> downloadMedia({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required MediaItemModel item,
    required void Function(int received, int total) onProgress,
    MediaDownloadCancelToken? cancelToken,
    Directory? targetDir,
  }) async {
    final dir = targetDir ?? await getApplicationDocumentsDirectory();
    final mediaDir = Directory('${dir.path}/LaptopControl_Media');
    if (!mediaDir.existsSync()) {
      mediaDir.createSync(recursive: true);
    }
    final destFile = File('${mediaDir.path}/${item.filename}');
    if (destFile.existsSync() && item.sha256.isNotEmpty) {
      final existingHash = await _sha256File(destFile);
      if (existingHash == item.sha256) {
        onProgress(item.fileSize, item.fileSize);
        return destFile;
      }
    }

    final path = '/api/v1/media/${item.id}/download';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );

    final req = http.Request('GET', uri)..headers.addAll(headers);
    final streamed = await _client.send(req).timeout(const Duration(seconds: 30));
    if (streamed.statusCode < 200 || streamed.statusCode >= 300) {
      throw MediaServiceException('Download failed (${streamed.statusCode})');
    }

    final tmpFile = File('${destFile.path}.part');
    final sink = tmpFile.openWrite();
    int received = 0;
    final total = streamed.contentLength ?? item.fileSize;
    try {
      await for (final chunk in streamed.stream) {
        if (cancelToken?.cancelled == true) {
          await sink.close();
          if (tmpFile.existsSync()) tmpFile.deleteSync();
          throw const MediaServiceException('Download cancelled');
        }
        sink.add(chunk);
        received += chunk.length;
        onProgress(received, total);
      }
      await sink.close();

      if (item.sha256.isNotEmpty) {
        final actualHash = await _sha256File(tmpFile);
        if (actualHash != item.sha256) {
          if (tmpFile.existsSync()) tmpFile.deleteSync();
          throw const MediaServiceException('SHA-256 verification failed');
        }
      }
      if (destFile.existsSync()) destFile.deleteSync();
      tmpFile.renameSync(destFile.path);
      return destFile;
    } catch (e) {
      try {
        await sink.close();
      } catch (_) {}
      if (tmpFile.existsSync()) {
        try {
          tmpFile.deleteSync();
        } catch (_) {}
      }
      rethrow;
    }
  }

  Future<String> _sha256File(File file) async {
    final algo = Sha256();
    final sink = algo.newHashSink();
    await for (final chunk in file.openRead()) {
      sink.add(chunk);
    }
    sink.close();
    final digest = await sink.hash();
    return digest.bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  }

  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(RecordingStatusModel status) onRecordingStatus,
    required void Function(MediaItemModel item) onItemAdded,
    required void Function(String error) onError,
    required void Function() onDone,
  }) async {
    await closeSocket();
    final wsUri = Uri(scheme: 'ws', host: laptop.host, port: laptop.port, path: '/ws/v1/media');
    try {
      _channel = WebSocketChannel.connect(wsUri);
      final timestamp = DateTime.now().toUtc().toIso8601String();
      final sig = await _crypto.signUtf8Base64(
        'WS|/ws/v1/media|$timestamp|$sessionId',
      );
      _channel!.sink.add(
        jsonEncode({
          'type': 'media.auth',
          'version': '1.0.0',
          'device_id': laptop.deviceId,
          'session_id': sessionId,
          'timestamp': timestamp,
          'signature': sig,
        }),
      );
      _wsSub = _channel!.stream.listen(
        (raw) {
          try {
            final msg = jsonDecode(raw as String) as Map<String, dynamic>;
            if (msg['type'] == 'media.recording_status') {
              onRecordingStatus(
                RecordingStatusModel.fromJson(msg['status'] as Map<String, dynamic>),
              );
            } else if (msg['type'] == 'media.item_added') {
              onItemAdded(
                MediaItemModel.fromJson(msg['item'] as Map<String, dynamic>),
              );
            } else if (msg['type'] == 'error') {
              onError((msg['detail'] as String?) ?? 'Media WebSocket error');
            }
          } catch (_) {}
        },
        onError: (e) => onError(e.toString()),
        onDone: onDone,
      );
    } on SocketException catch (e) {
      onError('Media socket error: $e');
    } catch (e) {
      onError('Media socket error: $e');
    }
  }

  Future<void> closeSocket() async {
    await _wsSub?.cancel();
    _wsSub = null;
    await _channel?.sink.close();
    _channel = null;
  }
}
