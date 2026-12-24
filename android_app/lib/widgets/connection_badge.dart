import 'package:flutter/material.dart';

import '../core/theme.dart';
import '../services/websocket_service.dart';

class ConnectionBadge extends StatelessWidget {
  final AgentConnectionState state;

  const ConnectionBadge({super.key, required this.state});

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (state) {
      AgentConnectionState.connected => ('Connected', AppTheme.statusConnected),
      AgentConnectionState.connecting => ('Connecting', AppTheme.statusConnecting),
      AgentConnectionState.reconnecting => ('Reconnecting...', AppTheme.statusConnecting),
      AgentConnectionState.revoked => ('Revoked', AppTheme.statusDisconnected),
      AgentConnectionState.disconnected => ('Disconnected', AppTheme.statusDisconnected),
    };

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 8),
          Text(
            label,
            style: TextStyle(
              color: color,
              fontWeight: FontWeight.w600,
              fontSize: 12,
            ),
          ),
        ],
      ),
    );
  }
}
