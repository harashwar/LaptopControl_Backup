import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:web_socket_channel/web_socket_channel.dart';

import '../core/constants.dart';
import '../models/laptop_status.dart';
import '../models/pairing_models.dart';
import '../models/protocol.dart';
import 'crypto_service.dart';

enum AgentConnectionState {
  disconnected,
  connecting,
  connected,
  reconnecting,
  revoked,
}

class AgentWebSocketService {
  final CryptoService _crypto;

  WebSocketChannel? _channel;
  StreamSubscription? _subscription;
  Timer? _pingTimer;
  Timer? _statusTimer;
  Timer? _reconnectTimer;

  PairedLaptopRecord? _target;
  String? _sessionId;
  bool _manualDisconnect = false;
  int _reconnectAttempt = 0;

  final _stateController = StreamController<AgentConnectionState>.broadcast();
  final _statusController = StreamController<LaptopStatus>.broadcast();
  final _errorController = StreamController<String>.broadcast();

  Stream<AgentConnectionState> get stateStream => _stateController.stream;
  Stream<LaptopStatus> get statusStream => _statusController.stream;
  Stream<String> get errorStream => _errorController.stream;
  String? get sessionId => _sessionId;

  AgentWebSocketService({required CryptoService crypto}) : _crypto = crypto;

  Future<void> connect(PairedLaptopRecord target) async {
    _target = target;
    _manualDisconnect = false;
    _reconnectAttempt = 0;
    await _openSocket();
  }

  Future<void> _openSocket() async {
    final target = _target;
    if (target == null) return;

    _cleanupSocketOnly();
    _stateController.add(
      _reconnectAttempt == 0
          ? AgentConnectionState.connecting
          : AgentConnectionState.reconnecting,
    );

    final uri = target.wsUri('/ws/v1');
    try {
      final channel = WebSocketChannel.connect(uri);
      _channel = channel;
      _subscription = channel.stream.listen(
        (dynamic raw) => _handleIncoming(raw.toString()),
        onError: (_) => _handleSocketClosed(),
        onDone: _handleSocketClosed,
      );
    } catch (e) {
      _errorController.add('Connection failed: $e');
      _scheduleReconnect();
    }
  }

  Future<void> _handleIncoming(String raw) async {
    try {
      final envelope = ProtocolEnvelope.fromJson(jsonDecode(raw) as Map<String, dynamic>);

      if (envelope.type == 'auth.challenge') {
        final nonce = envelope.payload['nonce'] as String;
        final target = _target!;
        final sig = await _crypto.signUtf8Base64('$nonce|${target.deviceId}');
        _send(ProtocolEnvelope.create(
          type: 'auth.response',
          payload: {
            'device_id': target.deviceId,
            'nonce': nonce,
            'signature': sig,
          },
        ));
      } else if (envelope.type == 'auth.ok') {
        _sessionId = envelope.sessionId;
        _reconnectAttempt = 0;
        _stateController.add(AgentConnectionState.connected);
        _startTimers();
        requestStatus();
      } else if (envelope.type == 'auth.error') {
        _manualDisconnect = true;
        _errorController.add(envelope.error?.message ?? 'Authentication failed');
        _stateController.add(AgentConnectionState.disconnected);
      } else if (envelope.type == 'system.status') {
        _statusController.add(LaptopStatus.fromJson(envelope.payload));
      } else if (envelope.type == 'session.closed') {
        if (envelope.error?.code == 'DEVICE_REVOKED') {
          _manualDisconnect = true;
          _stateController.add(AgentConnectionState.revoked);
          _errorController.add('This device was revoked on Windows.');
        } else {
          _stateController.add(AgentConnectionState.disconnected);
        }
      } else if (envelope.type == 'error' && envelope.error != null) {
        _errorController.add(envelope.error!.message);
      }
    } catch (_) {
      _errorController.add('Received malformed message from agent');
    }
  }

  void requestStatus() {
    if (_sessionId == null) return;
    _send(ProtocolEnvelope.create(type: 'system.status.get', sessionId: _sessionId));
  }

  void _send(ProtocolEnvelope env) {
    _channel?.sink.add(jsonEncode(env.toJson()));
  }

  void _startTimers() {
    _pingTimer?.cancel();
    _statusTimer?.cancel();
    _pingTimer = Timer.periodic(AppConstants.pingInterval, (_) {
      if (_sessionId != null) {
        _send(ProtocolEnvelope.create(type: 'ping', sessionId: _sessionId));
      }
    });
    _statusTimer = Timer.periodic(AppConstants.statusPollInterval, (_) {
      requestStatus();
    });
  }

  void _handleSocketClosed() {
    _cleanupSocketOnly();
    if (_manualDisconnect) {
      return;
    }
    _scheduleReconnect();
  }

  void _scheduleReconnect() {
    if (_manualDisconnect || _target == null) return;
    _stateController.add(AgentConnectionState.reconnecting);
    _reconnectAttempt += 1;
    final exp = min(_reconnectAttempt - 1, 4);
    final delaySeconds = min(
      AppConstants.initialReconnectDelay.inSeconds * (1 << exp),
      AppConstants.maxReconnectDelay.inSeconds,
    );
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(Duration(seconds: delaySeconds), _openSocket);
  }

  Future<void> disconnect() async {
    _manualDisconnect = true;
    _reconnectTimer?.cancel();
    if (_sessionId != null && _channel != null) {
      try {
        _send(ProtocolEnvelope.create(type: 'session.close', sessionId: _sessionId));
      } catch (_) {}
    }
    _cleanupSocketOnly();
    _stateController.add(AgentConnectionState.disconnected);
  }

  void _cleanupSocketOnly() {
    _pingTimer?.cancel();
    _statusTimer?.cancel();
    _subscription?.cancel();
    _channel?.sink.close();
    _channel = null;
    _sessionId = null;
  }

  void dispose() {
    disconnect();
    _stateController.close();
    _statusController.close();
    _errorController.close();
  }
}
