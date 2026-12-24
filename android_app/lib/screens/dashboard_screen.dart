import 'package:flutter/material.dart';

import '../repositories/connection_repository.dart';
import '../services/websocket_service.dart';
import '../widgets/connection_badge.dart';
import '../widgets/status_card.dart';
import '../features/file_manager/screens/file_manager_screen.dart';
import '../features/file_manager/screens/system_controls_screen.dart';
import '../features/media/screens/media_screen.dart';
import '../features/sync/screens/sync_status_screen.dart';
import 'antigravity_screen.dart';
import 'apps_screen.dart';
import 'discovery_screen.dart';
import 'remote_desktop_screen.dart';
import 'terminal_manager_screen.dart';

class DashboardScreen extends StatelessWidget {
  final ConnectionRepository repository;

  const DashboardScreen({super.key, required this.repository});

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: repository,
      builder: (context, _) {
        final paired = repository.pairedLaptop;
        final status = repository.laptopStatus;
        final state = repository.connectionState;

        return Scaffold(
          appBar: AppBar(
            title: const Text('LaptopControl'),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: 16),
                child: ConnectionBadge(state: state),
              ),
            ],
          ),
          body: paired == null
              ? _buildUnpairedView(context)
              : _buildConnectedDashboard(context, paired.agentName, state, status),
        );
      },
    );
  }

  Widget _buildUnpairedView(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.laptop_windows, size: 64, color: Color(0xFF38BDF8)),
            const SizedBox(height: 16),
            const Text(
              'No Laptop Paired',
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Pair with your Windows LaptopControl agent over local Wi-Fi using a one-time QR code.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Color(0xFF94A3B8)),
            ),
            const SizedBox(height: 24),
            ElevatedButton.icon(
              onPressed: () {
                Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => DiscoveryScreen(repository: repository),
                  ),
                );
              },
              icon: const Icon(Icons.add_link),
              label: const Text('Discover & Pair Laptop'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildConnectedDashboard(
    BuildContext context,
    String fallbackName,
    AgentConnectionState state,
    dynamic status,
  ) {
    final cpuText = status?.cpuPercent != null
        ? '${status.cpuPercent.toStringAsFixed(1)}%'
        : 'Unavailable';
    final ramText = status?.ramPercent != null
        ? '${status.ramPercent.toStringAsFixed(1)}%'
        : 'Unavailable';
    final ramSub = (status?.ramUsedGb != null && status?.ramTotalGb != null)
        ? '${status.ramUsedGb} / ${status.ramTotalGb} GB'
        : null;
    final batteryText = status?.batteryPercent != null
        ? '${status.batteryPercent.toStringAsFixed(0)}%'
        : 'N/A (AC/Desktop)';
    final chargingSub = status?.isCharging == null
        ? null
        : (status.isCharging ? 'Charging' : 'On Battery');

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (repository.lastError != null)
          Card(
            color: const Color(0xFF451A1A),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(repository.lastError!),
            ),
          ),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  status?.deviceName ?? fallbackName,
                  style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                Text(
                  status?.windowsVersion ?? 'Windows',
                  style: const TextStyle(color: Color(0xFF94A3B8)),
                ),
                const SizedBox(height: 4),
                Text(
                  'Agent v${status?.agentVersion ?? "0.1.0"}',
                  style: const TextStyle(color: Color(0xFF64748B), fontSize: 12),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: StatusMetricTile(
                icon: Icons.memory,
                label: 'CPU',
                value: cpuText,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: StatusMetricTile(
                icon: Icons.storage,
                label: 'RAM',
                value: ramText,
                subtitle: ramSub,
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        StatusMetricTile(
          icon: Icons.battery_charging_full,
          label: 'Battery',
          value: batteryText,
          subtitle: chargingSub,
        ),
        const SizedBox(height: 16),
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: () {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => AppsScreen(repository: repository),
                    ),
                  );
                },
                icon: const Icon(Icons.apps),
                label: const Text('Application Manager'),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: ElevatedButton.icon(
                onPressed: () {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => RemoteDesktopScreen(repository: repository),
                    ),
                  );
                },
                icon: const Icon(Icons.desktop_windows),
                label: const Text('Remote Desktop'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: ElevatedButton.icon(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => TerminalManagerScreen(repository: repository),
                ),
              );
            },
            icon: const Icon(Icons.terminal),
            label: const Text('Terminal Manager'),
          ),
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: ElevatedButton.icon(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => AntigravityScreen(repository: repository),
                ),
              );
            },
            icon: const Icon(Icons.auto_awesome),
            label: const Text('Antigravity IDE'),
          ),
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: ElevatedButton.icon(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => MediaScreen(repository: repository),
                ),
              );
            },
            icon: const Icon(Icons.perm_media),
            label: const Text('Media & Recordings'),
          ),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: () {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => FileManagerScreen(repository: repository),
                    ),
                  );
                },
                icon: const Icon(Icons.folder_open),
                label: const Text('File Manager'),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: ElevatedButton.icon(
                onPressed: () {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) =>
                          SystemControlsScreen(repository: repository),
                    ),
                  );
                },
                icon: const Icon(Icons.tune),
                label: const Text('System Controls'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: ElevatedButton.icon(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => SyncStatusScreen(repository: repository),
                ),
              );
            },
            icon: const Icon(Icons.cloud_sync),
            label: const Text('Cloud Sync Status'),
          ),
        ),
        const SizedBox(height: 14),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: state == AgentConnectionState.connected
                    ? repository.disconnect
                    : repository.reconnect,
                icon: Icon(
                  state == AgentConnectionState.connected
                      ? Icons.link_off
                      : Icons.refresh,
                ),
                label: Text(
                  state == AgentConnectionState.connected
                      ? 'Disconnect'
                      : 'Reconnect',
                ),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: repository.unpairLocally,
                icon: const Icon(Icons.delete_outline),
                label: const Text('Unpair'),
              ),
            ),
          ],
        ),
      ],
    );
  }
}
