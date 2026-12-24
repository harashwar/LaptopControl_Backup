/// Data models for Phase 2 Windows Application Manager.
class ManagedApp {
  final String id;
  final String adapterType;
  final String displayName;
  final String source;
  final String? publisher;
  final String? version;
  final bool isApproved;
  final bool isAvailable;
  final bool running;
  final int processCount;

  const ManagedApp({
    required this.id,
    required this.adapterType,
    required this.displayName,
    required this.source,
    this.publisher,
    this.version,
    required this.isApproved,
    required this.isAvailable,
    required this.running,
    required this.processCount,
  });

  factory ManagedApp.fromJson(Map<String, dynamic> json) {
    return ManagedApp(
      id: json['id'] as String,
      adapterType: json['adapter_type'] as String? ?? 'generic_windows',
      displayName: json['display_name'] as String,
      source: json['source'] as String? ?? 'unknown',
      publisher: json['publisher'] as String?,
      version: json['version'] as String?,
      isApproved: json['is_approved'] as bool? ?? false,
      isAvailable: json['is_available'] as bool? ?? true,
      running: json['running'] as bool? ?? false,
      processCount: (json['process_count'] as num?)?.toInt() ?? 0,
    );
  }

  ManagedApp copyWith({
    bool? isAvailable,
    bool? running,
    int? processCount,
  }) {
    return ManagedApp(
      id: id,
      adapterType: adapterType,
      displayName: displayName,
      source: source,
      publisher: publisher,
      version: version,
      isApproved: isApproved,
      isAvailable: isAvailable ?? this.isAvailable,
      running: running ?? this.running,
      processCount: processCount ?? this.processCount,
    );
  }
}

class AppActionResponse {
  final String appId;
  final bool success;
  final String status;
  final String message;
  final bool running;

  const AppActionResponse({
    required this.appId,
    required this.success,
    required this.status,
    required this.message,
    required this.running,
  });

  factory AppActionResponse.fromJson(Map<String, dynamic> json) {
    return AppActionResponse(
      appId: json['app_id'] as String,
      success: json['success'] as bool? ?? false,
      status: json['status'] as String? ?? 'unknown',
      message: json['message'] as String? ?? '',
      running: json['running'] as bool? ?? false,
    );
  }
}
