import 'package:flutter/material.dart';

import '../models/antigravity_task_model.dart';

class AntigravityTaskDetails extends StatelessWidget {
  final AntigravityTaskModel? task;
  final VoidCallback? onCancel;

  const AntigravityTaskDetails({
    super.key,
    required this.task,
    this.onCancel,
  });

  @override
  Widget build(BuildContext context) {
    final t = task;
    if (t == null) {
      return const SizedBox.shrink();
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Task Details • ${t.projectName}',
                    style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700),
                  ),
                ),
                Text(
                  t.status,
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: Color(0xFF38BDF8),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(t.promptText, style: const TextStyle(fontSize: 13)),
            const SizedBox(height: 8),
            Text(
              'ID: ${t.taskId}\nCreated: ${t.createdAt}',
              style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
            ),
            if (t.resultSummary != null && t.resultSummary!.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                'Result: ${t.resultSummary}',
                style: const TextStyle(fontSize: 12, color: Color(0xFF34D399)),
              ),
            ],
            if (t.errorMessage != null && t.errorMessage!.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                'Error/Attention: ${t.errorMessage}',
                style: const TextStyle(fontSize: 12, color: Color(0xFFF87171)),
              ),
            ],
            if (onCancel != null &&
                t.status != 'completed' &&
                t.status != 'cancelled') ...[
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: onCancel,
                icon: const Icon(Icons.cancel_outlined, size: 16),
                label: const Text('Cancel Task'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
