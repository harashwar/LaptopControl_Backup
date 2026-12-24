import 'dart:io';

import 'package:flutter/material.dart';

import '../models/pairing_models.dart';
import '../repositories/connection_repository.dart';

class PairingScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final QrPairingPayload qr;

  const PairingScreen({
    super.key,
    required this.repository,
    required this.qr,
  });

  @override
  State<PairingScreen> createState() => _PairingScreenState();
}

class _PairingScreenState extends State<PairingScreen> {
  String _statusText = 'Connecting to laptop...';
  String? _error;
  bool _inProgress = true;

  @override
  void initState() {
    super.initState();
    _startPairing();
  }

  Future<void> _startPairing() async {
    try {
      await widget.repository.completePairing(
        widget.qr,
        deviceName: Platform.localHostname.isNotEmpty
            ? Platform.localHostname
            : 'Android Device',
        deviceModel: 'Android',
        onProgress: (msg) {
          if (mounted) setState(() => _statusText = msg);
        },
      );
      if (mounted) {
        Navigator.of(context).pop(true);
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _inProgress = false;
          _error = e.toString();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Pairing Device')),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    _error != null ? Icons.error_outline : Icons.security,
                    size: 48,
                    color: _error != null
                        ? Theme.of(context).colorScheme.error
                        : Theme.of(context).colorScheme.primary,
                  ),
                  const SizedBox(height: 16),
                  Text(
                    widget.qr.agentName,
                    style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    '${widget.qr.host}:${widget.qr.port}',
                    style: const TextStyle(color: Color(0xFF94A3B8)),
                  ),
                  const SizedBox(height: 20),
                  if (_inProgress) ...[
                    const CircularProgressIndicator(),
                    const SizedBox(height: 16),
                    Text(_statusText, textAlign: TextAlign.center),
                  ] else if (_error != null) ...[
                    Text(
                      _error!,
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Theme.of(context).colorScheme.error),
                    ),
                    const SizedBox(height: 16),
                    ElevatedButton(
                      onPressed: () => Navigator.of(context).pop(false),
                      child: const Text('Back'),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
