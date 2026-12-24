import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cryptography/cryptography.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

import '../../../models/pairing_models.dart';
import '../../../services/crypto_service.dart';
import '../models/file_item.dart';
import '../models/file_transfer.dart';
import '../models/system_status.dart';

class FileServiceException implements Exception {
  final String message;
  const FileServiceException(this.message);
  @override
  String toString() => message;
}

class TransferCancelToken {
  bool cancelled = false;
  void cancel() => cancelled = true;
}

class FileManagerService {
  final CryptoService _crypto;
  final http.Client _client;

  FileManagerService({required CryptoService crypto, http.Client? client})
      : _crypto = crypto,
        _client = client ?? http.Client();

  Future<Map<String, String>> _authHeaders({
    required String method,
    required String path,
    required PairedLaptopRecord laptop,
    required String sessionId,
    String contentType = 'application/json',
  }) async {
    final timestamp = DateTime.now().toUtc().toIso8601String();
    final sig = await _crypto.signUtf8Base64(
      '$method|$path|$timestamp|$sessionId',
    );
    return {
      'Accept': 'application/json',
      'Content-Type': contentType,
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
        (body['detail'] is String ? body['detail'] as String : null) ??
        'Request failed (${resp.statusCode})';
    throw FileServiceException(msg);
  }

  Future<List<ApprovedRoot>> listRoots({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/files/roots';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .get(Uri.parse('http://${laptop.host}:${laptop.port}$path'), headers: headers)
        .timeout(const Duration(seconds: 10));
    final body = _decodeOrThrow(resp);
    final raw = (body['roots'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => ApprovedRoot.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<FileListResult> listDirectory({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    String relPath = '',
    String sortBy = 'name',
    bool descending = false,
  }) async {
    const path = '/api/v1/files/list';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri.parse('http://${laptop.host}:${laptop.port}$path').replace(
      queryParameters: {
        'root_id': rootId,
        'rel_path': relPath,
        'sort_by': sortBy,
        'descending': descending.toString(),
      },
    );
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 15));
    return FileListResult.fromJson(_decodeOrThrow(resp));
  }

  Future<FileMetadataResult> getMetadata({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String relPath,
  }) async {
    const path = '/api/v1/files/metadata';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri.parse('http://${laptop.host}:${laptop.port}$path').replace(
      queryParameters: {'root_id': rootId, 'rel_path': relPath},
    );
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 10));
    return FileMetadataResult.fromJson(_decodeOrThrow(resp));
  }

  Future<List<FileItem>> search({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String query,
    String relPath = '',
  }) async {
    const path = '/api/v1/files/search';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final uri = Uri.parse('http://${laptop.host}:${laptop.port}$path').replace(
      queryParameters: {
        'root_id': rootId,
        'query': query,
        'rel_path': relPath,
      },
    );
    final resp = await _client
        .get(uri, headers: headers)
        .timeout(const Duration(seconds: 20));
    final body = _decodeOrThrow(resp);
    final raw = (body['items'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => FileItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> createFolder({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String parentRelPath,
    required String folderName,
  }) async {
    const path = '/api/v1/files/folder';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode({
            'root_id': rootId,
            'parent_rel_path': parentRelPath,
            'folder_name': folderName,
          }),
        )
        .timeout(const Duration(seconds: 10));
    _decodeOrThrow(resp);
  }

  Future<void> renameItem({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String relPath,
    required String newName,
  }) async {
    const path = '/api/v1/files/rename';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode({
            'root_id': rootId,
            'rel_path': relPath,
            'new_name': newName,
          }),
        )
        .timeout(const Duration(seconds: 10));
    _decodeOrThrow(resp);
  }

  Future<void> copyOrMove({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required bool isMove,
    required String sourceRootId,
    required String sourceRelPath,
    required String destRootId,
    required String destParentRelPath,
    bool overwrite = false,
  }) async {
    final path = isMove ? '/api/v1/files/move' : '/api/v1/files/copy';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode({
            'source_root_id': sourceRootId,
            'source_rel_path': sourceRelPath,
            'dest_root_id': destRootId,
            'dest_parent_rel_path': destParentRelPath,
            'overwrite': overwrite,
          }),
        )
        .timeout(const Duration(seconds: 20));
    _decodeOrThrow(resp);
  }

  Future<void> deleteItem({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String relPath,
  }) async {
    const path = '/api/v1/files/delete';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode({
            'root_id': rootId,
            'rel_path': relPath,
            'confirm': true,
          }),
        )
        .timeout(const Duration(seconds: 15));
    _decodeOrThrow(resp);
  }

