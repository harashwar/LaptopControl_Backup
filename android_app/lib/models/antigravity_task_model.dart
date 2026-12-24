class AntigravityProjectModel {
  final String id;
  final String name;
  final String path;
  final bool isActive;
  final String createdAt;

  const AntigravityProjectModel({
    required this.id,
    required this.name,
    required this.path,
    required this.isActive,
    required this.createdAt,
  });

  factory AntigravityProjectModel.fromJson(Map<String, dynamic> json) {
    return AntigravityProjectModel(
      id: json['id'] as String,
      name: json['name'] as String,
      path: json['path'] as String,
      isActive: (json['is_active'] as bool?) ?? true,
      createdAt: (json['created_at'] as String?) ?? '',
    );
  }
}

class AntigravityTaskModel {
  final String taskId;
  final String projectId;
  final String projectName;
  final String promptText;
  final String status;
  final int queuePosition;
  final String? resultSummary;
  final String? errorMessage;
  final double confidenceScore;
  final String createdAt;
  final String? approvedAt;
  final String? submittedAt;
  final String? completedAt;

  const AntigravityTaskModel({
    required this.taskId,
    required this.projectId,
    required this.projectName,
    required this.promptText,
    required this.status,
    required this.queuePosition,
    this.resultSummary,
    this.errorMessage,
    this.confidenceScore = 0.0,
    this.createdAt = '',
    this.approvedAt,
    this.submittedAt,
    this.completedAt,
  });

  factory AntigravityTaskModel.fromJson(Map<String, dynamic> json) {
    return AntigravityTaskModel(
      taskId: json['task_id'] as String,
      projectId: json['project_id'] as String,
      projectName: (json['project_name'] as String?) ?? '',
      promptText: json['prompt_text'] as String,
      status: json['status'] as String,
      queuePosition: (json['queue_position'] as int?) ?? 0,
      resultSummary: json['result_summary'] as String?,
      errorMessage: json['error_message'] as String?,
      confidenceScore: ((json['confidence_score'] as num?) ?? 0.0).toDouble(),
      createdAt: (json['created_at'] as String?) ?? '',
      approvedAt: json['approved_at'] as String?,
      submittedAt: json['submitted_at'] as String?,
      completedAt: json['completed_at'] as String?,
    );
  }
}
