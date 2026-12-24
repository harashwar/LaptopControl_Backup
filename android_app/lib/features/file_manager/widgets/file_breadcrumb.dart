import 'package:flutter/material.dart';

class FileBreadcrumb extends StatelessWidget {
  final String rootLabel;
  final String relPath;
  final void Function(String targetRelPath) onNavigate;

  const FileBreadcrumb({
    super.key,
    required this.rootLabel,
    required this.relPath,
    required this.onNavigate,
  });

  @override
  Widget build(BuildContext context) {
    final segments = relPath.isEmpty ? <String>[] : relPath.split('/');
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: [
          ActionChip(
            label: Text(rootLabel),
            avatar: const Icon(Icons.folder_shared, size: 16),
            onPressed: () => onNavigate(''),
          ),
          for (int i = 0; i < segments.length; i++) ...[
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 4),
              child: Icon(Icons.chevron_right, size: 16, color: Color(0xFF94A3B8)),
            ),
            ActionChip(
              label: Text(segments[i]),
              onPressed: () {
                final target = segments.sublist(0, i + 1).join('/');
                onNavigate(target);
              },
            ),
          ],
        ],
      ),
    );
  }
}
