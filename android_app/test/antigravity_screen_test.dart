import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/antigravity_queue_model.dart';
import 'package:laptop_control/models/antigravity_task_model.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/screens/antigravity_screen.dart';
import 'package:laptop_control/services/antigravity_service.dart';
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

class _FakeAntigravityService extends AntigravityService {
  bool launchCalled = false;
  bool submitCalled = false;
  bool pauseCalled = false;
  bool cancelCalled = false;
  List<AntigravityTaskModel> tasks = [];
  String qState = 'running';

  _FakeAntigravityService({required super.crypto});

  @override
  Future<AntigravityStatusModel> getStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return AntigravityStatusModel(
      installed: true,
      running: true,
      activeWorkspace: 'app_control',
      queueState: qState,
    );
  }

  @override
  Future<List<AntigravityProjectModel>> listProjects({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return const [
      AntigravityProjectModel(
        id: 'proj-1',
        name: 'app_control',
        path: r'C:\Users\haras\Desktop\AI_agent\app_control',
        isActive: true,
        createdAt: '2026-12-24T00:00:00Z',
      ),
    ];
  }

  @override
  Future<AntigravityQueueModel> getQueue({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return AntigravityQueueModel(state: qState, tasks: List.of(tasks));
  }

  @override
  Future<AntigravityStatusModel> launch({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? projectId,
  }) async {
    launchCalled = true;
    return AntigravityStatusModel(
      installed: true,
      running: true,
      activeWorkspace: 'app_control',
      queueState: qState,
    );
  }

  @override
  Future<AntigravityTaskModel> submitTask({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String projectId,
    required String prompt,
    required String clientRequestId,
  }) async {
    submitCalled = true;
    final t = AntigravityTaskModel(
      taskId: 'task-1',
      projectId: projectId,
      projectName: 'app_control',
      promptText: prompt,
      status: 'waiting_for_approval',
      queuePosition: 1,
      createdAt: '2026-12-24T00:00:00Z',
    );
    tasks = [t];
    return t;
  }

  @override
  Future<AntigravityQueueModel> pauseQueue({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    pauseCalled = true;
    qState = 'paused';
    return AntigravityQueueModel(state: qState, tasks: List.of(tasks));
  }

  @override
  Future<AntigravityTaskModel> cancelTask({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String taskId,
  }) async {
    cancelCalled = true;
    tasks = [
      const AntigravityTaskModel(
        taskId: 'task-1',
        projectId: 'proj-1',
        projectName: 'app_control',
        promptText: 'Build feature',
        status: 'cancelled',
        queuePosition: 1,
      ),
    ];
    return tasks.first;
  }

  @override
  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(AntigravityQueueModel queue, AntigravityStatusModel status) onUpdate,
    void Function(List<AntigravityProjectModel> projects)? onProjectsUpdated,
    required void Function(String error) onError,
    required void Function() onDone,
  }) async {}

  @override
  Future<void> closeSocket() async {}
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
    agentName: 'Test-PC',
    host: '192.168.1.50',
    port: 8765,
  );
  return repo;
}

void main() {
  testWidgets('AntigravityScreen shows disconnected view when offline', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    addTearDown(repo.dispose);
    final svc = _FakeAntigravityService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: AntigravityScreen(repository: repo, antigravityService: svc),
      ),
    );
    await tester.pump();
    expect(find.text('Laptop Disconnected'), findsOneWidget);
  });

  testWidgets('AntigravityScreen launches, submits prompt, pauses queue, and cancels task', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    addTearDown(repo.dispose);
    final svc = _FakeAntigravityService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: AntigravityScreen(repository: repo, antigravityService: svc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Antigravity Running'), findsOneWidget);
    await tester.tap(find.text('Launch'));
    await tester.pump();
    expect(svc.launchCalled, isTrue);

    await tester.enterText(find.byType(TextField), 'Build feature');
    await tester.ensureVisible(find.text('Submit to Queue'));
    await tester.tap(find.text('Submit to Queue'));
    await tester.pumpAndSettle();
    expect(svc.submitCalled, isTrue);
    expect(find.text('Build feature'), findsWidgets);

    await tester.ensureVisible(find.text('Pause Queue'));
    await tester.tap(find.text('Pause Queue'));
    await tester.pump();
    expect(svc.pauseCalled, isTrue);
    expect(find.text('Resume Queue'), findsOneWidget);

    await tester.ensureVisible(find.text('Cancel Task'));
    await tester.tap(find.text('Cancel Task'));
    await tester.pumpAndSettle();
    expect(svc.cancelCalled, isTrue);
  });
}
