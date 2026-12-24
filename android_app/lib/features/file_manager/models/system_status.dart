class DriveStorageInfo {
  final String mountpoint;
  final String device;
  final String fstype;
  final int totalBytes;
  final int usedBytes;
  final int freeBytes;
  final double usedPercent;

  const DriveStorageInfo({
    required this.mountpoint,
    required this.device,
    required this.fstype,
    required this.totalBytes,
    required this.usedBytes,
    required this.freeBytes,
    required this.usedPercent,
  });

  factory DriveStorageInfo.fromJson(Map<String, dynamic> json) {
    return DriveStorageInfo(
      mountpoint: json['mountpoint'] as String? ?? '',
      device: json['device'] as String? ?? '',
      fstype: json['fstype'] as String? ?? '',
      totalBytes: (json['total_bytes'] as num?)?.toInt() ?? 0,
      usedBytes: (json['used_bytes'] as num?)?.toInt() ?? 0,
      freeBytes: (json['free_bytes'] as num?)?.toInt() ?? 0,
      usedPercent: (json['used_percent'] as num?)?.toDouble() ?? 0.0,
    );
  }

  String formatGb(int bytes) =>
      '${(bytes / (1024 * 1024 * 1024)).toStringAsFixed(1)} GB';
}

class PowerInfo {
  final bool hasBattery;
  final double? batteryPercent;
  final bool? isCharging;
  final bool? powerPlugged;
  final int? secondsLeft;
  final String statusText;

  const PowerInfo({
    required this.hasBattery,
    this.batteryPercent,
    this.isCharging,
    this.powerPlugged,
    this.secondsLeft,
    required this.statusText,
  });

  factory PowerInfo.fromJson(Map<String, dynamic> json) {
    return PowerInfo(
      hasBattery: json['has_battery'] as bool? ?? false,
      batteryPercent: (json['battery_percent'] as num?)?.toDouble(),
      isCharging: json['is_charging'] as bool?,
      powerPlugged: json['power_plugged'] as bool?,
      secondsLeft: (json['seconds_left'] as num?)?.toInt(),
      statusText: json['status_text'] as String? ?? 'Unknown',
    );
  }
}

class VolumeInfo {
  final int volumePercent;
  final bool isMuted;
  final bool available;

  const VolumeInfo({
    required this.volumePercent,
    required this.isMuted,
    required this.available,
  });

  factory VolumeInfo.fromJson(Map<String, dynamic> json) {
    return VolumeInfo(
      volumePercent: (json['volume_percent'] as num?)?.toInt() ?? 0,
      isMuted: json['is_muted'] as bool? ?? false,
      available: json['available'] as bool? ?? true,
    );
  }
}

class SystemOverview {
  final String deviceName;
  final String windowsVersion;
  final double? cpuPercent;
  final double? ramPercent;
  final double? ramUsedGb;
  final double? ramTotalGb;
  final String agentVersion;
  final List<DriveStorageInfo> drives;
  final PowerInfo power;
  final VolumeInfo volume;

  const SystemOverview({
    required this.deviceName,
    required this.windowsVersion,
    this.cpuPercent,
    this.ramPercent,
    this.ramUsedGb,
    this.ramTotalGb,
    required this.agentVersion,
    required this.drives,
    required this.power,
    required this.volume,
  });

  factory SystemOverview.fromJson(Map<String, dynamic> json) {
    final storageJson = json['storage'] as Map<String, dynamic>? ?? const {};
    final rawDrives = storageJson['drives'] as List<dynamic>? ?? const [];
    return SystemOverview(
      deviceName: json['device_name'] as String? ?? 'Windows PC',
      windowsVersion: json['windows_version'] as String? ?? '',
      cpuPercent: (json['cpu_percent'] as num?)?.toDouble(),
      ramPercent: (json['ram_percent'] as num?)?.toDouble(),
      ramUsedGb: (json['ram_used_gb'] as num?)?.toDouble(),
      ramTotalGb: (json['ram_total_gb'] as num?)?.toDouble(),
      agentVersion: json['agent_version'] as String? ?? '',
      drives: rawDrives
          .map((e) => DriveStorageInfo.fromJson(e as Map<String, dynamic>))
          .toList(),
      power: PowerInfo.fromJson(
          json['power'] as Map<String, dynamic>? ?? const {}),
      volume: VolumeInfo.fromJson(
          json['volume'] as Map<String, dynamic>? ?? const {}),
    );
  }
}
