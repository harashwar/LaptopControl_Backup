import 'package:flutter/material.dart';

import '../models/file_item.dart';

class FileListItem extends StatelessWidget {
  final FileItem item;
  final VoidCallback onTap;
  final VoidCallback onDetails;
  final void Function(String action) onAction;

  const FileListItem({
    super.key,
    required this.item,
    required this.onTap,
    required this.onDetails,
    required this.onAction,
  });

  IconData _iconForItem() {
    if (item.isDir) return Icons.folder;
    switch (item.extension) {
      case '.png':
      case '.jpg':
      case '.jpeg':
      case '.webp':
        return Icons.image;
      case '.mp4':
      case '.mkv':
      case '.mov':
        return Icons.movie;
      case '.mp3':
      case '.wav':
      case '.flac':
        return Icons.audiotrack;
      case '.pdf':
        return Icons.picture_as_pdf;
      case '.zip':
      case '.7z':
      case '.rar':
        return Icons.archive;
      case '.txt':
      case '.md':
      case '.json':
      case '.py':
      case '.dart':
        return Icons.description;
      default:
        return Icons.insert_drive_file;
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListTile(
      leading: Icon(
        _iconForItem(),
        color: item.isDir ? const Color(0xFF38BDF8) : const Color(0xFF94A3B8),
      ),
      title: Text(
        item.name,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontWeight: FontWeight.w500),
      ),
      subtitle: Text(
        '${item.formattedSize} • ${item.modifiedAt.split('T').first}',
        style: const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
      ),
      onTap: onTap,
      trailing: PopupMenuButton<String>(
        onSelected: onAction,
        itemBuilder: (_) => [
          const PopupMenuItem(value: 'details', child: Text('Details')),
          if (!item.isDir)
            const PopupMenuItem(value: 'download', child: Text('Download')),
          const PopupMenuItem(value: 'rename', child: Text('Rename')),
          const PopupMenuItem(value: 'copy', child: Text('Copy')),
          const PopupMenuItem(value: 'move', child: Text('Move')),
          const PopupMenuItem(
            value: 'delete',
            child: Text('Delete', style: TextStyle(color: Color(0xFFF87171))),
          ),
        ],
      ),
    );
  }
}
