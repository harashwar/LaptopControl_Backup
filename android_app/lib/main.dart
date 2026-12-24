import 'package:flutter/material.dart';

import 'core/theme.dart';
import 'repositories/connection_repository.dart';
import 'screens/dashboard_screen.dart';
import 'services/crypto_service.dart';
import 'services/discovery_service.dart';
import 'services/pairing_service.dart';
import 'services/websocket_service.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final crypto = CryptoService();
  final repository = ConnectionRepository(
    cryptoService: crypto,
    discoveryService: DiscoveryService(),
    pairingService: PairingService(crypto: crypto),
    webSocketService: AgentWebSocketService(crypto: crypto),
  );
  repository.initialize();
  runApp(LaptopControlApp(repository: repository));
}

class LaptopControlApp extends StatelessWidget {
  final ConnectionRepository repository;

  const LaptopControlApp({super.key, required this.repository});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'LaptopControl',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ThemeMode.dark,
      home: DashboardScreen(repository: repository),
    );
  }
}
