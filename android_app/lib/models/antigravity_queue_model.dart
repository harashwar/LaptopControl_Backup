import 'antigravity_task_model.dart';

class AntigravityStatusModel {
  final bool installed;
  final bool running;
  final String? executablePath;
  final String? activeWorkspace;
  final String? windowTitle;
  final bool automationActive;
  final String queueState;
  final String? currentTaskId;

  const AntigravityStatusModel({
    required this.installed,
    required this.running,
    this.executablePath,
    this.activeWorkspace,
    this.windowTitle,
    this.automationActive = false,
    this.queueState = 'running',
    this.currentTaskId,
  });

  factory AntigravityStatusModel.fromJson(Map<String, dynamic> json) {
    return AntigravityStatusModel(
      installed: (json['installed'] as bool?) ?? false,
      running: (json['running'] as bool?) ?? false,
      executablePath: json['executable_path'] as String?,
      activeWorkspace: json['active_workspace'] as String?,
      windowTitle: json['window_title'] as String?,
      automationActive: (json['automation_active'] as bool?) ?? false,
      queueState: (json['queue_state'] as String?) ?? 'running',
      currentTaskId: json['current_task_id'] as String?,
    );
  }
}

class AntigravityQueueModel {
  final String state;
  final String? currentTaskId;
  final List<AntigravityTaskModel> tasks;

  const AntigravityQueueModel({
    required this.state,
    this.currentTaskId,
    required this.tasks,
  });

  factory AntigravityQueueModel.fromJson(Map<String, dynamic> json) {
    final raw = (json['tasks'] as List<dynamic>?) ?? const [];
    return AntigravityQueueModel(
      state: (json['state'] as String?) ?? 'running',
      currentTaskId: json['current_task_id'] as String?,
      tasks: raw
          .map((e) => AntigravityTaskModel.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}
