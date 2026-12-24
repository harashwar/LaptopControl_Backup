import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/terminal_command_model.dart';

class TerminalOutputPanel extends StatelessWidget {
  final TerminalCommandModel? command;
  final VoidCallback? onStopCommand;

  const TerminalOutputPanel({
    super.key,
    required this.command,
    this.onStopCommand,
  });

  @override
  Widget build(BuildContext context) {
    final cmd = command;
    if (cmd == null) {
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: const Color(0xFF020617),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: const Color(0xFF1E293B)),
        ),
        child: const Text(
          'No command selected. Submit a command below to request execution on Windows.',
          style: TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
        ),
      );
    }

    Color statusColor;
    switch (cmd.status) {
      case 'completed':
        statusColor = const Color(0xFF34D399);
        break;
      case 'running':
        statusColor = const Color(0xFF38BDF8);
        break;
      case 'pending_approval':
        statusColor = const Color(0xFFFBBF24);
        break;
      default:
        statusColor = const Color(0xFFF87171);
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF020617),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFF1E293B)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '\$ ${cmd.commandText}',
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                    color: Color(0xFFF8FAFC),
                  ),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: statusColor.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  cmd.status,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: statusColor,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 8,
            runSpacing: 2,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                'Exit: ${cmd.exitCode?.toString() ?? "-"}',
                style: const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
              ),
              if (cmd.status == 'pending_approval')
                const Text(
                  'Waiting for Windows approval...',
                  style: TextStyle(fontSize: 12, color: Color(0xFFFBBF24)),
                ),
              if (cmd.stdoutPreview.isNotEmpty || cmd.stderrPreview.isNotEmpty)
                TextButton.icon(
                  onPressed: () async {
                    final buf = StringBuffer();
                    if (cmd.stdoutPreview.isNotEmpty) {
                      buf.write(cmd.stdoutPreview.replaceAll('\r\n', '\n'));
                    }
                    if (cmd.stderrPreview.isNotEmpty) {
                      if (buf.isNotEmpty) buf.write('\n');
                      buf.write('[stderr]\n${cmd.stderrPreview.replaceAll('\r\n', '\n')}');
                    }
                    await Clipboard.setData(ClipboardData(text: buf.toString()));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Terminal output copied'),
                          duration: Duration(seconds: 1),
                        ),
                      );
                    }
                  },
                  icon: const Icon(Icons.copy, size: 15),
                  label: const Text('Copy', style: TextStyle(fontSize: 12)),
                ),
              if ((cmd.status == 'running' || cmd.status == 'pending_approval') &&
                  onStopCommand != null)
                TextButton.icon(
                  onPressed: onStopCommand,
                  icon: const Icon(Icons.stop, size: 16, color: Color(0xFFF87171)),
                  label: const Text(
                    'Stop Command',
                    style: TextStyle(fontSize: 12, color: Color(0xFFF87171)),
                  ),
                ),
            ],
          ),
          const Divider(color: Color(0xFF1E293B), height: 14),
          ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 110, maxHeight: 280),
            child: SingleChildScrollView(
              scrollDirection: Axis.vertical,
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: SelectableText.rich(
                  TextSpan(
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 11.5,
                      height: 1.35,
                    ),
                    children: [
                      if (cmd.stdoutPreview.isNotEmpty)
                        TextSpan(
                          text: cmd.stdoutPreview.replaceAll('\r\n', '\n'),
                          style: const TextStyle(color: Color(0xFFE2E8F0)),
                        ),
                      if (cmd.stderrPreview.isNotEmpty)
                        TextSpan(
                          text:
                              '${cmd.stdoutPreview.isNotEmpty ? "\n" : ""}[stderr]\n${cmd.stderrPreview.replaceAll('\r\n', '\n')}',
                          style: const TextStyle(color: Color(0xFFF87171)),
                        ),
                      if (cmd.stdoutPreview.isEmpty && cmd.stderrPreview.isEmpty)
                        TextSpan(
                          text: cmd.status == 'running'
                              ? 'Running...'
                              : 'No output captured.',
                          style: const TextStyle(color: Color(0xFF64748B)),
                        ),
                    ],
                  ),
                  textAlign: TextAlign.left,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
