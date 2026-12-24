import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/models/terminal_command_model.dart';
import 'package:laptop_control/models/terminal_session_model.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/screens/terminal_manager_screen.dart';
import 'package:laptop_control/services/crypto_service.dart';
import 'package:laptop_control/services/discovery_service.dart';
import 'package:laptop_control/services/pairing_service.dart';
import 'package:laptop_control/services/terminal_service.dart';
import 'package:laptop_control/services/websocket_service.dart';

class _FakeTerminalService extends TerminalService {
  bool createSessionCalled = false;
  bool submitCalled = false;
  bool stopCalled = false;
  bool closeCalled = false;
  void Function(String, String, String)? _onOutput;
  void Function(TerminalCommandModel)? _onStatus;

  _FakeTerminalService({required super.crypto});

  @override
  Future<List<TerminalDirectoryModel>> listDirectories({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return const [
      TerminalDirectoryModel(
        id: 'dir-1',
        path: r'C:\Users\haras\Desktop\AI_agent',
        label: 'AI_agent',
        isActive: true,
        createdAt: '2026-12-23T00:00:00Z',
      ),
    ];
  }

  @override
  Future<List<TerminalSessionModel>> listSessions({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return const [];
  }

  @override
  Future<TerminalSessionModel> createSession({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String directoryId,
  }) async {
    createSessionCalled = true;
    return const TerminalSessionModel(
      sessionId: 'ts-1',
      deviceId: 'dev-1',
      directoryId: 'dir-1',
      workingDir: r'C:\Users\haras\Desktop\AI_agent',
      status: 'active',
      createdAt: '2026-12-23T00:00:00Z',
      lastActivityAt: '2026-12-23T00:00:00Z',
    );
  }

  @override
  Future<({TerminalSessionModel session, List<TerminalCommandModel> commands})>
      getSessionDetail({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
  }) async {
    return (
      session: const TerminalSessionModel(
        sessionId: 'ts-1',
        deviceId: 'dev-1',
        directoryId: 'dir-1',
        workingDir: r'C:\Users\haras\Desktop\AI_agent',
        status: 'active',
        createdAt: '2026-12-23T00:00:00Z',
        lastActivityAt: '2026-12-23T00:00:00Z',
      ),
      commands: const <TerminalCommandModel>[],
    );
  }

  @override
  Future<TerminalCommandModel> submitCommand({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
    required String command,
    required String clientRequestId,
    int timeoutSeconds = 60,
  }) async {
    submitCalled = true;
    return TerminalCommandModel(
      commandId: 'cmd-1',
      sessionId: terminalSessionId,
      clientRequestId: clientRequestId,
      commandText: command,
      workingDir: r'C:\Users\haras\Desktop\AI_agent',
      status: 'pending_approval',
      isHighRisk: false,
    );
  }

  @override
  Future<TerminalCommandModel> stopCommand({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String commandId,
  }) async {
    stopCalled = true;
    return const TerminalCommandModel(
      commandId: 'cmd-1',
      sessionId: 'ts-1',
      clientRequestId: 'req-1',
      commandText: 'echo hello',
      workingDir: r'C:\Users\haras\Desktop\AI_agent',
      status: 'stopped',
      isHighRisk: false,
      exitCode: -1,
    );
  }

  @override
  Future<TerminalSessionModel> closeSession({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String terminalSessionId,
  }) async {
    closeCalled = true;
    return const TerminalSessionModel(
      sessionId: 'ts-1',
      deviceId: 'dev-1',
      directoryId: 'dir-1',
      workingDir: r'C:\Users\haras\Desktop\AI_agent',
      status: 'closed',
      createdAt: '2026-12-23T00:00:00Z',
      lastActivityAt: '2026-12-23T00:00:00Z',
    );
  }

  @override
  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(String commandId, String channel, String chunk) onOutput,
    required void Function(TerminalCommandModel command) onCommandStatus,
    required void Function(TerminalSessionModel session) onSessionStatus,
    required void Function(String error) onError,
    required void Function() onDone,
  }) async {
    _onOutput = onOutput;
    _onStatus = onCommandStatus;
  }

  @override
  Future<void> closeSocket() async {}

  void emitOutput(String commandId, String channel, String chunk) {
    _onOutput?.call(commandId, channel, chunk);
  }

  void emitCompleted(String commandId, int exitCode) {
    _onStatus?.call(
      TerminalCommandModel(
        commandId: commandId,
        sessionId: 'ts-1',
        clientRequestId: 'req-1',
        commandText: 'echo hello',
        workingDir: r'C:\Users\haras\Desktop\AI_agent',
        status: 'completed',
        isHighRisk: false,
        exitCode: exitCode,
      ),
    );
  }
}

class _FakeWebSocketService extends AgentWebSocketService {
  String? fakeSessionId;
  _FakeWebSocketService({required super.crypto, this.fakeSessionId});

  @override
  String? get sessionId => fakeSessionId;

  @override
  Future<void> disconnect() async {}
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
  testWidgets('TerminalManagerScreen shows disconnected view when offline', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    addTearDown(repo.dispose);
    final svc = _FakeTerminalService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: TerminalManagerScreen(repository: repo, terminalService: svc),
      ),
    );
    await tester.pump();
    expect(find.text('Laptop Disconnected'), findsOneWidget);
  });

  testWidgets('TerminalManagerScreen creates session, submits command, shows output & exit code, stops & closes', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    addTearDown(repo.dispose);
    final svc = _FakeTerminalService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: TerminalManagerScreen(repository: repo, terminalService: svc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('AI_agent'), findsWidgets);
    await tester.tap(find.text('New Session'));
    await tester.pumpAndSettle();
    expect(svc.createSessionCalled, isTrue);

    await tester.enterText(find.byType(TextField), 'echo hello');
    await tester.tap(find.text('Run'));
    await tester.pump();
    expect(svc.submitCalled, isTrue);
    expect(find.text('Waiting for Windows approval...'), findsOneWidget);

    svc.emitOutput('cmd-1', 'stdout', 'hello\n');
    await tester.pump();
    expect(find.textContaining('hello'), findsWidgets);

    await tester.ensureVisible(find.text('Stop Command'));
    await tester.tap(find.text('Stop Command'));
    await tester.pump();
    expect(svc.stopCalled, isTrue);

    svc.emitCompleted('cmd-1', 0);
    await tester.pump();
    expect(find.text('Exit: 0'), findsOneWidget);

    await tester.ensureVisible(find.text('Close'));
    await tester.tap(find.text('Close'));
    await tester.pump();
    expect(svc.closeCalled, isTrue);
  });
}
