class ApprovedRoot {
  final String dirId;
  final String label;
  final bool enabled;
  final String createdAt;
  final String updatedAt;

  const ApprovedRoot({
    required this.dirId,
    required this.label,
    required this.enabled,
    required this.createdAt,
    required this.updatedAt,
  });

  factory ApprovedRoot.fromJson(Map<String, dynamic> json) {
    return ApprovedRoot(
      dirId: json['dir_id'] as String? ?? '',
      label: json['label'] as String? ?? '',
      enabled: json['enabled'] as bool? ?? true,
      createdAt: json['created_at'] as String? ?? '',
      updatedAt: json['updated_at'] as String? ?? '',
    );
  }
}

class FileItem {
  final String name;
  final String rootId;
  final String relPath;
  final bool isDir;
  final int sizeBytes;
  final String modifiedAt;
  final String createdAt;
  final String extension;
  final bool isReadonly;
  final bool isHidden;

  const FileItem({
    required this.name,
    required this.rootId,
    required this.relPath,
    required this.isDir,
    required this.sizeBytes,
    required this.modifiedAt,
    required this.createdAt,
    required this.extension,
    required this.isReadonly,
    required this.isHidden,
  });

  factory FileItem.fromJson(Map<String, dynamic> json) {
    return FileItem(
      name: json['name'] as String? ?? '',
      rootId: json['root_id'] as String? ?? '',
      relPath: json['rel_path'] as String? ?? '',
      isDir: json['is_dir'] as bool? ?? false,
      sizeBytes: (json['size_bytes'] as num?)?.toInt() ?? 0,
      modifiedAt: json['modified_at'] as String? ?? '',
      createdAt: json['created_at'] as String? ?? '',
      extension: json['extension'] as String? ?? '',
      isReadonly: json['is_readonly'] as bool? ?? false,
      isHidden: json['is_hidden'] as bool? ?? false,
    );
  }

  String get formattedSize {
    if (isDir) return 'Folder';
    if (sizeBytes < 1024) return '$sizeBytes B';
    if (sizeBytes < 1024 * 1024) {
      return '${(sizeBytes / 1024).toStringAsFixed(1)} KB';
    }
    if (sizeBytes < 1024 * 1024 * 1024) {
      return '${(sizeBytes / (1024 * 1024)).toStringAsFixed(1)} MB';
    }
    return '${(sizeBytes / (1024 * 1024 * 1024)).toStringAsFixed(2)} GB';
  }
}

class FileListResult {
  final String rootId;
  final String rootLabel;
  final String relPath;
  final String? parentRelPath;
  final List<FileItem> items;
  final int totalCount;

  const FileListResult({
    required this.rootId,
    required this.rootLabel,
    required this.relPath,
    required this.parentRelPath,
    required this.items,
    required this.totalCount,
  });

  factory FileListResult.fromJson(Map<String, dynamic> json) {
    final raw = (json['items'] as List<dynamic>?) ?? const [];
    return FileListResult(
      rootId: json['root_id'] as String? ?? '',
      rootLabel: json['root_label'] as String? ?? '',
      relPath: json['rel_path'] as String? ?? '',
      parentRelPath: json['parent_rel_path'] as String?,
      items: raw
          .map((e) => FileItem.fromJson(e as Map<String, dynamic>))
          .toList(),
      totalCount: (json['total_count'] as num?)?.toInt() ?? raw.length,
    );
  }
}

class FileMetadataResult {
  final String rootId;
  final String rootLabel;
  final FileItem entry;
  final String mimeType;

  const FileMetadataResult({
    required this.rootId,
    required this.rootLabel,
    required this.entry,
    required this.mimeType,
  });

  factory FileMetadataResult.fromJson(Map<String, dynamic> json) {
    return FileMetadataResult(
      rootId: json['root_id'] as String? ?? '',
      rootLabel: json['root_label'] as String? ?? '',
      entry: FileItem.fromJson(json['entry'] as Map<String, dynamic>),
      mimeType: json['mime_type'] as String? ?? 'application/octet-stream',
    );
  }
}
