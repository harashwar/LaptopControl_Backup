class SyncStatusModel {
  final bool online;
  final String databaseBackend;
  final int pendingCount;
  final int failedCount;
  final int syncedCount;
  final int conflictCount;
  final String lastSyncedAt;
  final String lastError;
  final Map<String, String> checkpoints;

  const SyncStatusModel({
    required this.online,
    required this.databaseBackend,
    required this.pendingCount,
    required this.failedCount,
    required this.syncedCount,
    required this.conflictCount,
    required this.lastSyncedAt,
    required this.lastError,
    required this.checkpoints,
  });

  factory SyncStatusModel.fromJson(Map<String, dynamic> json) {
    final rawCp = (json['checkpoints'] as Map<String, dynamic>?) ?? const {};
    return SyncStatusModel(
      online: json['online'] as bool? ?? false,
      databaseBackend: json['database_backend'] as String? ?? 'sqlite',
      pendingCount: (json['pending_count'] as num?)?.toInt() ?? 0,
      failedCount: (json['failed_count'] as num?)?.toInt() ?? 0,
      syncedCount: (json['synced_count'] as num?)?.toInt() ?? 0,
      conflictCount: (json['conflict_count'] as num?)?.toInt() ?? 0,
      lastSyncedAt: json['last_synced_at'] as String? ?? '',
      lastError: json['last_error'] as String? ?? '',
      checkpoints: rawCp.map((k, v) => MapEntry(k, v.toString())),
    );
  }
}
