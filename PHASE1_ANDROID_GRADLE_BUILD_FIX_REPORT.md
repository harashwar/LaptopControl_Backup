# LaptopControl – Android Gradle API 33 Build Failure Fix Report

**Date:** 2026-12-23  
**Project Directory:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`  
**Flutter Application Directory:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl\android_app`  
**Environment:** Flutter `3.50.4` / Dart `3.14.4` / AGP `9.3.1` / Kotlin Gradle Plugin `2.4.20` / Gradle `9.5.0` / Java `17`  

---

## 1. Confirmed Root Cause

`bonsoir_android-5.1.6` (`C:\Users\haras\AppData\Local\Pub\Cache\hosted\pub.dev\bonsoir_android-5.1.6\android\build.gradle`) explicitly sets `compileSdkVersion 33` inside its `android { ... }` block, while transitive AndroidX dependencies in the project (such as `androidx.fragment:fragment:1.7.1`, `androidx.window:window:1.2.0`, `androidx.activity:activity:1.8.1`, `androidx.lifecycle:lifecycle-runtime:2.7.0`, `androidx.core:core:1.13.1`, and `androidx.exifinterface:exifinterface:1.4.1`) require `compileSdk` 34 or higher. As a result, `:bonsoir_android:checkDebugAarMetadata` failed with 15 AAR metadata issues reporting `:bonsoir_android is currently compiled against android-33`.

---

## 2. Why the Previous Override Failed

The previous root [build.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/build.gradle.kts) used:

```kotlin
subprojects {
    plugins.withId("com.android.library") {
        extensions.configure<com.android.build.api.dsl.LibraryExtension> {
            compileSdk = 36
        }
    }
}
```

In Gradle's evaluation lifecycle:
1. `plugins.withId("com.android.library")` executes its callback **immediately** when `apply plugin: 'com.android.library'` runs in `bonsoir_android`'s `build.gradle`.
2. Immediately afterward, `bonsoir_android`'s `android { compileSdkVersion 33 }` block is evaluated, overwriting `compileSdk = 36` back to `33`.
3. Conversely, deferring the override with `afterEvaluate` is **too late** in AGP `9.3.1` (`It is too late to set compileSdk. It has already been read to configure this project. Consider either moving this call to be during evaluation, or using the variant API.`).

---

## 3. Files Inspected

- [android/build.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/build.gradle.kts)
- [android/app/build.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/app/build.gradle.kts)
- [android/settings.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/settings.gradle.kts)
- [android/gradle.properties](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/gradle.properties)
- [.flutter-plugins-dependencies](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/.flutter-plugins-dependencies)
- `C:\Users\haras\AppData\Local\Pub\Cache\hosted\pub.dev\bonsoir_android-5.1.6\android\build.gradle`

---

## 4. Files Changed

- [android/build.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/build.gradle.kts) — Updated the `com.android.library` `subprojects` override to use `LibraryAndroidComponentsExtension.finalizeDsl`.
- [PHASE1_ANDROID_GRADLE_BUILD_FIX_REPORT.md](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/PHASE1_ANDROID_GRADLE_BUILD_FIX_REPORT.md) — Created this report.

---

## 5. Exact Technical Solution

Replaced the premature `LibraryExtension` configuration in [android/build.gradle.kts](file:///c:/Users/haras/Desktop/AI_agent/app_control/LaptopControl/android_app/android/build.gradle.kts) with AGP's `LibraryAndroidComponentsExtension.finalizeDsl` callback:

```kotlin
subprojects {
    plugins.withId("com.android.library") {
        extensions.configure<com.android.build.api.variant.LibraryAndroidComponentsExtension> {
            finalizeDsl { extension ->
                extension.compileSdk = 36
            }
        }
    }
}
```

`finalizeDsl` runs **after** each library module's `android { ... }` DSL block (including `bonsoir_android`'s `compileSdkVersion 33`) has been evaluated, and **before** AGP locks/reads `compileSdk` to configure variants and tasks. This keeps `:app`'s `compileSdk = 36`, `minSdk`, `targetSdk`, and `applicationId` unchanged, requires no edits to the global Pub cache, and preserves all Phase 1 dependencies and architecture.

---

## 6. Dependency Changes

None. `pubspec.yaml` and `pubspec.lock` were not modified; `bonsoir ^5.1.10` (`bonsoir_android 5.1.6`), `flutter_secure_storage`, and `mobile_scanner` remain intact.

---

## 7. Build Command and Complete Result

Executed in `LaptopControl/android_app`:
1. `flutter clean` — Exited with code `0`.
2. `flutter pub get` — Exited with code `0` (`Got dependencies!`).
3. `flutter build apk --debug --no-pub` — **Exited with code `0` (`74.2s`)**:
   - `Running Gradle task 'assembleDebug'...`
   - `√ Built build\app\outputs\flutter-apk\app-debug.apk`

---

## 8. APK Path and Size

- **Exists (`Test-Path ".\build\app\outputs\flutter-apk\app-debug.apk"`):** `True`
- **Full Path:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl\android_app\build\app\outputs\flutter-apk\app-debug.apk`
- **Size:** `174,737,208` bytes (`~166.64 MB`)

---

## 9. Flutter Analyze Result

Command: `flutter analyze`
- **Result:** `9 issues found. (ran in 16.6s)` — **0 errors**, **0 warnings**, `9` `info` notices (`deprecated_member_use` on `package:flutter/material.dart` across 8 `lib/` files and `test/widget_test.dart`, exit code `1`).

---

## 10. Flutter Test Result

Command: `flutter test --no-test-assets`
- **Result:** **4 passed, 0 failed** (exit code `0`):
  - `ProtocolEnvelope serializes and deserializes required fields`
  - `LaptopStatus handles missing battery gracefully`
  - `QrPairingPayload parses QR JSON string`
  - `LaptopControlApp renders unpaired dashboard view`

---

## 11. Remaining Warnings or Limitations

1. **Kotlin Gradle Plugin Deprecation Warning:** During `assembleDebug`, Flutter reported:
   `WARNING: Your app uses the following plugins that apply Kotlin Gradle Plugin (KGP): bonsoir_android, mobile_scanner` (future Flutter versions will require plugins to migrate to Built-in Kotlin).
2. **Material Import `info` Notices:** Flutter `3.50.4` deprecates `package:flutter/material.dart` in favor of `package:material_ui/material_ui.dart` (emits `info` notices only).
3. **Windows Application Control:** Default `flutter test` (with shader/asset bundling via `impellerc.exe`) remains blocked by Windows Application Control policy on this host; `flutter test --no-test-assets` is used for Dart/widget tests.

---

## 12. Recommended Next Steps

1. Install and test `build\app\outputs\flutter-apk\app-debug.apk` on the connected Android 15 (API 35) device (`adb install -r build\app\outputs\flutter-apk\app-debug.apk`) to verify mDNS discovery, QR pairing, and WebSocket communication against the Windows agent.
2. Begin Phase 2 only after physical-device Phase 1 verification passes.
