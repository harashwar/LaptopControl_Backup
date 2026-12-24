import 'package:flutter/material.dart';

class ActiveTransferProgress {
  final String fileName;
  final String direction;
  final int transferred;
  final int total;
  final VoidCallback onCancel;

  const ActiveTransferProgress({
    required this.fileName,
    required this.direction,
    required this.transferred,
    required this.total,
    required this.onCancel,
  });
}

class FileTransferCard extends StatelessWidget {
  final ActiveTransferProgress transfer;

  const FileTransferCard({super.key, required this.transfer});

  @override
  Widget build(BuildContext context) {
    final pct = transfer.total > 0
        ? (transfer.transferred / transfer.total).clamp(0.0, 1.0)
        : 0.0;
    return Card(
      color: const Color(0xFF0F172A),
      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  transfer.direction == 'upload'
                      ? Icons.upload_file
                      : Icons.download,
                  color: const Color(0xFF38BDF8),
                  size: 18,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    '${transfer.direction == 'upload' ? 'Uploading' : 'Downloading'} ${transfer.fileName}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
                TextButton(
                  onPressed: transfer.onCancel,
                  child: const Text('Cancel',
                      style: TextStyle(color: Color(0xFFF87171))),
                ),
              ],
            ),
            const SizedBox(height: 6),
            LinearProgressIndicator(value: pct),
            const SizedBox(height: 4),
            Text(
              '${(pct * 100).toStringAsFixed(0)}% (${transfer.transferred} / ${transfer.total} bytes)',
              style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
            ),
          ],
        ),
      ),
    );
  }
}
