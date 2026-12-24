import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:http/http.dart' as http;

import '../core/constants.dart';
import '../models/pairing_models.dart';
import 'crypto_service.dart';

class PairingException implements Exception {
  final String message;
  const PairingException(this.message);
  @override
  String toString() => message;
}

class PairingService {
  final CryptoService _crypto;
  final http.Client _client;
  bool _isPairingInFlight = false;

  PairingService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Future<PairedLaptopRecord> pairWithQr({
    required QrPairingPayload qr,
    required String deviceName,
    String? deviceModel,
    required void Function(String statusText) onProgress,
  }) async {
    if (_isPairingInFlight) {
      throw const PairingException('A pairing request is already in progress.');
    }
    if (qr.isExpired) {
      throw const PairingException('QR code has expired. Generate a new one on Windows.');
    }

    _isPairingInFlight = true;
    try {
      onProgress('Generating cryptographic proof...');
      final publicKey = await _crypto.getPublicKeyBase64();
      final proof = await _crypto.signUtf8Base64(qr.challenge);

      final baseUri = Uri(
        scheme: qr.port == 443 ? 'https' : 'http',
        host: qr.host,
        port: qr.port,
      );
      final submitResp = await _client
          .post(
            baseUri.replace(path: '/api/v1/pair/request'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'pairing_id': qr.pairingId,
              'challenge': qr.challenge,
              'device_name': deviceName,
              'device_model': deviceModel,
              'public_key': publicKey,
              'proof': proof,
            }),
          )
          .timeout(AppConstants.pairingRequestTimeout);

      if (submitResp.statusCode != 200) {
        throw PairingException(_extractSafeError(submitResp.body));
      }

      onProgress('Waiting for approval on Windows...');
      var currentDelay = AppConstants.initialPairingPollInterval;
      var consecutiveNetworkErrors = 0;

      while (true) {
        if (qr.isExpired) {
          throw const PairingException('Pairing request expired.');
        }

        await Future<void>.delayed(currentDelay);

        http.Response statusResp;
        try {
          statusResp = await _client
              .get(baseUri.replace(path: '/api/v1/pair/status/${qr.pairingId}'))
              .timeout(AppConstants.pairingRequestTimeout);
          consecutiveNetworkErrors = 0;
        } on TimeoutException {
          consecutiveNetworkErrors += 1;
          if (consecutiveNetworkErrors >= AppConstants.maxPairingPollNetworkErrors) {
            throw const PairingException('Lost connection to laptop while waiting for approval.');
          }
          onProgress('Connection interrupted; retrying...');
          currentDelay = _nextBackoff(currentDelay);
          continue;
        } on SocketException {
          consecutiveNetworkErrors += 1;
          if (consecutiveNetworkErrors >= AppConstants.maxPairingPollNetworkErrors) {
            throw const PairingException('Network unreachable while waiting for approval.');
          }
          onProgress('Network interrupted; retrying...');
          currentDelay = _nextBackoff(currentDelay);
          continue;
        } on http.ClientException {
          consecutiveNetworkErrors += 1;
          if (consecutiveNetworkErrors >= AppConstants.maxPairingPollNetworkErrors) {
            throw const PairingException('Network error while checking pairing status.');
          }
          currentDelay = _nextBackoff(currentDelay);
          continue;
        }

        if (statusResp.statusCode == 429) {
          final retryAfter = _parseRetryAfter(statusResp.headers['retry-after']);
          final waitDuration = retryAfter ?? _nextBackoff(currentDelay);
          onProgress('Rate limited; retrying in ${waitDuration.inSeconds}s...');
          currentDelay = waitDuration;
          continue;
        }

        if (statusResp.statusCode != 200) {
          throw PairingException(_extractSafeError(statusResp.body));
        }

        final body = jsonDecode(statusResp.body) as Map<String, dynamic>;
        final status = body['status'] as String? ?? 'unknown';
        if (status == 'approved') {
          final record = PairedLaptopRecord(
            deviceId: body['device_id'] as String,
            agentId: body['agent_id'] as String? ?? qr.agentId,
            agentName: body['agent_name'] as String? ?? qr.agentName,
            host: qr.host,
            port: qr.port,
          );
          await _crypto.savePairedLaptopJson(jsonEncode(record.toJson()));
          return record;
        }
        if (status == 'rejected') {
          throw const PairingException('Pairing was rejected on Windows.');
        }
        if (status == 'expired') {
          throw const PairingException('Pairing request expired.');
        }

        currentDelay = _nextBackoff(currentDelay);
      }
    } finally {
      _isPairingInFlight = false;
    }
  }

  Duration _nextBackoff(Duration current) {
    final nextSeconds = max(
      AppConstants.initialPairingPollInterval.inSeconds,
      (current.inSeconds * 1.5).ceil(),
    );
    return Duration(
      seconds: min(nextSeconds, AppConstants.maxPairingPollInterval.inSeconds),
    );
  }

  Duration? _parseRetryAfter(String? headerValue) {
    if (headerValue == null) return null;
    final seconds = int.tryParse(headerValue.trim());
    if (seconds == null || seconds <= 0) return null;
    return Duration(seconds: min(seconds, 60));
  }

  String _extractSafeError(String body) {
    try {
      final decoded = jsonDecode(body) as Map<String, dynamic>;
      final err = decoded['error'] as Map<String, dynamic>?;
      return err?['message'] as String? ?? 'Pairing failed';
    } catch (_) {
      return 'Pairing failed';
    }
  }
}
