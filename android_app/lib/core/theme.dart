import 'package:flutter/material.dart';

/// Theme configuration featuring a premium dark theme and a light-theme-ready architecture.
class AppTheme {
  AppTheme._();

  static const Color _darkBg = Color(0xFF0B0F17);
  static const Color _darkSurface = Color(0xFF121826);
  static const Color _darkCardBorder = Color(0xFF1E293B);
  static const Color _accentCyan = Color(0xFF38BDF8);
  static const Color _successGreen = Color(0xFF34D399);
  static const Color _warningAmber = Color(0xFFFBBF24);
  static const Color _dangerRed = Color(0xFFF87171);

  static Color get statusConnected => _successGreen;
  static Color get statusConnecting => _warningAmber;
  static Color get statusDisconnected => _dangerRed;

  static ThemeData dark() {
    final base = ThemeData.dark(useMaterial3: true);
    return base.copyWith(
      scaffoldBackgroundColor: _darkBg,
      colorScheme: const ColorScheme.dark(
        primary: _accentCyan,
        secondary: _successGreen,
        surface: _darkSurface,
        error: _dangerRed,
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: _darkBg,
        elevation: 0,
        centerTitle: false,
        titleTextStyle: TextStyle(
          fontSize: 20,
          fontWeight: FontWeight.w700,
          color: Color(0xFFF8FAFC),
        ),
      ),
      cardTheme: CardThemeData(
        color: _darkSurface,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: _darkCardBorder, width: 1),
        ),
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: _accentCyan,
          foregroundColor: const Color(0xFF082F49),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
          textStyle: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
        ),
      ),
    );
  }

  /// Light theme scaffold ready for future user preference toggle.
  static ThemeData light() {
    final base = ThemeData.light(useMaterial3: true);
    return base.copyWith(
      colorScheme: const ColorScheme.light(
        primary: Color(0xFF0284C7),
        secondary: Color(0xFF059669),
      ),
    );
  }
}
