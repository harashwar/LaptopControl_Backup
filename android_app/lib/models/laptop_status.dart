class LaptopStatus {
  final String deviceName;
  final String windowsVersion;
  final double? cpuPercent;
  final double? ramPercent;
  final double? ramUsedGb;
  final double? ramTotalGb;
  final double? batteryPercent;
  final bool? isCharging;
  final String connectionStatus;
  final String agentVersion;

  const LaptopStatus({
    required this.deviceName,
    required this.windowsVersion,
    this.cpuPercent,
    this.ramPercent,
    this.ramUsedGb,
    this.ramTotalGb,
    this.batteryPercent,
    this.isCharging,
    required this.connectionStatus,
    required this.agentVersion,
  });

  factory LaptopStatus.fromJson(Map<String, dynamic> json) {
    return LaptopStatus(
      deviceName: json['device_name'] as String? ?? 'Unknown PC',
      windowsVersion: json['windows_version'] as String? ?? 'Windows',
      cpuPercent: (json['cpu_percent'] as num?)?.toDouble(),
      ramPercent: (json['ram_percent'] as num?)?.toDouble(),
      ramUsedGb: (json['ram_used_gb'] as num?)?.toDouble(),
      ramTotalGb: (json['ram_total_gb'] as num?)?.toDouble(),
      batteryPercent: (json['battery_percent'] as num?)?.toDouble(),
      isCharging: json['is_charging'] as bool?,
      connectionStatus: json['connection_status'] as String? ?? 'unknown',
      agentVersion: json['agent_version'] as String? ?? '0.1.0',
    );
  }
}
