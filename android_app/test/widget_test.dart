// This is a basic Flutter widget test.
//
// To perform an interaction with a widget in your test, use the WidgetTester
// utility in the flutter_test package. For example, you can send tap and scroll
// gestures. You can also use WidgetTester to find child widgets in the widget
// tree, read text, and verify that the values of widget properties are correct.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:laptop_control/main.dart';
import 'package:laptop_control/repositories/connection_repository.dart';
import 'package:laptop_control/services/crypto_service.dart';
import 'package:laptop_control/services/discovery_service.dart';
import 'package:laptop_control/services/pairing_service.dart';
import 'package:laptop_control/services/websocket_service.dart';

void main() {
  testWidgets('LaptopControlApp renders unpaired dashboard view', (
    WidgetTester tester,
  ) async {
    final crypto = CryptoService();
    final repository = ConnectionRepository(
      cryptoService: crypto,
      discoveryService: DiscoveryService(),
      pairingService: PairingService(crypto: crypto),
      webSocketService: AgentWebSocketService(crypto: crypto),
    );
    addTearDown(repository.dispose);

    await tester.pumpWidget(LaptopControlApp(repository: repository));

    expect(find.text('LaptopControl'), findsOneWidget);
    expect(find.text('No Laptop Paired'), findsOneWidget);
    expect(find.text('Discover & Pair Laptop'), findsOneWidget);
    expect(find.byIcon(Icons.laptop_windows), findsOneWidget);
  });
}
