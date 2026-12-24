import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/screens/remote_desktop_screen.dart';
import 'package:laptop_control/services/crypto_service.dart';
import 'package:laptop_control/services/discovery_service.dart';
import 'package:laptop_control/services/pairing_service.dart';
import 'package:laptop_control/services/remote_control_service.dart';
import 'package:laptop_control/services/screen_stream_service.dart';
import 'package:laptop_control/services/websocket_service.dart';

class _FakeWebSocketService extends AgentWebSocketService {
  String? fakeSessionId;
  _FakeWebSocketService({required super.crypto, this.fakeSessionId});

  @override
  String? get sessionId => fakeSessionId;

  @override
  Future<void> disconnect() async {}
}

class _FakeStreamService extends ScreenStreamService {
  _FakeStreamService({required super.crypto});

  @override
  Future<StreamSessionInfo> requestStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return const StreamSessionInfo(
      streamId: 'stream-1',
      status: 'approved',
      resolution: '1280x720',
      fps: 15,
    );
  }

  @override
  Future<void> connectFrameStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
    required void Function(DecodedFrame frame) onFrame,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {}

  @override
  Future<void> stopStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
  }) async {}
}

class _FakeKeyboardControlService extends RemoteControlService {
  String kbStatus;
  bool stopKbCalled = false;
  final List<String> sent = [];

  _FakeKeyboardControlService({required super.crypto, this.kbStatus = 'approved'});

  @override
  Future<ControlSessionInfo> requestKeyboard({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return ControlSessionInfo(
      controlId: 'kb-1',
      status: kbStatus,
      deviceName: 'Pixel-Test',
    );
  }

  @override
  Future<void> connectKeyboardSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String keyboardId,
    required void Function() onReady,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {
    onReady();
  }

  @override
  Future<void> stopKeyboard({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String keyboardId,
    bool closeSocketIfUnused = true,
  }) async {
    stopKbCalled = true;
  }

  @override
  void sendTextInput(String text) => sent.add('text:$text');

  @override
  void sendKeyDown(String key) => sent.add('down:$key');

  @override
  void sendKeyUp(String key) => sent.add('up:$key');

  @override
  void sendKeyCombination(List<String> modifiers, String key) =>
      sent.add('combo:${modifiers.join('+')}:$key');

  @override
  void sendReleaseAllKeys() => sent.add('release_all_keys');
}

ConnectionRepository _buildRepo() {
  final crypto = CryptoService();
  final ws = _FakeWebSocketService(crypto: crypto, fakeSessionId: 'sess-1');
  final repo = ConnectionRepository(
    cryptoService: crypto,
    discoveryService: DiscoveryService(),
    pairingService: PairingService(crypto: crypto),
    webSocketService: ws,
  );
  repo.connectionState = AgentConnectionState.connected;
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
  testWidgets('RemoteKeyboardPanel requests approval, sends text, keys, shortcuts, and stops', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo();
    addTearDown(repo.dispose);
    final streamSvc = _FakeStreamService(crypto: repo.cryptoService);
    final ctrlSvc = _FakeKeyboardControlService(
      crypto: repo.cryptoService,
      kbStatus: 'approved',
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: RemoteDesktopScreen(
          repository: repo,
          streamService: streamSvc,
          controlService: ctrlSvc,
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.text('Request Screen Sharing'));
    await tester.pump();

    // Request Keyboard Control independently
    await tester.ensureVisible(find.text('Request Keyboard Control'));
    await tester.tap(find.text('Request Keyboard Control'));
    await tester.pump();
    expect(find.text('Keyboard Control Active'), findsOneWidget);

    // Send text
    await tester.enterText(find.byType(TextField), 'Hello Phase 3C');
    await tester.tap(find.text('Send'));
    await tester.pump();
    expect(ctrlSvc.sent, contains('text:Hello Phase 3C'));

    // Backspace, Space, Enter, then More Keys -> Shortcuts & Modifiers
    await tester.ensureVisible(find.text('Backspace'));
    await tester.tap(find.text('Backspace'));
    await tester.ensureVisible(find.text('Space'));
    await tester.tap(find.text('Space'));
    await tester.ensureVisible(find.text('Enter'));
    await tester.tap(find.text('Enter'));
    await tester.ensureVisible(find.text('More Keys'));
    await tester.tap(find.text('More Keys'));
    await tester.pump();
    await tester.ensureVisible(find.text('Shortcuts'));
    await tester.tap(find.text('Shortcuts'));
    await tester.pump();
    await tester.ensureVisible(find.text('Copy'));
    await tester.tap(find.text('Copy'));
    await tester.ensureVisible(find.text('Ctrl'));
    await tester.tap(find.text('Ctrl'));
    await tester.pump();
    expect(find.text('Ctrl*'), findsOneWidget);
    await tester.ensureVisible(find.text('Release All Keys'));
    await tester.tap(find.text('Release All Keys'));
    await tester.pump();

    expect(
      ctrlSvc.sent,
      containsAll([
        'combo::backspace',
        'combo::space',
        'combo::enter',
        'combo:ctrl:c',
        'down:ctrl',
        'release_all_keys',
      ]),
    );

    // Stop Keyboard Control
    await tester.ensureVisible(find.text('Stop Keyboard').first);
    await tester.tap(find.text('Stop Keyboard').first);
    await tester.pump(const Duration(milliseconds: 50));
    expect(ctrlSvc.stopKbCalled, isTrue);
    expect(find.text('Keyboard Control Active'), findsNothing);
  });

  testWidgets('Keyboard control shows waiting banner when pending approval', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo();
    addTearDown(repo.dispose);
    final streamSvc = _FakeStreamService(crypto: repo.cryptoService);
    final ctrlSvc = _FakeKeyboardControlService(
      crypto: repo.cryptoService,
      kbStatus: 'pending_approval',
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: RemoteDesktopScreen(
          repository: repo,
          streamService: streamSvc,
          controlService: ctrlSvc,
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.text('Request Screen Sharing'));
    await tester.pump();
    await tester.ensureVisible(find.text('Request Keyboard Control'));
    await tester.tap(find.text('Request Keyboard Control'));
    await tester.pump();

    expect(
      find.text('Waiting for Windows approval for Remote Keyboard Control...'),
      findsOneWidget,
    );
    await tester.tap(find.text('Dismiss'));
    await tester.pump(const Duration(milliseconds: 50));
  });
}

