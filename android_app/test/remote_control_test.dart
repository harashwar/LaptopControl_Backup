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

class _FakeControlService extends RemoteControlService {
  String nextStatus;
  bool stopCalled = false;
  final List<String> sentEvents = [];

  _FakeControlService({required super.crypto, this.nextStatus = 'approved'});

  @override
  Future<ControlSessionInfo> requestControl({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return ControlSessionInfo(
      controlId: 'ctrl-1',
      status: nextStatus,
      deviceName: 'Pixel-Test',
    );
  }

  @override
  Future<void> connectInputSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String controlId,
    required void Function() onReady,
    required void Function(String message) onError,
    required void Function() onDone,
  }) async {
    onReady();
  }

  @override
  Future<void> stopControl({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String controlId,
    bool closeSocketIfUnused = true,
  }) async {
    stopCalled = true;
  }

  @override
  void sendClick(String button) => sentEvents.add('click:$button');

  @override
  void sendDoubleClick() => sentEvents.add('double_click');

  @override
  void sendButtonDown(String button) => sentEvents.add('down:$button');

  @override
  void sendButtonUp(String button) => sentEvents.add('up:$button');

  @override
  void sendScroll(double scrollDy, {double scrollDx = 0.0}) =>
      sentEvents.add('scroll:$scrollDy,$scrollDx');

  @override
  void sendReleaseAll() => sentEvents.add('release_all');

  @override
  void sendPointerMoveDelta(double dx, double dy) => sentEvents.add('move');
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
  testWidgets('RemoteControl defaults to View Only, requests control, sends clicks, and stops', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo();
    addTearDown(repo.dispose);
    final streamSvc = _FakeStreamService(crypto: repo.cryptoService);
    final ctrlSvc = _FakeControlService(crypto: repo.cryptoService, nextStatus: 'approved');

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

    // Start stream -> defaults to View Only with Request Remote Control button
    await tester.tap(find.text('Request Screen Sharing'));
    await tester.pump();
    expect(find.text('Request Remote Control'), findsOneWidget);
    expect(find.text('Touchpad Area'), findsNothing);

    // Request Remote Control -> activates Touchpad Area
    await tester.tap(find.text('Request Remote Control'));
    await tester.pump();
    expect(find.text('Touchpad Area'), findsOneWidget);
    expect(find.text('Stop Control'), findsOneWidget);

    // Left, Middle, Right & Settings
    await tester.ensureVisible(find.text('Left'));
    await tester.tap(find.text('Left'));
    await tester.ensureVisible(find.text('Middle'));
    await tester.tap(find.text('Middle'));
    await tester.ensureVisible(find.text('Right'));
    await tester.tap(find.text('Right'));
    expect(
      ctrlSvc.sentEvents,
      containsAll([
        'click:left',
        'click:middle',
        'click:right',
      ]),
    );

    // Open Touchpad Settings
    await tester.ensureVisible(find.byTooltip('Touchpad Settings'));
    await tester.tap(find.byTooltip('Touchpad Settings'));
    await tester.pump();
    expect(find.text('Pointer Speed'), findsOneWidget);
    expect(find.text('Tap-to-Click'), findsOneWidget);

    // Stop Control returns to View Only
    await tester.tap(find.text('Stop Control'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
    expect(ctrlSvc.stopCalled, isTrue);
    expect(find.text('Touchpad Area'), findsNothing);
    expect(find.text('Request Remote Control'), findsOneWidget);
  });

  testWidgets('RemoteControl shows waiting banner when pending Windows approval', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo();
    addTearDown(repo.dispose);
    final streamSvc = _FakeStreamService(crypto: repo.cryptoService);
    final ctrlSvc = _FakeControlService(
      crypto: repo.cryptoService,
      nextStatus: 'pending_approval',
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
    await tester.tap(find.text('Request Remote Control'));
    await tester.pump();

    expect(
      find.text('Waiting for Windows approval for Remote Mouse Control...'),
      findsOneWidget,
    );
    await tester.tap(find.text('Dismiss'));
    await tester.pump(const Duration(milliseconds: 50));
  });
}
