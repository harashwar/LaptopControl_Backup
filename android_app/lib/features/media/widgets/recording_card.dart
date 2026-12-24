import 'package:flutter/material.dart';

import '../models/media_model.dart';

class RecordingCard extends StatelessWidget {
  final MediaItemModel recording;
  final VoidCallback onTap;

  const RecordingCard({
    super.key,
    required this.recording,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final sizeMb = (recording.fileSize / (1024 * 1024)).toStringAsFixed(2);
    return Card(
      child: ListTile(
        leading: const Icon(Icons.videocam, color: Color(0xFF34D399), size: 28),
        title: Text(
          recording.filename,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        ),
        subtitle: Text(
          '${recording.durationSeconds.toStringAsFixed(1)}s • ${recording.width}x${recording.height} • $sizeMb MB',
          style: const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
        ),
        trailing: const Icon(Icons.play_circle_outline),
        onTap: onTap,
      ),
    );
  }
}
