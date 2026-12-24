/// Application-wide constants for LaptopControl Android client.
class AppConstants {
  AppConstants._();

  static const String protocolVersion = '1.0.0';
  static const String mdnsServiceType = '_laptopcontrol._tcp';
  static const int defaultPort = 8765;
  static const String productionBackendUrl = String.fromEnvironment(
    'LAPTOPCONTROL_BACKEND_URL',
    defaultValue: '',
  );
  static const Duration initialPairingPollInterval = Duration(seconds: 2);
  static const Duration maxPairingPollInterval = Duration(seconds: 10);
  static const Duration pairingRequestTimeout = Duration(seconds: 10);
  static const int maxPairingPollNetworkErrors = 5;
  static const Duration statusPollInterval = Duration(seconds: 3);
  static const Duration pingInterval = Duration(seconds: 15);
  static const Duration initialReconnectDelay = Duration(seconds: 2);
  static const Duration maxReconnectDelay = Duration(seconds: 30);
}
