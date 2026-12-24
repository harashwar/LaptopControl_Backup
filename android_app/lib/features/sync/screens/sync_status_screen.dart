import 'package:flutter/material.dart';

import '../../../core/constants.dart';
import '../../../repositories/connection_repository.dart';
import '../../../services/websocket_service.dart';
import '../../../widgets/connection_badge.dart';
import '../models/sync_status.dart';
import '../services/sync_service.dart';

class SyncStatusScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final SyncService? syncService;

  const SyncStatusScreen({
    super.key,
    required this.repository,
    this.syncService,
  });

  @override
  State<SyncStatusScreen> createState() => _SyncStatusScreenState();
}

class _SyncStatusScreenState extends State<SyncStatusScreen> {
  late final SyncService _service;
  final _urlCtrl = TextEditingController(text: AppConstants.productionBackendUrl);

  SyncStatusModel? _status;
  bool _loading = false;
  bool _retrying = false;
  String? _error;
  bool _wasDisconnected = false;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.syncService ?? SyncService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    if (_isConnected) {
      _refresh();
    } else {
      _wasDisconnected = true;
    }
  }

  @override
  void dispose() {
    widget.repository.removeListener(_onRepoChanged);
    _urlCtrl.dispose();
    super.dispose();
  }

  void _onRepoChanged() {
    if (!mounted) return;
    if (_isConnected && _wasDisconnected) {
      _wasDisconnected = false;
      _retry(); // Automatic retry when connectivity returns
    } else if (!_isConnected) {
      _wasDisconnected = true;
    }
    setState(() {});
  }

  Future<void> _refresh() async {
    if (!_isConnected) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final st = await _service.getStatus(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        overrideBaseUrl: _urlCtrl.text,
      );
      if (!mounted) return;
      setState(() {
        _status = st;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.toString();
      });
    }
  }

  Future<void> _retry() async {
    if (!_isConnected || _retrying) return;
    setState(() {
      _retrying = true;
      _error = null;
    });
    try {
      final st = await _service.retrySync(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        overrideBaseUrl: _urlCtrl.text,
      );
      if (!mounted) return;
      setState(() {
        _status = st;
        _retrying = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _retrying = false;
        _error = e.toString();
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Cloud Synchronization'),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ConnectionBadge(state: widget.repository.connectionState),
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _isConnected ? _refresh : null,
          ),
        ],
      ),
      body: !_isConnected
          ? const Center(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Text(
                  'Offline mode active. Local SQLite operations remain available and will sync automatically when connected.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF94A3B8)),
                ),
              ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Production Backend URL (Optional HTTPS Override)',
                          style: TextStyle(fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 8),
                        TextField(
                          controller: _urlCtrl,
                          decoration: const InputDecoration(
                            hintText: 'https://laptopcontrol-api.onrender.com',
                            isDense: true,
                            border: OutlineInputBorder(),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 12),
                if (_loading && _status == null)
                  const Center(child: Padding(
                    padding: EdgeInsets.all(24),
                    child: CircularProgressIndicator(),
                  ))
                else if (_error != null && _status == null)
                  Card(
                    color: const Color(0xFF7F1D1D),
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text(_error!),
                    ),
                  )
                else if (_status != null)
                  _buildStatusCard(_status!),
              ],
            ),
    );
  }

  Widget _buildStatusCard(SyncStatusModel st) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  st.online ? Icons.cloud_done : Icons.cloud_off,
                  color: st.online ? const Color(0xFF34D399) : const Color(0xFFFBBF24),
                ),
                const SizedBox(width: 8),
                Text(
                  st.online ? 'Cloud Sync Online' : 'Cloud Offline (Queued Locally)',
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
                ),
              ],
            ),
            const SizedBox(height: 12),
            _metricRow('Backend Mode', st.databaseBackend.toUpperCase()),
            _metricRow('Pending Records', '${st.pendingCount}'),
            _metricRow('Synced Records', '${st.syncedCount}'),
            _metricRow('Failed Records', '${st.failedCount}'),
            _metricRow('Resolved Conflicts', '${st.conflictCount}'),
            _metricRow('Last Successful Sync', st.lastSyncedAt.isEmpty ? 'Never' : st.lastSyncedAt),
            if (st.lastError.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                'Last Error: ${st.lastError}',
                style: const TextStyle(color: Color(0xFFF87171), fontSize: 12),
              ),
            ],
            const SizedBox(height: 16),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: _retrying ? null : _retry,
                icon: const Icon(Icons.sync),
                label: Text(_retrying ? 'Syncing...' : 'Retry Sync Now'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _metricRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(color: Color(0xFF94A3B8))),
          Text(value, style: const TextStyle(fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }
}
