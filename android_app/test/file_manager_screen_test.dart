import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:laptop_control/features/file_manager/models/file_item.dart';
import 'package:laptop_control/features/file_manager/models/system_status.dart';
import 'package:laptop_control/features/file_manager/screens/file_manager_screen.dart';
import 'package:laptop_control/features/file_manager/screens/system_controls_screen.dart';
import 'package:laptop_control/features/file_manager/services/file_manager_service.dart';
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

class _FakeFileManagerService extends FileManagerService {
  bool createdFolder = false;
  bool deletedItem = false;
  int lastVolume = 35;
  bool lastMuted = false;
  final List<String> mediaActions = [];

  _FakeFileManagerService({required super.crypto});

  @override
  Future<List<ApprovedRoot>> listRoots({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return const [
      ApprovedRoot(
        dirId: 'root-1',
        label: 'Documents',
        enabled: true,
        createdAt: '2026-12-24T00:00:00Z',
        updatedAt: '2026-12-24T00:00:00Z',
      ),
    ];
  }

  @override
  Future<FileListResult> listDirectory({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    String relPath = '',
    String sortBy = 'name',
    bool descending = false,
  }) async {
    return const FileListResult(
      rootId: 'root-1',
      rootLabel: 'Documents',
      relPath: '',
      parentRelPath: null,
      items: [
        FileItem(
          name: 'Projects',
          rootId: 'root-1',
          relPath: 'Projects',
          isDir: true,
          sizeBytes: 0,
          modifiedAt: '2026-12-24T00:00:00Z',
          createdAt: '2026-12-24T00:00:00Z',
          extension: '',
          isReadonly: false,
          isHidden: false,
        ),
        FileItem(
          name: 'report.txt',
          rootId: 'root-1',
          relPath: 'report.txt',
          isDir: false,
          sizeBytes: 2048,
          modifiedAt: '2026-12-24T00:00:00Z',
          createdAt: '2026-12-24T00:00:00Z',
          extension: '.txt',
          isReadonly: false,
          isHidden: false,
        ),
      ],
      totalCount: 2,
    );
  }

  @override
  Future<void> createFolder({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String parentRelPath,
    required String folderName,
  }) async {
    createdFolder = true;
  }

  @override
  Future<void> deleteItem({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String relPath,
  }) async {
    deletedItem = true;
  }

  @override
  Future<SystemOverview> getSystemOverview({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    return SystemOverview(
      deviceName: 'TestLaptop',
      windowsVersion: 'Windows 11',
      cpuPercent: 18.0,
      ramPercent: 45.0,
      ramUsedGb: 7.2,
      ramTotalGb: 16.0,
      agentVersion: '0.7.0',
      drives: const [
        DriveStorageInfo(
          mountpoint: 'C:\\',
          device: 'C:\\',
          fstype: 'NTFS',
          totalBytes: 500000000000,
          usedBytes: 200000000000,
          freeBytes: 300000000000,
          usedPercent: 40.0,
        ),
      ],
      power: const PowerInfo(
        hasBattery: true,
        batteryPercent: 85.0,
        isCharging: true,
        powerPlugged: true,
        statusText: 'Charging',
      ),
      volume: VolumeInfo(
        volumePercent: lastVolume,
        isMuted: lastMuted,
        available: true,
      ),
    );
  }

  @override
  Future<VolumeInfo> setVolume({
    required PairedLaptopRecord laptop,
    required String sessionId,
    int? volumePercent,
    int? delta,
    bool? isMuted,
  }) async {
    if (volumePercent != null) lastVolume = volumePercent;
    if (delta != null) lastVolume = (lastVolume + delta).clamp(0, 100);
    if (isMuted != null) lastMuted = isMuted;
    return VolumeInfo(
      volumePercent: lastVolume,
      isMuted: lastMuted,
      available: true,
    );
  }

  @override
  Future<void> sendMediaAction({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String action,
  }) async {
    mediaActions.add(action);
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
    agentName: 'Test-PC',
    host: '192.168.1.10',
    port: 8765,
  );
  return repo;
}

void main() {
  testWidgets('FileManagerScreen shows disconnected state when offline',
      (tester) async {
    final repo = _buildRepo(state: AgentConnectionState.disconnected);
    final fakeSvc = _FakeFileManagerService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: FileManagerScreen(repository: repo, fileService: fakeSvc),
      ),
    );
    expect(find.textContaining('Connect to your paired Windows laptop'),
        findsOneWidget);
  });

  testWidgets('FileManagerScreen lists roots, files, and toggles grid view',
      (tester) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    final fakeSvc = _FakeFileManagerService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: FileManagerScreen(repository: repo, fileService: fakeSvc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Documents'), findsWidgets);
    expect(find.text('Projects'), findsOneWidget);
    expect(find.text('report.txt'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.grid_view));
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.view_list), findsOneWidget);
  });

  testWidgets('SystemControlsScreen displays storage, battery, and updates volume',
      (tester) async {
    final repo = _buildRepo(state: AgentConnectionState.connected);
    final fakeSvc = _FakeFileManagerService(crypto: repo.cryptoService);

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: SystemControlsScreen(repository: repo, service: fakeSvc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('TestLaptop'), findsOneWidget);
    expect(find.text('Battery: 85%'), findsOneWidget);
    expect(find.text('35%'), findsOneWidget);

    await tester.tap(find.text('+5%'));
    await tester.pumpAndSettle();
    expect(find.text('40%'), findsOneWidget);

    await tester.tap(find.text('Previous'));
    await tester.tap(find.text('Play / Pause'));
    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    expect(fakeSvc.mediaActions, ['previous', 'play_pause', 'next']);
  });
}
