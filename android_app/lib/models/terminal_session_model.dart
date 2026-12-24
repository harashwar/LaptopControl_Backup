class TerminalDirectoryModel {
  final String id;
  final String path;
  final String label;
  final bool isActive;
  final String createdAt;

  const TerminalDirectoryModel({
    required this.id,
    required this.path,
    required this.label,
    required this.isActive,
    required this.createdAt,
  });

  factory TerminalDirectoryModel.fromJson(Map<String, dynamic> json) {
    return TerminalDirectoryModel(
      id: json['id'] as String,
      path: json['path'] as String,
      label: json['label'] as String,
      isActive: (json['is_active'] as bool?) ?? true,
      createdAt: (json['created_at'] as String?) ?? '',
    );
  }
}

class TerminalSessionModel {
  final String sessionId;
  final String deviceId;
  final String? directoryId;
  final String workingDir;
  final String status;
  final String? runningCommandId;
  final String createdAt;
  final String lastActivityAt;
  final String? closedAt;

  const TerminalSessionModel({
    required this.sessionId,
    required this.deviceId,
    this.directoryId,
    required this.workingDir,
    required this.status,
    this.runningCommandId,
    required this.createdAt,
    required this.lastActivityAt,
    this.closedAt,
  });

  factory TerminalSessionModel.fromJson(Map<String, dynamic> json) {
    return TerminalSessionModel(
      sessionId: json['session_id'] as String,
      deviceId: json['device_id'] as String,
      directoryId: json['directory_id'] as String?,
      workingDir: json['working_dir'] as String,
      status: json['status'] as String,
      runningCommandId: json['running_command_id'] as String?,
      createdAt: (json['created_at'] as String?) ?? '',
      lastActivityAt: (json['last_activity_at'] as String?) ?? '',
      closedAt: json['closed_at'] as String?,
    );
  }
}
