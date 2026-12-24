import 'dart:async';

import 'package:bonsoir/bonsoir.dart';

import '../core/constants.dart';
import '../models/pairing_models.dart';

/// Discovers LaptopControl Windows agents on the local Wi-Fi via mDNS.
class DiscoveryService {
  BonsoirDiscovery? _discovery;
  final StreamController<List<DiscoveredLaptop>> _controller =
      StreamController<List<DiscoveredLaptop>>.broadcast();
  final Map<String, DiscoveredLaptop> _found = {};

  Stream<List<DiscoveredLaptop>> get laptopsStream => _controller.stream;

  Future<void> startDiscovery() async {
    await stopDiscovery();
    _found.clear();
    _controller.add(const []);

    final discovery = BonsoirDiscovery(type: AppConstants.mdnsServiceType);
    _discovery = discovery;
    await discovery.ready;

    discovery.eventStream?.listen((event) {
      if (event.type == BonsoirDiscoveryEventType.discoveryServiceFound) {
        event.service?.resolve(discovery.serviceResolver);
      } else if (event.type == BonsoirDiscoveryEventType.discoveryServiceResolved) {
        final service = event.service;
        if (service is ResolvedBonsoirService && service.host != null) {
          final attrs = service.attributes;
          final agentId = attrs['agent_id'] ?? service.name;
          final agentName = attrs['agent_name'] ?? service.name;
          _found[agentId] = DiscoveredLaptop(
            agentId: agentId,
            agentName: agentName,
            host: service.host!,
            port: service.port,
          );
          _controller.add(_found.values.toList());
        }
      } else if (event.type == BonsoirDiscoveryEventType.discoveryServiceLost) {
        final attrs = event.service?.attributes ?? const {};
        final agentId = attrs['agent_id'] ?? event.service?.name;
        if (agentId != null && _found.remove(agentId) != null) {
          _controller.add(_found.values.toList());
        }
      }
    });

    await discovery.start();
  }

  Future<void> stopDiscovery() async {
    if (_discovery != null) {
      await _discovery!.stop();
      _discovery = null;
    }
  }

  void dispose() {
    stopDiscovery();
    _controller.close();
  }
}
