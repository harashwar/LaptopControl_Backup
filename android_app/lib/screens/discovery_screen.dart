import 'package:flutter/material.dart';

import '../models/pairing_models.dart';
import '../repositories/connection_repository.dart';
import 'pairing_screen.dart';
import 'qr_scanner_screen.dart';

class DiscoveryScreen extends StatefulWidget {
  final ConnectionRepository repository;

  const DiscoveryScreen({super.key, required this.repository});

  @override
  State<DiscoveryScreen> createState() => _DiscoveryScreenState();
}

class _DiscoveryScreenState extends State<DiscoveryScreen> {
  @override
  void initState() {
    super.initState();
    widget.repository.discoveryService.startDiscovery();
  }

  @override
  void dispose() {
    widget.repository.discoveryService.stopDiscovery();
    super.dispose();
  }

  Future<void> _openScanner() async {
    final qr = await Navigator.of(context).push<QrPairingPayload>(
      MaterialPageRoute(builder: (_) => const QrScannerScreen()),
    );
    if (!mounted || qr == null) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => PairingScreen(repository: widget.repository, qr: qr),
      ),
    );
    if (mounted && widget.repository.pairedLaptop != null) {
      Navigator.of(context).pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Discover Laptops'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: () => widget.repository.discoveryService.startDiscovery(),
          ),
        ],
      ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ElevatedButton.icon(
              onPressed: _openScanner,
              icon: const Icon(Icons.qr_code_scanner),
              label: const Text('Scan Pairing QR Code'),
            ),
            const SizedBox(height: 20),
            const Text(
              'Laptops on Local Wi-Fi (mDNS)',
              style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 10),
            Expanded(
              child: StreamBuilder<List<DiscoveredLaptop>>(
                stream: widget.repository.discoveryService.laptopsStream,
                initialData: const [],
                builder: (context, snapshot) {
                  final laptops = snapshot.data ?? const [];
                  if (laptops.isEmpty) {
                    return const Center(
                      child: Text(
                        'Searching for Windows agents on local Wi-Fi...\nStart the agent on Windows and scan its QR code to pair.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: Color(0xFF94A3B8)),
                      ),
                    );
                  }
                  return ListView.separated(
                    itemCount: laptops.length,
                    separatorBuilder: (_, __) => const SizedBox(height: 10),
                    itemBuilder: (context, index) {
                      final laptop = laptops[index];
                      return Card(
                        child: ListTile(
                          leading: const Icon(Icons.laptop_windows, color: Color(0xFF38BDF8)),
                          title: Text(laptop.agentName),
                          subtitle: Text('${laptop.host}:${laptop.port}'),
                          trailing: TextButton(
                            onPressed: _openScanner,
                            child: const Text('Scan QR'),
                          ),
                        ),
                      );
                    },
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
