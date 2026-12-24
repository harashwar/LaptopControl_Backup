import 'dart:async';

import 'package:flutter/material.dart';

import '../models/managed_app.dart';
import '../repositories/connection_repository.dart';
import '../services/app_manager_service.dart';
import '../services/websocket_service.dart';
import '../widgets/connection_badge.dart';

class AppsScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final AppManagerService? appManagerService;

  const AppsScreen({
    super.key,
    required this.repository,
    this.appManagerService,
  });

  @override
  State<AppsScreen> createState() => _AppsScreenState();
}

class _AppsScreenState extends State<AppsScreen> {
  late final AppManagerService _service;
  final TextEditingController _searchController = TextEditingController();

  List<ManagedApp> _apps = const [];
  String _searchQuery = '';
  bool _loading = false;
  String? _busyAppId;
  String? _error;
  Timer? _pollTimer;
  bool _wasConnected = false;

  @override
  void initState() {
    super.initState();
    _service = widget.appManagerService ??
        AppManagerService(crypto: widget.repository.cryptoService);
    _wasConnected = _isConnected;
    widget.repository.addListener(_onRepositoryChanged);
    _pollTimer = Timer.periodic(
      const Duration(seconds: 5),
      (_) => _pollStatusSilently(),
    );
    _loadApps();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    widget.repository.removeListener(_onRepositoryChanged);
    _searchController.dispose();
    super.dispose();
  }

  void _onRepositoryChanged() {
    if (!mounted) return;
    final nowConnected = _isConnected;
    if (!_wasConnected && nowConnected) {
      _wasConnected = true;
      _loadApps();
    } else if (_wasConnected && !nowConnected) {
      _wasConnected = false;
      setState(() {
        _apps = const [];
        _error = null;
      });
    } else {
      setState(() {});
    }
  }

