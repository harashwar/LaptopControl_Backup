import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/antigravity_queue_model.dart';
import '../models/antigravity_task_model.dart';
import '../models/pairing_models.dart';
import 'crypto_service.dart';

class AntigravityServiceException implements Exception {
  final String message;
  const AntigravityServiceException(this.message);
  @override
  String toString() => message;
}

class AntigravityService {
  final CryptoService _crypto;
  final http.Client _client;
  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;

  AntigravityService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Future<Map<String, String>> _authHeaders({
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
    throw AntigravityServiceException(msg);
  }

  Future<AntigravityStatusModel> getStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/antigravity/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityStatusModel.fromJson(data['status'] as Map<String, dynamic>);
  }

  Future<List<AntigravityProjectModel>> listProjects({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/antigravity/projects';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    final raw = (data['projects'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => AntigravityProjectModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<AntigravityStatusModel> launch({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? projectId,
  }) async {
    final path = projectId == null
        ? '/api/v1/antigravity/launch'
        : '/api/v1/antigravity/projects/$projectId/open';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityStatusModel.fromJson(data['status'] as Map<String, dynamic>);
  }

  Future<AntigravityQueueModel> getQueue({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/antigravity/queue';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityQueueModel.fromJson(data['queue'] as Map<String, dynamic>);
  }

  Future<AntigravityTaskModel> submitTask({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String projectId,
    required String prompt,
    required String clientRequestId,
  }) async {
    const path = '/api/v1/antigravity/tasks';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          uri,
          headers: headers,
          body: jsonEncode({
            'project_id': projectId,
            'prompt': prompt,
            'client_request_id': clientRequestId,
          }),
        )
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityTaskModel.fromJson(data['task'] as Map<String, dynamic>);
  }

  Future<AntigravityTaskModel> cancelTask({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String taskId,
  }) async {
    final path = '/api/v1/antigravity/tasks/$taskId/cancel';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityTaskModel.fromJson(data['task'] as Map<String, dynamic>);
  }

  Future<AntigravityQueueModel> reorderTask({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String taskId,
    required int newPosition,
  }) async {
    final path = '/api/v1/antigravity/tasks/$taskId/reorder';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          uri,
          headers: headers,
          body: jsonEncode({'new_position': newPosition}),
        )
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityQueueModel.fromJson(data['queue'] as Map<String, dynamic>);
  }

  Future<AntigravityQueueModel> pauseQueue({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/antigravity/queue/pause';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityQueueModel.fromJson(data['queue'] as Map<String, dynamic>);
  }

  Future<AntigravityQueueModel> resumeQueue({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/antigravity/queue/resume';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return AntigravityQueueModel.fromJson(data['queue'] as Map<String, dynamic>);
  }

  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(AntigravityQueueModel queue, AntigravityStatusModel status) onUpdate,
    void Function(List<AntigravityProjectModel> projects)? onProjectsUpdated,
    required void Function(String error) onError,
    required void Function() onDone,
  }) async {
    await closeSocket();
    final wsUri = Uri(scheme: 'ws', host: laptop.host, port: laptop.port, path: '/ws/v1/antigravity');
    try {
      _channel = WebSocketChannel.connect(wsUri);
      final timestamp = DateTime.now().toUtc().toIso8601String();
      final sig = await _crypto.signUtf8Base64(
        'WS|/ws/v1/antigravity|$timestamp|$sessionId',
      );
      _channel!.sink.add(
        jsonEncode({
          'type': 'antigravity.auth',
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
            if (msg['type'] == 'antigravity.queue_status') {
              onUpdate(
                AntigravityQueueModel.fromJson(msg['queue'] as Map<String, dynamic>),
                AntigravityStatusModel.fromJson(msg['status'] as Map<String, dynamic>),
              );
            } else if (msg['type'] == 'antigravity.projects_updated' &&
                onProjectsUpdated != null) {
              final raw = (msg['projects'] as List<dynamic>?) ?? const [];
              onProjectsUpdated(
                raw
                    .map((e) => AntigravityProjectModel.fromJson(e as Map<String, dynamic>))
                    .toList(),
              );
            } else if (msg['type'] == 'error') {
              onError((msg['detail'] as String?) ?? 'Antigravity WebSocket error');
            }
          } catch (_) {}
        },
        onError: (e) => onError(e.toString()),
        onDone: onDone,
      );
    } on SocketException catch (e) {
      onError('Antigravity socket error: $e');
    } catch (e) {
      onError('Antigravity socket error: $e');
    }
  }

  Future<void> closeSocket() async {
    await _wsSub?.cancel();
    _wsSub = null;
    await _channel?.sink.close();
    _channel = null;
  }
}
