import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/pairing_models.dart';
import '../models/terminal_command_model.dart';
import '../models/terminal_session_model.dart';
import 'crypto_service.dart';

class TerminalServiceException implements Exception {
  final String message;
  const TerminalServiceException(this.message);
  @override
  String toString() => message;
}

class TerminalService {
  final CryptoService _crypto;
  final http.Client _client;
  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;

  TerminalService({required CryptoService crypto, http.Client? client})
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
    throw TerminalServiceException(msg);
  }

  Future<List<TerminalDirectoryModel>> listDirectories({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/terminal/directories';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    final raw = (data['directories'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => TerminalDirectoryModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<List<TerminalSessionModel>> listSessions({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/terminal/sessions';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    final raw = (data['sessions'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => TerminalSessionModel.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<TerminalSessionModel> createSession({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String directoryId,
  }) async {
    const path = '/api/v1/terminal/sessions';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .post(
          uri,
          headers: headers,
          body: jsonEncode({'directory_id': directoryId}),
        )
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return TerminalSessionModel.fromJson(data['session'] as Map<String, dynamic>);
  }

  Future<({TerminalSessionModel session, List<TerminalCommandModel> commands})>
      getSessionDetail({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
  }) async {
    final path = '/api/v1/terminal/sessions/$terminalSessionId';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    final session =
        TerminalSessionModel.fromJson(data['session'] as Map<String, dynamic>);
    final rawCmds = (data['commands'] as List<dynamic>?) ?? const [];
    final commands = rawCmds
        .map((e) => TerminalCommandModel.fromJson(e as Map<String, dynamic>))
        .toList();
    return (session: session, commands: commands);
  }

  Future<TerminalCommandModel> submitCommand({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
    required String command,
    required String clientRequestId,
    int timeoutSeconds = 60,
  }) async {
    final path = '/api/v1/terminal/sessions/$terminalSessionId/commands';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .post(
          uri,
          headers: headers,
          body: jsonEncode({
            'command': command,
            'client_request_id': clientRequestId,
            'timeout_seconds': timeoutSeconds,
          }),
        )
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return TerminalCommandModel.fromJson(data['command'] as Map<String, dynamic>);
  }

  Future<TerminalCommandModel> stopCommand({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String commandId,
  }) async {
    final path = '/api/v1/terminal/commands/$commandId/stop';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .post(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return TerminalCommandModel.fromJson(data['command'] as Map<String, dynamic>);
  }

  Future<TerminalSessionModel> closeSession({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
  }) async {
    final path = '/api/v1/terminal/sessions/$terminalSessionId/close';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final resp = await _client
        .post(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    final data = _decodeOrThrow(resp);
    return TerminalSessionModel.fromJson(data['session'] as Map<String, dynamic>);
  }

  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(String commandId, String channel, String chunk) onOutput,
    required void Function(TerminalCommandModel command) onCommandStatus,
    required void Function(TerminalSessionModel session) onSessionStatus,
    required void Function(String error) onError,
    required void Function() onDone,
  }) async {
    await closeSocket();
    final wsUri = Uri(scheme: 'ws', host: laptop.host, port: laptop.port, path: '/ws/v1/terminal');
    try {
      _channel = WebSocketChannel.connect(wsUri);
      final timestamp = DateTime.now().toUtc().toIso8601String();
      final sig = await _crypto.signUtf8Base64(
        'WS|/ws/v1/terminal|$timestamp|$sessionId',
      );
      _channel!.sink.add(
        jsonEncode({
          'type': 'terminal.auth',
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
            final type = msg['type'] as String?;
            if (type == 'terminal.output') {
              onOutput(
                msg['command_id'] as String,
                (msg['channel'] as String?) ?? 'stdout',
                (msg['chunk'] as String?) ?? '',
              );
            } else if (type == 'terminal.command_status') {
              onCommandStatus(
                TerminalCommandModel.fromJson(msg['command'] as Map<String, dynamic>),
              );
            } else if (type == 'terminal.session_status') {
              onSessionStatus(
                TerminalSessionModel.fromJson(msg['session'] as Map<String, dynamic>),
              );
            } else if (type == 'error') {
              onError((msg['detail'] as String?) ?? 'Terminal WebSocket error');
            }
          } catch (_) {}
        },
        onError: (e) => onError(e.toString()),
        onDone: onDone,
      );
    } on SocketException catch (e) {
      onError('Terminal socket error: $e');
    } catch (e) {
      onError('Terminal socket error: $e');
    }
  }

  Future<void> closeSocket() async {
    await _wsSub?.cancel();
    _wsSub = null;
    await _channel?.sink.close();
    _channel = null;
  }
}
