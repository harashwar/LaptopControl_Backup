import 'package:flutter/material.dart';

import '../models/file_item.dart';

class FileDetailsScreen extends StatelessWidget {
  final FileMetadataResult metadata;
  final VoidCallback? onDownload;

  const FileDetailsScreen({
    super.key,
    required this.metadata,
    this.onDownload,
  });

  @override
  Widget build(BuildContext context) {
    final e = metadata.entry;
    return Scaffold(
      appBar: AppBar(title: Text(e.name)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _row('Name', e.name),
                  _row('Approved Root', metadata.rootLabel),
                  _row('Relative Path', e.relPath.isEmpty ? '/' : e.relPath),
                  _row('Type', e.isDir ? 'Folder' : metadata.mimeType),
                  _row('Size', e.isDir ? '-' : '${e.formattedSize} (${e.sizeBytes} bytes)'),
                  _row('Modified (UTC)', e.modifiedAt),
                  _row('Created (UTC)', e.createdAt),
                  _row('Read-Only', e.isReadonly ? 'Yes' : 'No'),
                  _row('Hidden', e.isHidden ? 'Yes' : 'No'),
                ],
              ),
            ),
          ),
          if (!e.isDir && onDownload != null) ...[
            const SizedBox(height: 16),
            ElevatedButton.icon(
              onPressed: () {
                Navigator.of(context).pop();
                onDownload!();
              },
              icon: const Icon(Icons.download),
              label: const Text('Download to Android'),
            ),
          ],
        ],
      ),
    );
  }

  Widget _row(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 120,
            child: Text(
              label,
              style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
            ),
          ),
          Expanded(
            child: SelectableText(
              value,
              style: const TextStyle(fontWeight: FontWeight.w500, fontSize: 13),
            ),
          ),
        ],
      ),
    );
  }
}
