import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../models/managed_app.dart';
import '../models/pairing_models.dart';
import 'crypto_service.dart';

class AppManagerException implements Exception {
  final String message;
  const AppManagerException(this.message);
  @override
  String toString() => message;
}

/// Authenticated REST client for Windows Application Manager endpoints.
class AppManagerService {
  final CryptoService _crypto;
  final http.Client _client;

  AppManagerService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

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
      'X-Device-Id': laptop.deviceId,
      'X-Session-Id': sessionId,
      'X-Timestamp': timestamp,
      'X-Signature': sig,
    };
  }

  Future<List<ManagedApp>> listApps({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/apps';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.get(uri, headers: headers));
    final data = _decodeJson(resp);
    final rawList = (data['apps'] as List<dynamic>? ?? const []);
    return rawList
        .map((item) => ManagedApp.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<ManagedApp> getAppStatus({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String appId,
  }) async {
    final path = '/api/v1/apps/$appId/status';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.get(uri, headers: headers));
    final data = _decodeJson(resp);
    return ManagedApp.fromJson(data['app'] as Map<String, dynamic>);
  }

  Future<AppActionResponse> launchApp({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String appId,
  }) async {
    final path = '/api/v1/apps/$appId/launch';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.post(uri, headers: headers));
    return AppActionResponse.fromJson(_decodeJson(resp));
  }

  Future<AppActionResponse> closeApp({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String appId,
  }) async {
    final path = '/api/v1/apps/$appId/close';
    final uri = Uri(scheme: 'http', host: laptop.host, port: laptop.port, path: path);
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _send(() => _client.post(uri, headers: headers));
    return AppActionResponse.fromJson(_decodeJson(resp));
  }

  Future<http.Response> _send(Future<http.Response> Function() call) async {
    try {
      return await call().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      throw const AppManagerException('Request timed out waiting for Windows agent.');
    } on SocketException catch (e) {
      throw AppManagerException('Network error: ${e.message}');
    } on http.ClientException catch (e) {
      throw AppManagerException('HTTP error: ${e.message}');
    }
  }

  Map<String, dynamic> _decodeJson(http.Response resp) {
    Map<String, dynamic> body;
    try {
      body = jsonDecode(resp.body) as Map<String, dynamic>;
    } catch (_) {
      throw AppManagerException('Invalid server response (HTTP ${resp.statusCode}).');
    }
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      final err = body['error'] as Map<String, dynamic>?;
      final msg = err?['message'] as String? ?? 'Request failed (HTTP ${resp.statusCode}).';
      throw AppManagerException(msg);
    }
    return body;
  }
}
