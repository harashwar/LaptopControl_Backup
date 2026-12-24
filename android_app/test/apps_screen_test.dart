import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/managed_app.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/screens/apps_screen.dart';
import 'package:laptop_control/services/app_manager_service.dart';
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

class _FakeAppManagerService extends AppManagerService {
  List<ManagedApp> appsToReturn;
  String? errorToThrow;
  bool launchCalled = false;
  bool closeCalled = false;

  _FakeAppManagerService({
    required super.crypto,
    required this.appsToReturn,
    this.errorToThrow,
  });

  @override
  Future<List<ManagedApp>> listApps({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    if (errorToThrow != null) {
      throw AppManagerException(errorToThrow!);
    }
    return appsToReturn;
  }

  @override
  Future<AppActionResponse> launchApp({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String appId,
  }) async {
    launchCalled = true;
    return AppActionResponse(
      appId: appId,
      success: true,
      status: 'launched',
      message: 'Launched app',
      running: true,
    );
  }

  @override
  Future<AppActionResponse> closeApp({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String appId,
  }) async {
    closeCalled = true;
    return AppActionResponse(
      appId: appId,
      success: true,
      status: 'closed',
      message: 'Closed app',
      running: false,
    );
  }
}

ConnectionRepository _buildRepo({
  required AgentConnectionState state,
  String? sessionId,
}) {
  final crypto = CryptoService();
  final ws = _FakeWebSocketService(crypto: crypto, fakeSessionId: sessionId);
  final repo = ConnectionRepository(
    cryptoService: crypto,
    discoveryService: DiscoveryService(),
    pairingService: PairingService(crypto: crypto),
    webSocketService: ws,
  );
  repo.connectionState = state;
  repo.pairedLaptop = const PairedLaptopRecord(
    agentId: 'agent-1',
    agentName: 'DEV-PC',
    deviceId: 'dev-1',
    host: '192.168.1.50',
    port: 8765,
  );
  return repo;
}

void main() {
  testWidgets('AppsScreen shows disconnected view when laptop is offline', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    addTearDown(repo.dispose);
    final service = _FakeAppManagerService(
      crypto: repo.cryptoService,
      appsToReturn: const [],
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: AppsScreen(repository: repo, appManagerService: service),
      ),
    );
    await tester.pump();

    expect(find.text('Laptop Disconnected'), findsOneWidget);
    expect(find.text('Reconnect'), findsOneWidget);
  });

  testWidgets('AppsScreen renders apps, filters by search, launches and confirms close', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(
      state: AgentConnectionState.connected,
      sessionId: 'sess-1',
    );
    addTearDown(repo.dispose);
    final service = _FakeAppManagerService(
      crypto: repo.cryptoService,
      appsToReturn: const [
        ManagedApp(
          id: 'app-1',
          adapterType: 'vscode',
          displayName: 'Visual Studio Code',
          source: 'known_app',
          isApproved: true,
          isAvailable: true,
          running: false,
          processCount: 0,
        ),
        ManagedApp(
          id: 'app-2',
          adapterType: 'browser',
          displayName: 'Google Chrome',
          source: 'known_app',
          isApproved: true,
          isAvailable: true,
          running: true,
          processCount: 2,
        ),
      ],
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: AppsScreen(repository: repo, appManagerService: service),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Visual Studio Code'), findsOneWidget);
    expect(find.text('Google Chrome'), findsOneWidget);

    // Search filters list
    await tester.enterText(find.byType(TextField), 'Chrome');
    await tester.pumpAndSettle();
    expect(find.text('Google Chrome'), findsOneWidget);
    expect(find.text('Visual Studio Code'), findsNothing);

    // Clear search
    await tester.tap(find.byIcon(Icons.clear));
    await tester.pumpAndSettle();
    expect(find.text('Visual Studio Code'), findsOneWidget);

    // Launch stopped app
    await tester.tap(find.text('Launch').first);
    await tester.pumpAndSettle();
    expect(service.launchCalled, isTrue);

    // Close running app requires confirmation dialog
    await tester.tap(find.text('Close').last);
    await tester.pumpAndSettle();
    expect(find.text('Close Google Chrome?'), findsOneWidget);
    await tester.tap(find.text('Close App'));
    await tester.pumpAndSettle();
    expect(service.closeCalled, isTrue);
  });

  testWidgets('AppsScreen displays error banner on failure', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(
      state: AgentConnectionState.connected,
      sessionId: 'sess-1',
    );
    addTearDown(repo.dispose);
    final service = _FakeAppManagerService(
      crypto: repo.cryptoService,
      appsToReturn: const [],
      errorToThrow: 'Active authenticated session required',
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: AppsScreen(repository: repo, appManagerService: service),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Active authenticated session required'), findsOneWidget);
  });
}
