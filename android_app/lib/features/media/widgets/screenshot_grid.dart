import 'package:flutter/material.dart';

import '../models/media_model.dart';

class ScreenshotGrid extends StatelessWidget {
  final List<MediaItemModel> screenshots;
  final void Function(MediaItemModel item) onTap;

  const ScreenshotGrid({
    super.key,
    required this.screenshots,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    if (screenshots.isEmpty) {
      return const Card(
        child: Padding(
          padding: EdgeInsets.all(16),
          child: Text(
            'No screenshots captured yet.',
            style: TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
          ),
        ),
      );
    }

    return GridView.builder(
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      itemCount: screenshots.length,
      gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
        crossAxisCount: 2,
        mainAxisSpacing: 8,
        crossAxisSpacing: 8,
        childAspectRatio: 1.35,
      ),
      itemBuilder: (context, idx) {
        final item = screenshots[idx];
        final sizeKb = (item.fileSize / 1024).toStringAsFixed(0);
        return Card(
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: () => onTap(item),
            child: Padding(
              padding: const EdgeInsets.all(10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.image, color: Color(0xFF38BDF8), size: 28),
                  const Spacer(),
                  Text(
                    item.filename,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                  Text(
                    '${item.width}x${item.height} • $sizeKb KB',
                    style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}
