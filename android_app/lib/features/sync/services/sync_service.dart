import 'dart:convert';

import 'package:http/http.dart' as http;

import '../../../core/constants.dart';
import '../../../models/pairing_models.dart';
import '../../../services/crypto_service.dart';
import '../models/sync_status.dart';

class SyncServiceException implements Exception {
  final String message;
  const SyncServiceException(this.message);
  @override
  String toString() => message;
}

class SyncService {
  final CryptoService _crypto;
  final http.Client _client;

  SyncService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Uri _resolveUri(PairedLaptopRecord laptop, String path, {String? overrideBaseUrl}) {
    final candidate = (overrideBaseUrl != null && overrideBaseUrl.trim().isNotEmpty)
        ? overrideBaseUrl.trim()
        : AppConstants.productionBackendUrl.trim();
    if (candidate.isNotEmpty) {
      final parsed = Uri.parse(candidate);
      return parsed.replace(path: path);
    }
    return laptop.httpUri(path);
  }

  Future<Map<String, String>> _authHeaders({
    required String method,
    required String path,
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    final timestamp = DateTime.now().toUtc().toIso8601String();
    final sig = await _crypto.signUtf8Base64(
      '$method|$path|$timestamp|$sessionId',
    );
    return {
      'Accept': 'application/json',
      'Content-Type': 'application/json',
      'X-Device-Id': laptop.deviceId,
      'X-Session-Id': sessionId,
      'X-Timestamp': timestamp,
      'X-Signature': sig,
    };
  }

  Map<String, dynamic> _decodeOrThrow(http.Response resp) {
    final body = resp.body.isNotEmpty
        ? jsonDecode(resp.body) as Map<String, dynamic>
        : <String, dynamic>{};
    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      return body;
    }
    final err = body['error'] as Map<String, dynamic>?;
    final detail = body['detail'] as Map<String, dynamic>?;
    final msg = err?['message'] as String? ??
        detail?['message'] as String? ??
        'Sync request failed (${resp.statusCode})';
    throw SyncServiceException(msg);
  }

  Future<SyncStatusModel> getStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? overrideBaseUrl,
  }) async {
    const path = '/api/v1/sync/status';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .get(_resolveUri(laptop, path, overrideBaseUrl: overrideBaseUrl), headers: headers)
        .timeout(const Duration(seconds: 10));
    return SyncStatusModel.fromJson(_decodeOrThrow(resp));
  }

  Future<SyncStatusModel> retrySync({
    required PairedLaptopRecord laptop,
    required String sessionId,
    String? overrideBaseUrl,
  }) async {
    const path = '/api/v1/sync/retry';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(_resolveUri(laptop, path, overrideBaseUrl: overrideBaseUrl), headers: headers)
        .timeout(const Duration(seconds: 15));
    final body = _decodeOrThrow(resp);
    return SyncStatusModel.fromJson(body['status'] as Map<String, dynamic>);
  }
}
