import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/pairing_models.dart';
import 'crypto_service.dart';

class ScreenStreamException implements Exception {
  final String message;
  const ScreenStreamException(this.message);
  @override
  String toString() => message;
}

class StreamSessionInfo {
  final String streamId;
  final String status;
  final String resolution;
  final double fps;

  const StreamSessionInfo({
    required this.streamId,
    required this.status,
    required this.resolution,
    required this.fps,
  });

  factory StreamSessionInfo.fromJson(Map<String, dynamic> json) {
    return StreamSessionInfo(
      streamId: json['stream_id'] as String,
      status: json['status'] as String? ?? 'unknown',
      resolution: json['resolution'] as String? ?? '1280x720',
      fps: (json['fps'] as num?)?.toDouble() ?? 0.0,
    );
  }
}

class DecodedFrame {
  final int seq;
  final int tsMs;
  final int width;
  final int height;
  final int quality;
  final Uint8List jpegBytes;

  const DecodedFrame({
    required this.seq,
    required this.tsMs,
    required this.width,
    required this.height,
    required this.quality,
    required this.jpegBytes,
  });
}

/// Binary header format: 'LC' (2B) + seq (4B) + ts_ms (8B) + width (2B) + height (2B) + quality (1B) = 19 bytes.
DecodedFrame? parseBinaryFramePacket(Uint8List bytes) {
  if (bytes.length <= 19) return null;
  if (bytes[0] != 0x4C || bytes[1] != 0x43) return null; // 'LC'
  final bd = ByteData.sublistView(bytes, 0, 19);
  final seq = bd.getUint32(2, Endian.big);
  final tsMs = bd.getUint64(6, Endian.big);
  final width = bd.getUint16(14, Endian.big);
  final height = bd.getUint16(16, Endian.big);
  final quality = bd.getUint8(18);
  return DecodedFrame(
    seq: seq,
    tsMs: tsMs,
    width: width,
    height: height,
    quality: quality,
    jpegBytes: Uint8List.sublistView(bytes, 19),
  );
}

/// Authenticated REST signaling and binary WebSocket client for Phase 3A screen streaming.
class ScreenStreamService {
  final CryptoService _crypto;
  final http.Client _client;

  WebSocketChannel? _channel;
  StreamSubscription? _sub;

  ScreenStreamService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Future<Map<String, String>> _authHeaders({
    required String method,
    required String path,
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    final ts = DateTime.now().toUtc().toIso8601String();
    final sig = await _crypto.signUtf8Base64('$method|$path|$ts|$sessionId');
    return {
      'Accept': 'application/json',
      'X-Device-Id': laptop.deviceId,
      'X-Session-Id': sessionId,
      'X-Timestamp': ts,
      'X-Signature': sig,
    };
  }

  Future<StreamSessionInfo> requestStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/stream/request';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.post(uri, headers: headers));
    return StreamSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<StreamSessionInfo> getStreamStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
  }) async {
    final path = '/api/v1/stream/$streamId/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.get(uri, headers: headers));
    return StreamSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<void> stopStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
  }) async {
    try {
      _channel?.sink.add(jsonEncode({'action': 'stop'}));
    } catch (_) {}
    final path = '/api/v1/stream/$streamId/stop';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    await _send(() => _client.post(uri, headers: headers));
    await closeSocket();
  }

  Future<void> connectFrameStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
    required void Function(DecodedFrame frame) onFrame,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {
    await closeSocket();
    final ts = DateTime.now().toUtc().toIso8601String();
    final sig = await _crypto.signUtf8Base64('STREAM|$streamId|$sessionId|$ts');
    final uri = Uri(
      scheme: 'ws',
      host: laptop.host,
      port: laptop.port,
      path: '/ws/v1/stream',
      queryParameters: {
        'stream_id': streamId,
        'device_id': laptop.deviceId,
        'session_id': sessionId,
        'ts': ts,
        'sig': sig,
      },
    );

    final channel = WebSocketChannel.connect(uri);
    _channel = channel;
    _sub = channel.stream.listen(
      (dynamic data) {
        if (data is List<int>) {
          final bytes = data is Uint8List ? data : Uint8List.fromList(data);
          final sw = Stopwatch()..start();
          final frame = parseBinaryFramePacket(bytes);
          sw.stop();
          if (frame != null) {
            onFrame(frame);
            try {
              channel.sink.add(jsonEncode({
                'ack_seq': frame.seq,
                'decode_ms': sw.elapsedMilliseconds,
              }));
            } catch (_) {}
          }
        } else if (data is String) {
          try {
            final map = jsonDecode(data) as Map<String, dynamic>;
            final err = map['error'] as Map<String, dynamic>?;
            if (err != null) {
              onError(err['message'] as String? ?? 'Stream error');
            }
          } catch (_) {}
        }
      },
      onError: (Object err) => onError('Stream connection error: $err'),
      onDone: onDone,
    );
  }

  Future<void> closeSocket() async {
    await _sub?.cancel();
    _sub = null;
    try {
      await _channel?.sink.close();
    } catch (_) {}
    _channel = null;
  }

  Future<http.Response> _send(Future<http.Response> Function() call) async {
    try {
      return await call().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      throw const ScreenStreamException('Timed out waiting for Windows agent.');
    } on SocketException catch (e) {
      throw ScreenStreamException('Network error: ${e.message}');
    } on http.ClientException catch (e) {
      throw ScreenStreamException('HTTP error: ${e.message}');
    }
  }

  Map<String, dynamic> _decodeJson(http.Response resp) {
    Map<String, dynamic> body;
    try {
      body = jsonDecode(resp.body) as Map<String, dynamic>;
    } catch (_) {
      throw ScreenStreamException('Invalid response (HTTP ${resp.statusCode}).');
    }
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      final err = body['error'] as Map<String, dynamic>?;
      throw ScreenStreamException(
        err?['message'] as String? ?? 'Request failed (HTTP ${resp.statusCode}).',
      );
    }
    return body;
  }
}
