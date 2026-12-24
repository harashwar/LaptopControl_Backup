class FileTransferSession {
  final String transferId;
  final String direction;
  final String rootId;
  final String relPath;
  final String fileName;
  final int totalBytes;
  final int transferredBytes;
  final String sha256;
  final String status;
  final String errorMessage;
  final String createdAt;
  final String updatedAt;

  const FileTransferSession({
    required this.transferId,
    required this.direction,
    required this.rootId,
    required this.relPath,
    required this.fileName,
    required this.totalBytes,
    required this.transferredBytes,
    required this.sha256,
    required this.status,
    required this.errorMessage,
    required this.createdAt,
    required this.updatedAt,
  });

  factory FileTransferSession.fromJson(Map<String, dynamic> json) {
    return FileTransferSession(
      transferId: json['transfer_id'] as String? ?? '',
      direction: json['direction'] as String? ?? 'download',
      rootId: json['root_id'] as String? ?? '',
      relPath: json['rel_path'] as String? ?? '',
      fileName: json['file_name'] as String? ?? '',
      totalBytes: (json['total_bytes'] as num?)?.toInt() ?? 0,
      transferredBytes: (json['transferred_bytes'] as num?)?.toInt() ?? 0,
      sha256: json['sha256'] as String? ?? '',
      status: json['status'] as String? ?? 'pending',
      errorMessage: json['error_message'] as String? ?? '',
      createdAt: json['created_at'] as String? ?? '',
      updatedAt: json['updated_at'] as String? ?? '',
    );
  }

  double get progress {
    if (totalBytes <= 0) return status == 'completed' ? 1.0 : 0.0;
    return (transferredBytes / totalBytes).clamp(0.0, 1.0);
  }

  bool get isActive => status == 'pending' || status == 'active';
}