  Future<File> downloadFile({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String relPath,
    required String fileName,
    TransferCancelToken? cancelToken,
    void Function(int received, int total)? onProgress,
  }) async {
    const initPath = '/api/v1/files/download/init';
    final initHeaders = await _authHeaders(
      method: 'POST',
      path: initPath,
      laptop: laptop,
      sessionId: sessionId,
    );
    final initResp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$initPath'),
          headers: initHeaders,
          body: jsonEncode({'root_id': rootId, 'rel_path': relPath}),
        )
        .timeout(const Duration(seconds: 15));
    final initBody = _decodeOrThrow(initResp);
    final session = FileTransferSession.fromJson(
      initBody['transfer'] as Map<String, dynamic>,
    );

    final streamPath = '/api/v1/files/download/${session.transferId}';
    final streamHeaders = await _authHeaders(
      method: 'GET',
      path: streamPath,
      laptop: laptop,
      sessionId: sessionId,
    );
    final req =
        http.Request('GET', Uri.parse('http://${laptop.host}:${laptop.port}$streamPath'))
          ..headers.addAll(streamHeaders);
    final streamed = await _client.send(req);
    if (streamed.statusCode < 200 || streamed.statusCode >= 300) {
      throw FileServiceException(
          'Download failed (${streamed.statusCode})');
    }

    final docs = await getApplicationDocumentsDirectory();
    final saveDir = Directory('${docs.path}/LaptopControlDownloads');
    if (!await saveDir.exists()) {
      await saveDir.create(recursive: true);
    }
    final partFile = File('${saveDir.path}/${session.transferId}_$fileName.part');
    final outFile = File('${saveDir.path}/$fileName');
    final sink = partFile.openWrite();

