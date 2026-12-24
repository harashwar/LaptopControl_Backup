import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/models/pairing_models.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/screens/remote_desktop_screen.dart';
import 'package:laptop_control/services/crypto_service.dart';
import 'package:laptop_control/services/discovery_service.dart';
import 'package:laptop_control/services/pairing_service.dart';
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

class _FakeScreenStreamService extends ScreenStreamService {
  String requestStatus;
  bool stopCalled = false;
  bool throwOnRequest = false;
  void Function(DecodedFrame)? capturedOnFrame;

  _FakeScreenStreamService({
    required super.crypto,
    this.requestStatus = 'pending_approval',
  });

  @override
  Future<StreamSessionInfo> requestStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    if (throwOnRequest) {
      throw const ScreenStreamException('Stream request failed');
    }
    return StreamSessionInfo(
      streamId: 'stream-1',
      status: requestStatus,
      resolution: '1280x720',
      fps: 0,
    );
  }

  @override
  Future<StreamSessionInfo> getStreamStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
  }) async {
    return StreamSessionInfo(
      streamId: streamId,
      status: 'rejected',
      resolution: '1280x720',
      fps: 0,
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
  }) async {
    capturedOnFrame = onFrame;
  }

  @override
  Future<void> stopStream({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String streamId,
  }) async {
    stopCalled = true;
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
  test('parseBinaryFramePacket decodes valid LC header and payload', () {
    final pkt = Uint8List(23);
    pkt[0] = 0x4C; // L
    pkt[1] = 0x43; // C
    final bd = ByteData.sublistView(pkt, 0, 19);
    bd.setUint32(2, 42, Endian.big);
    bd.setUint64(6, 987654321, Endian.big);
    bd.setUint16(14, 1280, Endian.big);
    bd.setUint16(16, 720, Endian.big);
    bd.setUint8(18, 72);
    pkt.setRange(19, 23, [0xFF, 0xD8, 0xFF, 0xD9]);

    final frame = parseBinaryFramePacket(pkt);
    expect(frame, isNotNull);
    expect(frame!.seq, 42);
    expect(frame.width, 1280);
    expect(frame.height, 720);
    expect(frame.quality, 72);
    expect(frame.jpegBytes.length, 4);
  });

  testWidgets('RemoteDesktopScreen shows disconnected state when offline', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    addTearDown(repo.dispose);
    final svc = _FakeScreenStreamService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: RemoteDesktopScreen(repository: repo, streamService: svc),
      ),
    );
    await tester.pump();

    expect(find.text('Laptop Disconnected'), findsOneWidget);
    expect(find.text('Reconnect'), findsOneWidget);
  });

  testWidgets('RemoteDesktopScreen requests approval, handles error, and stops stream', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(
      state: AgentConnectionState.connected,
      sessionId: 'sess-1',
    );
    addTearDown(repo.dispose);
    final svc = _FakeScreenStreamService(
      crypto: repo.cryptoService,
      requestStatus: 'approved',
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: RemoteDesktopScreen(repository: repo, streamService: svc),
      ),
    );
    await tester.pump();

    expect(find.text('Request Screen Sharing'), findsOneWidget);
    await tester.tap(find.text('Request Screen Sharing'));
    await tester.pump();

    expect(find.text('Stop Viewing'), findsOneWidget);
    await tester.ensureVisible(find.text('Stop Viewing'));
    await tester.tap(find.text('Stop Viewing'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();

    expect(svc.stopCalled, isTrue);
    expect(find.text('Request Screen Sharing'), findsOneWidget);
  });

  testWidgets('RemoteDesktopScreen displays error state on request failure', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(
      state: AgentConnectionState.connected,
      sessionId: 'sess-1',
    );
    addTearDown(repo.dispose);
    final svc = _FakeScreenStreamService(crypto: repo.cryptoService)
      ..throwOnRequest = true;

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: RemoteDesktopScreen(repository: repo, streamService: svc),
      ),
    );
    await tester.pump();

    await tester.tap(find.text('Request Screen Sharing'));
    await tester.pump();

    expect(find.text('Stream Error'), findsOneWidget);
    expect(find.text('Stream request failed'), findsOneWidget);
  });
}
