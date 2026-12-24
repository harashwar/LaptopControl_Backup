import 'dart:convert';
import 'dart:io';

enum SensitivityLevel { low, medium, high }

enum DoubleClickSpeed { fast, normal, slow }

/// Harmless local UI preferences for touchpad & mouse ergonomics.
/// Never stores authentication credentials or private keys.
class TouchpadSettings {
  final SensitivityLevel pointerSensitivity;
  final SensitivityLevel scrollSensitivity;
  final bool gesturesEnabled;
  final bool tapToClickEnabled;
  final DoubleClickSpeed doubleClickSpeed;
  final bool dragModeDefault;

  const TouchpadSettings({
    this.pointerSensitivity = SensitivityLevel.medium,
    this.scrollSensitivity = SensitivityLevel.medium,
    this.gesturesEnabled = true,
    this.tapToClickEnabled = true,
    this.doubleClickSpeed = DoubleClickSpeed.normal,
    this.dragModeDefault = false,
  });

  double get pointerMultiplier {
    switch (pointerSensitivity) {
      case SensitivityLevel.low:
        return 0.85;
      case SensitivityLevel.medium:
        return 1.4;
      case SensitivityLevel.high:
        return 2.2;
    }
  }

  double get scrollDivisor {
    switch (scrollSensitivity) {
      case SensitivityLevel.low:
        return 26.0;
      case SensitivityLevel.medium:
        return 18.0;
      case SensitivityLevel.high:
        return 11.0;
    }
  }

  int get doubleClickWindowMs {
    switch (doubleClickSpeed) {
      case DoubleClickSpeed.fast:
        return 200;
      case DoubleClickSpeed.normal:
        return 280;
      case DoubleClickSpeed.slow:
        return 400;
    }
  }

  TouchpadSettings copyWith({
    SensitivityLevel? pointerSensitivity,
    SensitivityLevel? scrollSensitivity,
    bool? gesturesEnabled,
    bool? tapToClickEnabled,
    DoubleClickSpeed? doubleClickSpeed,
    bool? dragModeDefault,
  }) {
    return TouchpadSettings(
      pointerSensitivity: pointerSensitivity ?? this.pointerSensitivity,
      scrollSensitivity: scrollSensitivity ?? this.scrollSensitivity,
      gesturesEnabled: gesturesEnabled ?? this.gesturesEnabled,
      tapToClickEnabled: tapToClickEnabled ?? this.tapToClickEnabled,
      doubleClickSpeed: doubleClickSpeed ?? this.doubleClickSpeed,
      dragModeDefault: dragModeDefault ?? this.dragModeDefault,
    );
  }

  Map<String, dynamic> toJson() => {
        'pointerSensitivity': pointerSensitivity.name,
        'scrollSensitivity': scrollSensitivity.name,
        'gesturesEnabled': gesturesEnabled,
        'tapToClickEnabled': tapToClickEnabled,
        'doubleClickSpeed': doubleClickSpeed.name,
        'dragModeDefault': dragModeDefault,
      };

  factory TouchpadSettings.fromJson(Map<String, dynamic> json) {
    return TouchpadSettings(
      pointerSensitivity: SensitivityLevel.values.firstWhere(
        (e) => e.name == json['pointerSensitivity'],
        orElse: () => SensitivityLevel.medium,
      ),
      scrollSensitivity: SensitivityLevel.values.firstWhere(
        (e) => e.name == json['scrollSensitivity'],
        orElse: () => SensitivityLevel.medium,
      ),
      gesturesEnabled: json['gesturesEnabled'] as bool? ?? true,
      tapToClickEnabled: json['tapToClickEnabled'] as bool? ?? true,
      doubleClickSpeed: DoubleClickSpeed.values.firstWhere(
        (e) => e.name == json['doubleClickSpeed'],
        orElse: () => DoubleClickSpeed.normal,
      ),
      dragModeDefault: json['dragModeDefault'] as bool? ?? false,
    );
  }

  static File _defaultFile() =>
      File('${Directory.systemTemp.path}${Platform.pathSeparator}laptopcontrol_touchpad_prefs.json');

  static Future<TouchpadSettings> load([File? file]) async {
    try {
      final f = file ?? _defaultFile();
      if (!await f.exists()) return const TouchpadSettings();
      final raw = await f.readAsString();
      return TouchpadSettings.fromJson(jsonDecode(raw) as Map<String, dynamic>);
    } catch (_) {
      return const TouchpadSettings();
    }
  }

  Future<void> save([File? file]) async {
    try {
      final f = file ?? _defaultFile();
      await f.writeAsString(jsonEncode(toJson()));
    } catch (_) {}
  }
}
