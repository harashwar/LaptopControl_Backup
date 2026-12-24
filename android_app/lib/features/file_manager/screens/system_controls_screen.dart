import 'package:flutter/material.dart';

import '../../../repositories/connection_repository.dart';
import '../../../services/websocket_service.dart';
import '../../../widgets/connection_badge.dart';
import '../models/system_status.dart';
import '../services/file_manager_service.dart';

class SystemControlsScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final FileManagerService? service;

  const SystemControlsScreen({
    super.key,
    required this.repository,
    this.service,
  });

  @override
  State<SystemControlsScreen> createState() => _SystemControlsScreenState();
}

class _SystemControlsScreenState extends State<SystemControlsScreen> {
  late final FileManagerService _service;
  SystemOverview? _overview;
  bool _loading = false;
  String? _error;
  double? _sliderVol;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.service ??
        FileManagerService(crypto: widget.repository.cryptoService);
    if (_isConnected) {
      _refresh();
    }
  }

  Future<void> _refresh() async {
    if (!_isConnected) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await _service.getSystemOverview(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
      );
      if (!mounted) return;
      setState(() {
        _overview = res;
        _sliderVol = res.volume.volumePercent.toDouble();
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

  Future<void> _applyVolume({int? percent, int? delta, bool? muted}) async {
    if (!_isConnected) return;
    try {
      final vol = await _service.setVolume(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        volumePercent: percent,
        delta: delta,
        isMuted: muted,
      );
      if (!mounted || _overview == null) return;
      setState(() {
        _sliderVol = vol.volumePercent.toDouble();
        _overview = SystemOverview(
          deviceName: _overview!.deviceName,
          windowsVersion: _overview!.windowsVersion,
          cpuPercent: _overview!.cpuPercent,
          ramPercent: _overview!.ramPercent,
          ramUsedGb: _overview!.ramUsedGb,
          ramTotalGb: _overview!.ramTotalGb,
          agentVersion: _overview!.agentVersion,
          drives: _overview!.drives,
          power: _overview!.power,
          volume: vol,
        );
      });
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.toString())),
      );
    }
  }

  Future<void> _sendMedia(String action) async {
    if (!_isConnected) return;
    try {
      await _service.sendMediaAction(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        action: action,
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.toString())),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Laptop System Controls'),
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
              child: Text(
                'Connect to your paired Windows laptop to view system status.',
                style: TextStyle(color: Color(0xFF94A3B8)),
              ),
            )
          : _loading && _overview == null
              ? const Center(child: CircularProgressIndicator())
              : _error != null && _overview == null
                  ? Center(
                      child: Text(_error!,
                          style: const TextStyle(color: Color(0xFFF87171))),
                    )
                  : _overview == null
                      ? const SizedBox.shrink()
                      : ListView(
                          padding: const EdgeInsets.all(16),
                          children: [
                            _buildHostCard(_overview!),
                            const SizedBox(height: 12),
                            _buildVolumeCard(_overview!),
                            const SizedBox(height: 12),
                            _buildMediaCard(),
                            const SizedBox(height: 12),
                            _buildPowerCard(_overview!),
                            const SizedBox(height: 12),
                            _buildStorageCard(_overview!),
                          ],
                        ),
    );
  }

  Widget _buildHostCard(SystemOverview ov) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(ov.deviceName,
                style:
                    const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(ov.windowsVersion,
                style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 13)),
            const SizedBox(height: 8),
            Text(
              'CPU: ${ov.cpuPercent?.toStringAsFixed(1) ?? '--'}% • RAM: ${ov.ramUsedGb?.toStringAsFixed(1) ?? '--'} / ${ov.ramTotalGb?.toStringAsFixed(1) ?? '--'} GB',
              style: const TextStyle(fontSize: 13),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildVolumeCard(SystemOverview ov) {
    final vol = ov.volume;
    final currentPct = (_sliderVol ?? vol.volumePercent.toDouble()).round();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(vol.isMuted ? Icons.volume_off : Icons.volume_up,
                    color: const Color(0xFF38BDF8)),
                const SizedBox(width: 8),
                const Text('Master Volume',
                    style:
                        TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                const Spacer(),
                Text(
                  vol.available
                      ? (vol.isMuted ? 'Muted ($currentPct%)' : '$currentPct%')
                      : 'Unavailable',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
              ],
            ),
            Slider(
              value: currentPct.toDouble().clamp(0, 100),
              min: 0,
              max: 100,
              divisions: 20,
              label: '$currentPct%',
              onChanged: vol.available
                  ? (v) => setState(() => _sliderVol = v)
                  : null,
              onChangeEnd: vol.available
                  ? (v) => _applyVolume(percent: v.round())
                  : null,
            ),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                OutlinedButton.icon(
                  onPressed:
                      vol.available ? () => _applyVolume(delta: -5) : null,
                  icon: const Icon(Icons.volume_down),
                  label: const Text('-5%'),
                ),
                OutlinedButton.icon(
                  onPressed: vol.available
                      ? () => _applyVolume(muted: !vol.isMuted)
                      : null,
                  icon: Icon(vol.isMuted ? Icons.volume_up : Icons.volume_off),
                  label: Text(vol.isMuted ? 'Unmute' : 'Mute'),
                ),
                OutlinedButton.icon(
                  onPressed:
                      vol.available ? () => _applyVolume(delta: 5) : null,
                  icon: const Icon(Icons.volume_up),
                  label: const Text('+5%'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMediaCard() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Row(
              children: [
                Icon(Icons.music_note, color: Color(0xFF38BDF8)),
                SizedBox(width: 8),
                Text(
                  'Media Playback',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                OutlinedButton.icon(
                  onPressed: () => _sendMedia('previous'),
                  icon: const Icon(Icons.skip_previous),
                  label: const Text('Previous'),
                ),
                ElevatedButton.icon(
                  onPressed: () => _sendMedia('play_pause'),
                  icon: const Icon(Icons.play_arrow),
                  label: const Text('Play / Pause'),
                ),
                OutlinedButton.icon(
                  onPressed: () => _sendMedia('next'),
                  icon: const Icon(Icons.skip_next),
                  label: const Text('Next'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildPowerCard(SystemOverview ov) {
    final p = ov.power;
    return Card(
      child: ListTile(
        leading: Icon(
          p.powerPlugged == true
              ? Icons.battery_charging_full
              : Icons.battery_std,
          color: const Color(0xFF34D399),
        ),
        title: Text(
          p.hasBattery && p.batteryPercent != null
              ? 'Battery: ${p.batteryPercent!.toStringAsFixed(0)}%'
              : 'Power Status',
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
        subtitle: Text(p.statusText),
      ),
    );
  }

  Widget _buildStorageCard(SystemOverview ov) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Windows Storage',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            const SizedBox(height: 10),
            for (final d in ov.drives) ...[
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text('${d.mountpoint} (${d.fstype})',
                      style: const TextStyle(fontWeight: FontWeight.w500)),
                  Text(
                    '${d.formatGb(d.freeBytes)} free / ${d.formatGb(d.totalBytes)}',
                    style:
                        const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              LinearProgressIndicator(
                  value: (d.usedPercent / 100.0).clamp(0.0, 1.0)),
              const SizedBox(height: 12),
            ],
          ],
        ),
      ),
    );
  }
}
