import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/pairing_models.dart';
import 'crypto_service.dart';

class RemoteControlException implements Exception {
  final String message;
  const RemoteControlException(this.message);
  @override
  String toString() => message;
}

class ControlSessionInfo {
  final String controlId;
  final String status;
  final String deviceName;

  const ControlSessionInfo({
    required this.controlId,
    required this.status,
    required this.deviceName,
  });

  factory ControlSessionInfo.fromJson(Map<String, dynamic> json) {
    return ControlSessionInfo(
      controlId: json['control_id'] as String,
      status: json['status'] as String? ?? 'unknown',
      deviceName: json['device_name'] as String? ?? '',
    );
  }
}

/// Authenticated REST signaling and WebSocket input client (no credentials in URLs).
class RemoteControlService {
  final CryptoService _crypto;
  final http.Client _client;

  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  bool _ready = false;
  void Function()? _onMouseReadyCb;
  void Function()? _onKeyboardReadyCb;
  void Function(String)? _onErrorCb;
  void Function()? _onDoneCb;

  RemoteControlService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  bool get isReady => _ready && _channel != null;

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

  Future<ControlSessionInfo> requestControl({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/input/request';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.post(uri, headers: headers));
    return ControlSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<ControlSessionInfo> getControlStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String controlId,
  }) async {
    final path = '/api/v1/input/$controlId/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.get(uri, headers: headers));
    return ControlSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<void> stopControl({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String controlId,
    bool closeSocketIfUnused = true,
  }) async {
    sendReleaseAll();
    final path = '/api/v1/input/$controlId/stop';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    await _send(() => _client.post(uri, headers: headers));
    if (closeSocketIfUnused) {
      await closeSocket();
    }
  }

  Future<ControlSessionInfo> requestKeyboard({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/keyboard/request';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.post(uri, headers: headers));
    return ControlSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<ControlSessionInfo> getKeyboardStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String keyboardId,
  }) async {
    final path = '/api/v1/keyboard/$keyboardId/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.get(uri, headers: headers));
    return ControlSessionInfo.fromJson(_decodeJson(resp));
  }

  Future<void> stopKeyboard({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String keyboardId,
    bool closeSocketIfUnused = true,
  }) async {
    sendReleaseAllKeys();
    final path = '/api/v1/keyboard/$keyboardId/stop';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    await _send(() => _client.post(uri, headers: headers));
    if (closeSocketIfUnused) {
      await closeSocket();
    }
  }

  Future<void> connectInputSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String controlId,
    required void Function() onReady,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {
    _onMouseReadyCb = onReady;
    _onErrorCb = onError;
    _onDoneCb = onDone;

    if (_ready && _channel != null) {
      final ts = DateTime.now().toUtc().toIso8601String();
      final sig = await _crypto.signUtf8Base64('MOUSE|$controlId|$sessionId|$ts');
      _channel!.sink.add(jsonEncode({
        'type': 'mouse.attach',
        'version': '1.0.0',
        'target_id': controlId,
        'timestamp': ts,
        'signature': sig,
      }));
      return;
    }

    await _openSocket(
      laptop: laptop,
      sessionId: sessionId,
      controlId: controlId,
      keyboardId: null,
    );
  }

  Future<void> connectKeyboardSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String keyboardId,
    required void Function() onReady,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {
    _onKeyboardReadyCb = onReady;
    _onErrorCb = onError;
    _onDoneCb = onDone;

    if (_ready && _channel != null) {
      final ts = DateTime.now().toUtc().toIso8601String();
      final sig = await _crypto.signUtf8Base64('KEYBOARD|$keyboardId|$sessionId|$ts');
      _channel!.sink.add(jsonEncode({
        'type': 'keyboard.attach',
        'version': '1.0.0',
        'target_id': keyboardId,
        'timestamp': ts,
        'signature': sig,
      }));
      return;
    }

    await _openSocket(
      laptop: laptop,
      sessionId: sessionId,
      controlId: null,
      keyboardId: keyboardId,
    );
  }

  Future<void> _openSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? controlId,
    String? keyboardId,
  }) async {
    await closeSocket();
    final uri = Uri(
      scheme: 'ws',
      host: laptop.host,
      port: laptop.port,
      path: '/ws/v1/input',
    );
    final channel = WebSocketChannel.connect(uri);
    _channel = channel;

    final ts = DateTime.now().toUtc().toIso8601String();
    final signStr = keyboardId == null
        ? 'INPUT|$controlId|$sessionId|$ts'
        : 'INPUT|${controlId ?? ''}|$keyboardId|$sessionId|$ts';
    final sig = await _crypto.signUtf8Base64(signStr);

    final authPayload = <String, dynamic>{
      'type': 'input.auth',
      'version': '1.0.0',
      'device_id': laptop.deviceId,
      'session_id': sessionId,
      'timestamp': ts,
      'signature': sig,
    };
    if (controlId != null) authPayload['control_id'] = controlId;
    if (keyboardId != null) authPayload['keyboard_id'] = keyboardId;

    channel.sink.add(jsonEncode(authPayload));

    _sub = channel.stream.listen(
      (dynamic raw) {
        try {
          final map = jsonDecode(raw.toString()) as Map<String, dynamic>;
          final msgType = map['type'] as String?;
          if (msgType == 'input.ok') {
            _ready = true;
            if (map['control_id'] != null) _onMouseReadyCb?.call();
            if (map['keyboard_id'] != null) _onKeyboardReadyCb?.call();
          } else if (msgType == 'mouse.ok') {
            _onMouseReadyCb?.call();
          } else if (msgType == 'keyboard.ok') {
            _onKeyboardReadyCb?.call();
          } else if (map['error'] != null) {
            final err = map['error'] as Map<String, dynamic>;
            _onErrorCb?.call(err['message'] as String? ?? 'Input error');
          }
        } catch (_) {}
      },
      onError: (Object err) {
        _ready = false;
        _onErrorCb?.call('Input socket error: $err');
      },
      onDone: () {
        _ready = false;
        _onDoneCb?.call();
      },
    );
  }

  void _sendEvent(Map<String, dynamic> event) {
    if (!_ready || _channel == null) return;
    try {
      _channel!.sink.add(jsonEncode({'version': '1.0.0', ...event}));
    } catch (_) {}
  }

  void sendPointerMoveDelta(double dx, double dy) {
    _sendEvent({
      'type': 'pointer_move',
      'dx': dx.clamp(-1.0, 1.0),
      'dy': dy.clamp(-1.0, 1.0),
    });
  }

  void sendPointerMoveNormalized(double x, double y) {
    _sendEvent({
      'type': 'pointer_move',
      'x': x.clamp(0.0, 1.0),
      'y': y.clamp(0.0, 1.0),
    });
  }

  void sendButtonDown(String button) {
    _sendEvent({'type': 'button_down', 'button': button});
  }

  void sendButtonUp(String button) {
    _sendEvent({'type': 'button_up', 'button': button});
  }

  void sendClick(String button) {
    _sendEvent({'type': 'click', 'button': button});
  }

  void sendDoubleClick() {
    _sendEvent({'type': 'double_click'});
  }

  void sendScroll(double scrollDy, {double scrollDx = 0.0}) {
    final payload = <String, dynamic>{'type': 'scroll'};
    if (scrollDy != 0.0) {
      payload['scroll_dy'] = scrollDy.clamp(-20.0, 20.0);
    }
    if (scrollDx != 0.0) {
      payload['scroll_dx'] = scrollDx.clamp(-20.0, 20.0);
    }
    if (payload.length > 1) {
      _sendEvent(payload);
    }
  }

  void sendReleaseAll() {
    _sendEvent({'type': 'release_all'});
  }

  void sendTextInput(String text) {
    if (text.isEmpty) return;
    _sendEvent({'type': 'text_input', 'text': text});
  }

  void sendKeyDown(String key) {
    _sendEvent({'type': 'key_down', 'key': key});
  }

  void sendKeyUp(String key) {
    _sendEvent({'type': 'key_up', 'key': key});
  }

  void sendKeyCombination(List<String> modifiers, String key) {
    _sendEvent({
      'type': 'key_combination',
      'modifiers': modifiers,
      'key': key,
    });
  }

  void sendReleaseAllKeys() {
    _sendEvent({'type': 'release_all_keys'});
  }

  Future<void> closeSocket() async {
    _ready = false;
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
      throw const RemoteControlException('Timed out waiting for Windows agent.');
    } on SocketException catch (e) {
      throw RemoteControlException('Network error: ${e.message}');
    } on http.ClientException catch (e) {
      throw RemoteControlException('HTTP error: ${e.message}');
    }
  }

  Map<String, dynamic> _decodeJson(http.Response resp) {
    Map<String, dynamic> body;
    try {
      body = jsonDecode(resp.body) as Map<String, dynamic>;
    } catch (_) {
      throw RemoteControlException('Invalid response (HTTP ${resp.statusCode}).');
    }
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      final err = body['error'] as Map<String, dynamic>?;
      throw RemoteControlException(
        err?['message'] as String? ?? 'Request failed (HTTP ${resp.statusCode}).',
      );
    }
    return body;
  }
}
