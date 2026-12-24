import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../models/laptop_status.dart';
import '../models/pairing_models.dart';
import '../services/crypto_service.dart';
import '../services/discovery_service.dart';
import '../services/pairing_service.dart';
import '../services/websocket_service.dart';

/// Coordinates paired laptop persistence, connection lifecycle, and live telemetry.
class ConnectionRepository extends ChangeNotifier {
  final CryptoService cryptoService;
  final DiscoveryService discoveryService;
  final PairingService pairingService;
  final AgentWebSocketService webSocketService;

  PairedLaptopRecord? pairedLaptop;
  AgentConnectionState connectionState = AgentConnectionState.disconnected;
  LaptopStatus? laptopStatus;
  String? lastError;

  String? get currentSessionId => webSocketService.sessionId;

  StreamSubscription? _stateSub;
  StreamSubscription? _statusSub;
  StreamSubscription? _errSub;

  ConnectionRepository({
    required this.cryptoService,
    required this.discoveryService,
    required this.pairingService,
    required this.webSocketService,
  }) {
    _stateSub = webSocketService.stateStream.listen((state) {
      connectionState = state;
      if (state == AgentConnectionState.revoked) {
        cryptoService.clearPairedLaptop();
        pairedLaptop = null;
        laptopStatus = null;
      }
      notifyListeners();
    });
    _statusSub = webSocketService.statusStream.listen((status) {
      laptopStatus = status;
      notifyListeners();
    });
    _errSub = webSocketService.errorStream.listen((err) {
      lastError = err;
      notifyListeners();
    });
  }

  Future<void> initialize() async {
    final jsonStr = await cryptoService.loadPairedLaptopJson();
    if (jsonStr != null && jsonStr.isNotEmpty) {
      pairedLaptop = PairedLaptopRecord.fromJson(
        jsonDecode(jsonStr) as Map<String, dynamic>,
      );
      notifyListeners();
      await webSocketService.connect(pairedLaptop!);
    }
  }

  Future<void> completePairing(
    QrPairingPayload qr, {
    required String deviceName,
    String? deviceModel,
    required void Function(String) onProgress,
  }) async {
    lastError = null;
    final record = await pairingService.pairWithQr(
      qr: qr,
      deviceName: deviceName,
      deviceModel: deviceModel,
      onProgress: onProgress,
    );
    pairedLaptop = record;
    notifyListeners();
    await webSocketService.connect(record);
  }

  Future<void> reconnect() async {
    if (pairedLaptop == null) return;
    lastError = null;
    await webSocketService.connect(pairedLaptop!);
  }

  Future<void> disconnect() async {
    await webSocketService.disconnect();
  }

  Future<void> unpairLocally() async {
    await webSocketService.disconnect();
    await cryptoService.clearPairedLaptop();
    pairedLaptop = null;
    laptopStatus = null;
    notifyListeners();
  }

  @override
  void dispose() {
    _stateSub?.cancel();
    _statusSub?.cancel();
    _errSub?.cancel();
    webSocketService.dispose();
    discoveryService.dispose();
    super.dispose();
  }
}