    int received = 0;
    final bytesAcc = <int>[];
    try {
      await for (final chunk in streamed.stream) {
        if (cancelToken?.cancelled ?? false) {
          await sink.close();
          if (await partFile.exists()) await partFile.delete();
          await cancelTransfer(
            laptop: laptop,
            sessionId: sessionId,
            transferId: session.transferId,
          );
          throw const FileServiceException('Download cancelled');
        }
        sink.add(chunk);
        bytesAcc.addAll(chunk);
        received += chunk.length;
        onProgress?.call(received, session.totalBytes);
      }
      await sink.flush();
      await sink.close();

      if (session.sha256.isNotEmpty) {
        final hash = await Sha256().hash(bytesAcc);
        final hex = hash.bytes
            .map((b) => b.toRadixString(16).padLeft(2, '0'))
            .join();
        if (hex.toLowerCase() != session.sha256.toLowerCase()) {
          if (await partFile.exists()) await partFile.delete();
          throw const FileServiceException('Downloaded file checksum mismatch');
        }
      }

      if (await outFile.exists()) {
        await outFile.delete();
      }
      return await partFile.rename(outFile.path);
    } catch (e) {
      await sink.close();
      rethrow;
    }
  }

  Future<FileTransferSession> uploadFile({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String rootId,
    required String parentRelPath,
    required File localFile,
    required String fileName,
    bool overwrite = false,
    TransferCancelToken? cancelToken,
    void Function(int sent, int total)? onProgress,
  }) async {
    final bytes = await localFile.readAsBytes();
    final hash = await Sha256().hash(bytes);
    final shaHex =
        hash.bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();

    const initPath = '/api/v1/files/upload/init';
    final initHeaders = await _authHeaders(
      method: 'POST',
      path: initPath,
      laptop: laptop,
      sessionId: sessionId,
    );
    final initResp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$initPath'),
          headers: initHeaders,
          body: jsonEncode({
            'root_id': rootId,
            'parent_rel_path': parentRelPath,
            'file_name': fileName,
            'total_bytes': bytes.length,
            'sha256': shaHex,
            'overwrite': overwrite,
          }),
        )
        .timeout(const Duration(seconds: 15));
    final session = FileTransferSession.fromJson(
      _decodeOrThrow(initResp)['transfer'] as Map<String, dynamic>,
    );

    const chunkSize = 256 * 1024;
    int offset = 0;
    while (offset < bytes.length || (bytes.isEmpty && offset == 0)) {
      if (cancelToken?.cancelled ?? false) {
        await cancelTransfer(
          laptop: laptop,
          sessionId: sessionId,
          transferId: session.transferId,
        );
        throw const FileServiceException('Upload cancelled');
      }
      final end = (offset + chunkSize).clamp(0, bytes.length);
      final slice = bytes.sublist(offset, end);
      final chunkPath = '/api/v1/files/upload/${session.transferId}/chunk';
      final headers = await _authHeaders(
        method: 'PUT',
        path: chunkPath,
        laptop: laptop,
        sessionId: sessionId,
        contentType: 'application/octet-stream',
      );
      final resp = await _client
          .put(
            Uri.parse('http://${laptop.host}:${laptop.port}$chunkPath?offset=$offset'),
            headers: headers,
            body: slice,
          )
          .timeout(const Duration(seconds: 30));
      _decodeOrThrow(resp);
      offset = end;
      onProgress?.call(offset, bytes.length);
      if (bytes.isEmpty) break;
    }

    final completePath = '/api/v1/files/upload/${session.transferId}/complete';
    final completeHeaders = await _authHeaders(
      method: 'POST',
      path: completePath,
      laptop: laptop,
      sessionId: sessionId,
    );
    final completeResp = await _client
        .post(
          Uri.parse(
              'http://${laptop.host}:${laptop.port}$completePath?overwrite=$overwrite'),
          headers: completeHeaders,
        )
        .timeout(const Duration(seconds: 20));
    return FileTransferSession.fromJson(
      _decodeOrThrow(completeResp)['transfer'] as Map<String, dynamic>,
    );
  }

  Future<List<FileTransferSession>> listTransfers({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/files/transfers';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .get(Uri.parse('http://${laptop.host}:${laptop.port}$path'), headers: headers)
        .timeout(const Duration(seconds: 10));
    final body = _decodeOrThrow(resp);
    final raw = (body['transfers'] as List<dynamic>?) ?? const [];
    return raw
        .map((e) => FileTransferSession.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> cancelTransfer({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String transferId,
  }) async {
    final path = '/api/v1/files/transfers/$transferId/cancel';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(Uri.parse('http://${laptop.host}:${laptop.port}$path'), headers: headers)
        .timeout(const Duration(seconds: 10));
    _decodeOrThrow(resp);
  }

  // ------------------------------------------------------------------
  // System Info & Explicit Volume Controls
  // ------------------------------------------------------------------

  Future<SystemOverview> getSystemOverview({
    required PairedLaptopRecord laptop,
    required String sessionId,
  }) async {
    const path = '/api/v1/system/info';
    final headers = await _authHeaders(
      method: 'GET',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .get(Uri.parse('http://${laptop.host}:${laptop.port}$path'), headers: headers)
        .timeout(const Duration(seconds: 10));
    return SystemOverview.fromJson(_decodeOrThrow(resp));
  }

  Future<VolumeInfo> setVolume({
    required PairedLaptopRecord laptop,
    required String sessionId,
    int? volumePercent,
    int? delta,
    bool? isMuted,
  }) async {
    const path = '/api/v1/system/volume';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final payload = <String, dynamic>{};
    if (volumePercent != null) payload['volume_percent'] = volumePercent;
    if (delta != null) payload['delta'] = delta;
    if (isMuted != null) payload['is_muted'] = isMuted;
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode(payload),
        )
        .timeout(const Duration(seconds: 10));
    return VolumeInfo.fromJson(_decodeOrThrow(resp));
  }

  Future<void> sendMediaAction({
    required PairedLaptopRecord laptop,
    required String sessionId,
    required String action,
  }) async {
    const path = '/api/v1/system/media';
    final headers = await _authHeaders(
      method: 'POST',
      path: path,
      laptop: laptop,
      sessionId: sessionId,
    );
    final resp = await _client
        .post(
          Uri.parse('http://${laptop.host}:${laptop.port}$path'),
          headers: headers,
          body: jsonEncode({'action': action}),
        )
        .timeout(const Duration(seconds: 10));
    _decodeOrThrow(resp);
  }
}
