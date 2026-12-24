import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/features/media/models/media_model.dart';
import 'package:laptop_control/features/media/screens/media_screen.dart';
import 'package:laptop_control/features/media/services/media_service.dart';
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

class _FakeMediaService extends MediaService {
  bool captureCalled = false;
  bool requestRecCalled = false;
  bool stopRecCalled = false;
  bool deleteCalled = false;
  List<MediaItemModel> items = [];
  RecordingStatusModel recStatus = const RecordingStatusModel(status: 'idle');

  _FakeMediaService({required super.crypto});

  @override
  Future<({List<MediaItemModel> items, MediaStorageUsageModel? storage})> listMedia({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return (
      items: List.of(items),
      storage: const MediaStorageUsageModel(
        usedBytes: 102400,
        limitBytes: 1073741824,
        warning: false,
      ),
    );
  }

  @override
  Future<({RecordingStatusModel status, MediaStorageUsageModel? storage})> getRecordingStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return (status: recStatus, storage: null);
  }

  @override
  Future<MediaItemModel> captureScreenshot({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String format = 'jpeg',
    int quality = 88,
  }) async {
    captureCalled = true;
    const item = MediaItemModel(
      id: 'm-ss-1',
      filename: 'screenshot_1.jpg',
      mediaType: 'screenshot',
      mimeType: 'image/jpeg',
      fileSize: 45000,
      width: 1920,
      height: 1080,
      durationSeconds: 0.0,
      sha256: '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
      createdAt: '2026-12-24T00:00:00Z',
      status: 'ready',
    );
    items = [item, ...items];
    return item;
  }

  @override
  Future<RecordingStatusModel> requestRecording({
    required PairedLaptopRecord laptop,
    required String sessionId,
    int fps = 15,
  }) async {
    requestRecCalled = true;
    recStatus = const RecordingStatusModel(
      recordingId: 'rec-1',
      status: 'pending_approval',
      fps: 15,
    );
    return recStatus;
  }

  @override
  Future<RecordingStatusModel> stopRecording({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? recordingId,
  }) async {
    stopRecCalled = true;
    recStatus = const RecordingStatusModel(status: 'ready');
    return recStatus;
  }

  @override
  Future<void> deleteMedia({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String mediaId,
  }) async {
    deleteCalled = true;
    items.removeWhere((e) => e.id == mediaId);
  }

  @override
  Future<void> connectSocket({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required void Function(RecordingStatusModel status) onRecordingStatus,
    required void Function(MediaItemModel item) onItemAdded,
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
  testWidgets('MediaScreen shows disconnected view when offline', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    addTearDown(repo.dispose);
    final svc = _FakeMediaService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: MediaScreen(repository: repo, mediaService: svc),
      ),
    );
    await tester.pump();
    expect(find.text('Laptop Disconnected'), findsOneWidget);
  });

  testWidgets('MediaScreen captures screenshot, requests & stops recording, opens viewer & deletes', (
    WidgetTester tester,
  ) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    addTearDown(repo.dispose);
    final svc = _FakeMediaService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: MediaScreen(repository: repo, mediaService: svc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('No screenshots captured yet.'), findsOneWidget);

    await tester.tap(find.text('Capture Screenshot'));
    await tester.pumpAndSettle();
    expect(svc.captureCalled, isTrue);
    expect(find.text('screenshot_1.jpg'), findsOneWidget);

    await tester.tap(find.text('Start Recording'));
    await tester.pump();
    expect(svc.requestRecCalled, isTrue);
    expect(find.text('Waiting for Windows recording approval...'), findsOneWidget);
    expect(find.text('Stop Recording'), findsOneWidget);

    await tester.tap(find.text('Stop Recording'));
    await tester.pumpAndSettle();
    expect(svc.stopRecCalled, isTrue);

    // Open viewer and test delete confirmation
    await tester.tap(find.text('screenshot_1.jpg'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byTooltip('Delete'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Delete Media'), findsOneWidget);
    await tester.tap(find.text('Delete'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(svc.deleteCalled, isTrue);
  });
}
