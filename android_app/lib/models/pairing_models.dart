import 'dart:convert';

class DiscoveredLaptop {
  final String agentId;
  final String agentName;
  final String host;
  final int port;

  const DiscoveredLaptop({
    required this.agentId,
    required this.agentName,
    required this.host,
    required this.port,
  });
}

class QrPairingPayload {
  final String version;
  final String host;
  final int port;
  final String agentId;
  final String agentName;
  final String pairingId;
  final String challenge;
  final DateTime expiresAt;

  const QrPairingPayload({
    required this.version,
    required this.host,
    required this.port,
    required this.agentId,
    required this.agentName,
    required this.pairingId,
    required this.challenge,
    required this.expiresAt,
  });

  bool get isExpired => DateTime.now().toUtc().isAfter(expiresAt);

  factory QrPairingPayload.fromQrString(String raw) {
    final map = jsonDecode(raw) as Map<String, dynamic>;
    return QrPairingPayload(
      version: map['v'] as String,
      host: map['host'] as String,
      port: (map['port'] as num).toInt(),
      agentId: map['agent_id'] as String,
      agentName: map['agent_name'] as String,
      pairingId: map['pairing_id'] as String,
      challenge: map['challenge'] as String,
      expiresAt: DateTime.parse(map['expires_at'] as String).toUtc(),
    );
  }
}

class PairedLaptopRecord {
  final String deviceId;
  final String agentId;
  final String agentName;
  final String host;
  final int port;
  final bool useTls;

  const PairedLaptopRecord({
    required this.deviceId,
    required this.agentId,
    required this.agentName,
    required this.host,
    required this.port,
    this.useTls = false,
  });

  Uri httpUri(String path, [Map<String, String>? queryParameters]) {
    return Uri(
      scheme: useTls ? 'https' : 'http',
      host: host,
      port: port,
      path: path,
      queryParameters: queryParameters,
    );
  }

  Uri wsUri(String path) {
    return Uri(
      scheme: useTls ? 'wss' : 'ws',
      host: host,
      port: port,
      path: path,
    );
  }

  factory PairedLaptopRecord.fromJson(Map<String, dynamic> json) {
    final port = (json['port'] as num).toInt();
    return PairedLaptopRecord(
      deviceId: json['device_id'] as String,
      agentId: json['agent_id'] as String,
      agentName: json['agent_name'] as String,
      host: json['host'] as String,
      port: port,
      useTls: json['use_tls'] as bool? ?? (port == 443),
    );
  }

  Map<String, dynamic> toJson() => {
        'device_id': deviceId,
        'agent_id': agentId,
        'agent_name': agentName,
        'host': host,
        'port': port,
        'use_tls': useTls,
      };
}
