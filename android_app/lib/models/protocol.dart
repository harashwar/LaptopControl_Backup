import 'package:uuid/uuid.dart';

import '../core/constants.dart';

const _uuid = Uuid();

class ProtocolError {
  final String code;
  final String message;
  final bool retryable;

  const ProtocolError({
    required this.code,
    required this.message,
    required this.retryable,
  });

  factory ProtocolError.fromJson(Map<String, dynamic> json) {
    return ProtocolError(
      code: json['code'] as String? ?? 'UNKNOWN',
      message: json['message'] as String? ?? 'Unknown error',
      retryable: json['retryable'] as bool? ?? false,
    );
  }
}

class ProtocolEnvelope {
  final String type;
  final String version;
  final String messageId;
  final String? sessionId;
  final String timestamp;
  final Map<String, dynamic> payload;
  final ProtocolError? error;

  const ProtocolEnvelope({
    required this.type,
    required this.version,
    required this.messageId,
    this.sessionId,
    required this.timestamp,
    required this.payload,
    this.error,
  });

  factory ProtocolEnvelope.create({
    required String type,
    String? sessionId,
    Map<String, dynamic>? payload,
  }) {
    return ProtocolEnvelope(
      type: type,
      version: AppConstants.protocolVersion,
      messageId: _uuid.v4(),
      sessionId: sessionId,
      timestamp: DateTime.now().toUtc().toIso8601String(),
      payload: payload ?? const {},
    );
  }

  factory ProtocolEnvelope.fromJson(Map<String, dynamic> json) {
    return ProtocolEnvelope(
      type: json['type'] as String,
      version: json['version'] as String,
      messageId: json['message_id'] as String,
      sessionId: json['session_id'] as String?,
      timestamp: json['timestamp'] as String,
      payload: (json['payload'] as Map<String, dynamic>?) ?? const {},
      error: json['error'] != null
          ? ProtocolError.fromJson(json['error'] as Map<String, dynamic>)
          : null,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'type': type,
      'version': version,
      'message_id': messageId,
      'session_id': sessionId,
      'timestamp': timestamp,
      'payload': payload,
      'error': null,
    };
  }
}
