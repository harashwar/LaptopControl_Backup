import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/laptop_status.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/models/protocol.dart';

void main() {
  test('ProtocolEnvelope serializes and deserializes required fields', () {
    final env = ProtocolEnvelope.create(
      type: 'system.status.get',
      sessionId: 'sess-123',
    );
    final jsonMap = env.toJson();
    expect(jsonMap['type'], 'system.status.get');
    expect(jsonMap['version'], '1.0.0');
    expect(jsonMap['session_id'], 'sess-123');

    final parsed = ProtocolEnvelope.fromJson(jsonMap);
    expect(parsed.type, 'system.status.get');
    expect(parsed.messageId, env.messageId);
  });

  test('LaptopStatus handles missing battery gracefully', () {
    final status = LaptopStatus.fromJson({
      'device_name': 'DEV-PC',
      'windows_version': 'Windows 11',
      'cpu_percent': 12.5,
      'ram_percent': 45.0,
      'battery_percent': null,
      'is_charging': null,
      'connection_status': 'connected',
      'agent_version': '0.1.0',
    });
    expect(status.deviceName, 'DEV-PC');
    expect(status.batteryPercent, isNull);
    expect(status.isCharging, isNull);
  });

  test('QrPairingPayload parses QR JSON string', () {
    final raw = jsonEncode({
      'v': '1.0.0',
      'host': '192.168.1.50',
      'port': 8765,
      'agent_id': 'agent-1',
      'agent_name': 'MY-LAPTOP',
      'pairing_id': 'pair-1',
      'challenge': 'abc123',
      'expires_at': DateTime.now().toUtc().add(const Duration(minutes: 2)).toIso8601String(),
    });
    final payload = QrPairingPayload.fromQrString(raw);
    expect(payload.host, '192.168.1.50');
    expect(payload.port, 8765);
    expect(payload.isExpired, isFalse);
  });
}