  Future<void> _pollStatusSilently() async {
    if (!mounted || !_isConnected || _loading || _busyAppId != null) return;
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    try {
      final apps = await _service.listApps(laptop: laptop, sessionId: sessionId);
      if (!mounted || !_isConnected) return;
      setState(() {
        _apps = apps;
      });
    } catch (_) {
      // Keep UI responsive; explicit refresh or reconnect will surface errors.
    }
  }

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  Future<void> _loadApps() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) {
      setState(() {
        _loading = false;
        _error = null;
      });
      return;
    }

    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final apps = await _service.listApps(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;
      setState(() {
        _apps = apps;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  Future<void> _refreshStatus(ManagedApp app) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() => _busyAppId = app.id);
    try {
      final updated = await _service.getAppStatus(
        laptop: laptop,
        sessionId: sessionId,
        appId: app.id,
      );
      if (!mounted) return;
      setState(() {
        _apps = _apps.map((a) => a.id == app.id ? updated : a).toList();
        _busyAppId = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _busyAppId = null;
      });
    }
  }

  Future<void> _launchApp(ManagedApp app) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _busyAppId = app.id;
      _error = null;
    });
    try {
      final res = await _service.launchApp(
        laptop: laptop,
        sessionId: sessionId,
        appId: app.id,
      );
      if (!mounted) return;
      setState(() {
        _apps = _apps
            .map((a) => a.id == app.id ? a.copyWith(running: res.running) : a)
            .toList();
        _busyAppId = null;
      });
      _showSnack(res.message, isError: !res.success);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _busyAppId = null;
      });
    }
  }

  Future<void> _confirmAndClose(ManagedApp app) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Close ${app.displayName}?'),
        content: const Text(
          'This sends a graceful close request to the application on your laptop. Unsaved work may prompt on Windows.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Close App'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _busyAppId = app.id;
      _error = null;
    });
    try {
      final res = await _service.closeApp(
        laptop: laptop,
        sessionId: sessionId,
        appId: app.id,
      );
      if (!mounted) return;
      setState(() {
        _apps = _apps
            .map((a) => a.id == app.id ? a.copyWith(running: res.running) : a)
            .toList();
        _busyAppId = null;
      });
      _showSnack(res.message, isError: !res.success);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _busyAppId = null;
      });
    }
  }

  void _showSnack(String msg, {bool isError = false}) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg),
        backgroundColor: isError ? const Color(0xFF7F1D1D) : const Color(0xFF065F46),
      ),
    );
  }

  List<ManagedApp> get _filteredApps {
    final q = _searchQuery.trim().toLowerCase();
    if (q.isEmpty) return _apps;
    return _apps
        .where((a) => a.displayName.toLowerCase().contains(q))
        .toList();
  }

  IconData _iconForAdapter(String adapterType) {
    switch (adapterType) {
      case 'antigravity':
        return Icons.auto_awesome;
      case 'vscode':
        return Icons.code;
      case 'terminal':
        return Icons.terminal;
      case 'browser':
        return Icons.public;
      default:
        return Icons.apps;
    }
  }

  @override
  Widget build(BuildContext context) {
    final filtered = _filteredApps;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Application Manager'),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ConnectionBadge(state: widget.repository.connectionState),
          ),
          IconButton(
            tooltip: 'Refresh Applications',
            onPressed: _loading || !_isConnected ? null : _loadApps,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: !_isConnected
          ? _buildDisconnectedView()
          : Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
                  child: TextField(
                    controller: _searchController,
                    onChanged: (v) => setState(() => _searchQuery = v),
                    decoration: InputDecoration(
                      hintText: 'Search applications...',
                      prefixIcon: const Icon(Icons.search),
                      suffixIcon: _searchQuery.isNotEmpty
                          ? IconButton(
                              icon: const Icon(Icons.clear),
                              onPressed: () {
                                _searchController.clear();
                                setState(() => _searchQuery = '');
                              },
                            )
                          : null,
                      filled: true,
                      fillColor: const Color(0xFF121826),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(12),
                        borderSide: const BorderSide(color: Color(0xFF1E293B)),
                      ),
                    ),
                  ),
                ),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                    child: Card(
                      color: const Color(0xFF451A1A),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Row(
                          children: [
                            const Icon(Icons.error_outline, color: Color(0xFFF87171)),
                            const SizedBox(width: 10),
                            Expanded(child: Text(_error!)),
                          ],
                        ),
                      ),
                    ),
                  ),
                Expanded(
                  child: _loading
                      ? const Center(child: CircularProgressIndicator())
                      : filtered.isEmpty
                          ? _buildEmptyView()
                          : RefreshIndicator(
                              onRefresh: _loadApps,
                              child: ListView.separated(
                                padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                                itemCount: filtered.length,
                                separatorBuilder: (_, __) => const SizedBox(height: 10),
                                itemBuilder: (context, idx) => _buildAppCard(filtered[idx]),
                              ),
                            ),
                ),
              ],
            ),
    );
  }

  Widget _buildDisconnectedView() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.wifi_off, size: 56, color: Color(0xFFF87171)),
            const SizedBox(height: 16),
            const Text(
              'Laptop Disconnected',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Reconnect to your paired Windows laptop to manage approved applications.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Color(0xFF94A3B8)),
            ),
            const SizedBox(height: 20),
            ElevatedButton.icon(
              onPressed: widget.repository.pairedLaptop == null
                  ? null
                  : () async {
                      await widget.repository.reconnect();
                    },
              icon: const Icon(Icons.refresh),
              label: const Text('Reconnect'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEmptyView() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.apps_outage, size: 52, color: Color(0xFF64748B)),
            const SizedBox(height: 12),
            Text(
              _searchQuery.isNotEmpty
                  ? 'No matching applications'
                  : 'No Approved Applications',
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 6),
            Text(
              _searchQuery.isNotEmpty
                  ? 'Try a different search term.'
                  : 'Approve applications in the LaptopControl Windows agent to launch them from here.',
              textAlign: TextAlign.center,
              style: const TextStyle(color: Color(0xFF94A3B8)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildAppCard(ManagedApp app) {
    final busy = _busyAppId == app.id;
    final statusColor = !app.isAvailable
        ? const Color(0xFFFBBF24)
        : (app.running ? const Color(0xFF34D399) : const Color(0xFF94A3B8));
    final statusLabel = !app.isAvailable
        ? 'Unavailable'
        : (app.running ? 'Running' : 'Stopped');

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    color: const Color(0xFF1E293B),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Icon(_iconForAdapter(app.adapterType), color: const Color(0xFF38BDF8)),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        app.displayName,
                        style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
                      ),
                      const SizedBox(height: 4),
                      Wrap(
                        spacing: 8,
                        runSpacing: 4,
                        children: [
                          _pill(statusLabel, statusColor),
                          _pill(
                            app.isApproved ? 'Approved' : 'Blocked',
                            app.isApproved ? const Color(0xFF38BDF8) : const Color(0xFFF87171),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                IconButton(
                  tooltip: 'Refresh status',
                  onPressed: busy ? null : () => _refreshStatus(app),
                  icon: busy
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.sync, size: 20),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: busy || !app.isApproved || !app.isAvailable
                        ? null
                        : () => _launchApp(app),
                    icon: const Icon(Icons.play_arrow),
                    label: Text(app.running ? 'Running' : 'Launch'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: busy || !app.running ? null : () => _confirmAndClose(app),
                    icon: const Icon(Icons.close),
                    label: const Text('Close'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _pill(String label, Color color) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color.withValues(alpha: 0.45)),
      ),
      child: Text(
        label,
        style: TextStyle(color: color, fontSize: 11, fontWeight: FontWeight.w600),
      ),
    );
  }
}
