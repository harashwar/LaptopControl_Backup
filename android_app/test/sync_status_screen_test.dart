import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/features/sync/models/sync_status.dart';
import 'package:laptop_control/features/sync/screens/sync_status_screen.dart';
import 'package:laptop_control/features/sync/services/sync_service.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/services/crypto_service.dart';
import 'package:laptop_control/services/discovery_service.dart';
import 'package:laptop_control/services/pairing_service.dart';
import 'package:laptop_control/services/websocket_service.dart';

class _FakeWebSocketService extends AgentWebSocketService {
  String? fakeSessionId;
  _FakeWebSocketService({required super.crypto, this.fakeSessionId});

  @override
  String? get sessionId => fakeSessionId;

  @override
  Future<void> disconnect() async {}
}

class _FakeSyncService extends SyncService {
  int pending = 3;
  int failed = 1;
  bool retryCalled = false;

  _FakeSyncService({required super.crypto});

  @override
  Future<SyncStatusModel> getStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? overrideBaseUrl,
  }) async {
    return SyncStatusModel(
      online: false,
      databaseBackend: 'sqlite',
      pendingCount: pending,
      failedCount: failed,
      syncedCount: 12,
      conflictCount: 0,
      lastSyncedAt: '2026-12-24T08:00:00Z',
      lastError: 'Cloud unreachable',
      checkpoints: const {'settings': '2026-12-24T08:00:00Z'},
    );
  }

  @override
  Future<SyncStatusModel> retrySync({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? overrideBaseUrl,
  }) async {
    retryCalled = true;
    pending = 0;
    failed = 0;
    return const SyncStatusModel(
      online: true,
      databaseBackend: 'mongodb',
      pendingCount: 0,
      failedCount: 0,
      syncedCount: 16,
      conflictCount: 0,
      lastSyncedAt: '2026-12-24T08:30:00Z',
      lastError: '',
      checkpoints: {'settings': '2026-12-24T08:30:00Z'},
    );
  }
}

ConnectionRepository _buildRepo({
  AgentConnectionState state = AgentConnectionState.connected,
}) {
  final crypto = CryptoService();
  final ws = _FakeWebSocketService(crypto: crypto, fakeSessionId: 'sess-1');
  final repo = ConnectionRepository(
    cryptoService: crypto,
    discoveryService: DiscoveryService(),
    pairingService: PairingService(crypto: crypto),
    webSocketService: ws,
  );
  repo.connectionState = state;
  repo.pairedLaptop = const PairedLaptopRecord(
    deviceId: 'dev-1',
    agentId: 'agent-1',
    agentName: 'Render-API',
    host: 'laptopcontrol-api.onrender.com',
    port: 443,
    useTls: true,
  );
  return repo;
}

void main() {
  testWidgets('SyncStatusScreen shows offline message when disconnected',
      (tester) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    final fakeSvc = _FakeSyncService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: SyncStatusScreen(repository: repo, syncService: fakeSvc),
      ),
    );

    expect(find.textContaining('Offline mode active'), findsOneWidget);
  });

  testWidgets('SyncStatusScreen displays pending/failed counts and retries sync',
      (tester) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    final fakeSvc = _FakeSyncService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: SyncStatusScreen(repository: repo, syncService: fakeSvc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Cloud Offline (Queued Locally)'), findsOneWidget);
    expect(find.text('3'), findsOneWidget);
    expect(find.text('1'), findsOneWidget);

    await tester.tap(find.text('Retry Sync Now'));
    await tester.pumpAndSettle();

    expect(fakeSvc.retryCalled, isTrue);
    expect(find.text('Cloud Sync Online'), findsOneWidget);
    expect(find.text('16'), findsOneWidget);
  });
}
