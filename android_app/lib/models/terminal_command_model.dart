class TerminalCommandModel {
  final String commandId;
  final String sessionId;
  final String clientRequestId;
  final String commandText;
  final String workingDir;
  final String status;
  final bool isHighRisk;
  final String? riskReason;
  final int? exitCode;
  final bool outputTruncated;
  final String stdoutPreview;
  final String stderrPreview;
  final String createdAt;

  const TerminalCommandModel({
    required this.commandId,
    required this.sessionId,
    required this.clientRequestId,
    required this.commandText,
    required this.workingDir,
    required this.status,
    required this.isHighRisk,
    this.riskReason,
    this.exitCode,
    this.outputTruncated = false,
    this.stdoutPreview = '',
    this.stderrPreview = '',
    this.createdAt = '',
  });

  bool get isTerminal =>
      status == 'completed' ||
      status == 'failed' ||
      status == 'stopped' ||
      status == 'timeout' ||
      status == 'rejected';

  factory TerminalCommandModel.fromJson(Map<String, dynamic> json) {
    return TerminalCommandModel(
      commandId: json['command_id'] as String,
      sessionId: json['session_id'] as String,
      clientRequestId: json['client_request_id'] as String,
      commandText: json['command_text'] as String,
      workingDir: json['working_dir'] as String,
      status: json['status'] as String,
      isHighRisk: (json['is_high_risk'] as bool?) ?? false,
      riskReason: json['risk_reason'] as String?,
      exitCode: json['exit_code'] as int?,
      outputTruncated: (json['output_truncated'] as bool?) ?? false,
      stdoutPreview: (json['stdout_preview'] as String?) ?? '',
      stderrPreview: (json['stderr_preview'] as String?) ?? '',
      createdAt: (json['created_at'] as String?) ?? '',
    );
  }

  TerminalCommandModel copyWith({
    String? status,
    int? exitCode,
    bool? outputTruncated,
    String? stdoutPreview,
    String? stderrPreview,
  }) {
    return TerminalCommandModel(
      commandId: commandId,
      sessionId: sessionId,
      clientRequestId: clientRequestId,
      commandText: commandText,
      workingDir: workingDir,
      status: status ?? this.status,
      isHighRisk: isHighRisk,
      riskReason: riskReason,
      exitCode: exitCode ?? this.exitCode,
      outputTruncated: outputTruncated ?? this.outputTruncated,
      stdoutPreview: stdoutPreview ?? this.stdoutPreview,
      stderrPreview: stderrPreview ?? this.stderrPreview,
      createdAt: createdAt,
    );
  }
}
