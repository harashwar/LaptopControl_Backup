import 'dart:convert';
import 'dart:typed_data';

import 'package:cryptography/cryptography.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Manages the Android device's Ed25519 identity keypair in secure storage.
class CryptoService {
  static const _privateKeyStorageKey = 'laptopcontrol_ed25519_seed_b64';
  static const _pairedLaptopStorageKey = 'laptopcontrol_paired_laptop_json';

  final Ed25519 _ed25519 = Ed25519();
  final FlutterSecureStorage _storage;

  CryptoService({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
            );

  Future<SimpleKeyPair> getOrCreateIdentityKeyPair() async {
    final existingSeed = await _storage.read(key: _privateKeyStorageKey);
    if (existingSeed != null && existingSeed.isNotEmpty) {
      final seedBytes = base64Decode(existingSeed);
      return _ed25519.newKeyPairFromSeed(seedBytes);
    }
    final keyPair = await _ed25519.newKeyPair();
    final seedBytes = await keyPair.extractPrivateKeyBytes();
    await _storage.write(
      key: _privateKeyStorageKey,
      value: base64Encode(seedBytes),
    );
    return keyPair;
  }

  Future<String> getPublicKeyBase64() async {
    final kp = await getOrCreateIdentityKeyPair();
    final pub = await kp.extractPublicKey();
    return base64Encode(pub.bytes);
  }

  Future<String> signBytesBase64(List<int> message) async {
    final kp = await getOrCreateIdentityKeyPair();
    final sig = await _ed25519.sign(Uint8List.fromList(message), keyPair: kp);
    return base64Encode(sig.bytes);
  }

  Future<String> signUtf8Base64(String message) =>
      signBytesBase64(utf8.encode(message));

  Future<void> savePairedLaptopJson(String json) =>
      _storage.write(key: _pairedLaptopStorageKey, value: json);

  Future<String?> loadPairedLaptopJson() =>
      _storage.read(key: _pairedLaptopStorageKey);

  Future<void> clearPairedLaptop() =>
      _storage.delete(key: _pairedLaptopStorageKey);
}
