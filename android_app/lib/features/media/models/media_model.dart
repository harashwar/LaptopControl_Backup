class MediaItemModel {
  final String id;
  final String filename;
  final String mediaType; // 'screenshot' | 'recording'
  final String mimeType;
  final int fileSize;
  final int width;
  final int height;
  final double durationSeconds;
  final String sha256;
  final String? monitorInfo;
  final String createdAt;
  final String status;

  const MediaItemModel({
    required this.id,
    required this.filename,
    required this.mediaType,
    required this.mimeType,
    required this.fileSize,
    required this.width,
    required this.height,
    required this.durationSeconds,
    required this.sha256,
    this.monitorInfo,
    required this.createdAt,
    required this.status,
  });

  factory MediaItemModel.fromJson(Map<String, dynamic> json) {
    return MediaItemModel(
      id: json['id'] as String,
      filename: json['filename'] as String,
      mediaType: json['media_type'] as String,
      mimeType: json['mime_type'] as String,
      fileSize: (json['file_size'] as int?) ?? 0,
      width: (json['width'] as int?) ?? 0,
      height: (json['height'] as int?) ?? 0,
      durationSeconds: ((json['duration_seconds'] as num?) ?? 0.0).toDouble(),
      sha256: (json['sha256'] as String?) ?? '',
      monitorInfo: json['monitor_info'] as String?,
      createdAt: (json['created_at'] as String?) ?? '',
      status: (json['status'] as String?) ?? 'ready',
    );
  }
}

class RecordingStatusModel {
  final String? recordingId;
  final String? mediaId;
  final String status;
  final String? deviceName;
  final double durationSeconds;
  final int fps;
  final int width;
  final int height;
  final String? errorMessage;

  const RecordingStatusModel({
    this.recordingId,
    this.mediaId,
    required this.status,
    this.deviceName,
    this.durationSeconds = 0.0,
    this.fps = 15,
    this.width = 0,
    this.height = 0,
    this.errorMessage,
  });

  factory RecordingStatusModel.fromJson(Map<String, dynamic> json) {
    return RecordingStatusModel(
      recordingId: json['recording_id'] as String?,
      mediaId: json['media_id'] as String?,
      status: (json['status'] as String?) ?? 'idle',
      deviceName: json['device_name'] as String?,
      durationSeconds: ((json['duration_seconds'] as num?) ?? 0.0).toDouble(),
      fps: (json['fps'] as int?) ?? 15,
      width: (json['width'] as int?) ?? 0,
      height: (json['height'] as int?) ?? 0,
      errorMessage: json['error_message'] as String?,
    );
  }
}

class MediaStorageUsageModel {
  final int usedBytes;
  final int limitBytes;
  final bool warning;

  const MediaStorageUsageModel({
    required this.usedBytes,
    required this.limitBytes,
    required this.warning,
  });

  factory MediaStorageUsageModel.fromJson(Map<String, dynamic> json) {
    return MediaStorageUsageModel(
      usedBytes: (json['used_bytes'] as int?) ?? 0,
      limitBytes: (json['limit_bytes'] as int?) ?? 0,
      warning: (json['warning'] as bool?) ?? false,
    );
  }
}
