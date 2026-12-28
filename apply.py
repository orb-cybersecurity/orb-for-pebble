#!/usr/bin/env python3
"""Turn a pristine checkout of Core's Pebble app (mobileapp/) into Orb for Pebble.

Usage:
    python3 apply.py                     apply the overlay and edits to mobileapp/
    python3 apply.py --reset             first restore mobileapp/ to its pinned commit, then apply
    python3 apply.py --check             verify the pin and the recorded upstream hashes only
    python3 apply.py --extra-abi x86_64  also package native code for this ABI (emulator tests);
                                         combines with --reset

Every edit asserts how many times it matched, and every replaced file is checked against the
hash of the upstream file it was written for, so an upstream change that needs a human look
fails here instead of silently building something else.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "mobileapp"
OVERLAY = ROOT / "overlay"
MARKER = APP / "orb" / ".applied"

APPLICATION_ID = "com.orbcybersecurity.orb"
APP_LABEL = "Orb"

# Upstream files the overlay replaces outright, with the sha256 of the upstream version each
# replacement was written against.
REPLACED = {
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WeatherScreen.kt":
        "13e674f5a1ae4a63a11bc629c2b0ac13b83f91a4159097dab2d76dcb95003a2f",
    "pebble/src/commonMain/kotlin/coredevices/pebble/weather/OpenWeather25Interceptor.kt":
        "c2240a3088469100b7e4e6e5996958a6301a8585a610ad5b681adfdca2f95d3a",
    "pebble/src/commonMain/kotlin/coredevices/pebble/weather/YahooWeatherInterceptor.kt":
        "b2bf0c0384aceda7de49ba05b3b75d0ce6ce02c22c0db935a64cba28f31e04b1",
    "util/src/commonMain/kotlin/coredevices/util/transcription/PlatformSpeechRecognizer.kt":
        "34e5738df81313cfe342cf74abea14241993a6c667fb4e2f20a8f6d774babae2",
    "util/src/commonMain/kotlin/coredevices/util/transcription/SpeechModelAvailability.kt":
        "eb27d582a32869f2bd415c3934ca0efef12de314d0943d55e4c46da39d4aefac",
    'pebble/src/androidMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.android.kt': '0feeaeb7072ca4bd3856a3febf3547af9a53340889666ede463497ad1fd2df87',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/web/FirmwareDownloader.kt': '6587322cb93bebe717c931502f9b3098465f51309796f2b70fb41216d00a2626',
    "util/src/androidMain/kotlin/coredevices/util/transcription/PlatformSpeechRecognizer.android.kt":
        "4b95f649c8dd2a5e2e3c6e3a19f9c05836d64315d0a75f8aa096201ff5819d36",
    "util/src/commonMain/kotlin/theme/Theme.kt":
        "5415eb2adbdd228ace4d8be86578ff50c7e7ab3468bcd041cb229a09a932e914",
    "util/src/androidMain/res/mipmap-anydpi-v26/ic_launcher.xml":
        "9c3a7e0a6515c6e1a7ae834a9ae430311ebc3241f7b2e5e7f0460aa690709a7c",
    "util/src/androidMain/res/values/ic_launcher_background.xml":
        "2b3d92d6e19240c4fc0600e8264074f8f225b309f8bddbf9f320e22c43e07fee",
    "util/src/androidMain/res/drawable/ic_notification.xml":
        "ebbaa2c938c3ec08711ad4321616ec4815993de4d59bd86edf83e5ce8acf8af2",
    # Rewritten without Core's Index 01 ring (see remove_index_ring()); the replacements also
    # carry Orb's other changes to these files.
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/PebbleService.kt":
        "23e588702e6b0a6e1598fb77bb6e13763db4d52f3c57c7bce5142fbc1e1a43cd",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/PebbleBackgroundManager.kt":
        "2a80e8e7742cd228ea693866f2a0a19b3304f7c0657758ac738343a82488a480",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportProcessor.kt":
        "67178be1d6d286a5fc3a2dff24cce042c0cab4d10b66a93ead9963c69d3ec431",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/OnboardingScreen.kt":
        "ab4ea0af03a1d2f5a6d1fbf4a07ffa4e177a63d5b20ecfd02a7cbd8d9e69872f",
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchHomeScreen.kt":
        "ed123f69f9017cb771943f3285cc9e1561a077c8d68deb9983104113fd2f7e09",
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt":
        "0be7633dab412890d7a561163579215bb7fde4693d55b59c6269b10650849ce6",
    "pebble/src/commonTest/kotlin/coredevices/pebble/ui/WatchHomeNavTabTest.kt":
        "4e443ba4a8d95781ba58cec133208c521b0d63363fc3346c80373671a3574dae",
    # Checks the sizes a watch sends before the Speex decoder sees them (see check_voice_sizes()).
    "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/voice/SpeexAudioFrameDecoder.kt":
        "87b784af236e49e64214af9577695bc6c7389d26ba7c6542c0b571b89af2fad0",
    # Rewritten without Core's cloud speech recognition and on-device engine (see
    # remove_core_speech()).
    "util/src/commonMain/kotlin/coredevices/util/transcription/HybridTranscriptionService.kt":
        "7294e5f0a3835d72c0e7746b477fa6c3d3aec2d3c25cf929c4e7cda88d955ff8",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/STTRouter.kt":
        "674549acfffccf97c791f67b47c46ba8ed4be50cddc0628efd8480d862af3d11",
    # Orb's on-phone list of store apps in place of Core's cloud locker (see remove_cloud_locker()).
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/FirestoreLocker.kt":
        "c23f89a47c3da5e07aa942979ca59bcc7b74ec92338ff48a47986fe4a933d749",
    # Orb's backup rules in place of Core's, which only excluded Firebase sign-in files (see
    # set_backup_rules()).
    "androidApp/src/main/res/xml/backup_rules.xml":
        "31731add4334f11a7fa5a4e4d6479bfd43f71c079023ddb8ea9a4f4b0a7de97e",
    "androidApp/src/main/res/xml/data_extraction_rules.xml":
        "c315d40bf10aa1ee14de35ffee01b39bc90adf68df80aebb10f7ab71e3a14783",
}

# Prebuilt binaries and files only they need, and Core's launcher artwork.
REMOVED = [
    # Only the lookup of places by Core's weather service used the phone's geocoder.
    "pebble/src/commonMain/kotlin/coredevices/pebble/weather/TimeoutPlatformGeocoder.kt",
    "pebble/src/commonTest/kotlin/coredevices/pebble/weather/TimeoutPlatformGeocoderTest.kt",
    "pebble/src/commonTest/kotlin/coredevices/pebble/weather/UsefulNameTest.kt",
    "pebble/src/commonTest/kotlin/coredevices/pebble/ui/ParseCoordinateTest.kt",
    # The original companion-app API, including its provider notifier and dictionaries.
    "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/classic",
    "cactus-native",
    "models",
    "composeApp/src/androidMain/assets/models/needle-pebble-ft-cq4.zip",
    "androidApp/src/google-services-dummy.json",
    # Core's telemetry uploads: the analytics heartbeat and Memfault diagnostics (see apply()).
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/AnalyticsIngest.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/AnalyticsHeartbeatQueue.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/MemfaultChunkQueue.kt",
    "util/src/androidMain/ic_launcher-playstore.png",
    "composeApp/src/commonMain/composeResources/drawable/pebble-logo.png",
    *(f"util/src/androidMain/res/mipmap-{d}/ic_launcher_foreground.webp"
      for d in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi")),
    # Core's Index 01 ring: its radio library is closed source and Orb has no plans to support
    # the ring. Its modules, and what only they used (see remove_index_ring()).
    "experimental",
    "libindex",
    "index-ai",
    "mcp",
    "resampler",
    # Used only to generate the removed ring's tool schemas.
    "toolschemagen",
    "toolschemaannotations",
    "androidApp/src/androidTest",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/ringonboarding",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/plugins",
    "composeApp/src/commonMain/composeResources/drawable/index01_mic.png",
    "util/src/commonMain/composeResources/drawable/ring_wireframe.png",
    "util/src/commonMain/kotlin/coredevices/EnableExperimentalDevices.kt",
    "util/src/commonMain/kotlin/coredevices/pebble/ui/IndexTabBadge.kt",
    "util/src/commonMain/kotlin/coredevices/ui/SecondaryProfileWarningDialog.kt",
    "util/src/commonMain/kotlin/coredevices/util/SecondaryProfileWarning.kt",
    "util/src/commonTest/kotlin/coredevices/util/SecondaryProfileWarningTest.kt",
    "util/src/commonTest/kotlin/coredevices/util/transcription/TranscriptionExceptionErrorTypeTest.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageClosedListener.kt",
    # Core's cloud speech recognition and its on-device engine (see remove_core_speech()).
    "cactus",
    "util/src/commonMain/kotlin/coredevices/api/WisprFlowAuth.kt",
    *(f"util/src/commonMain/kotlin/coredevices/util/transcription/{name}.kt" for name in (
        "WisprFlowTranscriptionService", "WisprFlowRESTTranscriptionService",
        "KirinkiTranscriptionService", "CactusTranscriptionService", "CactusModelPathProvider",
        "InferenceBoost")),
    "util/src/androidMain/kotlin/coredevices/util/transcription/CactusTranscriptionService.android.kt",
    "util/src/commonMain/kotlin/coredevices/util/models/ModelManager.kt",
    "util/src/commonMain/kotlin/coredevices/util/models/DownloadJobLiveness.kt",
    "util/src/androidMain/kotlin/coredevices/util/models/ModelManager.android.kt",
    "util/src/androidMain/kotlin/coredevices/util/models/ModelDownloadManager.android.kt",
    "util/src/commonMain/kotlin/coredevices/ui/ModelDownloadDialog.kt",
    "util/src/commonTest/kotlin/coredevices/util/models/DownloadJobLivenessTest.kt",
    "util/src/commonTest/kotlin/coredevices/util/transcription/LocalTimeoutTest.kt",
    "util/src/commonTest/kotlin/coredevices/util/transcription/WarmUpPolicyTest.kt",
    "util/src/commonTest/kotlin/coredevices/util/transcription/ValidateContainsSpeechTest.kt",
    "util/src/androidHostTest/kotlin/coredevices/util/transcription/MemInfoParserTest.kt",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/SttModelUpdatePrompt.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/ModelManagementScreen.kt",
    "pebble/src/commonMain/composeResources/drawable/wispr_flow_logo_black.png",
    "pebble/src/commonMain/composeResources/drawable/wispr_flow_logo_white.png",
    # Screens and dialogs that need a Core account, and Core's web pages about its own app
    # (see remove_core_account_screens()).
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/BatterySettingsScreen.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/ui/ContactDeveloperScreen.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/ContactDeveloperApi.kt",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportsListScreen.kt",
    "util/src/commonMain/kotlin/coredevices/ui/SignInButton.kt",
    "util/src/androidMain/kotlin/coredevices/ui/SignInButton.android.kt",
    "util/src/iosMain/kotlin/coredevices/ui/SignInButton.ios.kt",
    "util/src/commonMain/kotlin/AppUpdateTracker.kt",
    # Stand-ins for Core's noise-suppression library that nothing depends on.
    "krisp-stubs",
    # Core's support chat: push messages, its bug-report API and the ticket viewer
    # (see remove_core_support_chat()).
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/api",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/api",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/api",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/push",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/push",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/push",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/apiModule.kt",
    "util/src/commonMain/kotlin/CommonApiConfig.kt",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/ViewBugReportScreen.kt",
    "composeApp/src/commonTest/kotlin/coredevices/coreapp/ui/screens/ViewBugReportScreenTest.kt",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/BugReportService.kt",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/ui/screens/BugReportProcessor.android.kt",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/ui/screens/BugReportProcessor.ios.kt",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/ui/screens/BugReport.android.kt",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/ui/screens/BugReport.ios.kt",
    # Core's cloud locker's helpers: permission decisions uploaded to it, and a one-off move of
    # copies the official app once sideloaded (see remove_cloud_locker()).
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/PermissionDecisionSync.kt",
    "pebble/src/commonTest/kotlin/coredevices/pebble/account/PermissionDecisionSyncTest.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/BundledAppMigration.kt",
    # Core's account: its user record in Firestore, what synced with it, and the sign-in
    # providers, all switched off (see remove_core_account()).
    "util/src/commonMain/kotlin/coredevices/firestore",
    "util/src/commonTest/kotlin/coredevices/firestore",
    "util/src/commonMain/kotlin/coredevices/database/UserConfigDao.kt",
    "util/src/commonMain/kotlin/coredevices/util/auth",
    "util/src/commonMain/kotlin/coredevices/util/FirebaseAuth.kt",
    "composeApp/src/commonMain/kotlin/coredevices/coreapp/auth",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/auth",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/auth",
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/FirestoreKnownWatchesDao.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/FirestoreKnownWatchesSync.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/PermissionSettingsSync.kt",
    "pebble/src/commonTest/kotlin/coredevices/pebble/account/PermissionSettingsSyncTest.kt",
    # The last code that needed a Core sign-in token (see remove_firebase()).
    "util/src/commonMain/kotlin/coredevices/api/ApiClient.kt",
    "util/src/commonMain/kotlin/coredevices/api/ApiAuthException.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/plugin/HostedPluginOAuthApi.kt",
    # Core's app analytics, which had no backend in Orb (see remove_analytics()).
    "util/src/commonMain/kotlin/coredevices/analytics",
    "util/src/androidMain/kotlin/coredevices/analytics",
    "util/src/iosMain/kotlin/coredevices/analytics",
    "util/src/commonTest/kotlin/coredevices/analytics",
    "util/src/commonMain/kotlin/coredevices/util/transcription/TranscriptionAnalytics.kt",
    "util/src/commonTest/kotlin/coredevices/util/transcription/TranscriptionAnalyticsTest.kt",
    "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/LibPebbleAnalytics.kt",
    *(f"libpebble3/src/{source}/kotlin/io/rebble/libpebblecommon/connection/{name}.kt"
      for source, name in (
          ("commonMain", "ConnectionFailureHandler"),
          ("androidMain", "ConnectionFailureHandler.android"),
          ("iosMain", "ConnectionFailureHandler.ios"))),
    # Orb ships an Android app. Core's native iOS host still wires accounts, push and telemetry;
    # remove that unused host and its DI, retaining shared library platform implementations.
    "iosApp",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/IOSDelegate.kt",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/MetricKitExitReporter.kt",
    "composeApp/src/iosMain/kotlin/coredevices/coreapp/di/iosDefaultModule.kt",
    # Core's queue of background sync tasks, which nothing in Orb uses (see remove_sync_manager()).
    "util/src/commonMain/kotlin/coredevices/util/sync",
    "util/src/androidMain/kotlin/coredevices/util/sync",
    "util/src/iosMain/kotlin/coredevices/util/sync",
    "util/src/commonTest/kotlin/coredevices/util/sync",
    # Code left with nothing to call it once its features were removed
    # (see remove_dead_leftovers()).
    "util/src/commonMain/kotlin/coredevices/api/WisprFlow.kt",
    "util/src/commonMain/kotlin/coredevices/util/integrations",
    "util/src/androidMain/kotlin/coredevices/util/integrations",
    "util/src/iosMain/kotlin/coredevices/util/integrations",
    "util/src/commonMain/kotlin/coredevices/util/OAuthRedirectHandler.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/services/OAuthService.kt",
    "util/src/commonMain/kotlin/coredevices/util/queue",
    "util/src/commonTest/kotlin/coredevices/util/queue",
    "util/src/commonMain/kotlin/coredevices/util/transcription/NullTranscriptionService.kt",
    "pebble/src/commonMain/kotlin/coredevices/pebble/account/FirestoreKnownWatch.kt",
    "util/src/commonMain/kotlin/coredevices/database/UserConfig.kt",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/PermissionRequestHandler.kt",
    # The in-app web page viewer, last used for Core's help site (see remove_help_page()).
    "util/src/commonMain/kotlin/coredevices/ui/GenericWebViewScreen.kt",
    # Core's test hooks for adb, and a Bluetooth pairing logger (see remove_debug_receivers()).
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/debug",
    "composeApp/src/androidMain/kotlin/coredevices/coreapp/util/BluetoothPairingDebugLogger.kt",
    # Tables of Core's telemetry uploads and sync queue (see drop_core_telemetry_tables()).
    *(f"util/src/commonMain/kotlin/coredevices/database/{name}.kt" for name in (
        "HeartbeatEntity", "MemfaultChunkEntity", "AnalyticsHeartbeatEntity", "SyncTaskEntity")),
    # Inert permissions, phone-app updates, and speech model management.
    'util/src/iosMain/kotlin/coredevices/util/clock/NativeAlarmKitBridge.kt',
    'util/src/commonMain/kotlin/AppUpdate.kt',
    'util/src/androidMain/kotlin/AppUpdate.android.kt',
    'util/src/iosMain/kotlin/AppUpdate.ios.kt',
    'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/SpeechModelDownloadDialog.kt',
    'util/src/commonMain/kotlin/coredevices/util/models/ModelDownloadManager.kt',
    'util/src/iosMain/kotlin/coredevices/util/models/ModelDownloadManager.ios.kt',
    'util/src/commonTest/kotlin/coredevices/util/transcription/PlatformModelStateTest.kt',
    'util/src/commonTest/kotlin/coredevices/util/transcription/SpeechModelPromptTest.kt',
    'pebble/src/androidMain/kotlin/coredevices/pebble/services/CactusTranscription.android.kt',
    'pebble/src/iosMain/kotlin/coredevices/pebble/services/CactusTranscription.ios.kt',
    # Cloud developer transport and hosted plugin sign-ins.
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/devconnection/DevConnectionCloudpebbleProxy.kt',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/PluginOAuthApi.kt',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/PluginOAuthJsBridge.kt',
    # Android already forwards the real phone notifications.
    'util/src/commonMain/kotlin/coredevices/util/WatchNotifications.kt',
    'util/src/iosMain/kotlin/coredevices/util/IosWatchNotifier.kt',
    # Unreferenced providers, platform helpers, resources, and their obsolete tests.
    'pebble/src/commonMain/kotlin/coredevices/pebble/services/NullTranscriptionProvider.kt',
    'util/src/iosMain/kotlin/coredevices/util/transcription/CactusTranscriptionService.ios.kt',
    'util/src/commonMain/kotlin/coredevices/ui/PebbleWebview.kt',
    'util/src/androidMain/kotlin/coredevices/ui/PebbleWebview.android.kt',
    'util/src/iosMain/kotlin/coredevices/ui/PebbleWebview.ios.kt',
    'util/src/commonMain/kotlin/coredevices/util/PlatformBondingListener.kt',
    'util/src/androidMain/kotlin/coredevices/util/PlatformBondingListener.android.kt',
    'util/src/iosMain/kotlin/coredevices/util/PlatformBondingListener.ios.kt',
    'util/src/commonMain/kotlin/coredevices/util/flow/StateFlowExt.kt',
    'util/src/commonMain/kotlin/coredevices/util/flow/FlowExt.kt',
    'util/src/commonTest/kotlin/coredevices/util/flow/FlowExtTest.kt',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/services/AppLogService.kt',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/util/LazyLock.kt',
    'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/util/SerializationUtil.kt',
    'pebble/src/commonMain/kotlin/coredevices/pebble/services/Memfault.kt',
    'util/src/commonMain/kotlin/CoreIcons.kt',
    'util/src/commonMain/composeResources/drawable/core.xml',
    'util/src/commonMain/composeResources/drawable/notes.xml',
    'util/src/commonMain/composeResources/drawable/assistant.xml',
    'util/src/commonMain/composeResources/drawable/waveform.xml',
    'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/health/HealthParsingTest.kt',
    'pebble/src/commonTest/kotlin/coredevices/pebble/services/MemfaultTest.kt',
]

# Catalog accessors of dependencies and plugins that must not be referenced at all.
DROPPED_ACCESSORS = (
    r"libs\.(?:firebase\.bom|firebase\.crashlytics(?:\.ndk)?|gms\.(?:auth|location)|identity\.google"
    r"|play\.update(?:\.ktx)?|crashkios|mixpanel\.android|kmpnotifier"
    r"|firebase\.(?:auth|firestore|storage|common\.internal)"
    r"|plugins\.googleServices|plugins\.firebaseCrashlytics)\b"
)


# Settings Orb removes (by the string resource of their title): they need a Core account, Google
# services, the removed on-device speech engine, or Core's telemetry backends. Each must still
# exist upstream, so a rename fails the apply instead of the setting coming back.
REMOVED_SETTINGS = (
    "settings_app_update_available",
    "settings_view_bug_reports",
    "settings_open_google_fit",
    "settings_manage_offline_models",
    "settings_cloud_recognition_provider",
    "settings_send_app_crashes",
    "settings_send_watch_analytics",
    "settings_send_app_analytics",
    "settings_sign_in_pebble",
    "settings_sign_out_pebble",
)


class ApplyError(Exception):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_version() -> tuple[str, int]:
    props = dict(
        line.split("=", 1)
        for line in (ROOT / "version.properties").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    name, code = props["versionName"], int(props["versionCode"])
    match = re.fullmatch(r"(\d+(?:\.\d+){0,3})-orb(\d)", name)
    if not match:
        raise ApplyError(f"versionName {name!r} is not <upstream tag>-orb<0-9>")
    parts = [int(p) for p in match.group(1).split(".")]
    upstream_code = sum(scale * part for scale, part in zip((10_000_000, 100_000, 1_000, 1), parts))
    expected = upstream_code * 10 + int(match.group(2))
    if code != expected:
        raise ApplyError(f"versionCode {code} does not match {name!r} (expected {expected})")
    return name, code


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(APP), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def check_pin(version_name: str) -> None:
    """The pinned upstream commit must be the tag the version is named after."""
    if not (APP / ".git").exists():
        return
    tag = version_name.split("-orb")[0]
    try:
        head, tagged = git("rev-parse", "HEAD"), git("rev-parse", f"{tag}^{{commit}}")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return
    if head != tagged:
        raise ApplyError(f"mobileapp is at {head[:9]}, but version.properties names tag {tag} ({tagged[:9]})")


def check_replaced() -> None:
    stale = [
        path for path, digest in REPLACED.items()
        if not (APP / path).is_file() or sha256(APP / path) != digest
    ]
    if stale:
        raise ApplyError(
            "upstream changed files the overlay replaces; review each, update the overlay copy "
            "and its hash in REPLACED:\n  " + "\n  ".join(stale)
        )
    missing = [path for path in REPLACED if not (OVERLAY / path).is_file()]
    if missing:
        raise ApplyError("overlay is missing replacements for:\n  " + "\n  ".join(missing))


def edit(path: str, pattern: str, replacement: str, expect: int | tuple[int, ...] = 1) -> None:
    """Regex substitution in one file that must match exactly `expect` times.

    `expect` may list several acceptable counts, for text that F-Droid's build tooling has
    sometimes already removed by the time this runs.
    """
    allowed = (expect,) if isinstance(expect, int) else expect
    file = APP / path
    text, count = re.subn(pattern, replacement, file.read_text(), flags=re.MULTILINE)
    if count not in allowed:
        raise ApplyError(f"{path}: expected {allowed} match(es) of {pattern!r}, found {count}")
    file.write_text(text)


def delete_lines(paths: list[Path], pattern: str, at_least: int = 1) -> None:
    """Delete every whole line matching `pattern` across files; at least `at_least` in total."""
    regex = re.compile(pattern)
    total = 0
    for file in paths:
        lines = file.read_text().splitlines(keepends=True)
        kept = [line for line in lines if not regex.search(line)]
        if len(kept) != len(lines):
            total += len(lines) - len(kept)
            file.write_text("".join(kept))
    if total < at_least:
        raise ApplyError(f"expected at least {at_least} line(s) matching {pattern!r}, found {total}")


def gradle_files() -> list[Path]:
    return sorted(
        p for p in APP.rglob("*.gradle.kts")
        if "build" not in p.relative_to(APP).parts[:-1] and p.relative_to(APP).parts[0] != "orb"
    )


def remove_index_ring(settings_screen: str) -> None:
    """Remove Core's Index 01 ring.

    The ring's radio library is closed source, and Orb has no plans to support the ring. Its
    modules (experimental, libindex, index-ai, mcp, resampler) are in REMOVED; this
    unhooks everything that reached into them. Files changed too much to edit are replaced
    (REPLACED); the rest are edited here.
    """
    # Build wiring.
    edit("settings.gradle.kts", r'^include\(":(mcp|index-ai|resampler|libindex|experimental)"\)\n', "", expect=5)
    edit("composeApp/build.gradle.kts",
         r'^[ \t]*(implementation|api)\(project\(":(experimental|libindex|index-ai|mcp)"\)\)\n', "", expect=4)
    edit("composeApp/build.gradle.kts", r"^[ \t]*implementation\(libs\.coredevices\.haversine\)\n", "")
    edit("util/build.gradle.kts", r'^[ \t]*(implementation|api)\(project\(":(libindex|index-ai)"\)\)\n', "", expect=2)
    edit("pebble/build.gradle.kts", r'^[ \t]*implementation\(project\(":libindex"\)\)\n', "")
    edit("androidApp/build.gradle.kts",
         r'^[ \t]*androidTestImplementation\(project\(":(experimental|libindex|index-ai|mcp)"\)\)\n', "", expect=4)
    edit("gradle/libs.versions.toml", r"^coredevices-haversine = .*\n", "", expect=2)

    # util: the ring's config, routes and companion-device calls.
    core_config = "util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt"
    edit(core_config, r'listOf\("WatchFaces", "Index", "Watches"\)', 'listOf("WatchFaces", "Watches")')
    edit("util/src/commonTest/kotlin/coredevices/util/CoreConfigTest.kt",
         r'"WatchFaces", "Index", "Watches",', '"WatchFaces", "Watches",', expect=2)
    edit(core_config, r"^[ \t]*val (enableIndex|indexPermissionsConfirmed): Boolean = false,\n", "", expect=2)
    edit(core_config, r"^    val showIndexBatteryLife: Boolean = true,\n", "")
    edit(core_config,
         r"^[ \t]*/\*\* Stops the ring scan/sync loop.*\*/\n[ \t]*val disableRingBluetoothSync: Boolean = false,\n", "")
    edit("util/src/commonMain/kotlin/CommonRoutes.kt",
         r"^[ \t]*@Serializable\n[ \t]*data object RingOnboardingRoute : CoreRoute\n\n", "")
    edit("util/src/commonMain/kotlin/CommonRoutes.kt", r"^[ \t]*val recordingPath: String\? = null,\n", "")
    bug_button = "util/src/commonMain/kotlin/BugReportButton.kt"
    edit(bug_button, r"^[ \t]*recordingPath: String\? = null,\n", "")
    edit(bug_button, r"^[ \t]*recordingPath = recordingPath,\n", "")
    transcription_exception = "util/src/commonMain/kotlin/coredevices/util/transcription/TranscriptionException.kt"
    edit(transcription_exception, r"^import coredevices\.indexai\.data\.entity\.RecordingEntryErrorType\n\n", "")
    edit(transcription_exception,
         r"^[ \t]*/\*\* How this failure is persisted on the recording entry\. \*/\n[ \t]*abstract val errorType: RecordingEntryErrorType\n\n", "")
    # Each subclass then has an empty body.
    edit(transcription_exception,
         r" \{\n[ \t]*override val errorType = RecordingEntryErrorType\.[a-z_]+\n[ \t]*\}\n", "\n", expect=7)
    companion = "util/src/commonMain/kotlin/coredevices/util/CompanionDevice.kt"
    edit(companion, r"^import coredevices\.libindex\.device\.IndexIdentifier\n", "")
    edit(companion, r"^[ \t]*(suspend )?fun [a-zA-Z]+\(identifier: IndexIdentifier[^\n]*\n", "", expect=4)
    ios_companion = "util/src/iosMain/kotlin/coredevices/util/IosCompanionDevice.kt"
    edit(ios_companion, r"^import coredevices\.libindex\.device\.IndexIdentifier\n", "")
    remove_kotlin_block(ios_companion,
                        r"^    override suspend fun registerDevice\(\n        identifier: IndexIdentifier,\n"
                        r"        uiContext: PlatformUiContext,\n        useClassicAssociation: Boolean\n    \) \{")
    remove_kotlin_block(ios_companion,
                        r"^    override fun (?:hasApprovedDevice|canRemoveBond|removeBond)\(identifier: IndexIdentifier\): Boolean \{", expect=3)
    android_companion = "util/src/androidMain/kotlin/coredevices/util/AndroidCompanionDevice.kt"
    edit(android_companion, r"^import coredevices\.libindex\.device\.IndexIdentifier\n", "")
    edit(android_companion, r"^import android\.companion\.BluetoothDeviceFilter\n", "")
    edit(android_companion, r"^import android\.annotation\.SuppressLint\n", "")
    edit(android_companion,
         r"^    override suspend fun registerDevice\(\n[ \t]*identifier: IndexIdentifier,\n(?:.*\n)*?    \}\n\n", "")
    edit(android_companion,
         r"^    override fun hasApprovedDevice\(identifier: IndexIdentifier\): Boolean \{\n(?:.*\n)*?    \}\n\n", "")
    edit(android_companion,
         r"^    private fun bondRemovableAssociation\(identifier: IndexIdentifier\)(?:.*\n)*?"
         r"            false\n        \}\n    \}\n\n", "")
    edit(android_companion, r",\n[ \t]*useClassicAssociation: Boolean = false\n", "\n")
    edit(android_companion,
         r"^([ \t]*)val filter = if \(useClassicAssociation\) \{\n(?:.*\n)*?[ \t]*\} else \{\n"
         r"([ \t]*)BluetoothLeDeviceFilter\.Builder\(\)\n"
         r"[ \t]*\.setScanFilter\(ScanFilter\.Builder\(\)\.setDeviceAddress\(macAddress\)\.build\(\)\)\n"
         r"[ \t]*\.build\(\)\n[ \t]*\}\n",
         r"\1val filter = BluetoothLeDeviceFilter.Builder()" "\n"
         r"\1    .setScanFilter(ScanFilter.Builder().setDeviceAddress(macAddress).build())" "\n"
         r"\1    .build()" "\n")

    # composeApp: startup, DI, navigation and the bug report.
    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import coredevices\.ring\.RingDelegate\n", "")
    edit(android_module, r"^import coredevices\.util\.CoreConfigFlow\n", "")
    edit(android_module, r"^import kotlinx\.coroutines\.flow\.(combine|map)\n", "", expect=2)
    edit(android_module,
         r"^    single \{\n        val pebbleDelegate = get<PebbleAndroidDelegate>\(\)\n(?:.*\n)*?        \)\n    \}\n",
         "    single { RequiredPermissions(get<PebbleAndroidDelegate>().requiredPermissions) }\n")
    main_application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    edit(main_application, r"^import coredevices\.(ExperimentalDevices|experimentalModule)\n", "", expect=2)
    edit(main_application, r"^[ \t]*private val experimentalDevices: ExperimentalDevices by inject\(\)\n", "")
    edit(main_application, r"^[ \t]*experimentalModule,\n", "")
    edit(main_application, r"^[ \t]*experimentalDevices\.appInit\(\)\n", "")
    main_activity = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt"
    edit(main_activity, r"^import coredevices\.ExperimentalDevices\n", "")
    edit(main_activity, r"^[ \t]*private val experimentalDevices: ExperimentalDevices by inject\(\)\n", "")
    edit(main_activity, r"^[ \t]*experimentalDevices\.handleDeepLink\(it\)\n", "")
    app_delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(app_delegate, r"^import coredevices\.ExperimentalDevices\n", "")
    edit(app_delegate, r"^[ \t]*private val experimentalDevices: ExperimentalDevices,\n", "")
    edit(app_delegate, r"^import kotlinx\.coroutines\.withContext\n", "")
    edit(app_delegate,
         r"^([ \t]*)weatherFetcher\.init\(\)\n[ \t]*withContext\(Dispatchers\.Main\) \{\n"
         r"[ \t]*experimentalDevices\.init\(\)\n[ \t]*\}\n",
         r"\1weatherFetcher.init()" "\n")
    edit(app_delegate,
         r"^[ \t]*// Use the background runtime window even if the sync intervals below haven't elapsed\n"
         r"[ \t]*experimentalDevices\.onBackgroundSync\(\)\n", "")
    logging = "composeApp/src/commonMain/kotlin/coredevices/coreapp/util/logging.kt"
    edit(logging, r"^import coredevices\.ExperimentalDevices\n", "")
    edit(logging,
         r"^suspend fun generateDeviceSummary\(experimentalDevices: ExperimentalDevices\): String \{\n(?:.*\n)*?\}\n\n",
         "")
    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module,
         r"^import coredevices\.(EnableExperimentalDevices|coreapp\.plugins\.AppstorePluginStore"
         r"|pebble\.config\.ConfigPageClosedListener|ring\.agent\.integrations\.providers\.DefaultDestinationPrompter"
         r"|ring\.agent\.pebble_plugin\.PluginStore|util\.SecondaryProfileWarning)\n", "", expect=6)
    edit(util_module, r"^[ \t]*singleOf\(::EnableExperimentalDevices\)\n", "")
    edit(util_module, r"^[ \t]*single \{ SecondaryProfileWarning\(.*\n", "")
    edit(util_module, r"^[ \t]*singleOf\(::AppstorePluginStore\) bind PluginStore::class\n", "")
    edit(util_module, r"^[ \t]*single \{ ConfigPageClosedListener\(.*\n", "")
    edit("composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/App.kt",
         r"^import coredevices\.ring\.ui\.screens\.settings\.DefaultDestinationPromptHost\n", "")
    edit("composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/App.kt",
         r"^[ \t]*DefaultDestinationPromptHost\(\)\n", "")
    nav_host = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt"
    edit(nav_host,
         r"^import coredevices\.(ring\.ui\.navigation\.RingRoute|coreapp\.ui\.screens\.ringonboarding\.RingOnboardingScreen"
         r"|ring\.ui\.navigation\.addRingRoutes|ring\.ui\.screens\.IndexScreen|ring\.ui\.theme\.IndexThemeHost)\n",
         "", expect=5)
    edit(nav_host,
         r"^    NavHost\(navController, startDestination = startDestination\) \{\n"
         r"        addRingRoutes\(coreNav\)\n"
         r"        addPebbleRoutes\(\n(?:.*\n)*?        \)\n",
         "    NavHost(navController, startDestination = startDestination) {\n"
         "        addPebbleRoutes(coreNav)\n")
    edit(nav_host,
         r"^[ \t]*composable<CommonRoutes\.RingOnboardingRoute> \{\n[ \t]*IndexThemeHost \{\n"
         r"[ \t]*RingOnboardingScreen\(\n[ \t]*coreNav = coreNav,\n[ \t]*\)\n[ \t]*\}\n[ \t]*\}\n", "")
    edit(nav_host, r"^[ \t]*recordingPath = route\.recordingPath,\n", "")
    deep_links = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandler.kt"
    edit(deep_links, r"^import coredevices\.ring\.ui\.navigation\.RingRoutes\n", "")
    edit(deep_links, r"^[ \t]*RingRoutes\.[A-Z_]+_DEEP_LINK_PATH -> .*\n", "", expect=4)
    edit(deep_links, r"RingRoutes\.OBJECT_DEEP_LINK_HOST", '"deep-link"')
    edit(deep_links, r"^[ \t]*private const val ID_PARAM = RingRoutes\.OBJECT_DEEP_LINK_ID_PARAM\n", "")
    edit(deep_links, r"^[ \t]*val id = uri\.getQueryParameter\(ID_PARAM\).*\n", "")
    bug_report = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt"
    edit(bug_report, r"^expect fun getExperimentalDebugInfoDirectory\(\): String\n", "")
    edit(bug_report, r"^import androidx\.compose\.material3\.FilterChip\n", "")
    edit(bug_report, r"^import coredevices\.util\.CoreConfigFlow\n", "")
    edit(bug_report, r"^[ \t]*recordingPath: String\?,\n", "")
    edit(bug_report,
         r"^([ \t]*)// Default to an Index bug report when there are no watches stored in libpebble\.\n",
         r"\1// Watch logs and screenshots only apply when a watch is stored.\n")
    edit(bug_report, r"^[ \t]*val coreConfigFlow: CoreConfigFlow = koinInject\(\)\n[ \t]*val coreConfig by coreConfigFlow\.flow\.collectAsState\(\)\n", "")
    edit(bug_report, r"^[ \t]*val \((sendRecording, setSendRecording|sendRecentRecordings, setSendRecentRecordings)\) = remember \{ .*\n", "", expect=2)
    edit(bug_report, r"^[ \t]*(sendRecording = sendRecording|sendRecentRecordings = .*|expOutputPath = recordingPath|includeExperimentalDebugInfo = !isWatch),\n", "", expect=4)
    edit(bug_report,
         r"^[ \t]*if \(coreConfig\.enableIndex\) \{\n[ \t]*Text\(stringResource\(Res\.string\.bug_report_type_label\).*\n(?:.*\n)*?"
         r"[ \t]*label = \{ Text\(stringResource\(Res\.string\.bug_report_type_watch\)\) \}\n[ \t]*\)\n[ \t]*\}\n[ \t]*\}\n", "")
    edit(bug_report,
         r"^[ \t]*if \(recordingPath != null\) \{\n(?:.*\n)*?[ \t]*stringResource\(Res\.string\.bug_report_include_recording\),\n(?:.*\n)*?[ \t]*\}\n[ \t]*\}\n", "")
    edit(bug_report,
         r"^[ \t]*if \(coreConfig\.enableIndex && !isWatch\) \{\n(?:.*\n)*?[ \t]*stringResource\(Res\.string\.bug_report_include_recent_recordings\),\n(?:.*\n)*?[ \t]*\}\n[ \t]*\}\n", "")

    # pebble: the Index tab and routes, deep links, the locker's ring default, previews.
    routes = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PebbleRoutes.kt"
    edit(routes,
         r"^[ \t]*indexScreen: @Composable \(TopBarParams, NavBarNav, CoreNav\) -> Unit,\n"
         r"[ \t]*/\*\* A CoreNav scoped to the inner controller so RingRoute navigations\n"
         r"[ \t]*\*  stay inside the bottom-nav chrome\. Forwarded to \[indexScreen\]\. \*/\n"
         r"[ \t]*scopedCoreNav: CoreNav,\n", "")
    edit(routes,
         r"^[ \t]*composableWithAnimations<PebbleNavBarRoutes\.IndexRoute>\(viewModel\) \{\n"
         r"[ \t]*screen\(it\) \{ topBarParams ->\n"
         r"[ \t]*indexScreen\(topBarParams, nav, scopedCoreNav\)\n[ \t]*\}\n[ \t]*\}\n", "")
    edit(routes, r"^[ \t]*@Serializable\n[ \t]*data object IndexRoute : NavBarRoute\n\n", "")
    edit(routes,
         r"^    coreNav: CoreNav,\n    indexScreen: @Composable \(TopBarParams, NavBarNav, CoreNav\) -> Unit,\n"
         r"(?:[ \t]*(?:/\*\*|\*).*\n|[ \t]*(?:addExperimentalRoutes|isInnerScopedRoute): .*\n)+\) \{\n",
         "    coreNav: CoreNav,\n) {\n")
    edit(routes,
         r"WatchHomeScreen\(coreNav, indexScreen, addExperimentalRoutes, isInnerScopedRoute\)",
         "WatchHomeScreen(coreNav)")
    deep_link = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt"
    edit(deep_link, r"^import coredevices\.libindex\.device\.(IndexPlatformBluetoothAssociations|REQUEST_URI_HOST)\n",
         "", expect=2)
    edit(deep_link,
         r"^    /\*\*\n     \* Set when the user taps the \"Index 01 background access limited\" notification\.(?:.*\n)*?"
         r"    val requestIndexCompanion: StateFlow<Boolean>\n", "")
    edit(deep_link, r"^[ \t]*fun consumeRequestIndexCompanion\(\)\n\n?", "")
    edit(deep_link,
         r"^[ \t]*private val _requestIndexCompanion = MutableStateFlow\(false\)\n"
         r"[ \t]*override val requestIndexCompanion: StateFlow<Boolean> = .*\n", "")
    edit(deep_link,
         r"^    override fun consumeRequestIndexCompanion\(\) \{\n        _requestIndexCompanion\.value = false\n    \}\n\n", "")
    edit(deep_link, r"^[ \t]*NAVBAR_URL -> handleNavbar\(uri\.path\)\n", "")
    edit(deep_link, r"^[ \t]*REGISTER_INDEX_COMPANION_HOST -> handleRegisterIndexCompanion\(\)\n", "")
    edit(deep_link,
         r"^    // Show the Watches tab and ask it to \(re-\)register the paired ring as a companion device\.\n"
         r"    private fun handleRegisterIndexCompanion\(\): Boolean \{\n(?:.*\n)*?    \}\n\n", "")
    edit(deep_link, r"^    private fun handleNavbar\(path: String\?\): Boolean \{\n(?:.*\n)*?    \}\n\n", "")
    edit(deep_link, r'^[ \t]*private const val NAVBAR_URL: String = "navbar"\n', "")
    edit(deep_link, r"^[ \t]*private val REGISTER_INDEX_COMPANION_HOST = .*\n", "")
    edit(deep_link, r"^[ \t]*val NOTIFICATION_INTENT_URI_REGISTER_INDEX_COMPANION = .*\n", "")
    locker = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt"
    edit(locker, r"^import coredevices\.libindex\.(LibIndex|device\.KnownIndexDevice)\n", "", expect=2)
    # Core opened the locker on plugins for people with a ring and no watch.
    edit(locker,
         r"^[ \t]*val rings by koinInject<LibIndex>\(\)\.rings\.collectAsState\(\)\n"
         r"[ \t]*val watches = rememberWatches\(\) \?: return@Box\n"
         r"[ \t]*val defaultType = if \(\n(?:.*\n)*?[ \t]*\) AppType\.Plugin else AppType\.Watchface\n"
         r"[ \t]*LaunchedEffect\(defaultType\) \{\n(?:.*\n)*?        \}\n", "")
    edit(locker, r"^([ \t]*)var defaultType = AppType\.Watchface\n", r"\1val defaultType = AppType.Watchface\n")
    intro = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PermissionsIntro.kt"
    edit(intro, r"^import coredevices\.(util\.CoreConfigHolder|pebble\.rememberWatches)\n", "", expect=2)
    edit(intro, r"^import org\.koin\.compose\.koinInject\n", "")
    edit(intro,
         r"^[ \t]*val hasWatch = .*\n[ \t]*val indexEnabled = .*\n[ \t]*val body = when \{\n(?:.*\n)*?"
         r"[ \t]*else -> (Res\.string\.permissions_intro_body_watch)\n[ \t]*\}\n",
         r"    val body = \1" "\n")
    unwrap_kotlin_block(intro, "        if (hasWatch) {\n")
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt",
         r"^import coredevices\.pebble\.config\.ConfigPageClosedListener\n", "")
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt",
         r"^[ \t]*val closedListener: ConfigPageClosedListener = koinInject\(\)\n", "")
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt",
         r"^[ \t]*runCatching \{ Uuid\.parse\(uuid\) \}\.getOrNull\(\)\?\.let\(closedListener::onConfigPageClosed\)\n", "")
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt",
         r"^([ \t]*)// Opened from outside the locker \(a plugin picked as an Index destination\), nothing is cached\.\n",
         r"\1// Opened from outside the locker, nothing is cached.\n")
    watches_android = "pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchesScreen.android.kt"
    edit(watches_android,
         r"^import (androidx\.compose\.material\.icons\.Icons|androidx\.compose\.material\.icons\.outlined\.Delete"
         r"|androidx\.compose\.material3\.(DropdownMenuItem|Icon|Text)|androidx\.compose\.runtime\.(Composable|remember)"
         r"|androidx\.compose\.ui\.platform\.LocalContext|coredevices\.libindex\.device\.KnownIndexDevice"
         r"|coredevices\.util\.CompanionDevice|org\.koin\.compose\.koinInject)\n", "", expect=11)
    edit(watches_android, r"\n@Composable\nactual fun RemovePairingMenuItem\(\n(?:.*\n)*?\}\n", "")
    watches_ios = "pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchesScreen.ios.kt"
    remove_kotlin_block(watches_ios, r"^@Composable\nactual fun RemovePairingMenuItem\(")
    edit(watches_ios,
         r"^import (androidx\.compose\.material\.icons\.(Icons|outlined\.Delete)"
         r"|androidx\.compose\.material3\.(DropdownMenuItem|Icon|Text)|androidx\.compose\.runtime\.Composable"
         r"|coredevices\.libindex\.device\.KnownIndexDevice)\n", "", expect=7)
    preview = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt"
    edit(preview, r"^import coredevices\.libindex\..*\n", "", expect=3)
    edit(preview, r"^import coredevices\.util\.SecondaryProfileWarning\n", "")
    edit(preview, r"^[ \t]*single \{ SecondaryProfileWarning\(.*\n", "")
    edit(preview, r"^    single<LibIndex> \{\n        object : LibIndex \{\n(?:.*\n)*?        \}\n    \}\n", "")
    edit(preview, r"^[ \t]*override val requestIndexCompanion: StateFlow<Boolean> = .*\n", "")
    edit(preview, r"^[ \t]*override fun consumeRequestIndexCompanion\(\) \{\}\n", "")
    edit(preview,
         r"^        override suspend fun registerDevice\(\n            identifier: IndexIdentifier,\n(?:.*\n)*?        \}\n\n", "")
    edit(preview,
         r"^        override fun (hasApprovedDevice|canRemoveBond|removeBond)\(identifier: IndexIdentifier\): Boolean \{\n"
         r"[ \t]*return (true|false)\n        \}\n\n", "", expect=3)
    edit(settings_screen, r"^import coredevices\.EnableExperimentalDevices\n", "")
    edit(settings_screen,
         r"^[ \t]*val enableExperimentalDevices: EnableExperimentalDevices = koinInject\(\)\n"
         r"[ \t]*val experimentalDevices by enableExperimentalDevices\.enabled\.collectAsState\(\)\n", "")
    edit(settings_screen, r"^[ \t]*experimentalDevices,\n", "")
    edit(settings_screen, r'keywords = "tabs navigation health notifications devices apps index"',
         'keywords = "tabs navigation health notifications devices apps"')
    remove_setting(settings_screen, "settings_enable_index_feed")
    edit(settings_screen,
         r'^[ \t]*navBarNav\?\.let \{basicSettingsActionItem\(\n[ \t]*title = SettingsText\("Show Ring Onboarding"\),\n(?:.*\n)*?[ \t]*\) \},\n', "")

    # The ring's Notion sign-in callback (voiceapp://) and its label.
    edit("androidApp/src/main/AndroidManifest.xml",
         r'^[ \t]*<intent-filter android:label="@string/intent_filter_notion_login">\n'
         r'(?:(?!</intent-filter>).*\n)*?[ \t]*<data android:scheme="voiceapp" />\n[ \t]*</intent-filter>\n', "")
    edit("androidApp/src/main/res/values/strings.xml",
         r'^[ \t]*<string name="intent_filter_notion_login">Notion Linking</string>\n', "")
    for file in sorted(APP.glob("androidApp/src/main/res/values-*/strings.xml")):
        edit(str(file.relative_to(APP)), r'^[ \t]*<string name="intent_filter_notion_login">.*</string>\n', "")
        if "<string" not in file.read_text():
            shutil.rmtree(file.parent)

    # These permissions belonged only to removed ring features.

    android_permission_requester = 'util/src/androidMain/kotlin/coredevices/util/AndroidPermissionRequester.kt'
    ios_permission_requester = 'util/src/iosMain/kotlin/coredevices/util/IosPermissionRequester.kt'

    edit('util/src/commonMain/kotlin/coredevices/util/Permission.kt',
         r"^    (?:SetAlarms|BatteryOptimization|Beeper|Reminders|AlarmKit),\n", '', expect=5)
    edit('util/src/commonMain/kotlin/coredevices/util/PermissionRequester.kt',
         r"^    Permission\.(?:SetAlarms|BatteryOptimization|Beeper|Reminders|AlarmKit) -> .*\n", '', expect=10)
    edit(android_permission_requester,
         r"^            Permission\.(?:SetAlarms|BatteryOptimization) -> .*\n", '', expect=4)
    edit(android_permission_requester,
         r"^    Permission\.(?:SetAlarms|BatteryOptimization|Reminders|AlarmKit) -> .*\n", '', expect=4)
    edit(android_permission_requester, r"^    Permission\.Beeper -> listOf\(\n(?:.*\n){2}    \)\n", '')

    remove_kotlin_block(android_permission_requester, r"^    private (?:suspend )?fun hasAlarmPermission\(")
    remove_kotlin_block(android_permission_requester, r"^    private (?:suspend )?fun requestAlarmPermission\(")

    remove_kotlin_block(android_permission_requester,
                    r"^    private (?:suspend )?fun batteryOptimizationsAreDisabled\(")
    remove_kotlin_block(android_permission_requester,
                    r"^    private (?:suspend )?fun requestBatteryOptimizationDisable\(")
    edit(android_permission_requester,
         r"^import (?:android\.app\.AlarmManager|android\.os\.PowerManager|androidx\.core\.content\.getSystemService|androidx\.core\.net\.toUri)\n", '', expect=4)
    edit(ios_permission_requester,
         r"^        (?:    )?Permission\.(?:SetAlarms|BatteryOptimization|Beeper|Reminders|AlarmKit) -> .*\n", '', expect=10)
    replace_literal(ios_permission_requester, 'import coredevices.util.clock.NativeAlarmKitBridge\n', '')

    replace_literal(ios_permission_requester, '    private var remindersGrantedThisSession = false\n', '')
    edit(ios_permission_requester,
         r"^    private fun hasRemindersPermission\(\): Boolean = remindersGrantedThisSession \|\|\n(?:.*\n){3}", '')
    remove_kotlin_block(ios_permission_requester, r"^    private (?:suspend )?fun requestRemindersPermission\(")

    remove_kotlin_block(ios_permission_requester, r"^    private (?:suspend )?fun hasAlarmKitPermission\(")
    remove_kotlin_block(ios_permission_requester, r"^    private (?:suspend )?fun requestAlarmKitPermission\(")


def kotlin_bracket_pairs(text: str) -> dict[int, int]:
    """Map each "(" / "{" / "[" offset in Kotlin source to the offset of its closing bracket.

    Skips comments, string and raw-string literals (including ${...} templates) and char
    literals, so brackets inside setting descriptions don't count.
    """
    pairs: dict[int, int] = {}
    stack: list[int] = []
    closers = {")": "(", "}": "{", "]": "["}
    # Each frame: "code", a string kind, or "template:<offset of its ${ brace>".
    modes: list[str] = ["code"]
    i, n = 0, len(text)
    while i < n:
        mode, c = modes[-1], text[i]
        if mode in ('"', '"""'):
            if mode == '"' and c == "\\":
                i += 2
                continue
            if text.startswith(mode, i) and not (mode == '"""' and text.startswith('""""', i)):
                modes.pop()
                i += len(mode)
                continue
            if text.startswith("${", i):
                stack.append(i + 1)
                modes.append(f"template:{i + 1}")
                i += 2
                continue
            i += 1
            continue
        if text.startswith("//", i):
            i = text.find("\n", i)
            i = n if i < 0 else i
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise ApplyError("unterminated block comment")
            i = end + 2
            continue
        if text.startswith('"""', i):
            modes.append('"""')
            i += 3
            continue
        if c == '"':
            modes.append('"')
            i += 1
            continue
        if c == "'":
            end = i + 1
            while end < n and text[end] != "'":
                end += 2 if text[end] == "\\" else 1
            i = end + 1
            continue
        if c in "({[":
            stack.append(i)
        elif c in closers:
            if not stack or text[stack[-1]] != closers[c]:
                raise ApplyError(f"unbalanced {c!r} at offset {i}")
            opener = stack.pop()
            pairs[opener] = i
            if mode == f"template:{opener}":
                modes.pop()
        i += 1
    if stack or modes != ["code"]:
        raise ApplyError("unbalanced brackets or unterminated string")
    return pairs


def remove_kotlin_block(path: str, start: str, expect: int = 1) -> None:
    """Remove whole Kotlin blocks: from the line where `start` matches through the line that
    closes the bracket `start` ends on (its last character must be "(" or "{").

    A blank line left doubled by the removal is dropped too.
    """
    file = APP / path
    text = file.read_text()
    matches = list(re.finditer(start, text, re.MULTILINE))
    if len(matches) != expect:
        raise ApplyError(f"{path}: expected {expect} match(es) of {start!r}, found {len(matches)}")
    pairs = kotlin_bracket_pairs(text)
    spans = []
    for m in matches:
        bracket = m.end() - 1
        if text[bracket] not in "({" or bracket not in pairs:
            raise ApplyError(f"{path}: {start!r} must end on an opening bracket")
        close = pairs[bracket]
        # A parameter list followed by a body on the same line: `fun f(…) {`, `x(…) {`.
        body = re.compile(r"\)[^\n{}()=]*\{").match(text, close)
        if text[bracket] == "(" and body:
            close = pairs[body.end() - 1]
        begin = text.rfind("\n", 0, m.start()) + 1
        end = text.find("\n", close)
        end = len(text) if end < 0 else end + 1
        if text[begin - 2:begin] == "\n\n" and text[end:end + 1] == "\n":
            end += 1
        spans.append((begin, end))
    for begin, end in reversed(spans):
        text = text[:begin] + text[end:]
    file.write_text(text)


SETTING_CALL = re.compile(r"\b(?:basicSettings\w*Item|SettingsItem)\($")


def remove_setting(path: str, title: str) -> None:
    """Remove the settings-list entry titled `title`, whole, from the settings screen.

    `title` is the name of the title's string resource, or the title itself for the few entries
    upstream does not translate. The entry is the innermost `basicSettings…Item(` /
    `SettingsItem(` call around `title = SettingsText(<title>)`, with a `navBarNav?.let { nav -> … }` wrapper if it has one, through
    its trailing comma. Exactly one such entry must exist.
    """
    file = APP / path
    text = file.read_text()
    shown = f"Res.string.{title}" if re.fullmatch(r"[a-z0-9_]+", title) else f'"{title}"'
    hits = [m.start() for m in re.finditer(rf"^[ \t]*title = SettingsText\({re.escape(shown)}\),$",
                                           text, re.MULTILINE)]
    if len(hits) != 1:
        raise ApplyError(f"{path}: expected 1 setting titled {title!r}, found {len(hits)}")
    pairs = kotlin_bracket_pairs(text)
    calls = [o for o, c in pairs.items()
             if text[o] == "(" and o < hits[0] < c and SETTING_CALL.search(text, 0, o + 1)]
    if not calls:
        raise ApplyError(f"{path}: setting {title!r} is not inside a settings item call")
    open_paren = max(calls)
    close = pairs[open_paren]
    start = text.rfind("\n", 0, open_paren) + 1
    line_head = text[start:open_paren + 1]
    wrapped = re.fullmatch(r"[ \t]*navBarNav\?\.let \{ nav -> \w+\(", line_head)
    if not (wrapped or re.fullmatch(r"[ \t]*\w+\(", line_head)):
        raise ApplyError(f"{path}: setting {title!r} starts in an unexpected form: {line_head!r}")
    tail = re.compile(r"\) \},\n" if wrapped else r"\),\n")
    m = tail.match(text, close)
    if not m:
        raise ApplyError(f"{path}: setting {title!r} doesn't end with the expected comma")
    file.write_text(text[:start] + text[m.end():])


def replace_literal(path: str, old: str, new: str, expect: int = 1) -> None:
    """Literal (non-regex) replacement in one file that must match exactly `expect` times."""
    file = APP / path
    text = file.read_text()
    count = text.count(old)
    if count != expect:
        raise ApplyError(f"{path}: expected {expect} occurrence(s) of {old!r}, found {count}")
    file.write_text(text.replace(old, new))


def unwrap_kotlin_block(path: str, head: str) -> None:
    """Replace the block that the line `head` opens with its body, one level less indented.

    `head` is the whole opening line, ending in "{\n"; the block must have no else branch.
    """
    file = APP / path
    text = file.read_text()
    if text.count(head) != 1:
        raise ApplyError(f"{path}: expected one {head.strip()!r}")
    start = text.index(head)
    close = kotlin_bracket_pairs(text)[start + len(head) - 2]
    body = text[start + len(head):text.rfind("\n", 0, close) + 1]
    indent = len(head) - len(head.lstrip()) + 4
    body = "".join(line[4:] if line.startswith(" " * indent) else line for line in body.splitlines(True))
    end = text.index("\n", close) + 1
    if text[close + 1:end].strip():
        raise ApplyError(f"{path}: {head.strip()!r} has an else branch")
    file.write_text(text[:start] + body + text[end:])


def string_files(module: str) -> list[Path]:
    """The module's Compose string files, English first, then the translations."""
    resources = APP / module / "src/commonMain/composeResources"
    english = resources / "values/strings.xml"
    return [english, *sorted(p for p in resources.glob("values-*/strings.xml"))]


def string_entry(name: str) -> re.Pattern:
    """A whole <string> or <plurals> entry, up to its line end."""
    return re.compile(rf'^[ \t]*<(string|plurals) name="{re.escape(name)}"[^>]*>.*?</\1>[ \t]*\n',
                      re.MULTILINE | re.DOTALL)


def set_string(module: str, name: str, text: str, was: str) -> None:
    """Say something else in an upstream string, in English and so in every language.

    `was` is upstream's English text, so a changed one fails here and gets a look. The
    translations of the old text go; Compose falls back to the English one.
    """
    english, *translations = string_files(module)
    content = english.read_text()
    found = string_entry(name).findall(content)
    old = f'<string name="{name}">{was}</string>'
    if len(found) != 1 or content.count(old) != 1:
        raise ApplyError(f"{module}: string {name!r} is not {was!r}")
    english.write_text(content.replace(old, f'<string name="{name}">{text}</string>'))
    for file in translations:
        file.write_text(string_entry(name).sub("", file.read_text()))


def add_strings(module: str, strings: dict[str, str]) -> None:
    """Add Orb's own English strings to a module."""
    english = string_files(module)[0]
    content = english.read_text()
    for name in strings:
        if string_entry(name).search(content):
            raise ApplyError(f"{module}: string {name!r} already exists")
    lines = "".join(f'    <string name="{name}">{text}</string>\n' for name, text in strings.items())
    if content.count("</resources>") != 1:
        raise ApplyError(f"{english}: unexpected form")
    english.write_text(content.replace("</resources>", lines + "</resources>"))


RESOURCE_IMPORT = re.compile(r"^import coreapp\.\w+\.generated\.resources\.(\w+)(?: as (\w+))?\n", re.MULTILINE)


def drop_unused_strings() -> None:
    """Drop the string imports the edits above left unused, then every string no code shows.

    Upstream's text names an account, a cloud, a shop and a ring that Orb does not have. Text
    whose screen is gone must not stay in the APK in eight languages.
    """
    sources = [p for p in APP.rglob("*.kt") if "build" not in p.relative_to(APP).parts]
    used: set[str] = set()
    for file in sources:
        text = file.read_text()
        code = RESOURCE_IMPORT.sub("", text)
        words = set(re.findall(r"\w+", code))
        kept = RESOURCE_IMPORT.sub(lambda m: m[0] if (m[2] or m[1]) in words else "", text)
        if kept != text:
            file.write_text(kept)
        used.update(re.findall(r"\b(?:string|plurals)\.(\w+)", code))
    for module in sorted({p.relative_to(APP).parts[0] for p in APP.glob("*/src/commonMain/composeResources")}):
        for file in string_files(module):
            if not file.exists():
                continue
            text = file.read_text()
            for name in re.findall(r'<(?:string|plurals) name="(\w+)"', text):
                if name not in used:
                    text = string_entry(name).sub("", text)
            file.write_text(text)


def confirm_external_input() -> None:
    """Links and files from outside the app take effect only after the user confirms them.

    - A custom-boot-config-url link must be https with a plain ASCII host; Orb shows the host
      and switches the Rebble account only once the user allows it.
    - A watchapp (.pbw) or language pack (.pbl) another app sends is installed only once the
      user confirms it by name; a watchapp replacing an installed one says so.
    - One request at a time, each in its own file, so what the user approves is what installs.
    The dialogs for boot configs and language packs are in Orb's WatchHomeScreen.kt overlay.
    """
    handler = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt"
    replace_literal(handler, "    val pendingFirmwareSideload: StateFlow<PendingFirmwareSideload?>\n", """\
    val pendingFirmwareSideload: StateFlow<PendingFirmwareSideload?>

    /** A language pack from another app waiting for the user to confirm it. */
    val pendingLanguagePack: StateFlow<PendingLanguagePack?>
    fun confirmPendingLanguagePack(expected: PendingLanguagePack)
    fun dismissPendingLanguagePack()
""")
    replace_literal(handler, "data class PendingFirmwareSideload(val file: Path, val fileName: String)\n", """\
data class PendingFirmwareSideload(val file: Path, val fileName: String)
data class PendingLanguagePack(val file: Path, val name: String)

/** A name from a file or package, made safe to show: no control or formatting characters, one short line. */
fun orbDisplayName(raw: String, max: Int = 64): String {
    val cleaned = raw.filter {
        it.category !in setOf(
            CharCategory.CONTROL, CharCategory.FORMAT, CharCategory.LINE_SEPARATOR,
            CharCategory.PARAGRAPH_SEPARATOR, CharCategory.PRIVATE_USE,
        )
    }.replace(Regex("\\\\s+"), " ").trim()
    return if (cleaned.length > max) cleaned.take(max - 1) + "…" else cleaned
}
""")
    replace_literal(handler, "    private var reservedSideloadCount = 0\n", """\
    private var reservedSideloadCount = 0
    private val _pendingLanguagePack = MutableStateFlow<PendingLanguagePack?>(null)
    override val pendingLanguagePack: StateFlow<PendingLanguagePack?> = _pendingLanguagePack.asStateFlow()

    override fun confirmPendingLanguagePack(expected: PendingLanguagePack) {
        if (!_pendingLanguagePack.compareAndSet(expected, null)) return
        GlobalScope.launch {
            val connectedWatch =
                libPebble.watches.first().filterIsInstance<ConnectedPebble.Language>().firstOrNull()
            if (connectedWatch == null) {
                logger.w { "handleLanguagePack: no connected watch" }
                _snackBarMessages.tryEmit(getString(Res.string.deeplink_langpack_no_watch))
                SystemFileSystem.delete(expected.file, mustExist = false)
                return@launch
            }
            _snackBarMessages.tryEmit(getString(Res.string.deeplink_langpack_installing))
            connectedWatch.installLanguagePack(expected.file, expected.name)
        }
    }

    override fun dismissPendingLanguagePack() {
        val pending = _pendingLanguagePack.value ?: return
        _pendingLanguagePack.value = null
        SystemFileSystem.delete(pending.file, mustExist = false)
    }
""")
    # Keep Core's pending state and parser, with Orb's stricter host validation and a
    # confirmation bound to the displayed request. A second link cannot replace that request.
    replace_literal(handler, "    fun confirmPendingBootConfig()\n",
                    "    fun confirmPendingBootConfig(expected: PendingBootConfig)\n")
    replace_literal(handler, "        _pendingBootConfig.value = pending\n", """\
        if (!_pendingBootConfig.compareAndSet(null, pending)) {
            logger.w("boot config link ignored: another one is waiting for the user")
            return false
        }
""")
    replace_literal(handler, """\
    override fun confirmPendingBootConfig() {
        val pending = _pendingBootConfig.value ?: return
        _pendingBootConfig.value = null
""", """\
    override fun confirmPendingBootConfig(expected: PendingBootConfig) {
        if (!_pendingBootConfig.compareAndSet(expected, null)) return
        val pending = expected
""")
    replace_literal(handler, """\
            val url = Uri.parseOrNull(path.removePrefix("/")) ?: return null
            if (url.scheme != "https") return null
            val host = url.host?.takeIf { it.isNotBlank() } ?: return null
""", """\
            val host = bootConfigHost(path) ?: return null
""")
    replace_literal(handler, "        internal fun parseTokenFrom(path: String?): String? {\n", """\
        /**
         * Host (with any explicit port) of a boot-config link's URL. Null unless it is https with
         * no user info and a plain ASCII host name, so the name shown is the one connected to.
         */
        internal fun bootConfigHost(path: String): String? {
            val url = com.eygraber.uri.Uri.parseOrNull(path.removePrefix("/")) ?: return null
            if (!url.scheme.equals("https", ignoreCase = true)) return null
            if (url.encodedUserInfo != null) return null
            if (url.encodedAuthority?.contains('%') != false) return null
            val host = url.host ?: return null
            if (!Regex("[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?").matches(host)) return null
            return if (url.port > 0) "$host:${url.port}" else host
        }

        internal fun parseTokenFrom(path: String?): String? {
""")
    # Language packs: park for confirmation instead of installing at once.
    edit(handler,
         r"^(        val file = writeFile\(context, uri\)\n"
         r"        if \(file == null\) \{\n"
         r"            logger\.w \{ \"handleLanguagePack: couldn't write file\" \}\n"
         r"            GlobalScope\.launch \{ _snackBarMessages\.tryEmit\(getString\(Res\.string\.deeplink_langpack_load_failed\)\) \}\n"
         r"            return false\n"
         r"        \}\n)"
         r"        GlobalScope\.launch \{\n            val connectedWatch =\n(?:.*\n)*?"
         r"            connectedWatch\.installLanguagePack\(file, name\)\n        \}\n"
         r"        return true\n",
         lambda m: m.group(1) + """\
        if (_pendingLanguagePack.value != null) {
            SystemFileSystem.delete(file, mustExist = false)
            return false
        }
        _pendingLanguagePack.value = PendingLanguagePack(file, orbDisplayName(name))
        navigateToTab(PebbleNavBarRoutes.WatchesRoute)
        return true
""")

    # Watchapps another app sends: confirm by name (and what it replaces) before installing.
    locker = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt"
    replace_literal(locker, "import kotlin.uuid.Uuid\n",
                    "import kotlin.uuid.Uuid\nimport kotlinx.coroutines.flow.first\n")
    replace_literal(locker, "        val pendingAppSideload by deepLinks.pendingAppSideload.collectAsState()\n", """\
        // (file, name or null if unreadable, title of the installed app it replaces)
        var externalSideload by remember { mutableStateOf<Triple<Path, String?, String?>?>(null) }
        externalSideload?.let { (path, name, replaces) ->
            fun discard() {
                externalSideload = null
                SystemFileSystem.delete(path, mustExist = false)
            }
            androidx.compose.material3.AlertDialog(
                onDismissRequest = ::discard,
                title = { Text(if (name != null) "Install watchapp?" else "Can't install this file") },
                text = {
                    Text(
                        when {
                            name == null -> "Another app sent a file that isn't a readable watchapp."
                            replaces != null -> "Another app sent \\"$name\\". Installing it replaces " +
                                "\\"$replaces\\" on your watch, and it keeps that app's permissions and " +
                                "data. Only install watchapps from sources you trust."
                            else -> "Another app sent \\"$name\\". Install it on your watch? Only " +
                                "install watchapps from sources you trust."
                        }
                    )
                },
                confirmButton = {
                    if (name != null) {
                        androidx.compose.material3.TextButton(onClick = {
                            externalSideload = null
                            sideload(path)
                        }) { Text("Install") }
                    } else {
                        androidx.compose.material3.TextButton(onClick = ::discard) { Text("OK") }
                    }
                },
                dismissButton = {
                    if (name != null) {
                        androidx.compose.material3.TextButton(onClick = ::discard) { Text("Cancel") }
                    }
                },
            )
        }
        val pendingAppSideload by deepLinks.pendingAppSideload.collectAsState()
""")
    replace_literal(locker, """\
            pendingAppSideload?.let {
                deepLinks.consumePendingAppSideload()
                sideload(it)
""", """\
            pendingAppSideload?.let {
                deepLinks.consumePendingAppSideload()
                // In the screen's scope: consuming the sideload restarts this effect.
                scope.launch {
                    if (externalSideload != null) {
                        // One at a time; the user is deciding on another file.
                        SystemFileSystem.delete(it, mustExist = false)
                        return@launch
                    }
                    val info = withContext(Dispatchers.IO) {
                        try {
                            PbwApp(it).info
                        } catch (e: Exception) {
                            null
                        }
                    }
                    val name = info?.let { i -> coredevices.pebble.orbDisplayName(i.longName.ifBlank { i.shortName }) }
                        ?.ifBlank { null }
                    val replaces = info?.let { i -> Uuid.parseOrNull(i.uuid) }
                        ?.let { uuid -> libPebble.getLockerApp(uuid).first() }
                        ?.let { app -> coredevices.pebble.orbDisplayName(app.properties.title) }
                    externalSideload = Triple(it, name, replaces)
                }
""")

    # The preview stand-in implements the handler interface too.
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt",
        "        override val pendingAppSideload: StateFlow<Path?> = MutableStateFlow(null)\n", """\
        override val pendingAppSideload: StateFlow<Path?> = MutableStateFlow(null)
        override val pendingLanguagePack: StateFlow<coredevices.pebble.PendingLanguagePack?> = MutableStateFlow(null)
        override fun confirmPendingLanguagePack(expected: coredevices.pebble.PendingLanguagePack) {}
        override fun dismissPendingLanguagePack() {}
""")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt",
                    "        override fun confirmPendingBootConfig() {}\n",
                    "        override fun confirmPendingBootConfig(expected: coredevices.pebble.PendingBootConfig) {}\n")


def remove_core_speech(settings_screen: str) -> None:
    """Remove Core's cloud speech recognition and its on-device engine.

    Core's cloud recognizers (Wispr Flow, Kirinki) need a Core account. Its on-device engine
    (Cactus) is a prebuilt binary that Orb doesn't ship, and its models came from Hugging Face.
    Dictation goes to the phone's speech recognition service, or to Rebble's if the user chooses
    that. The speech services and router are replaced (REPLACED); the module, models and
    screens are removed (REMOVED); this unhooks the rest. CactusSTTMode stays, because
    settings that are already stored name its values; STTRouter sends every non-Rebble mode
    to the system recognizer.
    """
    # Build wiring: the cactus module.
    edit("settings.gradle.kts", r'^include\(":cactus"\)\n', "")
    for gradle in ("androidApp", "pebble", "util"):
        edit(f"{gradle}/build.gradle.kts", r'^[ \t]*(?:implementation|api|androidTestImplementation)\(project\(":cactus"\)\)\n', "")

    # util: what only the removed services used.
    transcription = "util/src/commonMain/kotlin/coredevices/util/transcription/TranscriptionService.kt"
    remove_kotlin_block(transcription,
                        r"^/\*\* A \[TranscriptionService\] that can run on-device engines.*\n"
                        r"interface LocalTranscriptionService : TranscriptionService \{")
    edit(transcription, r"^import kotlinx\.coroutines\.flow\.SharedFlow\n", "")

    # composeApp: dependency injection, start-up and screens.
    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module,
         r"^import coredevices\.(api\.WisprFlowAuth|util\.models\.ModelManager"
         r"|util\.transcription\.(CactusModelPathProvider|CactusTranscriptionService"
         r"|KirinkiTranscriptionService|LocalTranscriptionService|WisprFlowRESTTranscriptionService))\n",
         "", expect=7)
    edit(util_module, r"^import org\.koin\.dsl\.binds\n", "")
    edit(util_module,
         r"^[ \t]*single \{ ModelManager\(get\(\), get\(\), getOrNull\(\)\) \}\n", "")
    edit(util_module,
         r"^[ \t]*singleOf\(::(WisprFlowAuth|WisprFlowRESTTranscriptionService|KirinkiTranscriptionService)\)\n",
         "", expect=3)
    remove_kotlin_block(util_module, r"^    single \{(?=\n        CactusTranscriptionService\()")
    edit(util_module,
         r"^    single \{\n        HybridTranscriptionService\(.*\n    \} binds arrayOf\(TranscriptionService::class, LocalTranscriptionService::class\)\n",
         "    single { HybridTranscriptionService(get(), get()) } bind TranscriptionService::class\n")
    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import coredevices\.util\.models\.ModelDownloadManager\n", "")
    edit(android_module, r"^[ \t]*singleOf\(::ModelDownloadManager\)\n", "")

    delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    remove_kotlin_block(delegate, r"^    private fun initCactus\(\) \{")
    edit(delegate, r"^[ \t]*initCactus\(\)\n", "")
    edit(delegate, r"^internal (?:const )?val STT_\w+ = .*\n", "", expect=4)
    edit(delegate, r"^import coredevices\.util\.transcription\.CactusModelPathProvider\n", "")

    app = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/App.kt"
    edit(app, r"^[ \t]*SttModelUpdatePrompt\(\)\n", "")

    # pebble: the router's wiring and the offline-models screen.
    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    edit(watch_module,
         r"^(        STTRouter\(\n)            cactus = get\(\),\n            rebble = get\(\),\n"
         r"            cactusService = get\(\),\n            coreConfigFlow = get\(\),\n"
         r"            audioFrameDecoder = get\(\),\n",
         r"\1            system = get(),\n            rebble = get(),\n            coreConfigFlow = get(),\n")
    edit(watch_module, r"^import coredevices\.pebble\.ui\.ModelManagementScreenViewModel\n", "")
    edit(watch_module, r"^[ \t]*viewModelOf\(::ModelManagementScreenViewModel\)\n", "")
    routes = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PebbleRoutes.kt"
    edit(routes, r"^[ \t]*@Serializable\n[ \t]*data object OfflineModelsRoute : NavBarRoute\n\n", "")
    remove_kotlin_block(routes, r"^[ \t]*composable<PebbleNavBarRoutes\.OfflineModelsRoute> \{")

    # Settings: the state behind the removed speech settings, and the mode picker's checks for
    # cloud sign-in, the on-device engine and its models.
    edit(settings_screen,
         r"^import (com\.cactus\.isCactusSupported|coreapp\.pebble\.generated\.resources\.wispr_flow_logo_\w+"
         r"|coredevices\.util\.models\.(ModelInfo|ModelManager|RecommendedModel))\n",
         "", expect=6)
    remove_kotlin_block(settings_screen, r"^sealed interface RequestedLocalSTTMode \{")
    edit(settings_screen,
         r"^[ \t]*(val modelManager: ModelManager = koinInject\(\)"
         r"|var pendingSTTModeDialog by remember \{ mutableStateOf<CactusSTTMode\?>\(null\) \}"
         r"|val recommendedSTTModel = modelManager\.getRecommendedSTTModel\(\)"
         r"|val modelDownloadState by modelManager\.modelDownloadStatus\.collectAsState\(\)"
         r"|val modelDownloadStatus by modelManager\.modelDownloadStatus\.collectAsState\(\)"
         r"|val cactusSupported = remember \{ isCactusSupported\(\) \})\n",
         "", expect=6)
    remove_kotlin_block(settings_screen, r"^[ \t]*pendingSTTModeDialog\?\.let \{")
    remove_kotlin_block(settings_screen, r"^[ \t]*LaunchedEffect\(modelDownloadStatus\) \{")
    remove_kotlin_block(settings_screen, r"^[ \t]*val hasOfflineModels by produceState\(false\) \{")
    edit(settings_screen,
         r"^([ \t]*)val needsLocal = it == CactusSTTMode\.LocalOnly \|\|\n(?:[ \t]*it == .*\n){3}", "")
    edit(settings_screen,
         r"^[ \t]*\} else if \(it != CactusSTTMode\.RemoteOnly && !isPlatform && !cactusSupported\) \{\n"
         r"[ \t]*scope\.launch \{ snackbarDisplay\.showSnackbar\(.*\n"
         r"[ \t]*\} else if \(it != CactusSTTMode\.LocalOnly && !isPlatform && !isRebble && coreUser == null\) \{\n"
         r"[ \t]*scope\.launch \{ snackbarDisplay\.showSnackbar\(.*\n"
         r"[ \t]*showSignInDialog = true\n"
         r"[ \t]*\} else if \(needsLocal && !hasOfflineModels\) \{\n"
         r"[ \t]*pendingSTTModeDialog = it\n",
         "")
    remove_kotlin_block(settings_screen, r"^[ \t]*extraSupportingContent = \{(?=\n[ \t]*modelDownloadState\.takeIf)")

    # The system recognizer consumes audio and language, with the watch timeout outside it.

    hybrid_transcription = 'pebble/src/commonMain/kotlin/coredevices/pebble/services/HybridTranscription.kt'
    notification_dao = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/database/dao/NotificationDao.kt'
    app_nav_host = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt'
    platform_speech_recognizer_ios = 'util/src/iosMain/kotlin/coredevices/util/transcription/PlatformSpeechRecognizer.ios.kt'
    core_config = 'util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt'

    edit(hybrid_transcription,
         r"^import (?:io\.rebble\.libpebblecommon\.connection\.LibPebble|kotlinx\.io\.files\.Path)\n", '', expect=2)
    replace_literal(hybrid_transcription, 'internal expect fun tempTranscriptionDirectory(): Path\n', '')

    replace_literal(hybrid_transcription, '    private val libPebbleLazy: Lazy<LibPebble>,\n', '')
    replace_literal(hybrid_transcription, '        service.earlyInit()\n', '')

    edit(hybrid_transcription,
         r"^            val recentContacts = if \(isNotificationReply\) \{\n(?:.*\n)*?            \} else null\n", '')
    edit(hybrid_transcription,
         r"^                    (?:contentContext|dictionaryContext|encoding|totalTimeout) = .*\n", '', expect=4)
    replace_literal(watch_module, '            lazy { get<LibPebble>() },\n', '')

    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/LibPebble.kt',
                    '    public fun mostRecentNotificationParticipants(limit: Int): Flow<List<String>>\n', '')
    remove_kotlin_block('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/FakeLibPebble.kt',
                    r"^    override fun mostRecentNotificationParticipants\(")
    edit('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/notification/PlatformNotificationListener.kt',
         r"^    override fun mostRecentNotificationParticipants\(limit: Int\): Flow<List<String>> =\n        notificationsDao\.mostRecentParticipants\(limit\)\.map \{ row -> row\.flatMap \{ it\.people \} \}\n", '')
    edit(notification_dao,
         r'^    @Query\("SELECT DISTINCT people FROM NotificationEntity.*\n    fun mostRecentParticipants\(.*\n', '')
    remove_kotlin_block(notification_dao, r"^internal data class PeopleList\(")

    remove_kotlin_block(transcription,
                    r"^    /\*\*\n     \* Begin initialization of transcription service in the background\.\n     \*/\n    fun earlyInit\(")
    edit(transcription, r"^    val onInitialized: Channel<Boolean>\n", '')

    edit(transcription,
         r"^import (?:kotlin\.time\.Duration|kotlinx\.coroutines\.channels\.Channel|coredevices\.util\.AudioEncoding)\n", '', expect=3)
    edit(transcription,
         r"^        (?:conversationContext|dictionaryContext|contentContext|encoding|initialTimeout|totalTimeout): .*\n", '', expect=6)
    edit(transcription, r"^     \* @param (?:initialTimeout|totalTimeout).*\n", '', expect=2)

    remove_kotlin_block(transcription, r"^data class STTConversationMessage\(")
    remove_kotlin_block(transcription, r"^data class STTConversationContext\(")

    remove_kotlin_block(transcription, r"^enum class STTConvoRole \{")

    # Android recognizers manage their own models; there is no Orb download action.

    edit(settings_screen,
         r"^import coredevices\.util\.(?:models\.ModelDownloadStatus|transcription\.(?:SpeechModelAvailability|platformModelNeedsDownload|platformModelState))\n", '', expect=4)
    replace_literal(settings_screen,
                    '    val platformDownloadStatus by platformSpeechRecognizer.downloadStatus.collectAsState()\n', '')
    remove_kotlin_block(settings_screen, r"^    val platformModelAvailability by produceState\(")

    replace_literal(settings_screen,
                    '    val platformNeedsDownload = platformModelNeedsDownload(platformModelAvailability, platformDownloadStatus)\n', '')
    replace_literal(settings_screen, '                platformSpeechRecognizer.releaseUnusedModels(code)\n', '')

    remove_kotlin_block(settings_screen,
                    r"^                if \(coreConfig\.sttConfig\.mode == CactusSTTMode\.PlatformOnly\) \{")
    remove_kotlin_block(settings_screen,
                    r"^                            if \(isPlatform && platformNeedsDownload\) \{")
    remove_setting(settings_screen, "settings_system_speech_model")
    edit('util/src/commonMain/kotlin/CommonRoutes.kt',
         r"^    /\*\* Dialog offering to download.*\n     \*  Routed.*\*/\n    @Serializable\n    data object SpeechModelDownloadDialog : CoreRoute\n\n    const val SPEECH_MODEL_DOWNLOAD_DEEP_LINK_PATH = .*\n    const val SPEECH_MODEL_DOWNLOAD_DEEP_LINK = .*\n", '')
    replace_literal(app_nav_host, 'import coredevices.coreapp.ui.SpeechModelDownloadDialog\n', '')

    remove_kotlin_block(app_nav_host, r"^        dialog<CommonRoutes\.SpeechModelDownloadDialog> \{")
    replace_literal('composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandler.kt',
                    '            CommonRoutes.SPEECH_MODEL_DOWNLOAD_DEEP_LINK_PATH -> CommonRoutes.SpeechModelDownloadDialog\n', '')

    edit(platform_speech_recognizer_ios,
         r"^import (?:coredevices\.util\.models\.(?:ModelDownloadStatus|inProgress)|kotlinx\.coroutines\.flow\.asStateFlow)\n", '', expect=3)
    replace_literal(platform_speech_recognizer_ios,
                    '    private val _downloadStatus = MutableStateFlow<ModelDownloadStatus>(ModelDownloadStatus.Idle)\n', '')
    replace_literal(platform_speech_recognizer_ios,
                    '    actual val downloadStatus: StateFlow<ModelDownloadStatus> = _downloadStatus.asStateFlow()\n', '')
    replace_literal(platform_speech_recognizer_ios,
                    '    actual suspend fun modelAvailability', '    private suspend fun modelAvailability')
    replace_literal(platform_speech_recognizer_ios,
                    '        if (_downloadStatus.value.inProgress) return SpeechModelAvailability.Downloading\n', '')
    remove_kotlin_block(platform_speech_recognizer_ios, r"^    actual fun downloadModel\(")

    remove_kotlin_block(platform_speech_recognizer_ios, r"^    actual fun releaseUnusedModels\(")
    edit(platform_speech_recognizer_ios,
         r"^    /\*\* Progress is 0\.\.1;.*\*/\n    @Volatile\n    var downloadAssets:.*\n\n    @Volatile\n    var releaseUnusedReservations:.*\n", '')
    replace_literal(platform_speech_recognizer_ios,
                    '    private val logger = Logger.withTag("PlatformSpeechRecognizer")\n', '')
    replace_literal(platform_speech_recognizer_ios, 'import co.touchlab.kermit.Logger\n', '')

    replace_literal(watch_module, 'import coredevices.pebble.services.NullTranscriptionProvider\n', '')

    replace_literal(watch_module,
                    '    factoryOf(::NullTranscriptionProvider) bind TranscriptionProvider::class\n', '')
    replace_literal(core_config, '    val modelName: String? = null,\n', '')

    replace_literal(core_config, '        val model = settings.getStringOrNull("cactus_stt_model")\n', '')
    replace_literal(core_config, '                    modelName = model,\n', '')

    replace_literal(core_config, 'mode=$mode, model=$model', 'mode=$mode')

    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
                    'import coredevices.util.models.inProgress\n',
                    '')


def remove_core_account_screens(settings_screen: str) -> None:
    """Remove screens and dialogs that only work with a Core account, and Core's web pages
    about its own app.

    - Battery history is a page on Core's server for signed-in accounts. Its entry points were
      already gone (apply() and WatchesScreen.kt); the screen and its route go too.
    - Contact Developer sends messages through Core's app store with a Core sign-in token.
    - The list of submitted bug reports is fetched from Core's support backend for the signed-in
      account. Sharing logs as a file stays.
    - The sign-in dialog offers only Google, Apple and GitHub sign-in to Core's account, all of
      which Orb switches off, so it only ever said that sign-in is disabled.
    - "What's new" opened Core's changelogs for its own app and for PebbleOS, hosted on Notion.
      The badge that pointed at them goes too. The alpha testers' guide had no entry point.
    - The settings screen kept the state of the removed telemetry toggles.

    Core's release builds and Orb's are both QA builds (util/build.gradle.kts defaults QA to
    true), so the routes inside `if (CommonBuildKonfig.QA)` were reachable.
    """
    # Battery.
    routes = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PebbleRoutes.kt"
    edit(routes, r"^    @Serializable\n    data object BatterySettingsRoute : NavBarRoute\n\n", "")
    remove_kotlin_block(routes,
                        r"^    composableWithAnimations<PebbleNavBarRoutes\.BatterySettingsRoute>\(viewModel\) \{")

    # Contact Developer.
    edit(routes,
         r"^\n    @Serializable\n    data class ContactDeveloperRoute\(\n"
         r"        val appId: String,\n        val appTitle: String,\n    \) : CoreRoute\n", "")
    remove_kotlin_block(routes, r"^    composable<PebbleRoutes\.ContactDeveloperRoute> \{")
    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    edit(watch_module, r"^import coredevices\.pebble\.services\.ContactDeveloperApi\n", "")
    edit(watch_module, r"^[ \t]*singleOf\(::ContactDeveloperApi\)\n", "")
    locker_app = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerAppScreen.kt"
    edit(locker_app, r"^[ \t]*val contactStoreId = entry\.storeId\n", "")
    edit(locker_app,
         r"^( *)\} else if \(\n *commonAppStore\?\.contactable == true &&\n(?:.*\n)*?"
         r" *PebbleRoutes\.ContactDeveloperRoute\(\n(?:.*\n)*?\1\}\n",
         r"\1}\n")

    # Core's web pages and the bug-report list.
    nav_host = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt"
    gone_routes = ("AlphaTestInstructionsRoute", "ViewMyBugReportsRoute", "RoadmapChangelogRoute",
                   "PebbleOsChangelogRoute")
    for route in gone_routes:
        remove_kotlin_block(nav_host, rf"^[ \t]*composable<CommonRoutes\.{route}> \{{")
    edit(nav_host, r"^import coredevices\.coreapp\.ui\.screens\.BugReportsListScreen\n", "")
    edit("util/src/commonMain/kotlin/CommonRoutes.kt",
         rf"^    @Serializable\n    data object (?:{'|'.join(gone_routes)}) : CoreRoute\n\n",
         "", expect=len(gone_routes))
    for title in ("settings_whats_new_app", "settings_show_update_badge", "settings_whats_new_pebbleos"):
        remove_setting(settings_screen, title)
    edit(settings_screen,
         r"^    val appUpdateTracker: AppUpdateTracker = koinInject\(\)\n"
         r"    val appWasUpdated by appUpdateTracker\.appWasUpdated\.collectAsState\(\)\n"
         r"    val appUpdated = if \(appWasUpdated && coreConfig\.showAppUpdatedBadge\) 1 else 0\n"
         r"    return permissionBadgeCount \+ updatesAvailable \+ appUpdated\n",
         "    return permissionBadgeCount + updatesAvailable\n")
    edit(settings_screen,
         r"^    val appUpdateTracker: AppUpdateTracker = koinInject\(\)\n"
         r"    val showChangelogBadge = remember \{ appUpdateTracker\.appWasUpdated\.value \}\n", "")
    edit(settings_screen, r"^import AppUpdateTracker\n", "")
    for module, line in (
        ("composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt",
         r"^[ \t]*singleOf\(::AppUpdateTracker\)\n"),
        ("pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt",
         r"^[ \t]*single \{ AppUpdateTracker\(get\(\), get\(\)\) \}\n"),
    ):
        edit(module, line, "")
        edit(module, r"^import AppUpdateTracker\n", "")

    # The sign-in dialog. Choosing Rebble's speech service without a subscription still says so.
    edit(settings_screen, r"^[ \t]*var showSignInDialog by remember \{ mutableStateOf\(false\) \}\n", "")
    remove_kotlin_block(settings_screen, r"^[ \t]*if \(showSignInDialog\) \{")
    edit(settings_screen,
         r'^([ \t]*scope\.launch \{ snackbarDisplay\.showSnackbar\(getString\(Res\.string\.settings_stt_rebble_requires_subscription\)\) \}\n)'
         r"[ \t]*showSignInDialog = true\n",
         r"\1")
    bug_report = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt"
    edit(bug_report, r"^[ \t]*var showSignInDialog by remember \{ mutableStateOf\(false\) \}\n", "")
    remove_kotlin_block(bug_report, r"^[ \t]*if \(showSignInDialog\) \{")
    for path in (settings_screen, bug_report):
        edit(path, r"^import coredevices\.ui\.SignInDialog\n", "")

    # State left from the removed account and telemetry settings.
    edit(settings_screen,
         r"^    val coreUser by Firebase\.auth\.authStateChanged\.map \{\n"
         r"        it\?\.emailOrNull\n"
         r"    \}\.distinctUntilChanged\(\)\n"
         r"        \.collectAsState\(Firebase\.auth\.currentUser\?\.emailOrNull\)\n", "")
    edit(settings_screen,
         r"^    val (analyticsBackend: AnalyticsBackend|usersDao: UsersDao|coreAnalytics: CoreAnalytics) = koinInject\(\)\n",
         "", expect=3)
    edit(settings_screen,
         r"^    val enable(Firebase|Memfault|Mixpanel) = remember \{ mutableStateOf\(settings\.getBoolean\(KEY_ENABLE_\w+_UPLOADS, true\)\) \}\n",
         "", expect=3)
    edit(settings_screen, r"^            enable(Firebase|Memfault|Mixpanel),\n", "", expect=3)
    edit(settings_screen,
         r"^object SettingsKeys \{\n(?:    const val KEY_ENABLE_\w+_UPLOADS = \"\w+\"\n){3}\}\n\n", "")
    edit(settings_screen,
         r"^import (coredevices\.analytics\.(AnalyticsBackend|CoreAnalytics|setUser)"
         r"|coredevices\.firestore\.UsersDao"
         r"|coredevices\.pebble\.ui\.SettingsKeys\.KEY_ENABLE_\w+_UPLOADS"
         r"|coredevices\.util\.emailOrNull"
         r"|dev\.gitlive\.firebase\.(Firebase|auth\.auth|crashlytics\.crashlytics)"
         r"|kotlinx\.coroutines\.flow\.(distinctUntilChanged|map))\n",
         "", expect=13)

    # Nothing depends on the stand-ins for Core's noise-suppression library (in REMOVED).
    edit("settings.gradle.kts", r'^include\(":krisp-stubs"\)\n', "")

    # Delete the empty phone-app update integration after removing its consumers.

    common_app_delegate = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt'
    preview_util = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt'
    android_default_module = 'composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt'

    edit(common_app_delegate, r"^import coredevices\.coreapp\.util\.AppUpdate\n", '')
    replace_literal(common_app_delegate, '    private val appUpdate: AppUpdate,\n', '')

    replace_literal(common_app_delegate,
                    '                    add(scope.launch {\n                        appUpdate.updateAvailable.value\n                    })\n', '')
    edit(settings_screen, r"^import coredevices\.coreapp\.util\.AppUpdate(?:State)?\n", '', expect=2)

    replace_literal(settings_screen,
                    '    val appUpdate: AppUpdate = koinInject()\n    val updateState by appUpdate.updateAvailable.collectAsState()\n', '', expect=2)
    remove_kotlin_block(settings_screen, r"^    val updatesAvailable = when \(updateState\) \{")

    replace_literal(settings_screen, 'return permissionBadgeCount + updatesAvailable', 'return permissionBadgeCount')
    remove_kotlin_block(preview_util, r"^    single \{ object : AppUpdate \{")

    edit(preview_util, r"^import coredevices\.coreapp\.util\.AppUpdate(?:PlatformContent|State)?\n", '', expect=3)
    edit(android_default_module, r"^import coredevices\.coreapp\.util\.(?:AndroidAppUpdate|AppUpdate)\n", '', expect=2)

    replace_literal(android_default_module, '    singleOf(::AndroidAppUpdate) bind AppUpdate::class\n', '')
    replace_literal('util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt',
                    '    val showAppUpdatedBadge: Boolean = true,\n', '')

    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
                    '            updateState,\n',
                    '')


def remove_core_support_chat() -> None:
    """Remove Core's support chat and the push messages that fed it.

    Core uploads bug reports to its support backend for a signed-in Core account and answers
    them in a chat that arrives as push messages (KMPNotifier on Firebase Cloud Messaging) and
    opens in a ticket viewer. Orb has no Core account and no Firebase, so the report is only
    ever shared as a file (BugReportProcessor.kt, replaced); the API, the push handling, the
    viewer and the foreground service that showed upload progress go (REMOVED), and this
    unhooks them. KMPNotifier and Orb's stand-in for it go too: nothing else used them.
    """
    delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(delegate,
         r"^import (com\.mmk\.kmpnotifier\.notification\.NotifierManager"
         r"|coredevices\.coreapp\.api\.BugReports|coredevices\.coreapp\.push\.PushMessaging)\n",
         "", expect=3)
    edit(delegate, r"^    private val (pushMessaging: PushMessaging|bugReports: BugReports),\n", "", expect=2)
    edit(delegate, r"^        (pushMessaging|bugReports)\.init\(\)\n", "", expect=2)

    main_application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    edit(main_application,
         r"^import (com\.mmk\.kmpnotifier\.notification\.(NotifierManager|configuration\.NotificationPlatformConfiguration)"
         r"|coredevices\.coreapp\.di\.apiModule)\n",
         "", expect=3)
    edit(main_application, r"^[ \t]*apiModule,\n", "")
    remove_kotlin_block(main_application, r"^        NotifierManager\.initialize\(")

    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.coreapp\.push\.PushMessaging\n", "")
    edit(util_module, r"^[ \t]*singleOf\(::PushMessaging\)\n", "")

    # The ticket viewer, its route and the deep link that push notifications opened.
    nav_host = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt"
    remove_kotlin_block(nav_host, r"^[ \t]*composable<CommonRoutes\.ViewBugReportRoute>\(")
    edit(nav_host, r"^import coredevices\.coreapp\.ui\.screens\.ViewBugReportScreen\n", "")
    edit("util/src/commonMain/kotlin/CommonRoutes.kt",
         r"^    @Serializable\n    data class ViewBugReportRoute\(\n        val conversationId: String,\n"
         r"    \) : CoreRoute\n\n", "")
    deep_links = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandler.kt"
    edit(deep_links, r"^        private const val (VIEW_BUG_REPORT_PATH|CONVERSATION_ID_QUERY_PARAM) = .*\n", "", expect=2)
    edit(deep_links,
         r"^\n        fun CommonRoutes\.ViewBugReportRoute\.asUri\(\): Uri = Uri\.Builder\(\)\n"
         r"(?:            \..*\n){4}            \.build\(\)\n", "")

    # The bug-report screen asked whether Core's upload service was configured.
    edit("composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt",
         r"^[ \t]*val canSendReports = bugReportProcessor\.canSendReports\(\)\n", "")

    # The upload progress service, and a service entry whose class went with Core's model
    # downloads (remove_core_speech()).
    manifest = "androidApp/src/main/AndroidManifest.xml"
    edit(manifest,
         r'^        <service\n            android:name="\.BugReportService"\n(?:            .*\n){2}'
         r'            android:foregroundServiceType="connectedDevice" />\n', "")
    edit(manifest,
         r'^        <service android:name="coredevices\.util\.models\.ModelDownloadService"\n'
         r'(?:            .*\n){2}        </service>\n', "")

    # Sharing is the only report path. Keep attachment capture and failures.

    bug_report_screen = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt'

    remove_kotlin_block(bug_report_screen, r"^data class UserProps\(")


    replace_literal(bug_report_screen,
                    '        val (showSuccess, setShowSuccess) = remember { mutableStateOf(false) }\n', '')
    replace_literal(bug_report_screen,
                    '        val (sendingProgress, setSendingProgress) = remember { mutableStateOf<Double?>(null) }\n', '')
    replace_literal(bug_report_screen, 'fun sendLogs(shareLocally: Boolean)', 'fun sendLogs()')

    replace_literal(bug_report_screen, 'sendLogs(shareLocally = true)', 'sendLogs()', expect=2)
    replace_literal(bug_report_screen,
                    '            // Check if user is signed in before proceeding\n            if (user == null && !shareLocally) {\n                setStatus(signInRequiredText)\n                return\n            }\n\n', '')
    replace_literal(bug_report_screen,
                    '                // Extract Google ID token from current user\n                val currentUser = user\n                if (currentUser == null && !shareLocally) {\n                    setStatus(signInRequiredText)\n                    setSending(false)\n                    return@launch\n                }\n\n', '')
    edit(bug_report_screen,
         r"^                    (?:userName = currentUser\?\.userName,|userEmail = currentUser\?\.userEmail,|shareLocally = shareLocally,)\n", '', expect=3)
    replace_literal(bug_report_screen,
                    '                        is BugReportState.BugReportResult.Success -> Unit\n', '')
    replace_literal(bug_report_screen, '                        BugReportState.UploadingAttachments -> Unit\n', '')

    replace_literal(bug_report_screen, 'BugReportState.BugReportResult.Failed', 'BugReportState.Failed')
    edit(bug_report_screen, r"^                            setSendingProgress\(null\)\n", '', expect=2)

    replace_literal(bug_report_screen,
                    '        val signInRequiredText = stringResource(Res.string.bug_report_sign_in_required)\n', '')
    replace_literal(bug_report_screen,
                    '                            if (!shareLocally) {\n                                coreNav.goBack()\n                            } else {\n                                setStatus(gatheringWatchLogsText)\n                            }', '                            setStatus(gatheringWatchLogsText)')
    replace_literal(bug_report_screen,
                    '!sending && !showSuccess && !screenshotLoading', '!sending && !screenshotLoading')
    remove_kotlin_block(bug_report_screen, r"^                                showSuccess -> \{")

    remove_kotlin_block(bug_report_screen,
                    r"^                if \(sending\) \{(?=\n                    CoreLinearProgressIndicator)")
    replace_literal(bug_report_screen, 'import coredevices.ui.CoreLinearProgressIndicator\n', '')

    replace_literal('composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
                    '                            status.contains("error", ignoreCase = true) ||\n                            status.contains("authentication", ignoreCase = true)',
                    '                            status.contains("error", ignoreCase = true)', expect=2)


def remove_crashlytics() -> None:
    """Remove the calls into Crashlytics, Google's crash reporting.

    Orb has no Firebase, and the stand-in Crashlytics drops everything, so a log writer that
    forwarded every log line and the crash-context keys the app set were inert. The file log
    (FileLogWriter) is unchanged; Share Logs still includes it.
    """
    logging = "composeApp/src/commonMain/kotlin/coredevices/coreapp/util/logging.kt"
    remove_kotlin_block(logging, r"^    Logger\.addLogWriter\(object : LogWriter\(\) \{")
    edit(logging,
         r"^    try \{\n        // Cactus logging is handled natively in the vendored SDK\n"
         r"    \} catch \(e: Exception\) \{\n        Logger\.e\(e\) \{ \"Failed to initialize Cactus logging\" \}\n    \}\n",
         "")
    edit(logging, r"^import dev\.gitlive\.firebase\.(Firebase|crashlytics\.crashlytics)\n", "", expect=2)

    delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    remove_kotlin_block(delegate,
                        r"^            GlobalScope\.launch \{(?=\n                libPebble\.watches\.mapNotNull \{ watches ->\n"
                        r"                    watches\.maxByOrNull)")
    edit(delegate, r'^[ \t]*Firebase\.crashlytics\.setCustomKey\("active_pkjs_sessions", activeSessions\.size\)\n', "")
    edit(delegate, r"^[ \t]*Firebase\.crashlytics\.setCustomKey\(\n(?:[ \t]+.*\n){2}[ \t]*\)\n", "", expect=3)
    edit(delegate, r"^import dev\.gitlive\.firebase\.(Firebase|crashlytics\.crashlytics)\n", "", expect=(1, 2))


def remove_cloud_locker() -> None:
    """Keep the list of the user's store apps on the phone instead of in Core's cloud.

    Core's locker list lives in Firestore under a Core account. In Orb nobody is ever signed in,
    so that list never loaded: locker sync returned nothing (a Rebble account's locker never came
    in), and the check for which store an installed app came from never finished. Orb's
    FirestoreLocker.kt (replaced) keeps the list in the app's settings and syncs from the stores
    directly. What only fed the cloud list goes: uploading permission decisions to it, and moving
    the official app's old sideloaded copies into it, which nothing in Orb ever marks for moving.
    """
    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    edit(watch_module, r"^import coredevices\.pebble\.account\.(FirestoreLockerDao|PermissionDecisionSync)\n", "", expect=2)
    edit(watch_module, r"^import coredevices\.pebble\.services\.BundledAppMigration\n", "")
    edit(watch_module, r"^import coredevices\.pebble\.account\.RealFirestoreLocker\n",
         "import coredevices.pebble.account.LocalLocker\n")
    edit(watch_module, r"^[ \t]*single \{ FirestoreLockerDao \{ get\(\) \} \}\n", "")
    edit(watch_module, r"^[ \t]*singleOf\(::(PermissionDecisionSync|BundledAppMigration)\)\n", "", expect=2)
    edit(watch_module, r"singleOf\(::RealFirestoreLocker\) bind FirestoreLocker::class",
         "singleOf(::LocalLocker) bind FirestoreLocker::class")

    delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    edit(delegate, r"^import coredevices\.pebble\.services\.BundledAppMigration\n", "")
    edit(delegate, r"^    private val bundledAppMigration: BundledAppMigration,\n", "")
    edit(delegate, r"^[ \t]*bundledAppMigration\.init\(\)\n", "")

    app_delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(app_delegate, r"^import coredevices\.pebble\.account\.(FirestoreLocker|PermissionDecisionSync)\n", "", expect=2)
    edit(app_delegate,
         r"^    private val (firestoreLocker: FirestoreLocker|permissionDecisionSync: PermissionDecisionSync),\n",
         "", expect=2)
    edit(app_delegate, r"^        (firestoreLocker|permissionDecisionSync)\.init\(\)\n", "", expect=2)

    edit("pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt",
         r"(override suspend fun removeApp\(uuid: Uuid\): Boolean = true\n)[ \t]*override fun init\(\) \{\}\n",
         r"\1")


def remove_core_account() -> None:
    """Remove Core's account: its user record, what synced with it, and the sign-in providers.

    Orb switches every sign-in provider off and has no Firebase, so nobody is ever signed in: the
    user record never loads, nothing is written to it, and the sign-in providers only ever
    answer "no". Their code goes (REMOVED), including Orb's two stand-ins for the Google sign-in
    files, and this unhooks it. Where the record decided something, Orb's answer is what it
    always was: the developer connection needs its LAN setting, the developer token is the
    Rebble one, requests that wanted a Core token go without, and Core's own store reports
    signed out.
    """
    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.(database\.UserConfigDao|firestore\.UsersDao|firestore\.UsersDaoImpl)\n",
         "", expect=3)
    edit(util_module, r"^    single \{ UserConfigDao \{ get\(\) \} \}\n", "")
    edit(util_module, r"^    single<UsersDao> \{ UsersDaoImpl\(.*\) \}\n", "")

    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module,
         r"^import coredevices\.(coreapp\.auth\.Real(Apple|Github|Google)AuthUtil"
         r"|util\.auth\.(AppleAuthUtil|GoogleAuthUtil|GitHubAuthUtil|SilentSignIn))\n",
         "", expect=7)
    edit(android_module, r"^    singleOf\(::Real(Google|Apple|Github)AuthUtil\) binds? .*\n", "", expect=3)

    app_delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(app_delegate,
         r"^import (coredevices\.firestore\.UsersDao|coredevices\.pebble\.account\.(FirestoreKnownWatchesSync|PermissionSettingsSync)"
         r"|coredevices\.util\.emailOrNull|dev\.gitlive\.firebase\.(Firebase|auth\.auth))\n",
         "", expect=6)
    edit(app_delegate,
         r"^    private val (usersDao: UsersDao|firestoreKnownWatchesSync: FirestoreKnownWatchesSync"
         r"|permissionSettingsSync: PermissionSettingsSync),\n",
         "", expect=3)
    edit(app_delegate,
         r"^        usersDao\.init\(\)\n"
         r"        GlobalScope\.launch\(Dispatchers\.Default\) \{\n"
         r"            usersDao\.initUserDevToken\(.*\)\n        \}\n"
         r"        GlobalScope\.launch\(Dispatchers\.Default\) \{\n"
         r"            Firebase\.auth\.currentUser\?\.emailOrNull\?\.let \{\n"
         r"                analyticsBackend\.setUser\(email = it\)\n            \}\n        \}\n",
         "")
    edit(app_delegate, r"^        (firestoreKnownWatchesSync|permissionSettingsSync)\.init\(\)\n", "", expect=2)

    account = "pebble/src/commonMain/kotlin/coredevices/pebble/account/PebbleAccount.kt"
    edit(account, r"^import coredevices\.firestore\.UsersDao\n", "")
    edit(account, r"^    private val usersDao: UsersDao,\n", "", expect=2)
    edit(account, r"^        usersDao\.initUserDevToken\(devPortalId\)\n", "")
    edit(account,
         r"(    override suspend fun getDevToken\(\): String\? \{\n)"
         r"        val userConfig = usersDao\.user\.firstOrNull\(\)\n"
         r"        return userConfig\?\.user\?\.rebbleUserToken \?: userConfig\?\.user\?\.pebbleUserToken \?: "
         r"(pebbleAccount\.devToken\.value)\n",
         r"\1        return \2\n")

    pebble_delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    edit(pebble_delegate, r"^import coredevices\.firestore\.UsersDao\n", "")
    edit(pebble_delegate, r"^    private val usersDao: UsersDao,\n", "")
    remove_kotlin_block(pebble_delegate, r"^            GlobalScope\.launch \{(?=\n                usersDao\.loginEvents\.collect \{)")
    edit(pebble_delegate, r"^[ \t]*usersDao\.updateLastConnectedWatch\(watch\.serial\)\n", "")

    watches = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt"
    edit(watches, r"^import coredevices\.firestore\.UsersDao\n", "")
    edit(watches,
         r"^                val usersDao: UsersDao = koinInject\(\)\n"
         r"                val user by usersDao\.user\.collectAsState\(null\)\n", "")
    edit(watches, r"val canUseDevConnection = user\?\.isAnonymousUser == false \|\| config\.watchConfig\.lanDevConnection",
         "val canUseDevConnection = config.watchConfig.lanDevConnection")

    preview = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt"
    edit(preview, r"^import coredevices\.firestore\.(PebbleUser|UsersDao)\n", "", expect=2)
    remove_kotlin_block(preview, r"^    val usersDao = object : UsersDao \{")
    edit(preview, r"^    single \{ usersDao \} bind UsersDao::class\n", "")

    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    edit(watch_module,
         r"^import coredevices\.pebble\.account\.(FirestoreKnownWatchesDao|FirestoreKnownWatchesSync"
         r"|RealFirestoreKnownWatchesSync|PermissionSettingsSync)\n",
         "", expect=4)
    edit(watch_module, r"^    single \{ FirestoreKnownWatchesDao \{ get\(\) \} \}\n", "")
    edit(watch_module, r"^    singleOf\(::RealFirestoreKnownWatchesSync\) bind FirestoreKnownWatchesSync::class\n", "")
    edit(watch_module, r"^    singleOf\(::PermissionSettingsSync\)\n", "")

    web_services = "pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt"
    edit(web_services, r"^import dev\.gitlive\.firebase\.(Firebase|auth\.auth)\n", "", expect=2)
    edit(web_services,
         r"HttpClientAuthType\.Core -> try \{\n"
         r"                Firebase\.auth\.currentUser\?\.getIdToken\(false\)\n"
         r"            \} catch \(e: Exception\) \{\n"
         r'                logger\.e\(e\) \{ "Network error fetching Firebase token" \}\n'
         r"                null\n            \}\n",
         "HttpClientAuthType.Core -> null\n")
    appstore = "pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt"
    edit(appstore, r"^import dev\.gitlive\.firebase\.(Firebase|auth\.auth)\n", "", expect=2)
    edit(appstore, r"(            PEBBLE_FEED_URL -> )\{\n                Firebase\.auth\.currentUser != null\n            \}\n",
         r"\1false\n")

    bug_report = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt"
    edit(bug_report, r"^import (coredevices\.util\.emailOrNull|dev\.gitlive\.firebase\.(Firebase|auth\.FirebaseUser|auth\.auth))\n",
         "", expect=(3, 4))
    remove_kotlin_block(bug_report, r"^fun FirebaseUser\?\.toUserProps\(\): UserProps\? =\n    this\?\.let \{")
    edit(bug_report,
         r"^        val user by Firebase\.auth\.authStateChanged\.map \{\n(?:.*\n){3}"
         r"            \.collectAsState\(Firebase\.auth\.currentUser\.toUserProps\(\)\)\n",
         "")

    # Only Rebble supports account hearts; Core store browsing stays public.

    replace_literal(web_services,
                    'getAllSources(enabledOnly = true).forEach { source ->', 'getAllSources(enabledOnly = true).filter { it.isRebbleFeed() }.forEach { source ->')
    edit(web_services,
         r"^    (?:suspend fun fetchUsersMeCore\(\): CoreUsersMe\?|override suspend fun fetchUsersMeCore\(\): CoreUsersMe\? = .*|Core,)\n", '', expect=3)
    replace_literal(web_services,
                    'HttpClientAuthType.Pebble, HttpClientAuthType.Core -> true', 'HttpClientAuthType.Pebble -> true')
    edit(web_services, r"^            HttpClientAuthType\.Core -> null\n", '')

    remove_kotlin_block(web_services, r"^@Serializable\ndata class CoreUsersMe\(")
    edit(appstore,
         r"^            PEBBLE_FEED_URL -> \{\n                (?:pebbleHttpClient\.(?:post|delete)\(.*|pebbleWebServices\.fetchUsersMeCore\(\)\?\.votedIds)\n            \}\n", '', expect=3)
    replace_literal(appstore, 'import coredevices.pebble.services.PebbleHttpClient.Companion.delete\n', '')

    replace_literal(preview, 'import coredevices.pebble.services.CoreUsersMe\n', '')
    replace_literal(preview, '        override suspend fun fetchUsersMeCore(): CoreUsersMe? = null\n', '')


def remove_firebase() -> None:
    """Remove the last uses of Firebase, so Orb builds without it or a stand-in for it.

    What was left needed a signed-in Core user, and there never is one: the Firestore setup
    nothing reads any more, the sign-in token libpebble was handed (always empty), Core's hosted
    OAuth broker for phone plugins (every call failed for want of a user) and an unused client
    for Core's firmware server. The Firebase libraries leave the build (DROPPED_ACCESSORS), and
    Orb's stand-in module for them is gone.
    """
    # Core changes one attribute of the push service that Firebase's own manifest declares. Without
    # the library this entry would declare the service, with no class behind it.
    replace_literal("androidApp/src/main/AndroidManifest.xml", """\
        <!-- App init touches credential-encrypted storage, so the process must not start in direct boot -->
        <service
            android:name="com.google.firebase.messaging.FirebaseMessagingService"
            android:directBootAware="false"
            tools:replace="android:directBootAware"
            tools:ignore="MissingClass" />
""", "")

    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    remove_kotlin_block(util_module, r"^    single<FirebaseFirestore> \{")
    edit(util_module,
         r"^import dev\.gitlive\.firebase\.(Firebase|firestore\.(FirebaseFirestore|FirebaseFirestoreSettings"
         r"|firestore|firestoreSettings|persistentCacheSettings))\n",
         "", expect=6)

    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    # libpebble's sign-in token for Core's services: always empty without a Core user. The
    # plugin OAuth broker is left out, so plugins see no OAuth bridge instead of a failing one.
    edit(watch_module,
         r"flow \{ emitAll\(Firebase\.auth\.idTokenChanged\) \}\n"
         r"[ \t]*\.map \{ try \{ it\?\.getIdToken\(false\) \}.*\n"
         r"[ \t]*\.stateIn\(GlobalScope, started = SharingStarted\.Lazily, initialValue = null\),\n"
         r"([ \t]*get\(\),\n[ \t]*get\(\),\n)[ \t]*get\(\),\n",
         r"\1")
    edit(watch_module, r"^    singleOf\(::HostedPluginOAuthApi\) bind PluginOAuthApi::class\n", "")
    edit(watch_module,
         r"^import (coredevices\.pebble\.plugin\.HostedPluginOAuthApi|dev\.gitlive\.firebase\.(Firebase|auth\.auth)"
         r"|io\.rebble\.libpebblecommon\.plugin\.PluginOAuthApi)\n",
         "", expect=4)

    remove_kotlin_block(
        "util/src/commonMain/kotlin/coredevices/api/EngDashOtaApi.kt",
        r"^class EngDashOtaApiImpl\(\n    private val baseUrl: String = BASE_URL,\n    private val appVersion: String\? = null,\n"
        r"\) : ApiClient\(CommonBuildKonfig\.USER_AGENT_VERSION\), EngDashOtaApi \{")

    # There is only the opt-in LAN transport; disabling it cancels the active server.

    lib_pebble_module = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt'
    lib_pebble = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/LibPebble.kt'
    dev_connection_manager = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/devconnection/DevConnectionManager.kt'
    pebble_device = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/PebbleDevice.kt'
    packets = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/devconnection/packets.kt'
    js_plugin_factory = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/JsPluginFactory.kt'
    js_plugin = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/JsPlugin.kt'
    plugin_manifest = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/PluginManifest.kt'
    eng_dash_ota = 'pebble/src/commonMain/kotlin/coredevices/pebble/services/EngDashOta.kt'

    edit(lib_pebble_module, r"^import io\.rebble\.libpebblecommon\.plugin\.PluginOAuthApi\n", '')
    edit(lib_pebble_module,
         r"^    (?:        )?(?:proxyTokenProvider: StateFlow<String\?>,|pluginOAuthApi: PluginOAuthApi\? = null,)\n", '', expect=2)
    edit(lib_pebble, r"^import io\.rebble\.libpebblecommon\.plugin\.PluginOAuthApi\n", '')

    edit(lib_pebble,
         r"^    (?:        )?(?:proxyTokenProvider: StateFlow<String\?>,|pluginOAuthApi: PluginOAuthApi\? = null,)\n", '', expect=2)
    replace_literal(lib_pebble, ', proxyTokenProvider, transcriptionProvider', ', transcriptionProvider')

    replace_literal(lib_pebble, ', injectedPKJSHttpInterceptors, pluginOAuthApi, strings)', ', injectedPKJSHttpInterceptors, strings)')
    replace_literal(lib_pebble_module,
                    'import io.rebble.libpebblecommon.connection.devconnection.DevConnectionCloudpebbleProxy\n', '')
    remove_kotlin_block(lib_pebble_module,
                    r"^                single \{(?=\n                    DevConnectionCloudpebbleProxy\()")
    replace_literal(lib_pebble_module,
                    '                                    get<DevConnectionCloudpebbleProxy>()', '                                    null')
    replace_literal(lib_pebble_module, ', pluginOAuthApi) }', ') }')

    replace_literal(dev_connection_manager, 'Flow<DevConnectionTransport>,', 'Flow<DevConnectionTransport?>,')
    replace_literal(dev_connection_manager, '    private val lanServer: DevConnectionServer,\n', '')

    replace_literal(lib_pebble_module, '                            lanServer = get<DevConnectionServer>(),\n', '')
    replace_literal(dev_connection_manager,
                    '/** Watches with an active dev connection (value = forceLan), resumed on reconnection. */', '/** Watches with an active LAN developer connection, resumed on reconnection. */')
    replace_literal(dev_connection_manager,
                    'val active: MutableStateFlow<Map<PebbleIdentifier, Boolean>> = MutableStateFlow<Map<PebbleIdentifier, Boolean>>(emptyMap())',
                    'val active: MutableStateFlow<Set<PebbleIdentifier>> = MutableStateFlow(emptySet())')
    replace_literal(dev_connection_manager,
                    '        val forceLan = resumer.active.value[identifier] ?: return\n        start(forceLan)', '        if (identifier in resumer.active.value) start()')
    replace_literal(dev_connection_manager, 'startDevConnection(forceLan: Boolean)', 'startDevConnection()')

    replace_literal(dev_connection_manager, 'it + (identifier to forceLan)', 'it + identifier')
    replace_literal(dev_connection_manager, '        start(forceLan)', '        start()')

    replace_literal(dev_connection_manager, 'private fun start(forceLan: Boolean)', 'private fun start()')
    replace_literal(dev_connection_manager,
                    '        // Must never complete: onCompletion below stops the transport, so a finite flow would\n        // tear the server down as soon as it emitted.\n        val transport = if (forceLan) MutableStateFlow(lanServer) else transport\n', '')
    replace_literal(dev_connection_manager,
                    '                    last = it\n                    it.start',
                    '                    last = it\n'
                    '                    if (it == null) {\n'
                    '                        resumer.active.update { active -> active - identifier }\n'
                    '                        return@collectLatest\n'
                    '                    }\n'
                    '                    it.start')
    replace_literal(dev_connection_manager,
                    '                transport.onCompletion {\n                    last?.stop()\n                }.collectLatest {', '                transport.collectLatest {')
    replace_literal(dev_connection_manager, 'import kotlinx.coroutines.flow.onCompletion\n', '')

    replace_literal(pebble_device,
                    '        /** [forceLan] ignores the lanDevConnection config and always uses the LAN server. */\n', '')
    replace_literal(pebble_device, 'startDevConnection(forceLan: Boolean = false)', 'startDevConnection()')

    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/FakeLibPebble.kt',
                    'startDevConnection(forceLan: Boolean)', 'startDevConnection()', expect=2)
    remove_kotlin_block(packets, r"^internal class ProxyAuthenticationMessage\(\n    token: String\n\): StructMappable\(\) \{")

    remove_kotlin_block(packets,
                    r"^internal class ProxyAuthenticationMessageV2\(\n    token: String\n\): StructMappable\(\) \{")
    edit(packets, r"^import io\.rebble\.libpebblecommon\.structmapper\.S(?:LongString|String)\n", '', expect=2)

    edit('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/devconnection/ServerMessageType.kt',
         r"^    ProxyAuthentication(?:V2)?\(.*\n", '', expect=2)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/devconnection/ClientMessageType.kt',
                    '    //ProxyAuthenticationRequest(0x09),\n', '')
    replace_literal(js_plugin_factory, '    private val oauthApi: PluginOAuthApi? = null,\n', '')

    replace_literal(js_plugin, '    private val oauthApi: PluginOAuthApi? = null,\n', '')
    replace_literal(js_plugin_factory, '        oauthApi = oauthApi,\n', '')

    replace_literal(js_plugin,
                    '    /** Host-side hosted OAuth, when available. Only reachable by plugins that declare a connector. */\n', '')
    replace_literal(js_plugin,
                    '    /** Wired only when the plugin declares an `oauth` connector and the host has an OAuth API. */\n    private val oauth = oauthApi?.takeIf { manifest.oauth.isNotEmpty() }\n', '')
    remove_kotlin_block(js_plugin, r"^        val oauthBridge = oauth\?\.let \{")

    replace_literal(js_plugin, ', oauthBridge,', ',', expect=2)
    replace_literal(js_plugin, '        private val oauthBridge: PluginOAuthJsBridge?,\n', '')

    replace_literal(js_plugin, '            oauthBridge?.let { engine.eval(PluginOAuthJsBridge.INSTALL_JS) }\n', '')
    replace_literal(js_plugin, '            oauthBridge?.close()\n', '')

    edit(plugin_manifest,
         r"^    /\*\*\n     \* Hosted OAuth connectors.*\n(?:     \*.*\n)*?     \*/\n    val oauth: Map<String, OAuthConnector> = emptyMap\(\),\n", '')
    edit(plugin_manifest,
         r"^/\*\*\n \* A declared hosted-OAuth connector.*\n(?: \*.*\n)*? \*/\n@Serializable\npublic class OAuthConnector internal constructor\(\)\n", '')
    replace_literal(eng_dash_ota, 'import coredevices.pebble.services.Memfault.Companion.serialForMemfault\n', '')

    replace_literal(eng_dash_ota, '                deviceSerial = watch.serialForMemfault(),\n', '')
    edit(eng_dash_ota,
         r"^/\*\*\n \* OTA update check against eng-dash.*\n \* Core devices.*\n \*/", "/** Adapts Orb's firmware source to the watch update checker. */")
    replace_literal(eng_dash_ota, 'Error checking for updates from eng-dash:', 'Error checking for firmware updates:')

    edit('util/src/commonMain/kotlin/coredevices/api/EngDashOtaApi.kt',
         r"^        (?:deviceSerial: String,|deviceMac: String\? = null)\n", '', expect=2)
    replace_literal(dev_connection_manager,
                    'import kotlinx.coroutines.flow.collectLatest\n', 'import kotlinx.coroutines.flow.collectLatest\nimport kotlinx.coroutines.flow.transformWhile\n')
    replace_literal(dev_connection_manager,
                    '                transport.collectLatest {', '                transport.transformWhile { next ->\n                    emit(next)\n                    next != null\n                }.collectLatest {')
    replace_literal(lib_pebble_module,
                    'import io.rebble.libpebblecommon.connection.devconnection.CloudpebbleProxyProtocolVersion\n', '')


def remove_analytics() -> None:
    """Remove Core's app analytics.

    Events, heartbeat counters and watch-connection states were recorded and summarised for an
    analytics backend Orb never had (its Android backend was Orb's do-nothing stand-in), so the
    work only filled the phone's database. The analytics code goes (REMOVED), with Orb's
    stand-in, and so do the database accessors of the three telemetry tables, whose tables
    drop_core_telemetry_tables() deletes.
    """
    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import coredevices\.analytics\.createAndroidAnalytics\n", "")
    edit(android_module, r"^    single \{ createAndroidAnalytics\(get\(\)\) \}\n", "")

    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.analytics\.(CoreAnalytics|HeartbeatMetricsSource|RealCoreAnalytics)\n", "", expect=3)
    edit(util_module, r"^    single \{ RealCoreAnalytics\(.*\) \} bind CoreAnalytics::class\n", "")
    edit(util_module,
         r"^    single \{ get<CoreDatabase>\(\)\.(analyticsDao|memfaultChunkDao|analyticsHeartbeatDao)\(\) \}\n", "", expect=3)

    database = "util/src/commonMain/kotlin/coredevices/database"
    edit(f"{database}/CoreDatabase.kt",
         r"^    abstract fun (analyticsDao\(\): HeartbeatStateDao|memfaultChunkDao\(\): MemfaultChunkDao"
         r"|analyticsHeartbeatDao\(\): AnalyticsHeartbeatDao)\n",
         "", expect=3)

    app_delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(app_delegate, r"^import coredevices\.analytics\.(AnalyticsBackend|CoreAnalytics|setUser)\n", "", expect=3)
    edit(app_delegate, r"^    private val (analyticsBackend: AnalyticsBackend|coreAnalytics: CoreAnalytics),\n", "", expect=2)
    edit(app_delegate,
         r"^                    add\(scope\.launch \{\n                        coreAnalytics\.processHeartbeat\(\)\n"
         r"                    \}\)\n", "")

    firmware_check = "pebble/src/commonMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateCheck.kt"
    edit(firmware_check, r"^import coredevices\.analytics\.CoreAnalytics\n", "")
    edit(firmware_check, r"^    private val coreAnalytics: CoreAnalytics,\n", "")

    asr = "pebble/src/commonMain/kotlin/coredevices/pebble/services/RebbleAsrTranscription.kt"
    edit(asr,
         r"^import coredevices\.(analytics\.CoreAnalytics|util\.transcription\.logTranscription(Failure|Success))\n",
         "", expect=3)
    edit(asr, r"^    private val analytics: CoreAnalytics,\n", "")
    edit(asr,
         r"^        val result = transcribeInner\(encoderInfo, audioFrames\)\n"
         r"        if \(result is TranscriptionResult\.Success && result\.words\.isNotEmpty\(\)\) \{\n"
         r"(?:.*\n){3}        \}\n        return result\n",
         "        return transcribeInner(encoderInfo, audioFrames)\n")
    remove_kotlin_block(asr, r"^private fun TranscriptionResult\.failureReason\(\): String = when \(this\) \{")

    deep_links = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt"
    edit(deep_links, r"^import coredevices\.analytics\.CoreAnalytics\n", "")
    edit(deep_links, r"^    private val analytics: CoreAnalytics,\n", "")
    edit(deep_links, r'^[ \t]*analytics\.logEvent\("rebble\.logged-in"\)\n', "")

    delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    edit(delegate,
         r"^import coredevices\.analytics\.(CoreAnalytics|heartbeatWatchConnectGoalName|heartbeatWatchConnectedName)\n",
         "", expect=3)
    edit(delegate, r"^    private val analytics: CoreAnalytics,\n", "")
    for flow in ("analyticsEvents", "heartbeatCounterIncrements"):
        remove_kotlin_block(delegate, rf"^            GlobalScope\.launch \{{(?=\n                libPebble\.{flow}\.collect \{{)")
    remove_kotlin_block(delegate,
                        r"^                    watches\.groupBy \{ it\.watchType\(\) \}\.forEach \{(?= \(watchType, watches\) ->)")
    remove_kotlin_block(delegate,
                        r"^            GlobalScope\.launch \{(?=\n                libPebble\.watches\.collect \{ watches ->\n"
                        r"                    val connected = watches\.filterIsInstance<CommonConnectedDevice>\(\)\.firstOrNull\(\))")


def remove_sync_manager() -> None:
    """Remove Core's queue of background sync tasks.

    It retries queued work through WorkManager, but in Orb no task type has a handler and nothing
    queues a task, so it only ever resumed an empty queue. The queue code goes (REMOVED), with its
    database accessor; drop_core_telemetry_tables() deletes its table. Core's periodic
    background sync (SyncWorker) is separate and unchanged.
    """
    edit("util/src/commonMain/kotlin/coredevices/database/CoreDatabase.kt",
         r"^    abstract fun syncTaskDao\(\): SyncTaskDao\n", "")

    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.(database\.SyncTaskDao|util\.sync\.SyncHandler|util\.sync\.SyncManager)\n",
         "", expect=3)
    edit(util_module, r"^    single \{ get<CoreDatabase>\(\)\.syncTaskDao\(\) \}\n", "")
    edit(util_module, r"^    single \{ SyncManager\(.*\n", "")

    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import coredevices\.util\.sync\.(AndroidSyncScheduler|SyncManager|SyncScheduler)\n", "", expect=3)
    edit(android_module, r"^    single<SyncScheduler> \{ AndroidSyncScheduler\(.*\n", "")

    app_delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    edit(app_delegate, r"^import coredevices\.util\.sync\.SyncManager\n", "")
    edit(app_delegate, r"^    private val syncManager: SyncManager,\n", "")
    edit(app_delegate,
         r"^        GlobalScope\.launch\(Dispatchers\.Default\) \{\n            syncManager\.resume\(\)\n        \}\n", "")


def remove_release_additions() -> None:
    """Unhook 2.0.0's account linkage, exit reporting and voice report upload.

    Keep local exit logging and Core's startup/exception fixes. Crash classification served
    only the removed persistent queue, so its platform API goes rather than returning a stub.
    """
    app = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    remove_kotlin_block(app, r"^                if \(info\.timestamp > lastReported && info\.processName == packageName\) \{")
    edit(app, r"^            // First run: only report the most recent exit, not the whole history\.\n"
         r"            val lastReported = .*\n(?:                \?: .*\n){2}", "")
    edit(app, r"^            reasons\.maxOfOrNull.*KEY_LAST_REPORTED_EXIT_TIMESTAMP.*\n", "")
    edit(app, r"^private const val KEY_LAST_REPORTED_EXIT_TIMESTAMP = .*\n", "")
    edit(app, r"^    private val (coreAnalytics: CoreAnalytics|settings: Settings) by inject\(\)\n", "", expect=2)
    edit(app, r"^import (coredevices\.analytics\.CoreAnalytics|com\.russhwolf\.settings\.(Settings|set))\n", "", expect=3)
    edit(app, r"^        // Cactus telemetry is initialized via CommonAppDelegate\.initCactus\(\)\n", "")

    delegate = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    remove_kotlin_block(delegate, r"^        GlobalScope\.launch\(Dispatchers\.Default\) \{(?=\n            Firebase\.auth\.authStateChanged\.collect)")
    edit(delegate, r"^import coredevices\.analytics\.PROP_FIREBASE_UID\n", "")
    module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(module, r"^import coredevices\.ring\.agent\.builtin_servlets\.bugreport\.BugReporter\n", "")
    edit(module, r"^    single \{ BugReporter\(get<BugReportProcessor>\(\)::newVoiceBugReport\) \}\n", "")
    edit("util/src/commonMain/kotlin/coredevices/api/EngDashOtaApi.kt",
         r"^import (coredevices\.util\.CommonBuildKonfig|io\.ktor\..*|kotlinx\.io\.IOException)\n", "", expect=8)
    screen = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt"
    edit(screen, r"^expect fun isThirdPartyTest\(\): Boolean\n", "")
    edit(screen, r"^            if \(isThirdPartyTest\(\)\) return\n", "")

    platform = "util/src/commonMain/kotlin/coredevices/util/Platform.kt"
    edit(platform, r"^    /\*\* Whether the previous run of the app ended in a crash, as opposed to being killed by the user or the OS\. \*/\n"
         r"    val previousRunCrashed: Boolean get\(\) = false\n", "")
    android = "util/src/androidMain/kotlin/coredevices/util/Platform.android.kt"
    remove_kotlin_block(android, r"^    override val previousRunCrashed: Boolean\n        get\(\) \{")
    edit(android, r"^import (android\.app\.(ActivityManager|ApplicationExitInfo)|dev\.gitlive\.firebase\.(Firebase|crashlytics\.crashlytics))\n", "", expect=4)
    ios = "util/src/iosMain/kotlin/coredevices/util/Platform.ios.kt"
    edit(ios, r"^    override val previousRunCrashed: Boolean\n        get\(\) = Firebase\.crashlytics\.didCrashOnPreviousExecution\(\)\n", "")
    edit(ios, r"^import dev\.gitlive\.firebase\.(Firebase|crashlytics\.crashlytics)\n", "", expect=2)
    edit("androidApp/src/main/AndroidManifest.xml",
         r'^        <meta-data\n            android:name="com\.google\.android\.geo\.API_KEY"\n            android:value="[^"]+" />\n', "")

    edit("settings.gradle.kts", r'^include\(":toolschema(?:gen|annotations)"\)\n', "", expect=2)
    # Remove native host build wiring as well as its source (REMOVED).
    gradle = "composeApp/build.gradle.kts"
    edit(gradle, r"^    alias\(libs\.plugins\.nativeCocoaPods\)\n", "")
    remove_kotlin_block(gradle, r'^    tasks\.register\("fixXcodeProject"\) \{')
    remove_kotlin_block(gradle, r'^    tasks\.named\("podInstall"\) \{')
    remove_kotlin_block(gradle, r"^    cocoapods \{")
    edit(gradle, r"^    // Make xcode invoke gradle from the right place\n", "")
    edit(gradle, r"^            // The binary FirebaseFirestoreInternal is static, so its C deps must be linked into\n"
         r"            // every binary that pulls in Firestore, not just the pod framework\.\n"
         r'            val grpcSlice = if \(target\.konanTarget\.name\.contains\("simulator"\)\) \{\n'
         r'                "ios-arm64_x86_64-simulator"\n            \} else \{\n'
         r'                "ios-arm64"\n            \}\n', "")
    remove_kotlin_block(gradle, r"^            listOf\(\n                \"FirebaseFirestoreGRPCCoreBinary/[^\n]*\n"
                        r"(?:.*\n){3}            \)\.forEach \{")

    # Drop dormant endpoint/credential configuration and catalog entries after their users go.
    gradle = "util/build.gradle.kts"
    edit(gradle, r'^        buildConfigField\(FieldSpec\.Type\.(?:STRING|BOOLEAN), "(?:BUG_URL|TOKEN_URL|MIXPANEL_TOKEN|WISPR_AUTH_URL|KIRINKI_URL|MEMFAULT_TOKEN|GOOGLE_\w+|APPLE_\w+|GITHUB_\w+|CACTUS_\w+)"[^\n]*\n', "", expect=17)
    remove_kotlin_block(gradle, r"^val properties = Properties\(\)\.apply \{")
    remove_kotlin_block(gradle, r"^fun gradleStringPropOrNull\(")
    edit(gradle, r"^fun gradleBooleanProp\(name: String, default: Boolean\): Boolean =\n    gradleStringPropOrNull\(name\)\?\.let \{ it == \"true\" \} \?: default\n", "")
    edit(gradle, r"^import java\.util\.Properties\n", "")
    delete_lines(gradle_files(), r"// gitlive's compile variant declares com\.google\.firebase:", at_least=2)
    edit("androidApp/build.gradle.kts", r"^ +// Crashlytics regenerates a mapping-id resource every build\n", "")
    edit("gradle.properties", r"^(?:bugUrl|tokenUrl|githubClientId|githubClientSecret|mixpanelToken|wisprAuthUrl|kirinkiUrl|memfaultToken|googleClientId|googleAuthEnabled|appleAuthEnabled|githubAuthEnabled|cactusProKey)=[^\n]*(?:\n|$)", "", expect=13)
    catalog = "gradle/libs.versions.toml"
    edit(catalog, r"^(?:googleServices|firebase[\w-]*|gms-(?:auth|location)|googleId|play-update(?:-ktx)?|crashkios|kmpnotifier|mixpanel-android|identity-google) = .*\n", "", expect=28)
    edit(catalog, r"^# (?:22\.x removed GoogleSignIn.*|Ahead of the BOM firebase-kotlin.*|NEVER downgrade below 34\.x.*|2\.x pulls firebase-ios-sdk.*)\n", "", expect=4)

    # CalendarProvider is a platform API. Keep its ownership check without a provider preference.
    calendar = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/calendar/AndroidSystemCalendar.kt"
    edit(calendar, r'^private const val GOOGLE_ACCOUNT_TYPE = "com\.google"\n', "")
    replace_literal(calendar, "The account's own primary calendar (ownerAccount == accountName), preferring a Google one:\n     * Samsung's local \"My calendar\" also matches the ownership rule and has the lowest _ID.",
                    "The first account-owned primary calendar (ownerAccount == accountName).")
    edit(calendar, r"^                    val type = cursor\.getNullableColumnIndex\(CalendarContract\.Calendars\.ACCOUNT_TYPE\)\n                        \?\.let \{ cursor\.getString\(it\) \}\n                    if \(type == GOOGLE_ACCOUNT_TYPE\) return@use id\n", "")
    set_string("pebble", "calendar_no_calendars",
               "Calendar permission is approved, but no calendars were found.\n\n Check that your calendar "
               "app allows other apps to read its calendars.",
               was="Calendar permission is approved, but no calendars were found.\n\n Is sharing enabled in the "
                   "Google Calendar app? See: Settings -&gt; General -&gt; Share Google Calendar data with other apps")
    replace_literal('composeApp/build.gradle.kts', '            implementation(libs.androidx.credentials)\n', '')

    edit(catalog,
         r"^(?:androidx-credentials|mcp|glance|kmpMaps|modelcontextprotocol-(?:client|core|server)|androidx-glance(?:-material3)?|swmansion-kmpMaps-core|cactus-lm-weights) = .*\n", '', expect=12)
    replace_literal(catalog, '# Cactus model checkpoints\n', '')

    replace_literal('composeApp/build.gradle.kts',
                    '        commonTest.dependencies {\n            implementation(libs.kotlin.test)\n',
                    '        commonTest.dependencies {\n            implementation(libs.kotlin.test)\n            implementation(libs.settings.test)\n')


def remove_library_telemetry() -> None:
    """Remove libpebble's unused event bus and plugin heartbeat counters.

    Per-app network usage and action history are local user-visible features and stay.
    System data logging still acknowledges watch batches, discarding non-health data.
    """
    base = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"
    plugin = f"{base}/plugin/PluginClient.kt"
    edit(plugin, r"^import io\.rebble\.libpebblecommon\.LibPebbleAnalytics\n", "")
    remove_kotlin_block(plugin, r"^public object PluginHeartbeatCounters \{")
    remove_kotlin_block(plugin, r"^    private fun count\(")
    edit(plugin, r"^    private val analytics: LibPebbleAnalytics,\n", "")
    edit(plugin, r"^        count\(caller, target\.pluginUuid, PluginHeartbeatCounters\..*\n", "", expect=2)
    replace_literal(plugin, "never prompts, isn't counted.", "never prompts.")

    module = f"{base}/di/LibPebbleModule.kt"
    edit(module, r"^import io\.rebble\.libpebblecommon\.(LibPebbleAnalytics|RealLibPebbleAnalytics|connection\.(AnalyticsEvents|ConnectionFailureHandler|RealConnectionFailureHandler))\n", "", expect=5)
    remove_kotlin_block(module, r"^internal interface ConnectionAnalyticsLogger \{")
    remove_kotlin_block(module, r"^internal class RealConnectionAnalyticsLogger\(")
    remove_kotlin_block(module, r"^internal fun LibPebbleAnalytics\.logWatchEvent\(")
    edit(module, r"^    (?:override )?val analyticsLogger: ConnectionAnalyticsLogger.*\n", "", expect=2)
    edit(module, r"^                singleOf\(::RealConnectionFailureHandler\) bind ConnectionFailureHandler::class\n", "")
    edit(module, r"^                    scopedOf\(::RealConnectionAnalyticsLogger\) bind ConnectionAnalyticsLogger::class\n", "")
    edit(module, r"^                singleOf\(::RealLibPebbleAnalytics\) binds arrayOf\(\n(?:.*\n){2}                \)\n", "")
    # LibPebble3 loses its analytics parameter below, so its positional call loses one get().
    edit(module, r"^(                    LibPebble3\(\n)                        get\(\),\n", r"\1")

    lib = f"{base}/connection/LibPebble.kt"
    replace_literal(lib, "Contacts, AnalyticsEvents, HealthApi", "Contacts, HealthApi")
    edit(lib, r"^public data class AnalyticsEvent internal constructor\(\n(?:    .*\n){2}\)\n", "")
    remove_kotlin_block(lib, r"^public interface AnalyticsEvents \{")
    edit(lib, r"^    private val analytics: AnalyticsEvents,\n", "")
    replace_literal(lib, "Contacts by contacts, AnalyticsEvents by analytics,", "Contacts by contacts,")
    edit(lib, r"^    public fun upload(?:MemfaultChunk|AnalyticsHeartbeat)\(.*\n", "", expect=2)
    fake = f"{base}/connection/FakeLibPebble.kt"
    edit(fake, r"^    override val (?:analyticsEvents: Flow<AnalyticsEvent>|heartbeatCounterIncrements: Flow<String>)\n        get\(\) = flow \{ \}\n", "", expect=2)
    manager = f"{base}/connection/WatchManager.kt"
    edit(manager, r"^import io\.rebble\.libpebblecommon\.(LibPebbleAnalytics|di\.logWatchEvent)\n", "", expect=2)
    edit(manager, r"^    private val (?:analytics: LibPebbleAnalytics|connectionFailureHandler: ConnectionFailureHandler),\n", "", expect=2)
    remove_kotlin_block(manager, r"^    private fun Watch\.logAnalyticsEvent\(")
    pairing = f"{base}/connection/bt/ble/pebble/PebblePairing.kt"
    edit(pairing, r"^import io\.rebble\.libpebblecommon\.di\.ConnectionAnalyticsLogger\n", "")
    edit(pairing, r"^// *analytics\.logEvent\(.*\n", "", expect=3)

    datalogging = f"{base}/datalogging/Datalogging.kt"
    remove_kotlin_block(datalogging, r"^            // Handle system-app datalogging tags\n            when \(tag\) \{")
    remove_kotlin_block(datalogging, r"^    companion object \{")
    remove_kotlin_block(datalogging, r"^internal class MemfaultChunk : StructMappable\(\) \{")
    edit(datalogging, r"^    private val webServices: WebServices,\n", "")
    edit(datalogging, r"^import io\.rebble\.libpebblecommon\.(connection\.WebServices|structmapper\.(SBytes|SUInt|StructMappable)|util\.(DataBuffer|Endian))\n", "", expect=6)
    # Chat counted every message, and timed the iOS shortcut.
    edit(lib, r"^public data class HeartbeatDuration internal constructor\(\n(?:    .*\n){2}\)\n\n", "")
    edit(fake, r"^    override val heartbeatDurations: Flow<HeartbeatDuration>\n        get\(\) = .*\n", "")
    chat = f"{base}/chat/ChatManager.kt"
    edit(chat, r"^import io\.rebble\.libpebblecommon\.LibPebbleAnalytics\n", "")
    edit(chat, r"^    private val analytics: LibPebbleAnalytics,\n", "")
    replace_literal(chat, """\
        val sent = platform.send(number, text)
        countSend(source, if (sent) "success" else "failed")
        return sent
""", "        return platform.send(number, text)\n")
    edit(chat, r"^    private fun countSend\(.*\n\n", "")
    edit(chat, r"^                countSend\(SEND_SOURCE_REPLY, .*\n", "")
    replace_literal(chat, """\
            val recipients = reply.recipients.await() ?: run {
                return@sendForWatch false
            }
""", "            val recipients = reply.recipients.await() ?: return@sendForWatch false\n")
    edit(chat, r"^        analytics\.incrementHeartbeatCounter\(\n.*\n        \)\n", "")
    replace_literal(chat, "text: String, source: String): Boolean", "text: String): Boolean")
    edit(chat, r"(send\(.*), SEND_SOURCE_\w+\)", r"\1)", expect=3)
    edit(chat, r'^        private const val SEND_SOURCE_(?:WATCH|REPLY) = .*\n', "", expect=2)
    edit(chat, r'^\n        /\*\* \[sendChatMessage\], which only Index uses\. \*/\n        private const val SEND_SOURCE_API = "api"\n', "")
    queue = f"{base}/chat/ShortcutTaskQueue.kt"
    edit(queue, r"^import io\.rebble\.libpebblecommon\.LibPebbleAnalytics\n", "")
    edit(queue, r"^    private val analytics: LibPebbleAnalytics,\n", "")
    edit(queue, r"^ *(?:if \(result != null\) )?analytics\..*\n", "", expect=4)
    edit(queue, r"^            val pickedUpAt = .*\n", "")
    edit(queue, r'^            val outcome = when \(result\?\.success\) \{\n(?:                .*\n){3}            \}\n', "")
    ios_chat = "libpebble3/src/iosMain/kotlin/io/rebble/libpebblecommon/chat/IosChatPlatform.kt"
    edit(ios_chat, r"^import io\.rebble\.libpebblecommon\.LibPebbleAnalytics\n", "")
    edit(ios_chat, r"^    private val analytics: LibPebbleAnalytics,\n", "")
    replace_literal(ios_chat, "ShortcutTaskQueue(::postTrigger, ::removeTrigger, analytics)", "ShortcutTaskQueue(::postTrigger, ::removeTrigger)")
    edit(ios_chat, r"^        analytics\.logEvent\(.*\n", "")
    tests = "libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/chat/ShortcutTaskQueueTest.kt"
    edit(tests, r"^import (?:io\.rebble\.libpebblecommon\.LibPebbleAnalytics|kotlin\.time\.Duration)\n", "", expect=2)
    edit(tests, r"^    private val analytics = RecordingAnalytics\(\)\n", "")
    replace_literal(tests, ", analytics = analytics)", ")")
    edit(tests, r"^        assertEquals\(.*analytics\.(?:counters|durations)\)\n", "", expect=8)
    remove_kotlin_block(tests, r"^private class RecordingAnalytics : LibPebbleAnalytics \{")
    delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    remove_kotlin_block(delegate, r"^            GlobalScope\.launch \{(?=\n                libPebble\.heartbeatDurations\.collect)")

    tests = "libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/plugin/PluginClientTest.kt"
    edit(tests, r"^import io\.rebble\.libpebblecommon\.LibPebbleAnalytics\n", "")
    remove_kotlin_block(tests, r"^private class CountingAnalytics : LibPebbleAnalytics \{")
    edit(tests, r"^    private val analytics = CountingAnalytics\(\)\n", "")
    replace_literal(tests, "running, analytics, logs)", "running, logs)")
    for method in ("appInvocationsAreCountedSeparately", "readingCountsAnObservation"):
        remove_kotlin_block(tests, rf"^    @Test\n    fun {method}\(\) = runTest \{{")
    edit(tests, r"^        assertEquals\(.*analytics\.counters\)\n", "", expect=3)
    replace_literal(tests, "theHostInvokesWithoutCallerPermissionsAndIsCounted", "theHostInvokesWithoutCallerPermissions")
    replace_literal(tests, "aProbeNeverPromptsAndIsNotCounted", "aProbeNeverPrompts")
    tests = "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/WatchManagerTest.kt"
    edit(tests, r"^import io\.rebble\.libpebblecommon\.(LibPebbleAnalytics|di\.ConnectionAnalyticsLogger)\n", "", expect=2)
    for variable, interface in (("analyticsLogger", "ConnectionAnalyticsLogger"),
                                ("connectionFailureHandler", "ConnectionFailureHandler"),
                                ("analytics", "LibPebbleAnalytics")):
        remove_kotlin_block(tests, rf"^        val {variable} = object : {interface} \{{")
    edit(tests, r"^        override val analyticsLogger: ConnectionAnalyticsLogger,\n", "")
    edit(tests, r"^ +(?:analyticsLogger|connectionFailureHandler|analytics) = \w+,\n", "", expect=3)
    for method in ("uploadMemfaultChunk", "uploadAnalyticsHeartbeat"):
        remove_kotlin_block(tests, rf"^        override fun {method}\(")


def ask_before_chat() -> None:
    """Pebble Chat sends text messages from the watch, so it waits until the user wants it.

    Core asks for the SMS permission together with the others after the first connection, badges
    the settings until it is given, and copies the phone's starred contacts to the watch at once.
    Here Chat's own settings entry asks, and nothing is copied before that. The phone-side call
    that let Core's ring send messages goes too, so only the watch's Chat app can send one, and
    only to the contacts listed in Chat's settings.
    """
    edit("pebble/src/androidMain/kotlin/coredevices/pebble/PebbleAndroidDelegate.kt",
         r"^            Permission\.SendSms,\n", "")
    dialog = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/ChatSetupDialog.kt"
    edit(dialog, r"^import (coredevices\.analytics\.CoreAnalytics|org\.koin\.compose\.koinInject)\n", "", expect=2)
    edit(dialog, r"^    val analytics: CoreAnalytics = koinInject\(\)\n    LaunchedEffect\(Unit\) \{\n"
                 r"        analytics\.logEvent\(.*\n    \}\n", "")
    base = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"
    chat = f"{base}/chat/ChatManager.kt"
    replace_literal(chat, """\
    /** Once, the first time the OS's starred contacts can be read. */
    private fun seedFromStarredContacts() {
        if (settings.getBoolean(KEY_SEEDED, false)) return
""", """\
    /** Once, the first time Chat is ready and the OS's starred contacts can be read. */
    private fun seedFromStarredContacts() {
        if (chatAvailability.value != ChatAvailability.Ready) return
        if (settings.getBoolean(KEY_SEEDED, false)) return
""")
    edit(chat, r"^    override suspend fun sendChatMessage\(.*\n\n", "")
    edit(f"{base}/chat/Chat.kt", r"^    public suspend fun sendChatMessage\(.*\n\n", "")
    edit(f"{base}/connection/FakeLibPebble.kt", r"^    override suspend fun sendChatMessage\(.*\n", "")
    # A message costs money, so the number has to be one the user picked.
    replace_literal(chat, """\
        val name = contactDao.getAll().firstOrNull { it.number == number }?.name ?: number
""", """\
        val name = contactDao.getAll().firstOrNull { it.number == number }?.name
        if (name == null) {
            logger.w { "Chat send from watch to a number that isn't a Chat contact" }
            return failed(strings.value.resultFailed)
        }
""")
    # "Rejected forever" opens Android's settings page, so it may only stand for a tap without a dialog.
    requester = "util/src/androidMain/kotlin/coredevices/util/AndroidPermissionRequester.kt"
    replace_literal(requester, "        return suspendCancellableCoroutine { continuation ->\n", """\
        val refusedBefore = permissions.any { ActivityCompat.shouldShowRequestPermissionRationale(activity, it) }
        val asked = kotlin.time.TimeSource.Monotonic.markNow()
        return suspendCancellableCoroutine { continuation ->
""")
    replace_literal(requester, """\
                    ActivityCompat.shouldShowRequestPermissionRationale(activity, it)
                }
""", """\
                    ActivityCompat.shouldShowRequestPermissionRationale(activity, it)
                }.unlessDialogWasShown(refusedBefore, asked.elapsedNow()) { hintAtAndroidSettings(activity) }
""")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt", """\
                    action = { nav.navigateTo(PebbleNavBarRoutes.PermissionsRoute) },
                    badge = if (coreConfig.hidePermissionWarningBadges) null else "1",
                    show = { Permission.SendSms in missingPermissions },
                ) },
""", """\
                    action = {
                        if (uiContext != null) scope.launch {
                            // No dialog came, as after two refusals: only Android's settings page helps.
                            if (permissionRequester.requestPermission(Permission.SendSms, uiContext) ==
                                coredevices.util.PermissionResult.RejectedForever) {
                                permissionRequester.openPermissionsScreen(uiContext)
                            }
                            libPebble.doStuffAfterPermissionsGranted()
                        }
                    },
                    show = { chatAvailability == ChatAvailability.NeedsPermission },
                ) },
""")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt",
                    "                navBarNav?.let { nav -> basicSettingsActionItem(\n"
                    "                    title = SettingsText(Res.string.chat_sms_permission_missing),",
                    "                navBarNav?.let { basicSettingsActionItem(\n"
                    "                    title = SettingsText(Res.string.chat_sms_permission_missing),")
    set_string("pebble", "chat_sms_permission_missing", "Send text messages from the watch",
               was="SMS permission missing")
    set_string("util", "permission_description_send_sms",
               "Allow the Chat app on your watch to send text messages through this phone. They go to the "
               "contacts you choose, and your mobile plan's charges apply.",
               was="To send messages to your Chat contacts from your watch")


def name_orb_in_strings() -> None:
    """Texts that send the user to "the Pebble app" mean this one."""
    for name, was in (
        ("perm_request_wants_review", "Wants to %1$s. Review them in the Pebble app."),
        ("perm_request_wants_one", "Wants a permission. Review it in the Pebble app."),
        ("perm_request_wants_many", "Wants %1$d permissions. Review them in the Pebble app."),
        ("watch_chat_not_set_up", "Set up Chat in the Pebble app"),
    ):
        set_string("pebble", name, was.replace("the Pebble app", "Orb"), was=was)
    set_string("util", "permission_description_background_location",
               "To power watchfaces using location for e.g. weather, while Orb is running in the background",
               was="To power watchfaces using location for e.g. weather, while the Pebble app is running in the background")
    # Shown until the string resources are loaded.
    replace_literal("libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/LibPebbleStrings.kt",
                    'chatNotSetUp: String = "Set up Chat in the Pebble app"', 'chatNotSetUp: String = "Set up Chat in Orb"')


def ignore_sideloaded_image_urls() -> None:
    """Don't load pictures from addresses in a sideloaded app's package.

    Core shows them in the locker list, so an app that was never allowed online could learn when
    and from where its user opens the list. Store apps' pictures come from the store.
    """
    pbw = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/disk/pbw/PbwApp.kt"
    replace_literal(pbw, "    val images = info.images\n", "")
    replace_literal(pbw, """\
            screenshotImageUrl = images?.screenshot,
            listImageUrl = images?.list,
            listImageTintable = images?.listTintable == true,
""", "")
    replace_literal(pbw, "        // No binaries; the rows only carry the images, as store plugins' do.\n",
                    "        // No binaries, only a row for each platform, as store plugins have.\n")
    tests = "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/disk/pbw/PbwAppVariantTest.kt"
    replace_literal(tests, "fun manifestImagesGoOnEveryBinaryPlatform()", "fun manifestImagesAreNotLoaded()")
    replace_literal(tests, 'it.screenshotImageUrl == "https://s" && it.listImageUrl == "https://l" && it.listImageTintable',
                    "it.screenshotImageUrl == null && it.listImageUrl == null && !it.listImageTintable")
    replace_literal(tests, "fun pluginOnlyPbwGetsImageRowsForEveryPlatform()", "fun pluginOnlyPbwGetsRowsForEveryPlatform()")
    replace_literal(tests, 'it.listImageUrl == "https://l" && it.screenshotImageUrl == "https://s"',
                    "it.listImageUrl == null && it.screenshotImageUrl == null")


def remove_dead_leftovers() -> None:
    """Remove code that nothing calls any more (REMOVED), found with R8's list of unused classes.

    - Message types of the removed cloud speech service, and an unused OAuth client.
    - Core's OAuth integrations (they served the removed ring's apps): nothing asks for the
      launcher, so the redirect handler only swallowed links whose host is "oauth". Such links now
      reach the normal link handling, which ignores them.
    - The persistent task queue behind the removed telemetry uploads.
    - A null speech service, the Firestore watch record, the Firestore user config record and an
      unused permission helper.
    """
    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import coredevices\.util\.integrations\.(AndroidOAuthLauncher|OAuthLauncher)\n", "", expect=2)
    edit(android_module, r"^    singleOf\(::AndroidOAuthLauncher\) bind OAuthLauncher::class\n", "")
    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.util\.OAuthRedirectHandler\n", "")
    edit(util_module, r"^    singleOf\(::OAuthRedirectHandler\)\n", "")

    main_activity = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt"
    edit(main_activity, r"^import coredevices\.util\.OAuthRedirectHandler\n", "")
    edit(main_activity, r"^    private val oAuthRedirectHandler: OAuthRedirectHandler by inject\(\)\n", "")
    # Its body always runs now.
    unwrap_kotlin_block(main_activity, "        if (!oAuthRedirectHandler.handleOAuthRedirect(uri)) {\n")

    # Android posts the real notifications and PendingIntents directly; the watch sink is empty.

    permission_request_notifier = 'pebble/src/commonMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.kt'
    firmware_update_ui_tracker = 'pebble/src/commonMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.kt'
    common_app_delegate = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt'
    pebble_app_delegate = 'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt'
    platform_android = 'util/src/androidMain/kotlin/coredevices/util/Platform.android.kt'
    platform = 'util/src/commonMain/kotlin/coredevices/util/Platform.kt'
    health_records = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/health/HealthRecords.kt'
    health = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/health/Health.kt'

    edit(permission_request_notifier,
         r"^import coredevices\.util\.(?:WatchNotifier|WatchNotificationAction|setWatchNotificationActionHandler)\n", '', expect=3)
    replace_literal(permission_request_notifier, '    private val watchNotifier: WatchNotifier,\n', '')

    edit(firmware_update_ui_tracker,
         r"^import coredevices\.util\.(?:WatchNotifier|WatchNotificationAction|setWatchNotificationActionHandler)\n", '', expect=2)
    replace_literal(firmware_update_ui_tracker, '    private val watchNotifier: WatchNotifier,\n', '')

    edit(common_app_delegate,
         r"^import coredevices\.util\.(?:WatchNotifier|WatchNotificationAction|setWatchNotificationActionHandler)\n", '')
    replace_literal(common_app_delegate, '    private val watchNotifier: WatchNotifier,\n', '')

    remove_kotlin_block(permission_request_notifier,
                    r"^    /\*\* Before the watch connects.*\*/\n    fun registerWatchActions\(")
    replace_literal(permission_request_notifier, '                watchNotifier.remove(watchKey(appUuid))\n', '')

    replace_literal(permission_request_notifier, 'import kotlinx.serialization.json.Json\n', '')

    edit(permission_request_notifier,
         r"^        private fun watchKey\(.*\n\n        private fun watchActionType\(.*\n", '')
    remove_kotlin_block(permission_request_notifier, r"^        private fun decodeWatchActionData\(")

    replace_literal(firmware_update_ui_tracker,
                    '        val actions = if (showUpdateAction) {\n            listOf(WatchNotificationAction("Update Now", FIRMWARE_UPDATE_NOW_WATCH_ACTION, identifier.asString))\n        } else {\n            emptyList()\n        }\n        watchNotifier.send(watchKey(key), title, body, actions)', '')
    replace_literal(firmware_update_ui_tracker, '            watchNotifier.remove(watchKey(notificationKey))\n', '')

    replace_literal(firmware_update_ui_tracker, '    private fun watchKey(key: Int) = "firmware-update/$key"\n', '')
    replace_literal(firmware_update_ui_tracker,
                    'const val FIRMWARE_UPDATE_NOW_WATCH_ACTION = "firmware_update_now"\n', '')
    edit(pebble_app_delegate,
         r"^import (?:coredevices\.pebble\.firmware\.FIRMWARE_UPDATE_NOW_WATCH_ACTION|coredevices\.util\.setWatchNotificationActionHandler)\n", '', expect=2)
    remove_kotlin_block(pebble_app_delegate,
                    r"^        libPebble\.setWatchNotificationActionHandler\(")
    replace_literal(pebble_app_delegate, '        permissionRequestNotifier.registerWatchActions()\n', '')

    edit(android_module, r"^import coredevices\.util\.(?:NoOpWatchNotifier|WatchNotifier)\n", '', expect=2)
    replace_literal(android_module, '    singleOf(::NoOpWatchNotifier) bind WatchNotifier::class\n', '')

    # Unreferenced library definitions; live health parsers and platform health sync stay.

    remove_kotlin_block(platform_android, r"^    companion object \{")
    replace_literal(platform_android, 'import kotlinx.coroutines.flow.MutableSharedFlow\n', '')

    remove_kotlin_block(platform, r"^    companion object \{")
    replace_literal(platform, 'import kotlinx.coroutines.channels.Channel\n', '')

    remove_kotlin_block(health_records, r"^internal data class StepsRecord\(")
    remove_kotlin_block(health_records, r"^internal data class OverlayRecord\(")

    remove_kotlin_block(health_records, r"^internal class RawStepsRecord : StructMappable\(\) \{")
    remove_kotlin_block(health_records, r"^internal class RawOverlayRecord : StructMappable\(\) \{")

    edit(health_records,
         r"^import io\.rebble\.libpebblecommon\.(?:structmapper\.(?:SUByte|SUInt|SUShort|StructMappable)|util\.Endian)\n", '', expect=5)
    remove_kotlin_block(health, r"^/\*\* [^\n]* \*/\ninternal data class StackedSleepData\(")

    remove_kotlin_block(health, r"^/\*\* [^\n]* \*/\ninternal data class WeeklyAggregatedData\(")
    remove_kotlin_block(health, r"^/\*\* [^\n]* \*/\ninternal data class SleepSegment\(")

    remove_kotlin_block(health, r"^/\*\* [^\n]* \*/\ninternal data class DailySleepData\(")
    remove_kotlin_block('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/XMLHTTPRequestManager.kt',
                    r"^@Serializable\ninternal data class CompleteXHRResponse\(")
    remove_kotlin_block('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/calendar/CalendarEvent.kt',
                    r"^internal data class EventRecurrenceRule\(")
    replace_literal(common_app_delegate, '    private val pebbleAccountProvider: PebbleAccountProvider,\n', '')

    replace_literal(common_app_delegate, 'import coredevices.pebble.services.PebbleAccountProvider\n', '')
    replace_literal(permission_request_notifier,
                    'notify(notificationFor(appUuid, keys))', 'notifyPermissionRequest(appContext, notificationFor(appUuid, keys))')
    remove_kotlin_block(permission_request_notifier, r"^    private fun notify\(")


def harden_release_manifest() -> None:
    """Take out of the release what it should never have exported.

    - Compose's PreviewActivity: a development tool, exported without a permission, that renders
      any composable an intent names. It comes with the tooling library the modules declare for
      every build; the release manifest drops it.
    - The cloud.repebble.com/githubAuth link: the landing point of Core's GitHub sign-in, removed
      with Core's account (remove_core_account()). Its handler did nothing, and Orb can't verify
      Core's domain for app links anyway.
    """
    manifest = "androidApp/src/main/AndroidManifest.xml"
    edit(manifest, r"^    </application>\n",
         '        <activity\n'
         '            android:name="androidx.compose.ui.tooling.PreviewActivity"\n'
         '            tools:node="remove" />\n'
         '        <activity\n'
         '            android:name="org.jetbrains.androidx.compose.ui.tooling.PreviewActivity"\n'
         '            tools:node="remove" />\n'
         "    </application>\n")
    edit(manifest,
         r'^            <intent-filter android:autoVerify="true">\n(?:.*\n)*?'
         r'                <data android:path="/githubAuth" />\n            </intent-filter>\n', "")

    deep_links = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt"
    remove_kotlin_block(deep_links, r'^            uri\.scheme == "https" \|\| uri\.scheme == "http" -> \{')
    remove_kotlin_block(deep_links, r"^    private fun handleGithubAuth\(uri: Uri\): Boolean \{")
    edit(deep_links, r"^        private const val GITHUB_OAUTH_CALLBACK_(HOST|PATH): String = .*\n", "", expect=2)


def remove_help_page() -> None:
    """Remove "Getting Started & Troubleshooting": Core's guide to its own app.

    The guide lives in Core's Intercom help centre and describes Core's app, accounts and
    support, much of which Orb doesn't have. The in-app page viewer that showed it had no other
    use and goes too.
    """
    remove_setting("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt",
                   "settings_getting_started")
    nav_host = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt"
    remove_kotlin_block(nav_host, r"^[ \t]*composable<CommonRoutes\.TroubleshootingRoute> \{")
    edit(nav_host, r"^import coredevices\.ui\.GenericWebViewScreen\n", "")
    edit("util/src/commonMain/kotlin/CommonRoutes.kt",
         r"^    @Serializable\n    data object TroubleshootingRoute : CoreRoute\n\n", "")


def remove_debug_receivers() -> None:
    """Take Core's adb test hooks out of the app.

    Three broadcast receivers let a shell user attach an emulated watch, start the LAN developer
    connection and write any app setting. Only the shell and the system could send to them
    (android.permission.DUMP), but they are test tooling, not features. A pairing logger wrote
    every Bluetooth pairing request, its key included, into the log that Share Logs sends.
    """
    edit("androidApp/src/main/AndroidManifest.xml",
         r"^\n        <!--\n            Attaches a QEMU emulator watch for automated testing\.(?:.*\n)*?"
         r'                <action android:name="coredevices\.coreapp\.SET_SETTING" />\n'
         r"            </intent-filter>\n        </receiver>\n", "")
    main_application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    edit(main_application, r"^import coredevices\.coreapp\.util\.registerBluetoothPairingDebugLogger\n", "")
    edit(main_application, r"^        registerBluetoothPairingDebugLogger\(this\)\n", "")


def remove_qa_flag() -> None:
    """Remove Core's QA build flag. Builds without the QA variable got QA, so it was always on.

    The screens it gated are Orb's own first-run and log-sharing screens and stay, without the
    condition. What else read it was unused: a bug-report button nothing shows, and a request for
    storage permissions the app doesn't declare.
    """
    nav_host = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt"
    unwrap_kotlin_block(nav_host, "        if (CommonBuildKonfig.QA) {\n")
    edit(nav_host, r"^import coredevices\.util\.CommonBuildKonfig\n", "")
    button = "util/src/commonMain/kotlin/BugReportButton.kt"
    remove_kotlin_block(button, r"^@Composable\nfun BugReportButton\(")
    edit(button, r"^import (?:androidx\.compose\..*|coredevices\.util\.CommonBuildKonfig|kotlinx\.serialization\.json\.Json|org\.koin\.compose\.koinInject)\n", "", expect=10)
    edit(button, r"^private val jsonPretty = Json \{\n(?:.*\n)*?\}\n\n", "")

    edit("util/src/androidMain/kotlin/coredevices/util/AndroidPermissionRequester.kt",
         r"^    Permission\.ExternalStorage -> if \(.*\n(?:.*\n)*?    \} else emptyList\(\)\n", "")
    edit("util/src/commonMain/kotlin/coredevices/util/Permission.kt", r"^    ExternalStorage,\n", "")
    edit("util/src/commonMain/kotlin/coredevices/util/PermissionRequester.kt",
         r"^    Permission\.ExternalStorage -> .*\n", "", expect=2)
    edit("util/src/iosMain/kotlin/coredevices/util/IosPermissionRequester.kt",
         r"^[ \t]*Permission\.ExternalStorage -> .*\n", "", expect=2)

    gradle = "util/build.gradle.kts"
    edit(gradle, r'^val enableQa = .*\n', "")
    edit(gradle, r'^[ \t]*buildConfigField\(FieldSpec\.Type\.BOOLEAN, "QA", enableQa\.toString\(\)\)\n', "")


def block_cleartext() -> None:
    """Allow encrypted connections only. Orb itself only ever uses HTTPS; Core allowed plain HTTP
    so that watchapps' own code and settings pages could reach servers that don't offer HTTPS.

    The network security config decides this for the whole app, the WebViews included, and
    makes the manifest's usesCleartextTraffic meaningless, so that attribute goes.
    """
    edit("androidApp/src/main/res/xml/network_security_config.xml",
         r"^    <!-- This overrides android:usesCleartextTraffic in the manifest, which is ignored whenever a\n"
         r"         network security config is present\. -->\n"
         r'^    <base-config cleartextTrafficPermitted="true">\n',
         '    <!-- HTTPS only, for Orb and for watchapps. -->\n'
         '    <base-config cleartextTrafficPermitted="false">\n')
    edit("androidApp/src/main/AndroidManifest.xml", r'^        android:usesCleartextTraffic="true"\n', "")


def opt_in_memory_protections() -> None:
    """Opt in to hardware memory tagging and to zeroed native heap allocations.

    memtagMode has Android run Orb with memory tagging on phones that have it switched on. In sync
    mode an access to the native heap with the wrong tag stops the process where it happens. With
    nativeHeapZeroInitialized Android's allocator zeroes the memory that native code asks for.
    Android 12 and newer read both from <application>. tools/check_apk.py looks for both in the
    release APK, and tools/accrescent_rules.py in the APK set for Accrescent.
    """
    edit("androidApp/src/main/AndroidManifest.xml", r'^(        android:name="\.MainApplication"\n)',
         r"\1"
         '        android:memtagMode="sync"\n'
         '        android:nativeHeapZeroInitialized="true"\n')


def set_backup_rules() -> None:
    """Back up what a new phone needs to have Orb as it was, and nothing else.

    Android's backup, Seedvault on GrapheneOS, is how the locker moves to a new phone: Orb has
    no account to keep it in. Orb's rules (the overlay's res/xml files, replacing Core's, which
    only excluded Firebase sign-in files) say what is copied and why. The manifest states the
    decision to allow backup at all.
    """
    # RestoredDataTest (overlay, androidApp/src/androidTest) checks on a device what a restore
    # brings: Keystore-encrypted values from another phone, and Core's database schema.
    gradle = "androidApp/build.gradle.kts"
    edit(gradle, r"^(    androidTestImplementation\(libs\.kotlin\.test\)\n)",
         r'\1'
         r"    androidTestImplementation(libs.room.testing)\n"
         r"    androidTestImplementation(libs.sqlite.bundled)\n")
    with (APP / gradle).open("a") as file:
        file.write('\n// Room\'s MigrationTestHelper reads the exported schemas from the test\'s assets.\n'
                   'android.sourceSets.getByName("androidTest").assets.srcDirs("../util/schema", "../libpebble3/schema")\n')
    edit("androidApp/src/main/AndroidManifest.xml", r"^(    <application\n)",
         "    <!-- Backup is allowed on purpose: it is how Orb's data reaches a new phone, since there\n"
         "         is no account to keep it in. res/xml/data_extraction_rules.xml says what it copies. -->\n"
         r"\1")


def drop_core_telemetry_tables() -> None:
    """Drop four tables of Core's app database that nothing reads or writes in Orb.

    They queued Memfault diagnostics, analytics heartbeats and their state, and the removed sync
    tasks. The database moves to version 12, which deletes them; Room stores its schema in
    overlay/util/schema.
    """
    database = "util/src/commonMain/kotlin/coredevices/database/CoreDatabase.kt"
    edit(database,
         r"^        (?:HeartbeatStateEntity|MemfaultChunkEntity|AnalyticsHeartbeatEntity|SyncTaskEntity)::class,\n",
         "", expect=4)
    edit(database, r"^    version = 11,\n", "    version = 12,\n")
    edit(database, r"^(        AutoMigration\(from = 10, to = 11\),\n)",
         r"\1        AutoMigration(from = 11, to = 12, spec = DropCoreTelemetryTables::class),\n")
    edit(database, r"^(import androidx\.room\.Database\n)", r"\1import androidx.room.DeleteTable\n")
    edit(database, r"^(import androidx\.room\.TypeConverters\n)",
         r"\1import androidx.room.migration.AutoMigrationSpec\n")
    with (APP / database).open("a") as file:
        file.write(
            "\n// Orb: Core's telemetry upload queues and sync tasks, which nothing in Orb uses.\n"
            "@DeleteTable.Entries(\n"
            '    DeleteTable(tableName = "HeartbeatStateEntity"),\n'
            '    DeleteTable(tableName = "memfault_chunks"),\n'
            '    DeleteTable(tableName = "analytics_heartbeats"),\n'
            '    DeleteTable(tableName = "sync_tasks"),\n'
            ")\n"
            "class DropCoreTelemetryTables : AutoMigrationSpec\n"
        )


def remove_google_fit() -> None:
    """Remove what is left of Google Fit: a function that opened the app or its Play Store page,
    which nothing calls since its setting went, and the health library's request to see it."""
    settings_screen = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt"
    edit(settings_screen, r"^expect fun openGoogleFitApp\(uiContext: PlatformUiContext\?\)\n\n", "")
    remove_kotlin_block("pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.android.kt",
                        r"^actual fun openGoogleFitApp\(")
    remove_kotlin_block("pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.ios.kt",
                        r"^actual fun openGoogleFitApp\(")
    edit("androidApp/src/main/AndroidManifest.xml", r"^(    <application\n)",
         '    <queries>\n'
         '        <package android:name="com.google.android.apps.fitness" tools:node="remove" />\n'
         '    </queries>\n'
         r"\1")


def harden_orb_release() -> None:
    """Release input, IPC, permission and credential boundaries."""
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        '    fun confirmPendingFirmwareSideload()',
        '    fun confirmPendingFirmwareSideload(expected: PendingFirmwareSideload)',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
        if (path != null) {
            GlobalScope.launch {
                firmwareUpdateUiTracker.updateWatchNow(libPebble, path.removePrefix("/").removeSuffix("/"))
            }
        }
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
        val previous = _pendingFirmwareSideload.value
        val reserved = reserveSideloadCopy(file)
        _pendingFirmwareSideload.value = PendingFirmwareSideload(reserved, fileName)
        previous?.takeIf { it.file != reserved }
            ?.let { SystemFileSystem.delete(it.file, mustExist = false) }
""",
        """\
        val pending = PendingFirmwareSideload(file, orbDisplayName(fileName))
        if (!_pendingFirmwareSideload.compareAndSet(null, pending)) {
            SystemFileSystem.delete(file, mustExist = false)
            return false
        }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
    override fun confirmPendingFirmwareSideload() {
        val pending = _pendingFirmwareSideload.value ?: return
        _pendingFirmwareSideload.value = null
        sideloadFirmware(pending.file)
""",
        """\
    override fun confirmPendingFirmwareSideload(expected: PendingFirmwareSideload) {
        if (!_pendingFirmwareSideload.compareAndSet(expected, null)) return
        sideloadFirmware(expected.file)
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
        if (_pendingLanguagePack.value != null) {
            SystemFileSystem.delete(file, mustExist = false)
            return false
        }
        _pendingLanguagePack.value = PendingLanguagePack(file, orbDisplayName(name))
""",
        """\
        if (!_pendingLanguagePack.compareAndSet(null, PendingLanguagePack(file, orbDisplayName(name)))) {
            SystemFileSystem.delete(file, mustExist = false)
            return false
        }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
        _pendingAppSideload.value = file
""",
        """\
        if (!_pendingAppSideload.compareAndSet(null, file)) {
            SystemFileSystem.delete(file, mustExist = false)
            return false
        }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt',
        '        override fun confirmPendingFirmwareSideload() {}',
        '        override fun confirmPendingFirmwareSideload(expected: coredevices.pebble.PendingFirmwareSideload) {}',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
import kotlinx.coroutines.GlobalScope
""",
        """\
import kotlinx.coroutines.GlobalScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.IO
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
    override fun handle(uri: Uri?): Boolean {
""",
        """\
    private val importLock = Semaphore(1)
    private var importing = false

    override fun handle(uri: Uri?): Boolean {
        uri ?: return false
        val isFile = uri.scheme == "content" || uri.lastPathSegment?.let {
            it.endsWith(".pbw") || it.endsWith(".pbz") || it.endsWith(".pbl")
        } == true
        if (isFile) {
            // handle() is an Activity entry point on the main thread.
            if (importing || _pendingFirmwareSideload.value != null ||
                _pendingLanguagePack.value != null || _pendingAppSideload.value != null) return false
            importing = true
            GlobalScope.launch(Dispatchers.IO) {
                try { importLock.withPermit { handleNow(uri) } }
                finally { importing = false }
            }
            return true
        }
        return handleNow(uri)
    }

    private fun handleNow(uri: Uri?): Boolean {
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
    private fun reserveSideloadCopy(shared: Path): Path {
        val directory = shared.parent ?: return shared
        if (reservedSideloadCount == 0) {
            sweepStaleSideloadCopies(directory)
        }
        val reserved = Path(directory, "$RESERVED_SIDELOAD_PREFIX${reservedSideloadCount++}.pbz")
        return try {
            SystemFileSystem.delete(reserved, mustExist = false)
            SystemFileSystem.atomicMove(shared, reserved)
            reserved
        } catch (e: Exception) {
            logger.w(e) { "reserveSideloadCopy: falling back to the shared path" }
            shared
        }
    }

    private fun sweepStaleSideloadCopies(directory: Path) {
        try {
            SystemFileSystem.list(directory)
                .filter { it.name.startsWith(RESERVED_SIDELOAD_PREFIX) }
                .forEach { SystemFileSystem.delete(it, mustExist = false) }
        } catch (e: Exception) {
            logger.w(e) { "sweepStaleSideloadCopies failed" }
        }
    }

""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
    private var reservedSideloadCount = 0
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
        private const val RESERVED_SIDELOAD_PREFIX = "pending_sideload_"
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.v { "handleContentFallback() $uri" }',
        'logger.v { "content import" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.w { "handleContentFallback: couldn\'t get name for $uri" }',
        'logger.w { "content import: missing name" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.d { "filename: $name" }',
        'logger.d { "content import: name resolved" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.v { "handleLanguagePack() $uri" }',
        'logger.v { "language pack import" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.v { "handleFirmware() $uri" }',
        'logger.v { "firmware import" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'logger.v { "handleApp() $uri" }',
        'logger.v { "watchapp import" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/PebbleAccount.kt',
        'import kotlinx.serialization.SerialName',
        """\
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.SerialName\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/PebbleAccount.kt',
        '    override suspend fun setToken(token: String?, bootUrl: String?) {',
        """\
    private val identityLock = Mutex()

    private fun clearIdentity() {
        settings.remove(DEV_KEY)
        _devToken.value = null
    }

    override suspend fun setToken(token: String?, bootUrl: String?) = identityLock.withLock {
        clearIdentity()\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/PebbleAccount.kt',
        """\
        setDevPortalId()
""",
        """\
        if (token != null) fetchDevPortalId()
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/PebbleAccount.kt',
        '    override suspend fun setDevPortalId() {',
        """\
    override suspend fun setDevPortalId() = identityLock.withLock {
        clearIdentity()
        if (_loggedIn.value != null) fetchDevPortalId()
    }

    private suspend fun fetchDevPortalId() {\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/BootConfig.kt',
        'logger.d("setUrl $url")',
        'logger.d("boot URL changed")',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/BootConfig.kt',
        'logger.d("got bootconfig: $bootConfig")',
        'logger.d("boot configuration received")',
    )
    replace_literal(
        'composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt',
        'logger.d { "handleIntent uri = $uri" }',
        'logger.d { "incoming link host=${uri?.host?.takeIf { Regex("[A-Za-z0-9.-]{1,253}").matches(it) }.orEmpty()}" }',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/AppPermissions.kt',
        '    if (subject.legacy && !config.askLegacyAppsForPermissions && isLegacyImplicit(permission, subject.hasAndroidCompanion)) {',
        """\
    if (subject.legacy && permission in setOf(PluginPermissions.GLOBAL_INTERNET, PluginPermissions.LOCATION)) {
        return PermissionDecision.NeedsApproval
    }
    if (subject.legacy && !config.askLegacyAppsForPermissions && isLegacyImplicit(permission, subject.hasAndroidCompanion)) {\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/AppPermissions.kt',
        '        config.permissionPolicy == PermissionPolicy.NeverAsk &&',
        """\
        !(subject.legacy && permission in setOf(PluginPermissions.GLOBAL_INTERNET, PluginPermissions.LOCATION)) &&
        config.permissionPolicy == PermissionPolicy.NeverAsk &&\
""",
    )
    set_string('pebble', 'settings_ask_legacy_apps', 'Ask before older apps use other permissions',
               was='Ask before older apps use permissions')
    set_string('pebble', 'settings_ask_legacy_apps_desc',
               'Network and location always require approval. Also ask older apps before other access, including health data. Some older apps may break',
               was="Otherwise apps built before permissions keep the access they've always had. They can never get more access without updating. Some older apps may break, particularly ones that use health data")
    replace_literal(
        'androidApp/src/main/res/xml/network_security_config.xml',
        """\
<?xml version="1.0" encoding="utf-8"?>
<!--
  Allow user-installed CA certificates to be trusted in addition to the system
  CA store. Since Android 7.0 (API 24), apps only trust the system store by
  default, so PKJS apps connecting to self-hosted servers with a self-signed or
  private-CA cert (e.g. Home Assistant over wss://) fail to connect even after
  the user installs and trusts the cert on their device.
-->
<network-security-config>
    <!-- HTTPS only, for Orb and for watchapps. -->
    <base-config cleartextTrafficPermitted="false">
        <trust-anchors>
            <certificates src="system" />
            <certificates src="user" />
        </trust-anchors>
    </base-config>
</network-security-config>
""",
        """\
<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <base-config cleartextTrafficPermitted="false">
        <trust-anchors>
            <certificates src="system" />
        </trust-anchors>
    </base-config>
</network-security-config>
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt',
        'import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice',
        """\
import android.content.Intent
import android.os.Binder
import android.os.Bundle
import android.os.IBinder
import io.rebble.pebblekit2.common.UniversalRequestResponse
import io.rebble.pebblekit2.common.SendDataCallback
import io.rebble.pebblekit2.common.model.toBundle
import io.rebble.libpebblecommon.pebblekit.PebbleKitAuthorization
import kotlinx.coroutines.launch
import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt',
        '    override suspend fun sendDataToPebble(',
        """\
    override fun onBind(intent: Intent?): IBinder {
        val original = UniversalRequestResponse.Stub.asInterface(super.onBind(intent))
        return object : UniversalRequestResponse.Stub() {
            override fun request(data: Bundle, callback: SendDataCallback) {
                val action = data.getString("ACTION")
                if (action != "START_APP" && action != "STOP_APP") {
                    original.request(data, callback)
                    return
                }
                val callers = packageManager.getPackagesForUid(Binder.getCallingUid()).orEmpty().toList()
                val uuid = data.getString("WATCHAPP_UUID")?.let { runCatching { UUID.fromString(it) }.getOrNull() }
                val targets = data.getStringArray("WATCHES_ID")?.map { WatchIdentifier(it) }
                coroutineScope.launch {
                    val allowed = uuid != null && PebbleKitAuthorization.allowed(callers, uuid.toKotlinUuid())
                    val result = runOnConnectedWatches(targets) { watch ->
                        if (!allowed) TransmissionResult.FailedNoPermissions
                        else {
                            if (action == "START_APP") watch.launchApp(uuid!!.toKotlinUuid())
                            else watch.stopApp(uuid!!.toKotlinUuid())
                            TransmissionResult.Success
                        }
                    }
                    val serialized = Bundle().apply {
                        result.forEach { (watch, status) -> putBundle(watch.value, status.toBundle()) }
                    }
                    try { callback.onResult(Bundle().apply { putBundle("TRANSMISSION_RESULTS", serialized) }) }
                    catch (_: android.os.RemoteException) { /* Caller went away. */ }
                }
            }
        }
    }

    override suspend fun sendDataToPebble(\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt',
        """\
            it.launchApp(watchappUUID.toKotlinUuid())
            TransmissionResult.Success\
""",
        '            TransmissionResult.FailedNoPermissions',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt',
        """\
            it.stopApp(watchappUUID.toKotlinUuid())
            TransmissionResult.Success\
""",
        '            TransmissionResult.FailedNoPermissions',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt',
        """\
        if (pkg == null) {
            return false
        }

        val lockerEntry = locker.getLockerApp(uuid.toKotlinUuid()).firstOrNull() ?: return false
        val pbwInfo = PbwApp(
            lockerPBWCache.getPBWFileForApp(
                lockerEntry.properties.id,
                lockerEntry.properties.version.orEmpty(),
                locker
            )
        )

        return pkg in pbwInfo.info.pebbleKit2Packages() &&
            permissions.request(uuid.toKotlinUuid(), pebbleKit2Key(pkg)) == PermissionDecision.Granted\
""",
        '        return pkg != null && PebbleKitAuthorization.allowed(listOf(pkg), uuid.toKotlinUuid())',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        'import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice',
        """\
import android.database.Cursor
import android.net.Uri
import android.os.Binder
import io.rebble.libpebblecommon.pebblekit.PebbleKitAuthorization
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        '   override fun getConnectedWatches()',
        """\
   override fun query(uri: Uri, projection: Array<out String>?, selection: String?,
                      selectionArgs: Array<out String>?, sortOrder: String?): Cursor? {
      val callers = context?.packageManager?.getPackagesForUid(Binder.getCallingUid()).orEmpty().toList()
      if (!runBlocking(Dispatchers.IO) { PebbleKitAuthorization.associated(callers) }) return null
      return super.query(uri, projection, selection, selectionArgs, sortOrder)
   }

   override fun getConnectedWatches()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt',
        '    private var jsRunner: JsRunner? = null',
        """\
    private val externalConfig = ExternalConfigRequest()

    public fun closeExternalConfig(state: String?, data: String): Boolean {
        if (!externalConfig.consume(state)) return false
        triggerOnWebviewClosed(data)
        return true
    }

    private var jsRunner: JsRunner? = null\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt',
        '    public suspend fun requestConfigurationUrl(): String? {',
        """\
    public suspend fun requestConfigurationUrl(): String? {
        externalConfig.clear()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt',
        '        return if (jsRunner.mayOpen(received)) received else null',
        """\
        if (!jsRunner.mayOpen(received)) return null
        val state = externalConfig.begin()
        return io.ktor.http.URLBuilder(received).apply {
            parameters.remove("orb_state")
            parameters.remove("return_to")
            parameters.append("orb_state", state)
            parameters.append("return_to", "pebblejs://close?orb_state=$state")
        }.buildString()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt',
        '    override suspend fun stop() {',
        """\
    override suspend fun stop() {
        externalConfig.clear()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt',
        '    public fun triggerOnWebviewClosed(data: String) {',
        """\
    public fun triggerOnWebviewClosed(data: String) {
        externalConfig.clear()\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
                GlobalScope.launch {
                    libPebble.watches.first()
                        .filterIsInstance<ConnectedPebbleDevice>()
                        .firstOrNull { it.currentPKJSSession.value != null }
                        ?.currentPKJSSession
                        ?.value
                        ?.triggerOnWebviewClosed(data)
                        ?: logger.w { "No PKJS session found, cannot handle webview close" }
                }\
""",
        """\
                val state = uri.getQueryParameter("orb_state") ?: return false
                GlobalScope.launch {
                    val accepted = libPebble.watches.first().filterIsInstance<ConnectedPebbleDevice>().any {
                        it.currentPKJSSession.value?.closeExternalConfig(state, data) == true
                    }
                    if (!accepted) logger.w { "No matching config request, ignoring webview close" }
                }\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'uri.host?.startsWith("close") == true',
        'uri.host == "close"',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/NetworkGate.kt',
        '    suspend fun check(url: String, wait: Boolean): PluginNetworkVerdict',
        """\
    suspend fun check(url: String, wait: Boolean): PluginNetworkVerdict
    fun changes(): kotlinx.coroutines.flow.Flow<Unit> = kotlinx.coroutines.flow.emptyFlow()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/NetworkGate.kt',
        """\
) : NetworkAccess {
""",
        """\
) : NetworkAccess {
    // This app's statuses already follow its rows, the policy, plugin definitions and its subject.
    override fun changes(): kotlinx.coroutines.flow.Flow<Unit> =
        permissions.statuses(appUuid).map { }
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/NetworkGate.kt',
        'import kotlin.uuid.Uuid',
        """\
import kotlinx.coroutines.flow.map
import kotlin.uuid.Uuid\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        'import kotlinx.coroutines.launch',
        """\
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.onStart\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        '            Instance(++lastInstance, url, protocols, headers).also { instances[it.id] = it }',
        """\
            check(instances.size < 16) { "Too many sockets" }
            Instance(++lastInstance, url, protocols, headers).also { instances[it.id] = it }\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        '        private val outgoing = Channel<Frame>(Channel.UNLIMITED)',
        '        private val outgoing = Channel<Frame>(64)',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        '            job.value = scope.launch { run() }',
        """\
            job.value = scope.launch {
                coroutineScope {
                    val connection = launch { run() }
                    val revocation = launch {
                        networkAccess.changes().collect {
                            if (networkAccess.check(url, wait = false) is PluginNetworkVerdict.Denied) connection.cancel()
                        }
                    }
                    try { connection.join() } finally { revocation.cancel() }
                }
            }\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        """\
                        for (frame in outgoing) {
                            ws.send(frame)\
""",
        """\
                        for (frame in outgoing) {
                            if (networkAccess.check(url, wait = false) is PluginNetworkVerdict.Denied) {
                                ws.cancel(); break
                            }
                            ws.send(frame)\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        '                    for (frame in ws.incoming) {',
        """\
                    for (frame in ws.incoming) {
                        if (networkAccess.check(url, wait = false) is PluginNetworkVerdict.Denied) {
                            ws.cancel(); break
                        }\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
        'logger.w(e) { "$appUuid websocket to $url failed: ${e.message}" }',
        'logger.w { "watchapp websocket failed" }',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        'import kotlinx.coroutines.Job',
        """\
import kotlinx.coroutines.Job
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.collectLatest
import kotlinx.atomicfu.locks.SynchronizedObject
import kotlinx.atomicfu.locks.synchronized\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        '    private val watchJobs = mutableMapOf<Int, Job>()',
        """\
    private val watchJobs = mutableMapOf<Int, Job>()
    private val watchLock = SynchronizedObject()\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        """\
        val job = scope.launch {
            if (!geolocationPermissionGranted()) {
                triggerPositionResultWatch(id.toInt(), GeolocationPositionResult.Error("Location permission not granted"))
                return@launch
            }
            systemGeolocation.watchPosition(interval.coerceAtLeast(200.0).milliseconds, highAccuracyBool).collect { result ->
                triggerPositionResultWatch(id.toInt(), result)
            }
        }
        watchJobs[id.toInt()] = job
""",
        """\
        val key = id.toInt()
        synchronized(watchLock) {
            watchJobs.remove(key)?.cancel()
            if (watchJobs.size >= 8) return key
            val job = scope.launch(start = CoroutineStart.LAZY) {
                val owner = currentCoroutineContext()[Job]
                try {
                    if (!geolocationPermissionGranted()) {
                        triggerPositionResultWatch(key, GeolocationPositionResult.Error("Location permission not granted"))
                        return@launch
                    }
                    val subject = permissions.subjectOf(appUuid) ?: return@launch
                    permissions.grantedKeys(subject, listOf(PluginPermissions.LOCATION)).collectLatest { grants ->
                        if (PluginPermissions.LOCATION !in grants) {
                            triggerPositionResultWatch(key, GeolocationPositionResult.Error("Location permission revoked"))
                            currentCoroutineContext().cancel()
                            return@collectLatest
                        }
                        systemGeolocation.watchPosition(interval.coerceAtLeast(200.0).milliseconds, highAccuracyBool).collect { result ->
                            if (permissions.check(appUuid, PluginPermissions.LOCATION) != PermissionDecision.Granted) {
                                currentCoroutineContext().cancel()
                            } else triggerPositionResultWatch(key, result)
                        }
                    }
                } finally {
                    synchronized(watchLock) { if (watchJobs[key] === owner) watchJobs.remove(key) }
                }
            }
            watchJobs[key] = job
            job.start()
        }
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        '        watchJobs.remove(id)?.cancel("Watch cleared")',
        '        synchronized(watchLock) { watchJobs.remove(id)?.cancel("Watch cleared") }',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        """\
        watchJobs.values.forEach { it.cancel() }
        watchJobs.clear()\
""",
        """\
        synchronized(watchLock) {
            watchJobs.values.toList().forEach { it.cancel() }
            watchJobs.clear()
        }\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/firmware/Cohorts.kt',
        '        val latestFwVersion = FirmwareVersion.from(',
        """\
        if (!Regex("[0-9a-fA-F]{64}").matches(normalFw.sha256)) {
            return FirmwareUpdateCheckResult.UpdateCheckFailed("Firmware digest missing or invalid")
        }
        val latestFwVersion = FirmwareVersion.from(\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/firmware/Cohorts.kt',
        '                url = normalFw.url,',
        '                url = normalFw.url.substringBefore(\'#\') + "#orb-sha256=" + normalFw.sha256.lowercase(),',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.v("get: ${url.sanitizeUrl(libPebble.value)} auth=$auth")',
        'logger.v("get host=${io.ktor.http.Url(url).host}")',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.v { "post url=$url result=${response.status}" }',
        'logger.v { "write host=${io.ktor.http.Url(url).host} result=${response.status}" }',
        expect=2,
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.v { "delete url=$url result=${response.status}" }',
        'logger.v { "delete host=${io.ktor.http.Url(url).host} result=${response.status}" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.w(e) { "Error doing put: ${e.message}" }',
        'logger.w { "HTTP write failed" }',
        expect=3,
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.w(e) { "Error doing get: ${e.message}" }',
        'logger.w { "HTTP read failed" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.i("http call failed: $response")',
        'logger.i("HTTP read failed")',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        'logger.e("error: ${e.message}", e)',
        'logger.e("HTTP response could not be decoded")',
        expect=2,
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandler.kt',
        'logger.d { "handle: uri = $uri" }',
        'logger.d { "incoming deep link" }',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/music/AndroidSystemMusicControl.kt',
        """\
            context.contentResolver.openInputStream(uri.toUri())
                ?.use { BitmapFactory.decodeStream(it) }\
""",
        '''            io.rebble.libpebblecommon.imaging.readImageWithTimeout { resources ->
                io.rebble.libpebblecommon.imaging.boundedImage(context, uri.toUri(), resources)
            }?.bitmap''',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/music/AndroidSystemMusicControl.kt',
        'logger.d(e) { "Couldn\'t read album art uri" }',
        'logger.d { "Couldn\'t read album art" }',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        """\
    val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    try {
        val stream = context.contentResolver.openInputStream(this) ?: return null
        // In bounds-only mode decodeStream returns null by design; the size lands in options.
        stream.use { BitmapFactory.decodeStream(it, null, options) }
    } catch (e: Exception) {
        // The listener only holds a read grant while the notification is posted, and the provider
        // can refuse regardless.
        logger.d(e) { "couldn't read notification image" }
        return null
    }
    if (options.outWidth <= 0 || options.outHeight <= 0) return null
    return NotificationImage(NotificationImageSource.FromUri(this), options.outWidth, options.outHeight)
}
""",
        '    if (scheme != "content" && scheme != "android.resource") return null\n    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }\n    try {\n        val stream = context.contentResolver.openInputStream(this) ?: return null\n        stream.use { BitmapFactory.decodeStream(it, null, bounds) }\n    } catch (_: Exception) { return null }\n    if (bounds.outWidth !in 1..8192 || bounds.outHeight !in 1..8192 ||\n        bounds.outWidth.toLong() * bounds.outHeight > 32L * 1024 * 1024) return null\n    return NotificationImage(NotificationImageSource.FromUri(this), bounds.outWidth, bounds.outHeight)\n}\n',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImageStore.kt',
        """\
            val options = BitmapFactory.Options().apply { inSampleSize = sample }
            val bitmap = context.contentResolver.openInputStream(source.uri)?.use {
                BitmapFactory.decodeStream(it, null, options)
            } ?: return null
            val orientation = context.contentResolver.openInputStream(source.uri)?.use {
                ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
            } ?: ExifInterface.ORIENTATION_NORMAL
""",
        """\
            val snapshot = io.rebble.libpebblecommon.imaging.boundedImage(context, source.uri) ?: return null
            val bitmap = snapshot.bitmap
            val orientation = snapshot.bytes.inputStream().use {
                ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
            }
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImageStore.kt',
        '    val sample = generateSequence(1) { it * 2 }',
        """\
    if (source is NotificationImageSource.FromBitmap &&
        (width !in 1..8192 || height !in 1..8192 || width.toLong() * height > 32L * 1024 * 1024)) return null
    val sample = generateSequence(1) { it * 2 }\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'settings.allowFileAccess = true',
        'settings.allowFileAccess = false',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'settings.allowUniversalAccessFromFileURLs = true',
        'settings.allowUniversalAccessFromFileURLs = false',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'settings.allowFileAccessFromFileURLs = true',
        'settings.allowFileAccessFromFileURLs = false',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        '            val urlAsUri = Uri.fromFile(File(jsUrl)).toString()',
        '            val appScript = withContext(Dispatchers.IO) { File(jsUrl).readText() }',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        """\
                webView.evaluateJavascript(
                        \"""
                            (() => {
                                const signalLoaded = () => {
                                    _Pebble.signalAppScriptLoadedByBootstrap();
                                }
                                const head = document.getElementsByTagName("head")[0];
                                const script = document.createElement("script");
                                script.type = "text/javascript";
                                script.onreadystatechange = signalLoaded;
                                script.onload = signalLoaded;
                                script.charset = "utf-8";
                                script.src = ${Json.encodeToString(urlAsUri)};
                                head.appendChild(script);
                            })();
                            \""".trimIndent()
                ) { value -> logger.d { "added app script tag" } }
                webView.evaluateJavascript("document.title = ${Json.encodeToString("PKJS: ${appInfo.longName}")};", null)\
""",
        """\
                webView.evaluateJavascript(appScript) {
                    webView.evaluateJavascript("_Pebble.signalAppScriptLoadedByBootstrap();", null)
                }\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'logger.d { "Page finished loading: $url" }',
        'logger.d { "PKJS page loaded" }',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewPrivatePKJSInterface.kt',
        'logger.v { "Startup script has loaded: $data" }',
        'logger.v { "Startup script loaded" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt',
        """\
    network: ConfigPageNetwork,
""",
        """\
    network: ConfigPageNetwork,
    expectedUrl: String,
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    network: ConfigPageNetwork,
""",
        """\
    network: ConfigPageNetwork,
    expectedUrl: String,
""",
    )
    replace_literal(
        'pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt',
        """\
    network: ConfigPageNetwork,
""",
        """\
    network: ConfigPageNetwork,
    expectedUrl: String,
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt',
        'webViewFactory(it, webViewUuid, bridge, mayLoad, pageNetwork)',
        'webViewFactory(it, webViewUuid, bridge, mayLoad, pageNetwork, url)',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageBridge.kt',
        '    if (android && android.call) return android.call(payload);',
        '    if (android && android.postMessage) return android.postMessage(payload);',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    addJavascriptInterface(ConfigNetwork(mayLoad), CONFIG_NETWORK_NAMESPACE)
""",
        """\
    settings.allowFileAccess = false
    settings.allowContentAccess = false
    settings.allowFileAccessFromFileURLs = false
    settings.allowUniversalAccessFromFileURLs = false
    check(WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER))
    val expected = Uri.parse(expectedUrl)
    val expectedOrigin = if (expected.scheme == "https" || expected.scheme == "http")
        "${expected.scheme}://${expected.encodedAuthority}" else null
    val origins = setOf(expectedOrigin ?: "*")
    fun accepts(origin: Uri, mainFrame: Boolean): Boolean = mainFrame &&
        if (expectedOrigin != null) origin.toString() == expectedOrigin
        else origin.toString() == "null" && url == expectedUrl
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        'configNetworkJs(context)',
        'configNetworkJs(context, network.csp)',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    addJavascriptInterface(NativeConfigBridge(bridge), CONFIG_NATIVE_NAMESPACE)
    bridge.attach { js -> post { evaluateJavascript(js, null) } }\
""",
        """\
    WebViewCompat.addWebMessageListener(this, CONFIG_NATIVE_NAMESPACE, origins) { _, message, origin, main, _ ->
        if (accepts(origin, main)) message.data?.let(bridge::onCall)
    }
    bridge.attach { js -> post {
        val current = Uri.parse(url.orEmpty())
        if (expectedOrigin?.let { "${current.scheme}://${current.encodedAuthority}" == it } ?: (url == expectedUrl))
            evaluateJavascript(js, null)
    } }\
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        'WebViewCompat.addDocumentStartJavaScript(this, CONFIG_PAGE_SHIM_JS, setOf("*"))',
        'WebViewCompat.addDocumentStartJavaScript(this, CONFIG_PAGE_SHIM_JS, origins)',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    val localStorageInterface = WebViewJSLocalStorageInterface("$uuid-config", AppContext(context))
    addJavascriptInterface(localStorageInterface, "_localStorage")
""",
        """\
    // Only the page the app asked for gets the saved settings, through a listener that checks
    // the origin and the frame (ConfigPageStore).
    val configStore = coredevices.pebble.config.ConfigPageStore(
        WebViewJSLocalStorageInterface("$uuid-config", AppContext(context)), document, profile,
    )
    configStorage[this] = configStore
    WebViewCompat.addWebMessageListener(this, coredevices.pebble.config.CONFIG_STORAGE_NAMESPACE, origins) { _, message, origin, main, _ ->
        if (accepts(origin, main) && message.type == androidx.webkit.WebMessageCompat.TYPE_STRING)
            message.data?.let(configStore::write)
    }
    configStore.install(this)
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        '        WebViewCompat.addDocumentStartJavaScript(this, WebViewJSLocalStorageInterface.INSTALL_JS, setOf("*"))\n',
        '',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
/** Only needed where [webViewFactory] couldn't install it at document start. */
internal actual suspend fun installLocalStorage(webView: NativeWebView) {
    if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) return
    withContext(Dispatchers.Main) {
        webView.evaluateJavascript(WebViewJSLocalStorageInterface.INSTALL_JS, null)
    }
}
""",
        """\
/** Only needed for a page that redirected to another origin before it loaded. */
internal actual suspend fun installLocalStorage(webView: NativeWebView) {
    withContext(Dispatchers.Main) { configStorage[webView]?.installNow(webView) }
}
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        '    actual val enforced = csp == null || WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)',
        """\
    actual val enforced = WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) &&
        (csp == null || WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT))\
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
private fun configNetworkJs(context: Context) =
    context.assets.open("realm_guard.js").bufferedReader().use { it.readText() } + \"""
        if (typeof $CONFIG_NETWORK_NAMESPACE !== 'undefined') {
          __pebbleGuardRealms(globalThis, $CONFIG_NETWORK_NAMESPACE.allowed.bind($CONFIG_NETWORK_NAMESPACE), false);
        }
    \""".trimIndent()

private class ConfigNetwork(private val mayLoad: (String) -> Boolean) {
    @JavascriptInterface
    fun allowed(url: String) = mayLoad(url)
}

private class NativeConfigBridge(private val bridge: ConfigPageBridge) {
    @JavascriptInterface
    fun call(json: String) = bridge.onCall(json)
}

""",
        """\
private val configStorage = java.util.WeakHashMap<WebView, coredevices.pebble.config.ConfigPageStore>()

private fun configNetworkJs(context: Context, csp: String?) =
    context.assets.open("realm_guard.js").bufferedReader().use { it.readText() } + \"""
        (function () {
          var policy = ${Json.encodeToString(csp?.substringAfter("connect-src ")?.substringBefore(';'))};
          function allowed(raw) {
            try {
              var u = new URL(raw, location.href);
              if (!['https:', 'http:', 'wss:', 'ws:'].includes(u.protocol)) return false;
              if (policy === null) return true;
              return policy.split(' ').some(function (rule) {
                if (rule === "'none'") return false;
                var r = new URL(rule.replace('://*.', '://'));
                return u.protocol === r.protocol && (u.hostname === r.hostname ||
                  (rule.includes('://*.') && u.hostname.endsWith('.' + r.hostname))) && u.port === r.port;
              });
            } catch (e) { return false; }
          }
          __pebbleGuardRealms(globalThis, allowed, false);
        })();
    \""".trimIndent()

""",
    )
    replace_literal(
        'pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt',
        '        (didReceiveScriptMessage.body as? String)?.let { bridge.onCall(it) }',
        '        if (didReceiveScriptMessage.frameInfo.mainFrame) (didReceiveScriptMessage.body as? String)?.let { bridge.onCall(it) }',
    )
    replace_literal(
        'util/src/androidMain/kotlin/RememberDocumentLauncher.android.kt',
        'logger.w(e) { "Couldn\'t open $uri" }',
        'logger.w { "Couldn\'t open incoming document" }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageBridge.kt',
        'logger.w(e) { "malformed call from config page" }',
        'logger.w { "malformed call from config page" }',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        'projection: Array<out String>?',
        'projection: Array<out String?>?',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        'selectionArgs: Array<out String>?',
        'selectionArgs: Array<out String?>?',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/BootConfig.kt',
        'logger.w("error decoding bootconfig", e)',
        'logger.w("error decoding boot configuration")',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/account/BootConfig.kt',
        'logger.w(e) { "Failed to refresh stale boot config, using cached version" }',
        'logger.w { "Boot configuration refresh failed; using cached version" }',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        """\
                            currentCoroutineContext().cancel()
                            return@collectLatest\
""",
        """\
                            owner?.cancel()
                            return@collectLatest\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/GeolocationInterface.kt',
        '                                currentCoroutineContext().cancel()',
        '                                owner?.cancel()',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        '    private var importing = false',
        '    private val importing = MutableStateFlow(false)',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
            if (importing || _pendingFirmwareSideload.value != null ||
                _pendingLanguagePack.value != null || _pendingAppSideload.value != null) return false
            importing = true\
""",
        """\
            if (_pendingBootConfig.value != null || _pendingFirmwareSideload.value != null ||
                _pendingLanguagePack.value != null || _pendingAppSideload.value != null ||
                !importing.compareAndSet(false, true)) return false\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        'finally { importing = false }',
        'finally { importing.value = false }',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        '    private fun handleBootConfig(path: String?): Boolean {',
        """\
    private fun handleBootConfig(path: String?): Boolean {
        if (importing.value || _pendingFirmwareSideload.value != null ||
            _pendingLanguagePack.value != null || _pendingAppSideload.value != null) return false\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        '    fun consumePendingAppSideload()',
        '    fun consumePendingAppSideload(expected: Path): Boolean',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt',
        """\
    override fun consumePendingAppSideload() {
        _pendingAppSideload.value = null
    }\
""",
        """\
    override fun consumePendingAppSideload(expected: Path): Boolean =
        _pendingAppSideload.compareAndSet(expected, null)\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt',
        '        override fun consumePendingAppSideload() {}',
        '        override fun consumePendingAppSideload(expected: Path) = false',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        """\
            fun discard() {
                externalSideload = null\
""",
        """\
            fun discard() {
                deepLinks.consumePendingAppSideload(path)
                externalSideload = null\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        '                            sideload(path)',
        '                            if (deepLinks.consumePendingAppSideload(path)) sideload(path)',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        """\
                deepLinks.consumePendingAppSideload()
                // In the screen's scope: consuming the sideload restarts this effect.
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'fun globalInternetIsImplicitForLegacyAppsUnlessTheUserWantsToBeAsked()',
        'fun legacyInternetAlwaysRequiresApproval()',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        '        assertEquals(Granted, decide(GLOBAL_INTERNET, legacy))',
        '        assertEquals(NeedsApproval, decide(GLOBAL_INTERNET, legacy))',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'fun legacyLocationIsImplicitUnlessTheUserWantsToBeAsked()',
        'fun legacyLocationAlwaysRequiresApproval()',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        '        assertEquals(Granted, decide(LOCATION, legacy, rows))',
        '        assertEquals(NeedsApproval, decide(LOCATION, legacy, rows))',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/js/WebSocketManagerTest.kt',
        """\
    @Test
    fun aBlockedHostIsNeverDialled()\
""",
        """\
    @Test
    fun permissionRevocationCancelsAnIdleConnection() = runTest {
        var allowed = true
        val changes = kotlinx.coroutines.flow.MutableSharedFlow<Unit>()
        val access = object : NetworkAccess {
            override suspend fun check(url: String, wait: Boolean) =
                if (allowed) PluginNetworkVerdict.Allowed else PluginNetworkVerdict.Denied("revoked")
            override fun changes() = changes
        }
        val client = HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }
        val evals = mutableListOf<String>()
        val manager = WebSocketManager(this, { evals.add(it) }, client, Uuid.random(), access, { _, _, _, _, _ -> })
        manager.dispatch("createInstance", listOf("wss://stream.example.com/", ""))
        runCurrent()
        allowed = false
        changes.emit(Unit)
        awaitSockets()
        assertEquals(listOf(ABNORMAL_CLOSE), evals)
        client.close()
    }

    @Test
    fun aBlockedHostIsNeverDialled()\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        """\
                SystemFileSystem.sink(tempAppPath).use { sink ->
                    file.source().use { source ->
                        source.transferTo(sink)
                    }
                }
                sideload(tempAppPath)\
""",
        """\
                scope.launch {
                    val copied = withContext(Dispatchers.IO) {
                        try {
                            file.source().use { source ->
                                SystemFileSystem.sink(tempAppPath).buffered().use { sink ->
                                    var total = 0L
                                    val buffer = ByteArray(8192)
                                    while (true) {
                                        val count = source.readAtMostTo(buffer)
                                        if (count < 0) break
                                        total += count
                                        require(total <= 32L * 1024 * 1024) { "Watchapp too large" }
                                        sink.write(buffer, 0, count)
                                    }
                                }
                            }
                            true
                        } catch (_: Exception) {
                            SystemFileSystem.delete(tempAppPath, mustExist = false)
                            false
                        }
                    }
                    if (copied) sideload(tempAppPath)
                    else deepLinks.showMessage("Couldn't read watchapp: unreadable or larger than 32 MiB")
                }\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/music/AndroidSystemMusicControl.kt',
        '            val bitmap = metadata.albumArtBitmap()',
        """\
            val bitmap = metadata.albumArtBitmap()?.takeIf {
                it.width in 1..8192 && it.height in 1..8192 && it.width.toLong() * it.height <= 32L * 1024 * 1024
            }\
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        'import kotlinx.io.files.Path',
        """\
import kotlinx.io.buffered
import kotlinx.io.files.Path\
""",
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'fun everyLegacyAppKeepsLocationWhateverItsCapabilitiesSay()',
        'fun everyLegacyAppMustAskForLocation()',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'assertEquals(Granted, decide(LOCATION, subject(legacy = true), exfiltrating))',
        'assertEquals(NeedsApproval, decide(LOCATION, subject(legacy = true), exfiltrating))',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        '        assertIs<PluginNetworkVerdict.Allowed>(gate(legacy = true).check("https://anywhere.example.org/", wait = false))',
        """\
        assertIs<PluginNetworkVerdict.Denied>(gate(legacy = true).check("https://anywhere.example.org/", wait = false))
        permissions.setDecisions(APP, mapOf(GLOBAL_INTERNET to true))
        assertIs<PluginNetworkVerdict.Allowed>(gate(legacy = true).check("https://anywhere.example.org/", wait = false))\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        'bigPicture(context)?.asNotificationImage()',
        'bigPicture(context)',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        'private fun StatusBarNotification.bigPicture(context: Context): Bitmap?',
        'private fun StatusBarNotification.bigPicture(context: Context): NotificationImage?',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        '    if (bitmap != null) return bitmap',
        '    if (bitmap != null) return bitmap.asNotificationImage()',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        '    return (icon.loadDrawable(context) as? BitmapDrawable)?.bitmap',
        """\
    return when (icon.type) {
        Icon.TYPE_URI, Icon.TYPE_URI_ADAPTIVE_BITMAP -> icon.uri.asNotificationImage(context)
        Icon.TYPE_BITMAP, Icon.TYPE_ADAPTIVE_BITMAP ->
            (icon.loadDrawable(context) as? BitmapDrawable)?.bitmap?.asNotificationImage()
        else -> null
    }\
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt',
        'if (width <= 0 || height <= 0) null',
        'if (width !in 1..8192 || height !in 1..8192 || width.toLong() * height > 32L * 1024 * 1024) null',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/FirmwareUpdater.kt',
        '        if (!watchConfig.value.autoResumeFirmwareUpdate || !fwupProps.supportsResume) return',
        """\
        if (interrupted.update.url.contains("&orb-pinned")) return
        if (!watchConfig.value.autoResumeFirmwareUpdate || !fwupProps.supportsResume) return\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/FirmwareUpdater.kt',
        '            logger.d { "updateFirmware: $update" }',
        """\
            val pinned = update.url.contains("&orb-pinned")
            if (pinned && (trigger == FirmwareUpdateTrigger.AutoUpdate || requireResume)) return@launch
            logger.d { "firmware installation requested" }\
""",
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/FirmwareUpdater.kt',
        """\
            if (!tryStartUpdateMutex(update, trigger)) {
                return@launch
            }
            val path = reusableDownloadedPbz(update)\
""",
        """\
            if (!pinned && update.version < fwupProps.runningFwVersion) {
                logger.w { "Refusing firmware downgrade" }
                return@launch
            }
            if (!tryStartUpdateMutex(update, trigger)) {
                return@launch
            }
            val path = reusableDownloadedPbz(update)\
""",
    )
    set_string('pebble', 'plugin_permissions_legacy_explanation',
               'Network and location always require approval. For other access, turn on '
               '"Ask before older apps use other permissions" in Settings.',
               was='Apps built before permissions existed can use these by default. To be asked first, turn on '
                   '"Ask before older apps use permissions" in Settings.')
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/InstallReview.kt',
        """\
            val text = if (config.watchConfig.askLegacyAppsForPermissions) {
                stringResource(Res.string.plugin_permissions_legacy_asks, access)
            } else {
                stringResource(Res.string.plugin_permissions_legacy_has_access, access)
            }\
""",
        """\
            val text = stringResource(Res.string.plugin_permissions_legacy_asks, access)\
""",
    )
    set_string('pebble', 'plugin_permissions_legacy_asks',
               'Built before permissions: %1$s. Network and location require approval; other access follows Settings.',
               was='Built before permissions: asks before using %1$s')
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'fun aLegacyAppIsOnlyReviewedWhenTheUserAsksForThat()',
        'fun aLegacyAppAlwaysReviewsNetworkAndLocation()',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        '        assertEquals(emptySet(), reviewed(legacy))',
        '        assertEquals(setOf(GLOBAL_INTERNET, LOCATION), reviewed(legacy))',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'assertEquals("granted", permissions.query(APP, internetKey("example.com")).queryState())',
        'assertEquals("prompt", permissions.query(APP, internetKey("example.com")).queryState())',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/permissions/AppPermissionsTest.kt',
        'assertNull(permissions(FakePermissionDao(), installed = installedAs(subject(legacy = true))).grantedDomains(APP))',
        'assertEquals(emptyList(), permissions(FakePermissionDao(), installed = installedAs(subject(legacy = true))).grantedDomains(APP))',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    val expected = Uri.parse(expectedUrl)
    val expectedOrigin = if (expected.scheme == "https" || expected.scheme == "http")
        "${expected.scheme}://${expected.encodedAuthority}" else null\
""",
        '    val expectedOrigin = coredevices.pebble.config.configPageOrigin(expectedUrl)',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
    fun accepts(origin: Uri, mainFrame: Boolean): Boolean = mainFrame &&
        if (expectedOrigin != null) origin.toString() == expectedOrigin
        else origin.toString() == "null" && url == expectedUrl\
""",
        """\
    fun accepts(origin: Uri, mainFrame: Boolean): Boolean =
        coredevices.pebble.config.configPageMayUseBridge(expectedUrl, origin.toString(), mainFrame, url)\
""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """\
        val current = Uri.parse(url.orEmpty())
        if (expectedOrigin?.let { "${current.scheme}://${current.encodedAuthority}" == it } ?: (url == expectedUrl))\
""",
        '        if (expectedOrigin?.let { coredevices.pebble.config.configPageOrigin(url.orEmpty()) == it } ?: (url == expectedUrl))',
    )

    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt', '                _snackBarMessages.tryEmit(getString(Res.string.deeplink_firmware_no_watch))\n                return@launch', '                _snackBarMessages.tryEmit(getString(Res.string.deeplink_firmware_no_watch))\n                SystemFileSystem.delete(file, mustExist = false)\n                return@launch')

    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt', 'import kotlinx.coroutines.sync.Semaphore\nimport kotlinx.coroutines.sync.withPermit\n', '')
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt', '    private val importLock = Semaphore(1)\n', '')
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt', 'try { importLock.withPermit { handleNow(uri) } }', 'try { handleNow(uri) }')

    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt', 'import co.touchlab.kermit.Logger', 'import io.rebble.libpebblecommon.util.safeLogHost\nimport co.touchlab.kermit.Logger', expect=1)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt', 'logger.w { "Not opening ${entry.title}\'s config page: ${verdict.reason}" }', 'logger.w { "Config page refused host=${safeLogHost(page)}" }', expect=1)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt', 'logger.w { "Blocked $title\'s config page loading $url: ${verdict.reason}" }', 'logger.w { "Config request refused host=${safeLogHost(url)}" }', expect=1)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt', 'import co.touchlab.kermit.Logger', 'import io.rebble.libpebblecommon.util.safeLogHost\nimport co.touchlab.kermit.Logger', expect=1)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt', 'logger.w { "$appUuid blocked: ${verdict.reason}" }', 'logger.w { "WebSocket refused host=${safeLogHost(url)}" }', expect=1)
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt', 'import co.touchlab.kermit.Logger', 'import io.rebble.libpebblecommon.util.safeLogHost\nimport co.touchlab.kermit.Logger', expect=1)
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt', 'logger.w { "Blocked ${url.host}: ${verdict.reason}" }', 'logger.w { "PKJS request refused host=${safeLogHost(url.toString())}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerAppScreen.kt', 'import co.touchlab.kermit.Logger', 'import io.rebble.libpebblecommon.util.safeLogHost\nimport co.touchlab.kermit.Logger', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerAppScreen.kt', 'logger.w(e) { "Failed to open URL: $url" }', 'logger.w { "Browser open failed host=${safeLogHost(url)}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerAppScreen.kt', 'logger.w { "Not opening invalid URL: $url" }', 'logger.w { "Browser URL refused host=${safeLogHost(url)}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'import co.touchlab.kermit.Logger', 'import io.rebble.libpebblecommon.util.safeLogHost\nimport co.touchlab.kermit.Logger', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'logger.v { "${it.call.request.url}" }', 'logger.v { "Store response host=${safeLogHost(it.call.request.url.toString())}" }', expect=2)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'logger.v { "fetchAppStoreHome fetching ${source.url}/v1/home/$typeString" }', 'logger.v { "Store home request host=${safeLogHost(source.url)}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'logger.v { "get ${url} with parameters $parameters" }', 'logger.v { "Store request host=${safeLogHost(url)}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'logger.w { "Failed to fetch home of type ${type.code}, status: ${it.status}, source = ${source.url}" }', 'logger.w { "Store home request failed host=${safeLogHost(source.url)}" }', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'logger.w(e)', 'logger.w', expect=12)
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.ios.kt', 'logger.i { "Failed to get security-scoped access for file URI: $uri. Will attempt direct access." }', 'logger.i { "File import: scoped access unavailable" }', expect=1)
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.ios.kt', 'logger.w { "NSURL path is null for URI: $uri after attempting security scope access." }', 'logger.w { "File import: path unavailable" }', expect=1)
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.ios.kt', 'logger.w { "File does not exist at security-scoped path: $sourcePath for URI: $uri" }', 'logger.w { "File import: file unavailable" }', expect=1)
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.ios.kt', 'logger.e(e) { "Error writing file for $uri" }', 'logger.e { "File import failed" }', expect=1)


def harden_config_pages_and_archives() -> None:
    screen = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt'
    android = 'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt'
    ios = 'pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt'
    pkjs = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PKJSApp.kt'
    runner = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt'

    # The PKJS runner installs its storage without blocking the bridge thread.
    replace_literal(runner, '    private fun installLocalStorage() {\n        runBlocking(Dispatchers.Main) {',
                    '    private suspend fun installLocalStorage() {\n        withContext(Dispatchers.Main) {', expect=1)

    # End return_to with the separator used by pages that append encodeURIComponent(settings).
    replace_literal(pkjs, '"pebblejs://close?orb_state=$state"', '"pebblejs://close?orb_state=$state#"', expect=1)
    replace_literal(pkjs, '    public fun closeExternalConfig(state: String?, data: String): Boolean {',
                    '    public fun consumeConfigState(state: String): Boolean = externalConfig.consume(state, external = false)\n\n'
                    '    public fun closeExternalConfig(state: String?, data: String): Boolean {', expect=1)
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageSession.kt',
                    '    /** Whatever the page put in its close URL. */',
                    '    fun consumeConfigState(state: String): Boolean = pkjs?.consumeConfigState(state) == true\n\n'
                    '    /** Whatever the page put in its close URL. */', expect=1)
    replace_literal(screen, 'import io.ktor.http.decodeURLPart',
                    'import io.rebble.libpebblecommon.js.ConfigCloseCallback\n'
                    'import io.rebble.libpebblecommon.js.isConfigCloseUrl\n'
                    'import io.rebble.libpebblecommon.js.parseConfigCloseUrl', expect=1)
    replace_literal(screen, '        val interceptor = remember {\n            SettingsRequestInterceptor(',
                    '        val interceptor = remember(url) {\n            SettingsRequestInterceptor(\n'
                    '                mayClose = { callback ->\n'
                    '                    coredevices.pebble.config.configPageMayComplete(\n'
                    '                        url, state.lastLoadedUrl, true, callback.state,\n'
                    '                    ) { session?.consumeConfigState(it) == true }\n'
                    '                },', expect=1)
    replace_literal(screen, 'private class SettingsRequestInterceptor(\n',
                    'internal class SettingsRequestInterceptor(\n'
                    '    private val mayClose: (ConfigCloseCallback) -> Boolean,\n', expect=1)
    replace_literal(screen, '    private val PREFIX = "pebblejs://close" // non-compliant intercept for close, because some apps just use "close"\n', '', expect=1)
    replace_literal(screen, '        if (!request.url.startsWith(PREFIX)) {',
                    '        if (!isConfigCloseUrl(request.url)) {', expect=1)
    replace_literal(screen, "        // Matches PREFIX followed by #, /, or /? \n"
                    r'''        // Ideally all apps would send pebblejs://close#param1=value1&param2=value2 but it's not the case.
        // The original Pebble Technology Corp App did deviate from the official spec and handled these wrong cases too.
        val closeUrlRegex = Regex("""^pebblejs://close(?:#|/\?|/)(.*)$""")

        val data = closeUrlRegex.find(request.url)?.groupValues?.get(1)?.decodeURLPart()''',
                    '''        if (!request.isForMainFrame) return WebRequestInterceptResult.Reject
        val callback = parseConfigCloseUrl(request.url) ?: return WebRequestInterceptResult.Reject
        if (!mayClose(callback)) return WebRequestInterceptResult.Reject
        val data = callback.data''', expect=1)
    replace_literal(screen, '        if (data?.isNotEmpty() == true) {', '        if (data.isNotEmpty()) {', expect=1)
    deep_link = 'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt'
    replace_literal(deep_link, '                val data = uri.encodedFragment ?: return false\n'
                    '                val state = uri.getQueryParameter("orb_state") ?: return false',
                    '                val callback = io.rebble.libpebblecommon.js.parseConfigCloseUrl(uri.toString()) ?: return false\n'
                    '                val data = callback.data\n'
                    '                val state = callback.state ?: return false', expect=1)

    # Bound inflated bytes before allocating strings or invoking a JSON decoder.
    pbw = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/disk/pbw/DiskUtil.kt'
    pbz = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/disk/pbz/DiskUtil.kt'
    for path in (pbw, pbz):
        replace_literal(path, 'import kotlinx.io.readString',
                        'import io.rebble.libpebblecommon.disk.MAX_ZIP_JSON_BYTES\n'
                        'import io.rebble.libpebblecommon.disk.readStringBounded', expect=1)
    replace_literal(pbw, 'import kotlinx.io.RawSource',
                    'import io.rebble.libpebblecommon.disk.MAX_ZIP_TEXT_BYTES\nimport kotlinx.io.RawSource', expect=1)
    replace_literal(pbw, 'pbwJson.decodeFromString(source.readString())',
                    'pbwJson.decodeFromString(source.readStringBounded(MAX_ZIP_JSON_BYTES))', expect=1)
    replace_literal(pbw, 'source.use { it.readString() }',
                    'source.use { it.readStringBounded(MAX_ZIP_JSON_BYTES) }', expect=1)
    replace_literal(pbw, '.use { it.readString() }',
                    '.use { it.readStringBounded(MAX_ZIP_TEXT_BYTES) }', expect=1)
    replace_literal(pbz, 'it.readString()', 'it.readStringBounded(MAX_ZIP_JSON_BYTES)', expect=1)

    # Never retain URL-bearing reasons, server text, exception messages or stack traces in PKJS logs.
    xhr = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/XMLHTTPRequestManager.kt'
    for old, category in (
        ('logger.w { "$appUuid blocked: ${verdict.reason}" }', 'REFUSED'),
        ('logger.w { "$appUuid blocked redirect: ${e.message}" }', 'REDIRECT_REFUSED'),
        ('logger.e { "Request timed out: ${e.message}" }', 'TIMED_OUT'),
        ('logger.e(e) { "Request (size ${data?.size}) failed: ${e.message}" }', 'FAILED'),
        ('logger.e(e) { "Failed to serialize response headers: ${e.message}" }', 'HEADERS_FAILED'),
        ('logger.e(e) { "Response has charset errors: ${e.message}. Decoding as UTF-8 with replacements" }', 'CHARSET_INVALID'),
        ('logger.e { "Invalid response type: $responseType" }', 'RESPONSE_TYPE_INVALID'),
        ('logger.e(e) { "Failed to read response body (type $responseType): ${e.message}" }', 'BODY_FAILED'),
    ):
        replace_literal(xhr, old, 'logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.' + category + ', url) }', expect=1)
    replace_literal(xhr, 'logger.v { "XHR Response: ${response.status.value} ${response.status.description}" }',
                    'logger.v { "XHR response status=${response.status.value}" }', expect=1)
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt',
                    'logger.w { "watchapp websocket failed" }',
                    'logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.FAILED, url) }', expect=1)
    replace_literal(runner, '''            logger.e {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    "Error loading page: ${error?.errorCode} ${error?.description}"
                } else {
                    "Error loading page: ${error?.toString()}"
                }
            }''', '            logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.PAGE_FAILED, request?.url?.toString().orEmpty()) }', expect=1)
    replace_literal(runner, 'logger.w { "Blocking access to file: ${url.path}" }',
                    'logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.REFUSED, url.toString()) }', expect=1)


def fix_live_watchapp_network() -> None:
    android = 'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt'
    screen = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt'
    ios = 'pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt'
    bridge = 'pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageBridge.kt'
    runner = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt'
    sockets = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt'
    config = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/LibPebbleConfig.kt'

    # Browser sockets are blocked by an always-present CSP. The existing native manager is
    # reached only through the origin/main-frame checked message listener, never a Java interface.
    replace_literal(android, '''        network.csp?.let { WebViewCompat.addDocumentStartJavaScript(this, cspJs(it), setOf("*")) }
        WebViewCompat.addDocumentStartJavaScript(this, configNetworkJs(context, network.csp), setOf("*"))''',
                    '''        WebViewCompat.addDocumentStartJavaScript(this,
            cspJs(coredevices.pebble.config.configPageCsp(network.domains, expectedUrl)), setOf("*"))
        WebViewCompat.addDocumentStartJavaScript(this, configNetworkJs(context), setOf("*"))''', expect=1)
    replace_literal(android, '    bridge.attach { js -> post {',
                    '    bridge.attachNetworkSockets(uuid)\n    bridge.attach { js -> post {', expect=1)
    edit(android, r'(?s)internal actual class ConfigPageNetwork\(val csp: String\?\) \{.*?\n\}\n\ninternal actual suspend fun configPageNetwork\(uuid: Uuid, domains: List<String>\?\) = ConfigPageNetwork\(.*?\n\)\n',
         '''internal actual class ConfigPageNetwork(val domains: List<String>?) {
    actual val enforced = WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) &&
        WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT) &&
        coredevices.pebble.config.ConfigPageProfile.supported
}

internal actual suspend fun configPageNetwork(uuid: Uuid, domains: List<String>?) = ConfigPageNetwork(domains)
''', expect=1)
    edit(android, r'(?s)private fun configNetworkJs\(context: Context, csp: String\?\) =.*?\n    """\.trimIndent\(\)\n',
         '''private fun configNetworkJs(context: Context) =
    context.assets.open("realm_guard.js").bufferedReader().use { it.readText() } +
        io.rebble.libpebblecommon.js.configPageWebSocketJs() +
        "__pebbleGuardRealms(globalThis, null, false);"
''', expect=1)
    replace_literal(android, 'private const val CONFIG_NETWORK_NAMESPACE = "_PebbleConfigNet"\n\n', '', expect=1)
    replace_literal(bridge, '    private val logger = Logger.withTag("ConfigPageBridge")', '''    private var networkSockets: io.rebble.libpebblecommon.js.ConfigPageSockets? = null

    internal fun attachNetworkSockets(uuid: kotlin.uuid.Uuid) {
        closeNetworkSockets()
        networkSockets = io.rebble.libpebblecommon.js.ConfigPageSockets.create(scope, uuid, ::evaluate)
    }

    internal fun closeNetworkSockets() {
        networkSockets?.close()
        networkSockets = null
    }

    private val logger = Logger.withTag("ConfigPageBridge")''', expect=1)
    replace_literal(bridge, '        when (call.method) {', '''        when (call.method) {
            "socket" -> {
                val answer = try {
                    networkSockets?.dispatch(call.message) ?: error("network bridge unavailable")
                } catch (e: Exception) {
                    error("socket command refused")
                }
                reply(call.id, answer)
            }''', expect=1)
    replace_literal(bridge, '  global.__pebbleConfig = {', '''  global.__pebbleConfig = {
    socket: function (command) { return call('socket', '', command); },''', expect=1)
    replace_literal(sockets, '            handshakeHeaders(args.getOrNull(2)?.toString().orEmpty()),',
                    '            handshakeHeaders(args.getOrNull(2)?.toString().orEmpty()),\n'
                    '            (args.getOrNull(3) as? Number)?.toInt(),', expect=1)
    replace_literal(sockets, 'private fun createInstance(url: String, protocols: String, headers: Map<String, String>): Int',
                    'private fun createInstance(url: String, protocols: String, headers: Map<String, String>, externalId: Int? = null): Int', expect=1)
    replace_literal(sockets, '            Instance(++lastInstance, url, protocols, headers).also { instances[it.id] = it }',
                    '''            val id = externalId ?: (lastInstance + 1)
            require(id > 0 && id !in instances) { "Invalid socket instance" }
            lastInstance = maxOf(lastInstance, id)
            Instance(id, url, protocols, headers).also { instances[it.id] = it }''', expect=1)
    # Browser WebSockets refuse redirects. A native upgrade must not follow one around its gate.
    replace_literal(sockets, '    private val logger = Logger.withTag("WebSocketManager")',
                    '''    private val logger = Logger.withTag("WebSocketManager")
    private val socketClientLazy = lazy { client.config { followRedirects = false } }
    private val socketClient by socketClientLazy''', expect=1)
    replace_literal(sockets, '        all.forEach { it.cancel() }',
                    '        all.forEach { it.cancel() }\n'
                    '        if (socketClientLazy.isInitialized()) socketClient.close()', expect=1)
    replace_literal(sockets, 'val ws = client.webSocketSession(url)',
                    'val ws = socketClient.webSocketSession(url)', expect=1)

    # Closing the page on lost effective grants also stops long-lived EventSource/resource loads
    # and discards the redirect CSP snapshot. Usage timestamps and new prompts aren't revocations.
    replace_literal(screen, '        val bridge = remember { ConfigPageBridge(scope) }', '''        val bridge = remember { ConfigPageBridge(scope) }
        DisposableEffect(bridge) {
            onDispose { bridge.closeNetworkSockets() }
        }
        LaunchedEffect(webViewUuid, bridge) {
            val id = webViewUuid ?: return@LaunchedEffect
            coredevices.pebble.config.configPageNetworkRevocations(libPebble.appPermissionStatuses(id)).collect {
                bridge.closeNetworkSockets()
                runCatching { state.nativeWebView }.getOrNull()?.let { closeConfigPageNetwork(it) }
                coreNav.goBack()
            }
        }''', expect=1)
    # Without this the closed page goes on running until it is garbage collected.
    replace_literal(screen, '                        factory = { webViewFactory(',
                    '                        onDispose = { closeConfigPageNetwork(it) },\n'
                    '                        factory = { webViewFactory(', expect=1)
    # The host tests need SQLite for the JVM.
    replace_literal('util/build.gradle.kts', '        androidMain {\n            dependencies {\n',
                    '        getByName("androidHostTest").dependencies {\n'
                    '            implementation("androidx.sqlite:sqlite-bundled-jvm:${libs.versions.sqlite.get()}")\n'
                    '        }\n\n        androidMain {\n            dependencies {\n', expect=1)
    # Before anything can load WebView, which would hold the files open.
    replace_literal('composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt',
                    '    override fun onCreate() {\n        super.onCreate()\n',
                    '    override fun onCreate() {\n        super.onCreate()\n'
                    '        coredevices.util.deleteWebPageLeftovers(this)\n', expect=1)
    # The profile has to be set before anything else is done with the WebView.
    replace_literal(android, '): NativeWebView = defaultWebViewFactory(params).apply {\n',
                    '): NativeWebView = defaultWebViewFactory(params).apply {\n'
                    '    val profile = coredevices.pebble.config.ConfigPageProfile.openFor(this, uuid)\n', expect=1)
    # Orb deletes this profile's folder at every start, so WebView has to forget the old one first.
    sign_in = 'pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt'
    replace_literal(sign_in, 'ProfileStore.getInstance().getOrCreateProfile(PROFILE)', 'signInProfile(PROFILE)', expect=1)
    replace_literal(sign_in, 'import androidx.webkit.ProfileStore\n', '', expect=1)
    # A profile that couldn't be deleted may hold another page's data, so nothing opens in one.
    replace_literal(sign_in, '    WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)\n',
                    '    ConfigPageProfile.supported\n', expect=1)
    replace_literal(sign_in, 'import androidx.webkit.WebViewFeature\n', '', expect=1)
    replace_literal(android, '        coredevices.pebble.config.ConfigPageProfile.supported\n',
                    '        coredevices.pebble.config.ConfigPageProfile.supported\n'
                    '    actual val oldPageLeft get() = !coredevices.util.webPageProfilesDeleted\n', expect=1)
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt',
                    'actual val enforced: Boolean = true)\n',
                    'actual val enforced: Boolean = true) {\n    actual val oldPageLeft = false\n}\n', expect=1)
    replace_literal(screen, '    val enforced: Boolean\n',
                    '    val enforced: Boolean\n\n'
                    "    /** The reason is data of an earlier page that couldn't be deleted. */\n"
                    '    val oldPageLeft: Boolean\n', expect=1)
    replace_literal(screen, """\
                        stringResource(Res.string.watchapp_settings_cant_open_safely),
""", """\
                        stringResource(
                            if (pageNetwork.oldPageLeft) Res.string.orb_settings_page_left
                            else Res.string.watchapp_settings_cant_open_safely
                        ),
""", expect=1)
    replace_literal(screen, 'import coreapp.pebble.generated.resources.watchapp_settings_cant_open_safely\n',
                    'import coreapp.pebble.generated.resources.orb_settings_page_left\n'
                    'import coreapp.pebble.generated.resources.watchapp_settings_cant_open_safely\n', expect=1)
    add_strings("pebble", {
        "orb_settings_page_left":
            "Orb couldn't delete the data an earlier settings page left on this phone. So that no other app "
            "gets it, Orb opens no settings page now. Restart the phone and try again.",
    })
    replace_literal(screen, 'internal expect suspend fun installLocalStorage(webView: NativeWebView)',
                    'internal expect suspend fun installLocalStorage(webView: NativeWebView)\n'
                    'internal expect fun closeConfigPageNetwork(webView: NativeWebView)', expect=1)
    replace_literal(screen, '/** [domains] each cover their subdomains; null leaves the page unrestricted. */',
                    '/** [domains] bound redirects; native requests still check permissions when null. */', expect=1)
    replace_literal(screen, '        // Fixed when the page opens: a domain approved later applies from the next visit.',
                    '        // Redirect policy is fixed for this visit; losing a network grant closes the page.', expect=1)
    replace_literal(android, 'private fun parseFileChooserResult(', '''internal actual fun closeConfigPageNetwork(webView: NativeWebView) {
    val store = configStorage.remove(webView) ?: return
    webView.settings.javaScriptEnabled = false
    webView.stopLoading()
    webView.loadUrl("about:blank")
    store.profile.destroy(webView)
}

private fun parseFileChooserResult(''', expect=1)
    replace_literal(ios, 'internal actual class ConfigPageNetwork(', '''internal actual fun closeConfigPageNetwork(webView: NativeWebView) {
    webView.stopLoading()
    webView.loadHTMLString("", null)
}

internal actual class ConfigPageNetwork(''', expect=1)

    # Every PKJS HTTP call uses the checked native transport; no browser CORS dependency or opt-out.
    replace_literal(runner, '''                if (libPebble.config.value.watchConfig.pkjsRequestsThroughApp) {
                    // In a block, so evaluating it again can't redeclare the class.
                    webView.evaluateJavascript(xhr.proxyJs() + "{" + XML_HTTP_REQUEST_JS + "}", null)
                }''', '''                // In a block, so evaluating it again can't redeclare the class.
                webView.evaluateJavascript(xhr.proxyJs() + "{" + XML_HTTP_REQUEST_JS + "}", null)
                webView.evaluateJavascript(PKJS_FETCH_JS, null)''', expect=1)
    replace_literal('libpebble3/src/androidMain/assets/webview_startup.html',
                    'connect-src file: http: https: data: blob:', 'connect-src data: blob:', expect=1)
    replace_literal(config, '    /** Android PKJS XMLHttpRequests go through the app, so their bytes are counted. */\n'
                    '    val pkjsRequestsThroughApp: Boolean = true,\n', '', expect=1)
    replace_literal(config, '            json.decodeFromString(string)', '''            val stored = json.parseToJsonElement(string)
            val migrated = migrateRemovedWatchSettings(stored)
            json.decodeFromJsonElement(LibPebbleConfig.serializer(), migrated).also {
                if (migrated != stored) saveToStorage(it)
            }''', expect=1)
    remove_setting('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
                   'PKJS requests through app instead of Webview')


def apply(extra_abis: list[str]) -> None:
    version_name, version_code = read_version()
    check_pin(version_name)
    check_replaced()
    if MARKER.exists():
        raise ApplyError("mobileapp/ already has Orb applied; run with --reset")

    for path in REMOVED:
        target = APP / path
        # is_symlink covers links whose target was removed earlier in this loop.
        if not (target.exists() or target.is_symlink()):
            raise ApplyError(f"{path}: expected to remove it, but it is not there")
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()

    shutil.copytree(OVERLAY, APP, dirs_exist_ok=True)

    # Build wiring.
    edit("settings.gradle.kts", r'^include\(":cactus-native"\)\n', "")
    with (APP / "settings.gradle.kts").open("a") as settings:
        settings.write('\napply(from = "orb/orb.settings.gradle.kts")\n')
    # Nothing in the build comes from JitPack or the local Maven cache. Leaving them in would
    # let a dependency change, or whatever is in the builder's ~/.m2, slip into the APK.
    edit("settings.gradle.kts", r'^[ \t]*maven\b.*"https://jitpack\.io".*\n', "", expect=2)
    edit(
        "settings.gradle.kts",
        r'^[ \t]*if \(properties\.getProperty\("USE_MAVEN_LOCAL"\) == "true"\) \{\n[ \t]*mavenLocal\(\)\n[ \t]*\}\n',
        "",
    )
    edit("settings.gradle.kts", r"^[ \t]*mavenLocal\(\)\n", "")
    # Core's own Maven server is left out too. Orb has its own Speex decoder, has no haversine
    # (the ring), and takes Kable from its authors: Core's fork changes only the Apple transport.
    edit(
        "settings.gradle.kts",
        r'^[ \t]*exclusiveContent \{\n[ \t]*forRepository \{ maven\("https://maven\.repebble\.com"\) \}\n'
        r'[ \t]*filter \{\n(?:[ \t]*includeGroup\("io\.github\.coredevices\.(?:kable|haversine|speex)"\)\n){3}'
        r'[ \t]*\}\n[ \t]*\}\n',
        "",
    )
    edit("gradle/libs.versions.toml", r'^kable = "0\.46\.1-core\.1"$', 'kable = "0.46.1"')
    edit("gradle/libs.versions.toml", r'^kable = \{ group = "io\.github\.coredevices\.kable",',
         'kable = { group = "com.juul.kable",')
    delete_lines(gradle_files(), DROPPED_ACCESSORS, at_least=10)
    edit(
        "libpebble3/build.gradle.kts",
        r"^publishing \{\n(?:(?!\}\n).*\n)*\}\n\n",
        "",
    )

    # The build must not depend on which JDKs the machine can provision: drop the toolchain
    # pins and state the bytecode target wherever the pin was the only thing setting it.
    edit(
        "blobdbgen/build.gradle.kts",
        r"^kotlin \{\n\s*jvmToolchain\(.*\)\n\}\n",
        "kotlin {\n"
        "    compilerOptions {\n"
        "        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)\n"
        "    }\n"
        "}\n\n"
        "java {\n"
        "    sourceCompatibility = JavaVersion.VERSION_17\n"
        "    targetCompatibility = JavaVersion.VERSION_17\n"
        "}\n",
    )
    edit(
        "blobannotations/build.gradle.kts",
        r"^    jvm\(\)\n",
        "    jvm {\n"
        "        compilerOptions {\n"
        "            jvmTarget.set(JvmTarget.JVM_17)\n"
        "        }\n"
        "    }\n",
    )
    delete_lines(gradle_files(), r"^\s*jvmToolchain\(", at_least=2)

    # App identity and version.
    edit(
        "androidApp/build.gradle.kts",
        r"\n[ \t]*configure<com\.google\.firebase\.crashlytics\.buildtools\.gradle\.CrashlyticsExtension> \{"
        r"\n[ \t]*mappingFileUploadEnabled = false\n[ \t]*\}",
        "",
        expect=2,
    )
    edit(
        "androidApp/build.gradle.kts",
        r'applicationId = "coredevices\.coreapp"',
        f'applicationId = "{APPLICATION_ID}"',
    )
    edit(
        "androidApp/build.gradle.kts",
        r"it\.versionCode\.set\(gitVersionCode\)",
        f"it.versionCode.set({version_code})",
    )
    edit(
        "androidApp/build.gradle.kts",
        r"it\.versionName\.set\(gitVersionName\)",
        f'it.versionName.set("{version_name}")',
    )
    edit(
        "androidApp/src/main/AndroidManifest.xml",
        r'\n[ \t]*<meta-data\n[ \t]*android:name="firebase_crashlytics_collection_enabled"\n[ \t]*android:value="true" />',
        "",
    )
    # Permissions that Core's libraries declare but nothing in Orb uses. Each was checked against
    # the release dex: no watch feature calls an API that needs it. WAKE_LOCK stays because
    # WorkManager takes wake locks itself. (The ring module declared more; it is removed whole.)
    unused_permissions = (
        "android.permission.BLUETOOTH_ADVERTISE",
        "android.permission.REQUEST_OBSERVE_COMPANION_DEVICE_PRESENCE",
        "android.permission.RUN_USER_INITIATED_JOBS",
        "android.permission.USE_BIOMETRIC",
        "android.permission.USE_FINGERPRINT",
    )
    edit(
        "androidApp/src/main/AndroidManifest.xml",
        r'^    <!-- Mixpanel -->\n    <uses-permission android:name="android\.permission\.ACCESS_NETWORK_STATE" />\n',
        '    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />\n'
        + "".join(
            f'    <uses-permission android:name="{name}" tools:node="remove" />\n'
            for name in unused_permissions
        ),
    )
    # The system speech recognizer checks its caller's microphone permission even when the caller
    # supplies the audio, so Orb's dictation needs RECORD_AUDIO. Core declared it only in the
    # ring module's manifest, which Orb removes.
    edit(
        "util/src/androidMain/AndroidManifest.xml",
        r"^    <uses-permission android:name=\"android\.permission\.RUN_USER_INITIATED_JOBS\" />\n",
        '    <uses-permission android:name="android.permission.RUN_USER_INITIATED_JOBS" />\n'
        "    <!-- Orb: dictation hands the watch's audio to the system speech recognizer, which still\n"
        "         checks the caller's microphone permission. -->\n"
        '    <uses-permission android:name="android.permission.RECORD_AUDIO" />\n',
    )
    edit(
        "androidApp/src/main/res/values/strings.xml",
        r'<string name="app_name" translatable="false">Pebble</string>',
        f'<string name="app_name" translatable="false">{APP_LABEL}</string>',
    )
    # A checkout without a keystore packages the release unsigned, for stores that sign.
    # F-Droid's tooling deletes the signing lines itself before this script runs.
    edit(
        "androidApp/build.gradle.kts",
        r'signingConfig = signingConfigs\.getByName\("release"\)',
        'signingConfig = signingConfigs.getByName("release").takeIf { it.storeFile?.exists() == true }',
        expect=(0, 1),
    )
    # Ship prebuilt native libraries as their AARs have them. Stripping uses whatever NDK the
    # machine has (F-Droid's build server has none), which would make the APK differ by machine
    # and rule out a reproducible, developer-signed release.
    edit(
        "androidApp/build.gradle.kts",
        r"^    packaging \{\n",
        "    packaging {\n"
        "        jniLibs {\n"
        '            keepDebugSymbols += "**/*.so"\n'
        "        }\n",
    )
    # The Gradle plugin otherwise embeds a dependency list encrypted to a Google key.
    edit(
        "androidApp/build.gradle.kts",
        r"^android \{\n",
        "android {\n"
        "    dependenciesInfo {\n"
        "        includeInApk = false\n"
        "        includeInBundle = false\n"
        "    }\n",
    )
    edit(
        "androidApp/build.gradle.kts",
        r'"proguard-rules\.pro"\)',
        '"proguard-rules.pro", "../orb/orb-proguard-rules.pro")',
    )

    # Core's telemetry: the watch's analytics heartbeats and Memfault diagnostic chunks, queued
    # in the database and uploaded to Core and to Memfault. Orb builds have no endpoint or key
    # for either, so the code could never send anything; it is removed rather than left inert.
    # The upload classes and their serial helper are in REMOVED. The
    # library drops non-health system data before parsing it (remove_library_telemetry()).
    # drop_core_telemetry_tables() also removes the old on-phone queues.
    services = "pebble/src/commonMain/kotlin/coredevices/pebble/services"
    edit(watch_module_path := "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt",
         r"^import coredevices\.pebble\.services\.(Memfault|AnalyticsHeartbeatQueue|AnalyticsIngest|MemfaultChunkQueue)\n",
         "", expect=4)
    edit(watch_module_path,
         r"^[ \t]*singleOf\(::(Memfault|MemfaultChunkQueue|AnalyticsIngest|AnalyticsHeartbeatQueue)\)\n",
         "", expect=4)
    firmware_check = "pebble/src/commonMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateCheck.kt"
    edit(firmware_check, r"^import coredevices\.pebble\.services\.Memfault\n", "")
    edit(firmware_check, r"^[ \t]*private val memfault: Memfault,\n", "")
    delegate = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleAppDelegate.kt"
    edit(delegate, r"^import coredevices\.pebble\.services\.(AnalyticsHeartbeatQueue|MemfaultChunkQueue)\n",
         "", expect=2)
    edit(delegate, r"^[ \t]*private val (memfaultChunkQueue: MemfaultChunkQueue|analyticsHeartbeatQueue: AnalyticsHeartbeatQueue),\n",
         "", expect=2)
    edit(delegate, r"^[ \t]*(memfaultChunkQueue|analyticsHeartbeatQueue)\.startProcessing\(GlobalScope\)\n",
         "", expect=2)
    edit(delegate,
         r"^[ \t]*scope\.launch \{\n[ \t]*(memfaultChunkQueue|analyticsHeartbeatQueue)\.uploadPendingFromDb\(\)\n[ \t]*\},\n",
         "", expect=2)
    web_services = f"{services}/PebbleWebServices.kt"
    edit(web_services, r"^import coredevices\.pebble\.services\.Memfault\.Companion\.serialForMemfault\n", "")
    edit(web_services, r"^[ \t]*private val (memfaultChunkQueue: MemfaultChunkQueue|analyticsHeartbeatQueue: AnalyticsHeartbeatQueue),\n",
         "", expect=2)
    for method in ("uploadMemfaultChunk", "uploadAnalyticsHeartbeat"):
        remove_kotlin_block(web_services, rf"^    override fun {method}\(")

    # The health library falls back to Google Fit, which needs Google Play services, on phones
    # without Health Connect. Switch the fallback off and drop its activity.
    watch_module = "pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt"
    edit(
        watch_module,
        r"^import com\.viktormykhailiv\.kmp\.health\.HealthManagerFactory\n",
        "import com.viktormykhailiv.kmp.health.HealthManagerFactory\n"
        "import com.viktormykhailiv.kmp.health.HealthManagerFactoryOptions\n",
    )
    edit(
        watch_module,
        r"HealthManagerFactory\(\)\.createManager\(\)",
        "HealthManagerFactory().createManager(HealthManagerFactoryOptions(useGoogleFit = false))",
    )
    edit(
        "androidApp/src/main/AndroidManifest.xml",
        r"^    </application>\n",
        '        <activity\n'
        '            android:name="com.viktormykhailiv.kmp.health.legacy.GoogleFitPermissionActivity"\n'
        '            tools:node="remove" />\n'
        "    </application>\n",
    )
    # Core names these after its own package; they have to follow the application ID.
    edit(
        "pebble/src/androidMain/AndroidManifest.xml",
        r'android:authorities="coredevices\.coreapp\.pebblekit"',
        'android:authorities="${applicationId}.pebblekit"',
    )
    edit(
        "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationHandler.kt",
        r'packageName == "coredevices\.coreapp" &&',
        f'packageName == "{APPLICATION_ID}" &&',
    )
    edit(
        "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/notification/NotificationDecisionTest.kt",
        r'notification\("coredevices\.coreapp", "Test Notification"',
        f'notification("{APPLICATION_ID}", "Test Notification"',
    )
    for provider in ("google", "apple", "github"):
        edit("gradle.properties", rf"^{provider}AuthEnabled=true$", f"{provider}AuthEnabled=false")

    # Call sites of Google code in files that change too often upstream to replace whole.
    main_application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    edit(main_application, r"^import com\.google\.firebase\.Firebase\n", "")
    edit(main_application, r"^import com\.google\.firebase\.crashlytics\.crashlytics\n", "")
    edit(
        main_application,
        r"^[ \t]*if \(AppContext\(this\)\.isDebugBuild\(\)\) \{\n"
        r"[ \t]*Firebase\.crashlytics\.setCrashlyticsCollectionEnabled\(false\)\n"
        r"[ \t]*\}\n",
        "",
    )
    android_module = "composeApp/src/androidMain/kotlin/coredevices/coreapp/di/androidDefaultModule.kt"
    edit(android_module, r"^import com\.google\.android\.play\.core\.appupdate\.AppUpdateManagerFactory\n", "")
    edit(android_module, r"^[ \t]*factory \{ AppUpdateManagerFactory\.create\(get\(\)\) \}\n", "")

    # Onboarding (replaced: OnboardingScreen.kt) goes straight from the welcome page to the
    # permissions; Orb supports watches only and has no account to sign in to. Core's trademark
    # rules leave "Pebble" only for saying which watches the app is for, so the welcome page
    # shows Orb's name, not the Pebble logo. The notification texts of the background service
    # (replaced: PebbleService.kt) name Orb and the watch, not Pebble.

    # Core defaults to cloud speech recognition, which needs a Core account.
    edit(
        "util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt",
        r"val mode: CactusSTTMode = CactusSTTMode\.RemoteOnly,",
        "val mode: CactusSTTMode = CactusSTTMode.PlatformOnly,",
    )

    # Core stamps the build with `git describe`, which reports a modified checkout here. Core's API
    # clients sent it as their user agent, but none of them is left: Orb's requests all say
    # "ktor-client". A fixed value keeps the build reproducible.
    edit(
        "util/build.gradle.kts",
        r"^val headSha by lazy \{\n"
        r"[ \t]*project\.providers\.exec \{\n"
        r'[ \t]*commandLine\("git", "describe", "--always", "--dirty"\)\n'
        r"[ \t]*\}\.standardOutput\.asText\.get\(\)\.trim\(\)\n"
        r"\}\n",
        f'val headSha = "{version_name}"\n',
    )

    # Core's "System" speech mode asks for this permission when selected. Android's speech
    # recognition service requires the microphone permission of its caller.
    edit(
        "util/src/androidMain/kotlin/coredevices/util/AndroidPermissionRequester.kt",
        r'Permission\.SpeechRecognizer -> throw IllegalArgumentException\("SpeechRecognizer not needed on Android"\)',
        "Permission.SpeechRecognizer -> listOf(Manifest.permission.RECORD_AUDIO)",
    )

    settings_screen = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt"
    for title in REMOVED_SETTINGS:
        remove_setting(settings_screen, title)
    # Of the speech modes, only the system recognizer and Rebble's service work without Core's
    # cloud or the removed on-device engine.
    edit(
        settings_screen,
        r"^(\s*)CactusSTTMode\.RebbleOnly,\n"
        r"\s*CactusSTTMode\.RebbleFirst,\n"
        r"\s*CactusSTTMode\.RebbleFallback -> rebbleVoiceAvailable\n"
        r"(\s*)CactusSTTMode\.PlatformOnly -> platformSttAvailable\n"
        r"\s*else -> true\n",
        r"\1CactusSTTMode.RebbleOnly -> rebbleVoiceAvailable\n"
        r"\2CactusSTTMode.PlatformOnly -> platformSttAvailable\n"
        r"\2else -> false\n",
    )
    set_string("pebble", "settings_new_bug_report", "Share Logs", was="New Bug Report")
    set_string("pebble", "settings_new_bug_report_desc",
               "Share the app and watch logs, e.g. with an issue report",
               was="Please report a bug if anything went wrong!")

    # Core's update server answers only signed-in accounts; take Core's watches' firmware from
    # Core's GitHub releases instead (overlay: pebble/.../firmware/GitHubFirmware.kt).
    util_module = "composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt"
    edit(util_module, r"^import coredevices\.api\.EngDashOtaApiImpl\n",
         "import coredevices.pebble.firmware.GitHubFirmwareApi\n")
    edit(util_module,
         r"single \{ EngDashOtaApiImpl\(appVersion = get<CoreAppVersion>\(\)\.version\) \} bind EngDashOtaApi::class",
         "single { GitHubFirmwareApi(get(), get()) } bind EngDashOtaApi::class")
    edit(settings_screen, r"^(\s*)\) \+ watchPrefs\n", r"\1) + watchPrefs + orbPinnedFirmwareSetting()\n")
    # A pinned version is the user's explicit choice, possibly a downgrade: offer it, never
    # install it unattended.
    edit(
        "pebble/src/commonMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.kt",
        r"^([ \t]*)update\.installsDirectly &&\n",
        r"\1update.installsDirectly &&" "\n" r'\1!update.url.contains("&orb-pinned") &&' "\n",
    )

    # Battery history is a page on Core's server for signed-in accounts.
    edit(
        settings_screen,
        r"^\s*Section\.Battery -> PebbleNavBarRoutes\.BatterySettingsRoute\n",
        "",
    )
    # The Watches screen's "Battery Life" menu item is removed in its replacement
    # (WatchesScreen.kt).

    # The bug-report screen can only submit to Core when signed in, but sharing the report
    # as a file works. Make sharing the main action.
    bug_report = "composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt"
    edit(
        bug_report,
        r"enabled = !sending && !showSuccess && !screenshotLoading && user != null && canSendReports,",
        "enabled = !sending && !showSuccess && !screenshotLoading,",
    )
    edit(bug_report, r"sendLogs\(shareLocally = false\)", "sendLogs(shareLocally = true)")
    set_string("composeApp", "bug_report_send", "Share Logs", was="Send Report")
    edit(
        bug_report,
        r"^[ \t]*if \(user == null\) \{\n"
        r"[ \t]*Text\(\n"
        r"[ \t]*stringResource\(Res\.string\.bug_report_must_sign_in\),\n"
        r"(?:.*\n)*?"
        r"[ \t]*Spacer\(Modifier\.height\(8\.dp\)\)\n"
        r"[ \t]*\}\n",
        "",
    )
    # Core's bug-filing guide, its changelog, and its list of submitted reports.
    edit(
        bug_report,
        r"^[ \t]*PebbleElevatedButton\(\n"
        r"[ \t]*onClick = \{\n"
        r"[ \t]*scope\.launch \{\n"
        r'[ \t]*platform\.openUrl\("https://pbl\.zip/bugs"\)\n'
        r"(?:.*\n)*?"
        r'[ \t]*platform\.openUrl\("https://ndocs\.repebble\.com/changelog"\)\n'
        r"(?:.*\n)*?"
        r"[ \t]*fontWeight = FontWeight\.Bold\n"
        r"[ \t]*\)\n",
        "",
    )
    set_string("composeApp", "bug_report_logs_note",
               "The file holds logs and device info. Check what is in it before posting it publicly.",
               was="Please note that logs + device info will be sent with this report")
    edit(
        bug_report,
        r"^[ \t]*ElevatedCard\(\n"
        r"(?:(?![ \t]*ElevatedCard\().*\n)*?"
        r"[ \t]*coreNav\.navigateTo\(CommonRoutes\.ViewMyBugReportsRoute\)\n"
        r"(?:.*\n)*?"
        r"[ \t]*text = stringResource\(Res\.string\.bug_report_my_reports\),\n"
        r"[ \t]*fontSize = 14\.sp,\n"
        r"[ \t]*\)\n"
        r"[ \t]*\}\n"
        r"[ \t]*\}\n"
        r"[ \t]*\}\n",
        "",
    )
    set_string("composeApp", "bug_report_describe", "Describe the problem (goes into the file)",
               was="Please describe the bug")

    remove_index_ring(settings_screen)
    remove_core_speech(settings_screen)
    confirm_external_input()
    remove_core_account_screens(settings_screen)
    remove_core_support_chat()
    remove_crashlytics()
    remove_cloud_locker()
    remove_core_account()
    remove_firebase()
    remove_analytics()
    remove_sync_manager()
    remove_release_additions()
    remove_library_telemetry()
    ask_before_chat()
    ignore_sideloaded_image_urls()
    name_orb_in_strings()
    remove_dead_leftovers()
    harden_release_manifest()
    remove_help_page()
    remove_debug_receivers()
    remove_qa_flag()
    block_cleartext()
    opt_in_memory_protections()
    set_backup_rules()
    drop_core_telemetry_tables()
    remove_google_fit()
    fit_delegate_call()
    harden_orb_release()
    harden_config_pages_and_archives()
    fix_live_watchapp_network()
    fix_recovery_pebblekit_and_release_checks()
    fix_final_release_findings()
    fix_runtime_release_findings()
    fix_round6_findings()
    remove_classic_pebblekit()
    check_voice_sizes()
    refuse_malformed_input()
    match_permission_setting_label()
    keep_language_packs_from_files()
    ask_services_for_less()
    see_only_launcher_apps()
    ask_only_for_used_permissions()
    keep_languages_together()
    set_webview_settings()
    take_weather_from_the_phone()
    bound_js_bridge()
    sign_in_in_own_process()
    from tools import apply_connection, apply_removals, apply_updates, apply_repairs
    apply_connection.apply(sys.modules[__name__])
    apply_removals.apply(sys.modules[__name__])
    apply_updates.apply(sys.modules[__name__])
    for path in APP.glob("*/src/**/*.kt"):
        text = path.read_text()
        if "coreOrange" in text:
            path.write_text(text.replace("coreOrange", "orbAccent"))
    apply_repairs.apply(sys.modules[__name__])
    drop_unused_strings()

    if extra_abis:
        edit(
            "androidApp/build.gradle.kts",
            r'abiFilters \+= setOf\("armeabi-v7a", "arm64-v8a"\)',
            "abiFilters += setOf("
            + ", ".join(f'"{abi}"' for abi in ["armeabi-v7a", "arm64-v8a", *extra_abis])
            + ")",
        )

    MARKER.write_text(f"{version_name}\n")
    print(f"Applied Orb {version_name} ({version_code}) to {APP.relative_to(ROOT)}/")


def fix_recovery_pebblekit_and_release_checks() -> None:
    """Keep review fixes reproducible after restoring the pinned Core checkout."""
    manifest = "androidApp/src/main/AndroidManifest.xml"
    edit(manifest, r'^                <data android:scheme="file" />\n', '', expect=2)

    fw = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/FirmwareUpdater.kt"
    replace_literal(fw, 'if (!pinned && update.version < fwupProps.runningFwVersion)',
                    'if (!pinned && !fwupProps.runningFwVersion.isRecovery && update.version < fwupProps.runningFwVersion)')
    replace_literal(fw, 'import io.rebble.libpebblecommon.web.FirmwareDownloader',
                    'import io.rebble.libpebblecommon.web.discardFirmwareDownload\nimport io.rebble.libpebblecommon.web.FirmwareDownloader')
    replace_literal(fw, '''    fun record(identifier: PebbleIdentifier, install: FirmwareInstall, reason: Reason = Reason.Interrupted): Unit =
        pending.update { it + (identifier to Pending(install, reason)) }

    fun clear(identifier: PebbleIdentifier): Unit = pending.update { it - identifier }''', '''    fun record(identifier: PebbleIdentifier, install: FirmwareInstall, reason: Reason = Reason.Interrupted) {
        val previous = pending.value[identifier]?.install
        pending.update { it + (identifier to Pending(install, reason)) }
        if (previous != null && previous.path != install.path && previous.update.url.isNotEmpty()) {
            discardFirmwareDownload(previous.path)
        }
    }

    fun clear(identifier: PebbleIdentifier) {
        val removed = pending.value[identifier]?.install
        pending.update { it - identifier }
        if (removed != null && removed.update.url.isNotEmpty()) discardFirmwareDownload(removed.path)
    }''')
    # The next PRF connection still needs the bundle. Clearing it is abandonment only on failure.
    replace_literal(fw, '''                pendingInstalls.clear(identifier)
                if (runningFwVersion.isRecovery) {''', '''                if (runningFwVersion.isRecovery) {''')
    replace_literal(fw, '''                    continueInPrf(pending.install)
                } else {''', '''                    continueInPrf(pending.install)
                } else {
                    pendingInstalls.clear(identifier)''')
    replace_literal(fw, '''            if (route !is InstallRoute.Direct) {
                _firmwareUpdateState''', '''            if (route !is InstallRoute.Direct) {
                pendingInstalls.clear(identifier)
                _firmwareUpdateState''')
    replace_literal(fw, '''                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    logger.w(e) { "Failed to parse firmware: ${e.message}" }''', '''                } catch (e: CancellationException) {
                    discardFirmwareDownload(path)
                    throw e
                } catch (e: Exception) {
                    discardFirmwareDownload(path)
                    logger.w(e) { "Failed to parse firmware: ${e.message}" }''')
    replace_literal(fw, '''            if (route == null) {
                _firmwareUpdateState''', '''            if (route == null) {
                pendingInstalls.clear(identifier)
                _firmwareUpdateState''')
    replace_literal(fw, '''           _firmwareUpdateState.value = FirmwareUpdateStatus.NotInProgress.Idle(e, trigger)
        }
    }

    private suspend fun determineResumeOffsets''', '''           _firmwareUpdateState.value = FirmwareUpdateStatus.NotInProgress.Idle(e, trigger)
        } finally {
            // Metadata may survive for a resumed transfer or failed boot; the next attempt can
            // re-download. Only the reboot-into-PRF handoff needs to keep the actual bundle.
            if (install.update.url.isNotEmpty()) discardFirmwareDownload(install.path)
        }
    }

    private suspend fun determineResumeOffsets''')
    lang = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/LanguagePackInstaller.kt"
    replace_literal(lang, '            logger.d { "installLanguagePack() $path" }', '''            try {
            logger.d { "installLanguagePack() $path" }''')
    replace_literal(lang, '''                source.close()
            }
        }
    }
}''', '''                source.close()
            }
            } finally {
                if (sideloadPath == null) io.rebble.libpebblecommon.web.discardFirmwareDownload(path)
            }
        }
    }
}''')

    ws = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/WebSocketManager.kt'
    replace_literal(ws, '        private val job = atomic<Job?>(null)', '''        private val job = atomic<Job?>(null)
        private val overflow = atomic(false)''')
    replace_literal(ws, '''                eval("$js._onClose($ABNORMAL_CLOSURE, '', false)")
                throw e''', '''                if (overflow.value) fail() else eval("$js._onClose($ABNORMAL_CLOSURE, '', false)")
                throw e''')
    replace_literal(ws, '            outgoing.trySend(frame)', '            enqueue(frame)')
    replace_literal(ws, '            outgoing.trySend(Frame.Close(CloseReason(code.toShort(), reason)))',
                    '            enqueue(Frame.Close(CloseReason(code.toShort(), reason)))')
    replace_literal(ws, '        fun cancel() {', '''        private fun enqueue(frame: Frame) {
            if (outgoing.trySend(frame).isFailure && overflow.compareAndSet(false, true)) {
                // Bridge calls cannot suspend. Fail the entire stream instead of losing a frame.
                outgoing.close()
                session.value?.cancel()
                job.value?.cancel()
            }
        }

        fun cancel() {''')

    sender = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleSenderReceiver.kt'
    replace_literal(sender, '''                    val result = runOnConnectedWatches(targets) { watch ->
                        if (!allowed) TransmissionResult.FailedNoPermissions
                        else {''', '''                    val result = io.rebble.libpebblecommon.pebblekit.companionResults(allowed) {
                        runOnConnectedWatches(targets) { watch ->''')
    replace_literal(sender, '''        return runOnConnectedWatches(watches) { watch ->
            val companionApp''', '''        return io.rebble.libpebblecommon.pebblekit.companionResults(
            isAllowedToCommunicate(callingPackage, watchappUUID)
        ) { runOnConnectedWatches(watches) { watch ->
            val companionApp''')
    replace_literal(sender, '''            companionApp.sendMessage(data)
        }
''', '''            companionApp.sendMessage(data)
        } }
''')
    # The base entry points have no caller identity; the onBind wrapper handles authorized calls.
    replace_literal(sender, '''        return runOnConnectedWatches(watches) {
            TransmissionResult.FailedNoPermissions
        }''', '''        return emptyMap()''', expect=2)

    replace_literal('util/src/androidMain/kotlin/PlatformShareLauncher.android.kt', 'type = "audio/wav"', 'type = "application/zip"')
    set_string('pebble', 'plugin_help_intro',
               'Plugins integrate with online services and your phone to provide shortcuts and live data to watchfaces and apps.',
               was='Plugins integrate with online services and your phone to provide shortcuts and live data to watchfaces, apps, and the Index Agent.')
    removed_permissions = r'(?:SET_INDEX_ALARMS|SEND_MESSAGES_BEEPER|WRITE_INDEX_NOTES|WRITE_INDEX_REMINDERS)'
    edit('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/plugin/PluginPermissions.kt',
         r'^    public const val ' + removed_permissions + r': String = .*\n', '', expect=4)
    edit('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/PermissionRegistry.kt',
         r'^        PermissionDefinition\(PluginPermissions\.' + removed_permissions + r', .*\n', '', expect=4)
    edit('pebble/src/commonMain/kotlin/coredevices/pebble/ui/InstallReview.kt',
         r'^    PluginPermissions\.' + removed_permissions + r' -> .*\n', '', expect=8)
    # Permission names are strings in storage; unknown names already parse and fail closed.

    nav = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt'
    remove_kotlin_block(nav, r'^                scope.launch \{(?=\n                    deepLinks.navigateToDeepLink.collect)')
    edit(nav, r'^    val deepLinks: CoreDeepLinkHandler = koinInject\(\)\n', '')
    replace_literal(nav, '''        composable<CommonRoutes.BugReport>(
            deepLinks = listOf(
                NavDeepLink("pebblecore://deep-link/bug-report?pebble={pebble}&context={context}&text={text}")
            )
        ) {''', '''        composable<CommonRoutes.BugReport> {''')
    for path in ('composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt',
                 'composeApp/src/iosMain/kotlin/coredevices/coreapp/IOSDelegateShortcuts.kt',
                 'composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt'):
        edit(path, r'^import coredevices.coreapp.ui.navigation.CoreDeepLinkHandler\n', '')
    activity = 'composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt'
    edit(activity, r'^    private val coreDeepLinkHandler: CoreDeepLinkHandler by inject\(\)\n', '')
    edit(activity, r'^            coreDeepLinkHandler.handle\(it\)\n', '')
    edit('composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt', r'^    singleOf\(::CoreDeepLinkHandler\)\n', '')
    (APP / 'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandler.kt').unlink()
    dead_test = APP / 'composeApp/src/commonTest/kotlin/coredevices/coreapp/ui/navigation/CoreDeepLinkHandlerTest.kt'
    if sha256(dead_test) != 'cd116f99cce317aa67d5e339cc2769e2c663899333fd7f70b3d4a091c4286e42':
        raise ApplyError('Core deep-link tests changed; review removed routes')
    dead_test.unlink()

    source_ui = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt'
    replace_literal(source_ui, '''parsedUrl.protocolOrNull in setOf(URLProtocol.HTTP, URLProtocol.HTTPS)''',
                    '''parsedUrl.protocolOrNull == URLProtocol.HTTPS''')
    set_string('pebble', 'appstore_source_url', 'Source URL (HTTPS)', was='Source URL')
    deep = 'pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt'
    replace_literal(deep, '''            if (name.isBlank() || url.isBlank()) return null''',
                    '''            if (name.isBlank() || !coredevices.pebble.services.validNewSourceUrl(url)) return null''')
    dao = 'util/src/commonMain/kotlin/coredevices/database/AppstoreSource.kt'
    sources = 'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreSources.kt'


    tracker = 'pebble/src/commonMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.kt'
    replace_literal(tracker, '    suspend fun updateWatchNow(libPebble: LibPebble, identifier: String)',
                    '    suspend fun updateWatchNow(libPebble: LibPebble, identifier: String, expectedVersion: String? = null)')
    replace_literal(tracker, 'override suspend fun updateWatchNow(libPebble: LibPebble, identifier: String)',
                    'override suspend fun updateWatchNow(libPebble: LibPebble, identifier: String, expectedVersion: String?)')
    replace_literal(tracker, 'if (update !is FirmwareUpdateCheckResult.FoundUpdate) {',
                    'if (update !is FirmwareUpdateCheckResult.FoundUpdate ||\n            (expectedVersion != null && update.version.stringVersion != expectedVersion)) {')
    replace_literal(tracker, '''            showUpdateAction = true,
''', '''            showUpdateAction = true,
            version = update.version.stringVersion,
''')
    replace_literal(tracker, 'private suspend fun notify(title: String, body: String, key: Int, identifier: PebbleIdentifier, showUpdateAction: Boolean)',
                    'private suspend fun notify(title: String, body: String, key: Int, identifier: PebbleIdentifier, showUpdateAction: Boolean, version: String? = null)')
    replace_literal(tracker, 'notifyFirmwareUpdate(appContext, title, body, key, identifier, showUpdateAction, updateResultTitle)',
                    'notifyFirmwareUpdate(appContext, title, body, key, identifier, showUpdateAction, updateResultTitle, version)')
    # All expect/actual declarations carry the advertised version to the Android PendingIntent.
    for path in (tracker,
                 'pebble/src/androidMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.android.kt',
                 'pebble/src/iosMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.ios.kt'):
        replace_literal(path, '    updateResultTitle: String,\n)', '    updateResultTitle: String,\n    version: String?,\n)')
    android_tracker = 'pebble/src/androidMain/kotlin/coredevices/pebble/firmware/FirmwareUpdateUiTracker.android.kt'
    edit(android_tracker, r'^import coredevices.pebble.RealPebbleDeepLinkHandler.Companion.updateNowUri\n', '')
    edit(android_tracker, r'^import android.app.PendingIntent.FLAG_MUTABLE\n', '')
    edit(android_tracker, r'^import android.app.PendingIntent.FLAG_UPDATE_CURRENT\n', '')
    edit(android_tracker, r'^    val updatePhoneIntent = context.packageManager.getLaunchIntentForPackage\(context.packageName\)\n(?:.*\n)*?(?=    val builder = NotificationCompat.Builder)', '''    val broadcastIntent = Intent(context, UpdateActionReceiver::class.java).apply {
        // A unique identity per watch and advertised version prevents another offer replacing it.
        data = android.net.Uri.Builder().scheme("orb-internal").authority("firmware")
            .appendPath(identifier.asString).appendPath(version.orEmpty()).build()
        putExtra(EXTRA_WATCH_IDENTIFIER, identifier.asString)
        putExtra(EXTRA_VERSION, version)
    }
    val updateIntent = PendingIntent.getBroadcast(context, 0, broadcastIntent, PendingIntent.FLAG_IMMUTABLE)
''')
    replace_literal(android_tracker, 'updatePhonePendingIntent', 'updateIntent')
    replace_literal(android_tracker, 'updateIntentWatch', 'updateIntent')
    replace_literal(android_tracker, '.setShowsUserInterface(true)', '.setShowsUserInterface(false)')
    replace_literal(android_tracker, 'private const val EXTRA_WATCH_IDENTIFIER = "IDENTIFIER"',
                    'private const val EXTRA_WATCH_IDENTIFIER = "IDENTIFIER"\nprivate const val EXTRA_VERSION = "VERSION"')
    replace_literal(android_tracker, '''        val identifier = intent.getStringExtra(EXTRA_WATCH_IDENTIFIER)''',
                    '''        val version = intent.getStringExtra(EXTRA_VERSION) ?: return
        val identifier = intent.getStringExtra(EXTRA_WATCH_IDENTIFIER)''')
    replace_literal(android_tracker, 'firmwareUpdateUiTracker.updateWatchNow(libPebble, identifier)',
                    'firmwareUpdateUiTracker.updateWatchNow(libPebble, identifier, version)')
    replace_literal(android_tracker, 'Firmware udpate notifications', 'Firmware update notifications')

    preview = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt'
    replace_literal(preview, '''            identifier: String
        ) {''', '''            identifier: String,
            expectedVersion: String?,
        ) {''')
    replace_literal(ws, '''                eval("$js._onClose($code, ${Json.encodeToString(reason?.message.orEmpty())}, true)")''',
                    '''                if (overflow.value) fail()
                else eval("$js._onClose($code, ${Json.encodeToString(reason?.message.orEmpty())}, true)")''')
    # The dialog and deep-link path enforce the same HTTPS-only source policy.
    replace_literal(source_ui, '''    val parsedUrl = parseUrl(normalizedUrl)
    // Feed urls are concatenated into request paths, so anything past the path is a broken source.
    val urlValid = parsedUrl != null &&
            parsedUrl.protocolOrNull == URLProtocol.HTTPS &&
            parsedUrl.encodedQuery.isEmpty() &&
            parsedUrl.fragment.isEmpty() &&
            normalizedUrl !in existingUrls''', '''    val urlValid = coredevices.pebble.services.validNewSourceUrl(normalizedUrl) &&
            normalizedUrl !in existingUrls''')
    # Staged catalog language downloads use the same owned-temp-file lifecycle as URL installs.
    repository = 'pebble/src/commonMain/kotlin/coredevices/pebble/services/LanguagePackRepository.kt'
    replace_literal(repository, 'val directory = getLockerPBWCacheDirectory(appContext)',
                    'val directory = io.rebble.libpebblecommon.web.firmwareDownloadDirectory(appContext)')
    replace_literal(repository, 'val path = Path(directory, "language.pbl")',
                    'val path = Path(directory, "download-${kotlin.uuid.Uuid.random()}.pbl")')
    replace_literal(lang, 'if (sideloadPath == null) io.rebble.libpebblecommon.web.discardFirmwareDownload(path)',
                    'firmwareDownloader.discardDownload(path)')

    socket_test = 'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/js/WebSocketManagerTest.kt'
    replace_literal(socket_test, '    private val internet =', '    @Test\n    fun overflowingTheOutgoingQueueReportsErrorAndCloses() = runTest {\n        val client = HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }\n        val evals = mutableListOf<String>()\n        val manager = WebSocketManager(this, { evals.add(it) }, client, Uuid.random(), internet, { _, _, _, _, _ -> })\n        manager.dispatch("createInstance", listOf("wss://stream.example.com/", ""))\n        runCurrent()\n        repeat(65) { manager.dispatch("send", listOf(1, "frame", false)) }\n        awaitSockets()\n        assertEquals(listOf("$INSTANCE._onError()", ABNORMAL_CLOSE), evals)\n        client.close()\n    }\n\n    private val internet =')

    # A companion removed by an app update must lose its persisted association too.
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/AppPermissions.kt',
                    '        val all = requested.all', '        val all = requested.all\n        val removedCompanions = dao.getByAppUuid(appUuid).map { it.permission }.filter {\n            permissionOf(it) == PluginPermissions.PEBBLEKIT_2 && it !in all\n        }\n        if (removedCompanions.isNotEmpty()) dao.deleteByAppUuidAndPermissions(appUuid, removedCompanions)')

    edit(deep, r'^        fun updateNowUri\(identifier: PebbleIdentifier\): Uri = .*\n', '')
    replace_literal(deep, 'SHOW_WATCHES_HOST -> handleShowWatches(uri.path)', 'SHOW_WATCHES_HOST -> handleShowWatches()')
    replace_literal(deep, 'private fun handleShowWatches(path: String?)', 'private fun handleShowWatches()')

    replace_literal(lang, '        if (_state.value !is LanguagePackInstallState.Idle) {\n            return\n        }', '        if (_state.value !is LanguagePackInstallState.Idle) {\n            sideloadPath?.let(firmwareDownloader::discardDownload)\n            return\n        }')
    replace_literal(lang, '                firmwareDownloader.discardDownload(path)\n            }\n        }\n    }\n}', '                firmwareDownloader.discardDownload(path)\n            }\n        }.invokeOnCompletion {\n            // Also covers a connection scope cancelled before the install coroutine starts.\n            sideloadPath?.let(firmwareDownloader::discardDownload)\n        }\n    }\n}')

def fix_final_release_findings() -> None:
    """Release corrections; keep behavior close to Core where it is safe."""
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt',
        """            appstoreSourceDao.getAllSources().first()
        }
    }
""",
        """            appstoreSourceDao.getAllSources().first()
        }.filter { validSourceUrl(it.url) }
    }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt',
        '                    Text(text = source.url)',
        """                    Column {
                        Text(text = source.url)
                        if (!coredevices.pebble.services.validSourceUrl(source.url)) {
                            Text("This source uses http and is not loaded; delete it and add the https address")
                        }
                    }""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        """        useCache: Boolean = true,
    ): List<LockerEntry>? {""",
        """        useCache: Boolean = true,
    ): List<LockerEntry>? {
        if (!validSourceUrl(source.url)) return null""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        '    ): StoreAppResponse? {',
        """    ): StoreAppResponse? {
        if (!validSourceUrl(source.url)) return null""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        '    suspend fun fetchAppStoreHome(type: AppType, hardwarePlatform: WatchType?, useCache: Boolean): AppStoreHome? {',
        """    suspend fun fetchAppStoreHome(type: AppType, hardwarePlatform: WatchType?, useCache: Boolean): AppStoreHome? {
        if (!validSourceUrl(source.url)) return null""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        """                appstoreCollectionDao.insertCollectionIfMissing(
                    AppstoreCollection(
                        sourceId = source.id,
                        title = "Hearted",""",
        """                if (source.isRebbleFeed() && isLoggedIn()) appstoreCollectionDao.insertCollectionIfMissing(
                    AppstoreCollection(
                        sourceId = source.id,
                        title = "Hearted",""",
    )
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', '        val showHearted = heartedRow?.enabled == true', '        val showHearted = source.isRebbleFeed() && isLoggedIn() && heartedRow?.enabled == true')
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt', 'if (isForbidden(request?.url) || !isNetworkAllowed(request?.url))', 'if (!pkjsAssetUrlAllowed(request?.url?.toString()))')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        """    /** Called off the main thread, so blocking is fine. */
    private fun isNetworkAllowed(url: Uri?): Boolean {
        val scheme = url?.scheme?.lowercase()
        if (scheme != "http" && scheme != "https") return true
        val verdict = runBlocking { networkAccess.check(url.toString(), wait = false) }
        if (verdict is PluginNetworkVerdict.Denied) logger.w { "PKJS request refused host=${safeLogHost(url.toString())}" }
        // Bytes unknown: the WebView makes this request itself.
        if (verdict is PluginNetworkVerdict.Allowed) dataUsage.record(Uuid.parse(appInfo.uuid), url.toString(), 0, 0, requests = 1)
        return verdict is PluginNetworkVerdict.Allowed
    }

    private fun isForbidden(url: Uri?): Boolean {
        return if (url == null) {
            logger.w { "Blocking null URL" }
            true
        } else if (url.scheme?.uppercase() != "FILE") {
            false
        } else if (url.path?.uppercase() == jsPath.toString().uppercase()) {
            false
        } else {
            logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.REFUSED, url.toString()) }
            true
        }
    }

""",
        '',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        '            val appScript = withContext(Dispatchers.IO) { File(jsUrl).readText() }',
        """            val appScript = withContext(Dispatchers.IO) {
                kotlinx.io.files.SystemFileSystem.source(kotlinx.io.files.Path(jsUrl)).buffered().use {
                    it.readStringBounded(MAX_PKJS_BYTES)
                }
            }""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'import co.touchlab.kermit.Logger',
        """import kotlinx.io.buffered
import io.rebble.libpebblecommon.disk.readStringBounded
import io.rebble.libpebblecommon.disk.MAX_PKJS_BYTES
import co.touchlab.kermit.Logger""",
    )
    replace_literal('libpebble3/src/androidMain/assets/webview_startup.html', 'content="script-src file: http: https:', 'content="default-src \'none\'; img-src \'self\' file: data: blob:; script-src file:')
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt', 'import kotlinx.io.readString', 'import io.rebble.libpebblecommon.disk.readStringBounded')
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt', 'sanitizeJS(source.readString())', 'sanitizeJS(source.readStringBounded(io.rebble.libpebblecommon.disk.MAX_PKJS_BYTES))')
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/JsRunner.kt', '${verdict.reason}', 'host=${io.rebble.libpebblecommon.util.safeLogHost(url)} refused')
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt',
        '    val all = if (notification.permissions.size > 1)',
        """    val requestId = Uuid.random().toString()
    val all = if (notification.permissions.size > 1)""",
    )
    replace_literal('pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt', '            notification.key * 2 + if (granted) 1 else 0,', '            0,')
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt',
        """            Intent(context, PermissionRequestReceiver::class.java)
""",
        """            Intent(context, PermissionRequestReceiver::class.java)
                .setData(permissionAnswerIdentity(notification.appUuid, notification.permissions, requestId, granted).toUri())
""",
    )
    replace_literal('pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt', '            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,', '            PendingIntent.FLAG_IMMUTABLE,')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/LibPebbleNotification.kt',
        '    val previousUuids: List<Uuid>,',
        """    val previousUuids: List<Uuid>,
    /** Previous items still sync as read, but permission actions must use their own snapshot. */
    val canUsePreviousActions: Boolean = true,""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationHandler.kt',
        '            itemId in it.previousUuids',
        '            it.canUsePreviousActions && itemId in it.previousUuids',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationHandler.kt',
        'is NotificationResult.Extracted -> result.notification.copy(silent = silent)',
        """is NotificationResult.Extracted -> result.notification.copy(silent = silent,
                canUsePreviousActions = !(sbn.packageName == context.packageName &&
                    sbn.notification.channelId == "app_permission_requests"))""",
    )
    replace_literal(
        'util/src/commonMain/kotlin/CommonRoutes.kt',
        """        /** Deep link only: base64url-encoded context attached to the report. */
        val context: String? = null,
        /** Deep link only: prefilled description. */
        val text: String? = null,
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt',
        """                screenContext = BugReportContext.decodeBugReportContext(route.context),
                initialText = route.text,
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
        """import NextBugReportContext
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
        """        val nextBugReportContext = koinInject<NextBugReportContext>()
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
        """                    screenContext = screenContext ?: nextBugReportContext.nextContext ?: "",
""",
        """                    screenContext = screenContext ?: "",
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt',
        """import NextBugReportContext
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt',
        """    val nextBugReportContext: NextBugReportContext = koinInject()
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt',
        """                                nextBugReportContext.nextContext = null
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
        """import NextBugReportContext
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
        """    val nextBugReportContext: NextBugReportContext = koinInject()
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt',
        """                        nextBugReportContext.nextContext = null
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt',
        """import NextBugReportContext
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt',
        """import NextBugReportContext
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/navigation/AppNavHost.kt',
        """import coredevices.util.BugReportContext
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/di/utilModule.kt',
        """    singleOf(::NextBugReportContext)
""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt',
        """    single { NextBugReportContext() }
""",
        '',
    )
    (APP / 'util/src/commonMain/kotlin/BugReportButton.kt').unlink()
    (APP / 'util/src/commonMain/kotlin/coredevices/util/BugReportContext.kt').unlink()
    set_string('pebble', 'plugin_capabilities_actions_info',
               'The things this plugin can do, like turning on a light. Watchfaces, apps and other plugins can ask it to do them; apps need your permission first. What apps have done is listed in Settings › Apps › App activity.',
               was='The things this plugin can do, like turning on a light. Watchfaces, apps, other plugins and Index can ask it to do them; apps need your permission first. What apps have done is listed in Settings › Apps › App activity.')
    remove_kotlin_block('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/Scanning.kt', r"override fun addQemuWatch\(")
    remove_kotlin_block('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/FakeLibPebble.kt', r"override fun addQemuWatch\(")
    remove_kotlin_block('libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/WatchManagerTest.kt', r"override fun addQemuWatch\(")
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/LibPebble.kt',
        """    public fun addQemuWatch(address: String, connect: Boolean = false)
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt',
        """import io.rebble.libpebblecommon.connection.qemu.QemuTransport
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt',
        """                    scoped { get<ConnectionScopeProperties>().identifier as PebbleSocketIdentifier }
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt',
        """                    scopedOf(::QemuTransport)
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt',
        """                            is PebbleSocketIdentifier -> get<QemuTransport>()
""",
        '',
    )
    (APP / 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/qemu/QemuTransport.kt').unlink()
    (APP / 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/qemu/QemuFraming.kt').unlink()
    (APP / 'libpebble3/src/commonTest/kotlin/io/rebble/libpebblecommon/connection/qemu/QemuFramingTest.kt').unlink()
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/DebugFirmwareSideload.kt',
        """                        // Sideload a .pbz dropped at the fixed container path (no picker). Used by
                        // automated QA (pushes over AFC/adb) and handy for developers. Its own row so
                        // the long label doesn't overflow the row above.
                        Button(onClick = {
                            val drop = getSideloadDropPath(appContext)
                            if (SystemFileSystem.exists(drop)) {
                                // Leave Idle before launching so a second tap can't start a 2nd job.
                                setUpdateState(UiFirmwareUpdateStatus.Starting)
                                doFirmwareUpdate {
                                    logger.d { "sideload from container path: $drop" }
                                    sideloadFirmware(drop, FirmwareUpdateTrigger.Sideload)
                                }
                            } else {
                                logger.w { "no firmware at $drop" }
                                setUpdateState(
                                    UiFirmwareUpdateStatus.Error(
                                        IllegalStateException("missing"),
                                        "No firmware at $drop"
                                    )
                                )
                            }
                        }, modifier = Modifier.padding(5.dp)) {
                            Text("Sideload from container")
                        }""",
        '',
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/DebugFirmwareSideload.kt',
        """expect fun getSideloadDropPath(appContext: AppContext): Path
""",
        '',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchFirmwareSideload.android.kt',
        """
// filesDir/sideload.pbz — a fixed drop path a .pbz can be pushed to (adb) and sideloaded without a
// picker; this mirrors the iOS QA path.
actual fun getSideloadDropPath(appContext: AppContext): Path {
    val file = appContext.context.filesDir.resolve("sideload.pbz")
    return Path(file.absolutePath)
}""",
        """
""",
    )
    replace_literal(
        'pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchFirmwareSideload.ios.kt',
        """
// Documents/sideload.pbz — reachable over AFC house-arrest (`go-ios file push --app`) on a dev build
// without UIFileSharingEnabled, so it never becomes visible to Files/Finder.
actual fun getSideloadDropPath(appContext: AppContext): Path {
    val fm = NSFileManager.defaultManager
    val nsUrl = fm.URLsForDirectory(NSDocumentDirectory, NSUserDomainMask).first()!! as NSURL
    return Path(nsUrl.path!!, "sideload.pbz")
}""",
        """
""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        'import android.database.Cursor',
        """import android.content.ContentProvider
import android.content.ContentValues
import android.database.MatrixCursor
import kotlinx.coroutines.flow.first
import android.database.Cursor""",
    )
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt', 'class PebbleKitProvider : BasePebbleKitProvider()', 'class PebbleKitProvider : ContentProvider()')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        """   override lateinit var coroutineScope: LibPebbleCoroutineScope
""",
        '',
    )
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt', '   override fun initialize()', '   fun initialize()')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        """      coroutineScope = getKoin().get()

      super.initialize()
""",
        '',
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        '      return super.query(uri, projection, selection, selectionArgs, sortOrder)',
        """      if (!::watchManager.isInitialized || uri.authority != "${context?.packageName}.pebblekit") return null
      return runBlocking(Dispatchers.IO) {
         val (available, rows) = when (uri.pathSegments.firstOrNull()) {
            "connectedWatches" -> ConnectedWatch.ALL_COLUMNS to getConnectedWatches().first()
            "activeApp" -> {
               val serial = uri.pathSegments.getOrNull(1) ?: return@runBlocking null
               ActiveApp.ALL_COLUMNS to listOfNotNull(getActiveApp(WatchIdentifier(serial)).first())
            }
            else -> return@runBlocking null
         }
         val columns = projection?.filterNotNull()?.filter { it in available } ?: available
         MatrixCursor(columns.toTypedArray()).apply {
            rows.forEach { row -> addRow(columns.map { row[it] }) }
         }
      }""",
    )
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt', '   override fun getConnectedWatches()', '   private fun getConnectedWatches()')
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt', '   override fun getActiveApp(', '   private fun getActiveApp(')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        '   companion object {',
        """   override fun onCreate() = true
   override fun getType(uri: Uri): String? = null
   override fun insert(uri: Uri, values: ContentValues?): Uri? = null
   override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?) = 0
   override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?) = 0

   companion object {""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt',
        'internal interface DatalogSender {',
        """internal interface DatalogSender {
    suspend fun isAuthorized(): Boolean = true""",
    )
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt', 'deliverWithRetry { sender.', 'deliverWithRetry(sender) { sender.', expect=2)
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt', '    private suspend fun deliverWithRetry(send: suspend () -> Boolean): Boolean {', '    private suspend fun deliverWithRetry(sender: DatalogSender, send: suspend () -> Boolean): Boolean {')
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt',
        '        repeat(attempts) { attempt ->',
        """        repeat(attempts) { attempt ->
            if (!sender.isAuthorized()) return false""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt',
        """                                        "(uuid=${key.uuid} tag=${key.tag})"
                            }
                        }""",
        """                                        "(uuid=${key.uuid} tag=${key.tag})"
                            }
                            discardUntilIdle(key, channel)
                            return
                        }""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKit2Datalogging.kt',
        '        return object : DatalogSender {',
        """        return object : DatalogSender {
            override suspend fun isAuthorized(): Boolean = packages.all {
                io.rebble.libpebblecommon.pebblekit.PebbleKitAuthorization.granted(listOf(it), uuid)
            }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        """        ids: List<String>,
        useCache: Boolean = true,
    ): List<StoreApplication>? {""",
        """        ids: List<String>,
        useCache: Boolean = true,
    ): List<StoreApplication>? {
        if (!validSourceUrl(source.url)) return null""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt',
        '            override suspend fun load(params: LoadParams<Int>): LoadResult<Int, CommonApp> {',
        """            override suspend fun load(params: LoadParams<Int>): LoadResult<Int, CommonApp> {
                if (!validSourceUrl(source.url)) return LoadResult.Error(IllegalStateException("Source requires HTTPS"))""",
        expect=2,
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt',
        '                val collections = collections?.get(source)',
        """                val collections = collections?.get(source)?.mapValues { (_, rows) ->
                    rows.filter { it.slug != coredevices.database.HEARTED_COLLECTION_SLUG ||
                        (source.isRebbleFeed() && pebbleLoggedIn) }
                }""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt',
        '        addSourceName = addSourceName,',
        """        pebbleLoggedIn = pebbleLoggedIn.value != null,
        addSourceName = addSourceName,""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt',
        '    sources: List<AppstoreSource>,',
        """    pebbleLoggedIn: Boolean = false,
    sources: List<AppstoreSource>,""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt',
        '        val interceptor = remember(url) {',
        """        val document = remember(url) { coredevices.pebble.config.ConfigPageDocument(url) }
        val interceptor = remember(url) {""",
    )
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt', '                        url, state.lastLoadedUrl, true, callback.state,', '                        document.expectedUrl, state.lastLoadedUrl, true, callback.state,')
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt', 'webViewFactory(it, webViewUuid, bridge, mayLoad, pageNetwork, url)', 'webViewFactory(it, webViewUuid, bridge, mayLoad, pageNetwork, document)')
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt', '    expectedUrl: String,', '    document: coredevices.pebble.config.ConfigPageDocument,')
    replace_literal('pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt', '    expectedUrl: String,', '    document: coredevices.pebble.config.ConfigPageDocument,')
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt', '    expectedUrl: String,', '    document: coredevices.pebble.config.ConfigPageDocument,')
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt',
        '        LaunchedEffect(state.loadingState) {',
        """        LaunchedEffect(state.loadingState) {
            if (state.loadingState is LoadingState.Finished) document.recordInitialLoad(state.lastLoadedUrl)""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        """    val expectedOrigin = coredevices.pebble.config.configPageOrigin(expectedUrl)
    val origins = setOf(expectedOrigin ?: "*")
    fun accepts(origin: Uri, mainFrame: Boolean): Boolean =
        coredevices.pebble.config.configPageMayUseBridge(expectedUrl, origin.toString(), mainFrame, url)""",
        """    val origins = setOf("*")
    fun accepts(origin: Uri, mainFrame: Boolean): Boolean {
        return document.accepts(origin.toString(), mainFrame, url)
    }""",
    )
    replace_literal('pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt', 'configPageCsp(network.domains, expectedUrl)', 'configPageCsp(network.domains, document.expectedUrl)')
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        '        if (expectedOrigin?.let { coredevices.pebble.config.configPageOrigin(url.orEmpty()) == it } ?: (url == expectedUrl))',
        """        val expectedOrigin = coredevices.pebble.config.configPageOrigin(document.expectedUrl)
        if (expectedOrigin?.let { coredevices.pebble.config.configPageOrigin(url.orEmpty()) == it } ?: (url == document.expectedUrl))""",
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt',
        '            client = object : AccompanistWebViewClient() {',
        """            client = object : AccompanistWebViewClient() {
                override fun onPageCommitVisible(view: WebView?, url: String?) {
                    // The first page may have redirected: only now is it known which origin the settings are for.
                    configStorage[view]?.let {
                        it.document.recordInitialLoad(url)
                        if (view != null) it.installNow(view)
                    }
                    super.onPageCommitVisible(view, url)
                }

                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    if (request != null && io.rebble.libpebblecommon.js.isConfigCloseUrl(request.url.toString())) {
                        val callback = io.rebble.libpebblecommon.js.parseConfigCloseUrl(request.url.toString()) ?: return true
                        val document = configStorage[view]?.document ?: return true
                        if (!coredevices.pebble.config.configPageMayNavigateClose(
                            document.expectedUrl, view?.url, request.isForMainFrame,
                            request.isRedirect, callback.state != null,
                        )) return true
                    }
                    return super.shouldOverrideUrlLoading(view, request)
                }
""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/HybridTranscription.kt',
        '    private val audioFrameDecoder: AudioFrameDecoder,',
        """    private val audioFrameDecoder: AudioFrameDecoder,
    private val platform: coredevices.util.transcription.PlatformSpeechRecognizer,
    private val appContext: io.rebble.libpebblecommon.connection.AppContext,""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/HybridTranscription.kt',
        """    override suspend fun canServeSession(): Boolean {
        return service.isAvailable()
    }""",
        """    private var microphoneNoticeShown = false

    override suspend fun canServeSession(): Boolean {
        if (coreConfigFlow.value.sttConfig.mode == coredevices.util.models.CactusSTTMode.PlatformOnly &&
            platform.isAvailable() && !hasDictationPermission(appContext) && !microphoneNoticeShown) {
            microphoneNoticeShown = true
            notifyDictationPermissionNeeded(appContext)
        }
        return service.isAvailable()
    }""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt',
        """        HybridTranscription(
            get(),
            get(),
            get(),
        )""",
        """        HybridTranscription(
            get(),
            get(),
            get(),
            get(),
            get(),
        )""",
    )
    replace_literal(
        'composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt',
        '    private fun handleIntent(intent: Intent) {',
        """    private fun handleIntent(intent: Intent) {
        if (intent.getBooleanExtra(coredevices.pebble.services.REQUEST_DICTATION_PERMISSION, false)) {
            lifecycleScope.launch {
                val requester: coredevices.util.PermissionRequester by inject()
                val recognizer: coredevices.util.transcription.PlatformSpeechRecognizer by inject()
                if (recognizer.isAvailable()) {
                    val ui = PlatformUiContext(this@MainActivity)
                    if (requester.requestPermission(coredevices.util.Permission.SpeechRecognizer, ui) ==
                        coredevices.util.PermissionResult.RejectedForever) requester.openPermissionsScreen(ui)
                }
            }
        }""",
    )
    replace_literal(
        'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt',
        """import io.rebble.pebblekit2.server.BasePebbleKitProvider
""",
        '',
    )
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/JsRunner.kt', '"Not opening ${appInfo.shortName}\'s page: host=${io.rebble.libpebblecommon.util.safeLogHost(url)} refused"', '"Config page refused host=${io.rebble.libpebblecommon.util.safeLogHost(url)}"')
    replace_literal(
        'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/Transport.kt',
        """
internal fun PebbleSocketIdentifier.displayName(): String =
    "QEMU ${address.substringBefore(':').substringAfterLast('.')}"
""",
        """
""",
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/Tests.kt',
        """import io.rebble.libpebblecommon.packets.QemuPacket
""",
        '',
    )
    replace_literal(
        'libpebble3/src/commonTest/kotlin/Tests.kt',
        """    @Test
    fun serializeQemuPacket() {
        val packet = QemuPacket.QemuSPP(ubyteArrayOf(0xCAu,0xFEu,0x10u))
        assertUByteArrayEquals(ubyteArrayOf(0xFEu, 0xEDu, 0x00u, 0x01u, 0x00u, 0x03u, 0xCAu, 0xFEu, 0x10u, 0xBEu, 0xEFu), packet.serialize())
    }""",
        '',
    )
    (APP / 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/packets/Emulator.kt').unlink()
    replace_literal(
        'composeApp/src/androidMain/kotlin/coredevices/coreapp/MainActivity.kt',
        'import android.content.Context',
        """import PlatformUiContext
import android.content.Context""",
    )
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreSources.kt',
        'fun AppstoreSource.isPebbleFeed(): Boolean = url == PEBBLE_FEED_URL',
        """fun AppstoreSource.isPebbleFeed(): Boolean = url == PEBBLE_FEED_URL
internal fun AppstoreSource.supportsHearts(loggedIn: Boolean): Boolean = isRebbleFeed() && loggedIn""",
    )
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt', 'source.isRebbleFeed() && isLoggedIn()', 'source.supportsHearts(isLoggedIn())', expect=2)
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt',
        'import coredevices.pebble.services.isRebbleFeed',
        """import coredevices.pebble.services.supportsHearts
import coredevices.pebble.services.isRebbleFeed""",
    )
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt', '(source.isRebbleFeed() && pebbleLoggedIn)', 'source.supportsHearts(pebbleLoggedIn)')
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
        """    screenContext: String? = null,
""",
        '',
    )
    replace_literal(
        'composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt',
        """    initialText: String? = null,
""",
        '',
    )
    replace_literal('composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt', 'mutableStateOf(initialText ?: "")', 'mutableStateOf("")')
    replace_literal('composeApp/src/commonMain/kotlin/coredevices/coreapp/ui/screens/BugReportScreen.kt', 'screenContext = screenContext ?: ""', 'screenContext = ""')

    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/di/LibPebbleModule.kt', 'import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier\n', '')
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt', 'import io.rebble.libpebblecommon.di.LibPebbleCoroutineScope\n', '')
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt', 'import java.io.File\n', '')
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt', 'import io.rebble.libpebblecommon.util.safeLogHost\n', '')
    replace_literal('pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchFirmwareSideload.ios.kt', 'import platform.Foundation.NSDocumentDirectory\n', '')


def fix_runtime_release_findings() -> None:
    replace_literal('libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt',
        'if (!pkjsAssetUrlAllowed(request?.url?.toString()))',
        'if (!pkjsResourceUrlAllowed(request?.url?.toString()))')
    replace_literal('composeApp/build.gradle.kts',
        '            implementation(libs.ktor.client.okhttp)\n        }\n        iosMain.dependencies',
        '            implementation(libs.ktor.client.okhttp)\n            implementation("org.mockito:mockito-core:5.24.0")\n            implementation(libs.coroutines.test)\n        }\n        iosMain.dependencies')
    replace_literal(
        'pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerScreen.kt',
        'storeSourceDao.getAllEnabledSources().map { it.id }',
        'storeSourceDao.getAllEnabledSources().filter { coredevices.pebble.services.validSourceUrl(it.url) }.map { it.id }',
    )
    replace_literal(
        'pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt',
        '''        context.getSystemService(NotificationManager::class.java)
            .cancel(PermissionRequestNotifier.keyOf(appUuid))
''',
        '''        // The notifier removes answered requests. An old snapshot must not cancel a newer one.
''',
    )
    settings = 'pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt'
    replace_literal(settings,
        '        if (accepts(origin, main)) message.data?.let(bridge::onCall)',
        '''        if (accepts(origin, main) && message.type == androidx.webkit.WebMessageCompat.TYPE_STRING)
            message.data?.let(bridge::onCall)''')
    replace_literal('libpebble3/src/androidMain/assets/webview_startup.html',
        '    <!-- No frames, workers or inline scripts: each would be a fresh realm with ungated network APIs. -->',
        '''    <!-- Chromium rejects file:///android_asset/ as a CSP source (empty host), and 'self'
         is unreliable for opaque file origins. Use the file: scheme for bundled scripts;
         shouldInterceptRequest restricts it to android_asset and blocks direct HTTP(S).
         Keep Core's eval and hashed onload support; images may also decode checked downloads
         through local data/blob URLs. Frames/workers stay blocked; XHR/fetch use the proxy. -->''')
    replace_literal('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/WatchManager.kt',
        '        val known = knownWatchDao.knownWatches().associate {',
        '''        // QEMU transport was removed; discard persisted sockets before any connection state exists.
        val known = knownWatchDao.knownWatches().filter { watch ->
            if (watch.transportType == io.rebble.libpebblecommon.database.entity.TransportType.Socket) {
                knownWatchDao.remove(watch.transportIdentifier)
                false
            } else true
        }.associate {''')
    replace_literal('libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/WatchManagerTest.kt',
        'import kotlinx.coroutines.test.runTest', 'import kotlinx.coroutines.test.runCurrent\nimport kotlinx.coroutines.test.runTest')
    replace_literal('libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/WatchManagerTest.kt',
        '    private fun seededWatch(lastConnected: MillisecondInstant?) = KnownWatchItem(',
        """    @Test
    fun persistedSocketWatchesAreForgottenBeforeConnectionStateLoads() = runTest(timeout = 5.seconds) {
        seededKnownWatches = listOf(true, false).map { connect ->
            seededWatch(null).copy(transportType = TransportType.Socket,
                transportIdentifier = "qemu-$connect", connectGoal = connect)
        }
        val manager = create(backgroundScope)
        manager.init()
        runCurrent()
        assertEquals(setOf("qemu-true", "qemu-false"), removedKnownWatches.toSet())
        assertEquals(emptyList<PebbleDevice>(), manager.watches.first())
        assertEquals(0, totalConnections)
    }

    private fun seededWatch(lastConnected: MillisecondInstant?) = KnownWatchItem(""")
    image = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt'
    replace_literal(image,
        '        stream.use { BitmapFactory.decodeStream(it, null, bounds) }',
        '''        io.rebble.libpebblecommon.imaging.EncodedImageInputStream(stream).use { bounded ->
            BitmapFactory.decodeStream(bounded, null, bounds)
            // Bounds decoding stops at the header; count the rest on the same stream.
            val buffer = ByteArray(8192)
            while (bounded.read(buffer) != -1) { }
        }''')
    replace_literal(image,
        '    return NotificationImage(NotificationImageSource.FromUri(this), bounds.outWidth, bounds.outHeight)',
        '''    val orientation = try {
        context.contentResolver.openInputStream(this)?.use {
            android.media.ExifInterface(it).getAttributeInt(
                android.media.ExifInterface.TAG_ORIENTATION,
                android.media.ExifInterface.ORIENTATION_NORMAL)
        } ?: android.media.ExifInterface.ORIENTATION_NORMAL
    } catch (_: Exception) { return null }
    // EXIF 5-8 transpose the stored axes; reserve the band for the upright image.
    val swapped = orientation in 5..8
    return NotificationImage(NotificationImageSource.FromUri(this),
        if (swapped) bounds.outHeight else bounds.outWidth,
        if (swapped) bounds.outWidth else bounds.outHeight)''')
    provider = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt'
    replace_literal(provider, '      locker = getKoin().get<LibPebble>()',
        '''      locker = getKoin().get<LibPebble>()
      // Keep the serial-free protocol notification. Never emit activeApp/<serial> URIs.
      getConnectedWatches().distinctUntilChanged().onEach {
         context?.let { ctx -> ctx.contentResolver.notifyChange(ConnectedWatch.getContentUri(ctx.packageName), null) }
      }.launchIn(getKoin().get<io.rebble.libpebblecommon.di.LibPebbleCoroutineScope>())''')
    replace_literal(provider, 'import kotlinx.coroutines.flow.Flow',
        '''import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.Flow''')
    # Re-resolve the sender on each retry after revocation, retaining the current event for remaining companions.
    delivery = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/DatalogDelivery.kt'
    replace_literal(delivery, '        val sender = resolveSenderSafely(key.uuid)', '        var sender = resolveSenderSafely(key.uuid)')
    replace_literal(delivery, '        try {\n            while (true) {',
        """        suspend fun senderForAttempt(): DatalogSender? {
            if (sender?.isAuthorized() != true) {
                sender?.close()
                sender = null
                sender = resolveSenderSafely(key.uuid)
            }
            return sender?.takeIf { it.isAuthorized() }
        }
        try {
            while (true) {""")
    replace_literal(delivery, 'deliverWithRetry(sender) { sender.', 'deliverWithRetry(::senderForAttempt) { it.', expect=2)
    replace_literal(delivery, '            sender.close()', '            sender?.close()')
    replace_literal(delivery, '    private suspend fun deliverWithRetry(sender: DatalogSender, send: suspend () -> Boolean): Boolean {',
        '''    private suspend fun deliverWithRetry(senderForAttempt: suspend () -> DatalogSender?, send: suspend (DatalogSender) -> Boolean): Boolean {''')
    replace_literal(delivery, '            if (!sender.isAuthorized()) return false', '            val sender = senderForAttempt() ?: return false')
    replace_literal(delivery, 'withTimeoutOrNull(sendTimeout) { send() }', 'withTimeoutOrNull(sendTimeout) { send(sender) }')


def fix_round6_findings() -> None:
    # Name both arguments so the constructor scanner also understands the trailing callback.
    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt',
        'RealBatteryChargedNotifier(get()) { postWatchFullyChargedNotification(appContext, it) }',
        'RealBatteryChargedNotifier(coreConfigFlow = get(), notify = { postWatchFullyChargedNotification(appContext, it) })')
    runner = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt'
    replace_literal(runner, '    private val context = appContext.context',
        '    private val appScriptRequest = AppScriptRequest(jsPath.toString())\n    private val context = appContext.context')
    replace_literal(runner, '    override suspend fun loadAppJs(jsUrl: String) {',
        '''    override suspend fun loadAppJs(jsUrl: String) {
        if (!appScriptRequest.accept(jsUrl)) {
            logger.w { "Refused PKJS script request" }
            return
        }''')
    replace_literal(runner, '''            if (jsUrl.isBlank() || !jsUrl.endsWith(".js")) {
                logger.e { "loadUrl passed to loadAppJs empty or invalid" }
                return
            }

''', '')
    replace_literal(runner, 'kotlinx.io.files.Path(jsUrl)', 'jsPath')
    replace_literal(runner, '            super.onPageStarted(view, url, favicon)',
        '            super.onPageStarted(view, url, favicon)\n'
        '            if (url?.startsWith(STARTUP_URL) == true) appScriptRequest.rearm()')
    music = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/music/AndroidSystemMusicControl.kt'
    replace_literal(music, 'private fun MediaMetadata.albumArtBitmap()', 'private suspend fun MediaMetadata.albumArtBitmap()')
    replace_literal(music, 'private fun decodeArtUri(', 'private suspend fun decodeArtUri(')


    source_ui = 'pebble/src/commonMain/kotlin/coredevices/pebble/ui/AppstoreSettingsScreen.kt'
    replace_literal(source_ui, '    private val pebbleWebServices: PebbleWebServices,',
        '''    private val pebbleWebServices: PebbleWebServices,
    private val firestoreLocker: coredevices.pebble.account.FirestoreLocker,''')
    replace_literal(source_ui, '            sourceDao.insertSource(source)',
        '''            if (!coredevices.pebble.services.validNewSourceUrl(source.url)) return@launch
            sourceDao.insertSource(source)
            firestoreLocker.relinkHttpSource(source.url)''')

    replace_literal('pebble/src/commonMain/kotlin/coredevices/pebble/ui/PreviewUtil.kt',
        '        override suspend fun removeApp(uuid: Uuid): Boolean = true',
        '        override suspend fun removeApp(uuid: Uuid): Boolean = true\n'
        '        override suspend fun relinkHttpSource(httpsUrl: String) {}')

    receiver = 'pebble/src/androidMain/kotlin/coredevices/pebble/permissions/PermissionRequestNotifier.android.kt'
    replace_literal(receiver, 'import kotlinx.coroutines.GlobalScope',
        'import io.rebble.libpebblecommon.connection.LibPebble\nimport kotlinx.coroutines.flow.first\nimport kotlinx.coroutines.GlobalScope')
    replace_literal(receiver, '                answerPermissionRequests(get(), appUuid, permissions, granted)',
        '''                val libPebble = get<LibPebble>()
                answerPermissionRequests(libPebble, appUuid, permissions, granted)
                // Also clear an orphan from an earlier process, but keep any newer waiting keys.
                if (libPebble.activePermissionRequests().first().none { it.appUuid == appUuid }) {
                    context.getSystemService(NotificationManager::class.java)
                        .cancel(PermissionRequestNotifier.keyOf(appUuid))
                }''')

    provider = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/pebblekit/two/PebbleKitProvider.kt'
    replace_literal(provider, 'import kotlinx.coroutines.flow.Flow',
        '''import io.rebble.libpebblecommon.permissions.AppPermissions
import io.rebble.libpebblecommon.permissions.PermissionStatus
import io.rebble.libpebblecommon.permissions.permissionOf
import io.rebble.libpebblecommon.plugin.PluginPermissions
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.Flow''')
    replace_literal(provider, '''      getConnectedWatches().distinctUntilChanged().onEach {''',
        '''      val scope = getKoin().get<io.rebble.libpebblecommon.di.LibPebbleCoroutineScope>()
      getKoin().get<AppPermissions>().statuses(null).map { statuses ->
         statuses.filter { permissionOf(it.permission) == PluginPermissions.PEBBLEKIT_2 &&
            it.status in setOf(PermissionStatus.Granted, PermissionStatus.AllowedAutomatically) }
            .map { it.appUuid to it.permission }.toSet()
      }.distinctUntilChanged().onEach {
         // The authority root reaches both connectedWatches and activeApp/<serial> observers.
         context?.let { ctx -> ctx.contentResolver.notifyChange(
            Uri.parse("content://${ctx.packageName}.pebblekit"), null) }
      }.launchIn(scope)
      getConnectedWatches().distinctUntilChanged().onEach {''')
    replace_literal(provider, '''      }.launchIn(getKoin().get<io.rebble.libpebblecommon.di.LibPebbleCoroutineScope>())''',
        '''      }.launchIn(scope)
      watchManager.watches.flatMapLatest { watches ->
         val connected = watches.filterIsInstance<ConnectedPebbleDevice>()
         if (connected.isEmpty()) flowOf(emptyList()) else combine(connected.map { watch ->
            watch.runningApp.map { watch.watchInfo.serial to it }
         }) { it.toList() }
      }.distinctUntilChanged().onEach {
         // Android also delivers this parent URI to observers of activeApp/<serial>.
         context?.let { ctx -> ctx.contentResolver.notifyChange(
            Uri.parse("content://${ctx.packageName}.pebblekit/activeApp"), null) }
      }.launchIn(scope)''')

    image = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImage.kt'
    replace_literal(image, 'fun StatusBarNotification.extractAttachment(', 'suspend fun StatusBarNotification.extractAttachment(')
    replace_literal(image, 'private fun StatusBarNotification.bigPicture(', 'private suspend fun StatusBarNotification.bigPicture(')
    # URI inspection belongs on IO and must have a deadline even for uncooperative providers.
    edit(image, r'private fun Uri.asNotificationImage\(context: Context\): NotificationImage\? \{[\s\S]*\Z',
        '''private suspend fun Uri.asNotificationImage(context: Context): NotificationImage? {
    val dimensions = io.rebble.libpebblecommon.imaging.notificationImageDimensions(context, this) ?: return null
    return NotificationImage(NotificationImageSource.FromUri(this), dimensions.first, dimensions.second)
}
''')
    store = 'libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationImageStore.kt'
    replace_literal(store, 'private fun NotificationImage.decode(', 'private suspend fun NotificationImage.decode(')
    replace_literal(store, 'io.rebble.libpebblecommon.imaging.boundedImage(context, source.uri)',
        'io.rebble.libpebblecommon.imaging.readImageWithTimeout { resources ->\n                io.rebble.libpebblecommon.imaging.boundedImage(context, source.uri, resources)\n            }')


def refuse_malformed_input() -> None:
    """End malformed input from a watch, a file or the air in a clean refusal.

    The fuzz tests in overlay/libpebble3/src/androidHostTest/.../fuzz and in :pebble look for
    input that ends in anything else (see tools/fuzz.sh).
    """
    # Both modules use the same fuzzer.
    replace_literal(
        "libpebble3/build.gradle.kts",
        '        getByName("androidHostTest").dependencies {\n',
        '        getByName("androidHostTest").kotlin.srcDir("src/fuzzSupport/kotlin")\n'
        '        getByName("androidHostTest").dependencies {\n',
    )
    with (APP / "libpebble3/build.gradle.kts").open("a") as build:
        build.write(
            "\n// A timed run of the fuzz tests has one process for each class.\n"
            'if (System.getenv("ORB_FUZZ_SECONDS") != null) tasks.withType<Test>().configureEach { maxParallelForks = 5 }\n'
        )
    replace_literal(
        "pebble/build.gradle.kts",
        "    sourceSets {\n        all {\n",
        '    sourceSets {\n        getByName("androidHostTest").kotlin.srcDir("../libpebble3/src/fuzzSupport/kotlin")\n        all {\n',
    )

    lib = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"

    # Bluetooth packets.
    path = f"{lib}/connection/bt/ble/ppog/PPoGPacket.kt"
    replace_literal(
        path,
        "internal fun ByteArray.asPPoGPacket(): PPoGPacket {\n  val firstByte = get(0).toInt()\n",
        "/** Orb: null for a packet that is malformed, which the connection ignores. */\n"
        "internal fun ByteArray.asPPoGPacket(): PPoGPacket? {\n  val firstByte = firstOrNull()?.toInt() ?: return null\n",
    )
    replace_literal(
        path,
        "RESET_REQUEST_MASK -> PPoGPacket.ResetRequest(sequence, get(1).asPPoGVersion())",
        "RESET_REQUEST_MASK -> getOrNull(1)?.asPPoGVersion()?.let { PPoGPacket.ResetRequest(sequence, it) }",
    )
    replace_literal(
        path,
        """          rxWindow = get(1).toInt(),
          txWindow = get(2).toInt()
        )
""",
        """          rxWindow = get(1).toUByte().toInt(),
          txWindow = get(2).toUByte().toInt()
        ).takeIf { it.rxWindow > 0 && it.txWindow > 0 }
""",
    )
    replace_literal(path, 'else -> throw IllegalArgumentException("Uknown packet type: $packetType")', "else -> null")
    replace_literal(
        path,
        "private fun Byte.asPPoGVersion(): PPoGVersion = PPoGVersion.entries.first {",
        "private fun Byte.asPPoGVersion(): PPoGVersion? = PPoGVersion.entries.firstOrNull {",
    )
    replace_literal(
        f"{lib}/connection/bt/ble/ppog/PPoG.kt",
        """                    when (packet) {
                        is PPoGPacket.Ack -> {
""",
        """                    when (packet) {
                        null -> logger.w("ignoring a malformed packet of ${bytes.size} bytes")

                        is PPoGPacket.Ack -> {
""",
    )
    replace_literal(
        "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/bt/ble/ppog/PPoGTest.kt",
        "outboundPPoGPackets.receive().asPPoGPacket()",
        "outboundPPoGPackets.receive().asPPoGPacket()!!",
    )

    # Advertisements.
    path = f"{lib}/connection/bt/ble/pebble/PebbleLeScanRecord.kt"
    replace_literal(
        path,
        """        internal fun ByteArray.decodePebbleScanRecord(): PebbleLeScanRecord {
""",
        """        /** Orb: the first part and, since v3.0, the second one. Null when either is cut short. */
        internal fun ByteArray.decodePebbleScanRecord(): PebbleLeScanRecord? {
            if (size != 13 && size < 13 + 6) return null
""",
    )
    replace_literal(
        f"{lib}/connection/Scanning.kt",
        "it.manufacturerData.data.decodePebbleScanRecord()\n",
        "it.manufacturerData.data.decodePebbleScanRecord() ?: return@collect\n",
    )

    # Packets.
    replace_literal(
        "libpebble3/src/androidMain/kotlin/util/DataBuffer.kt",
        "        val tBuf = ByteArray(count)\n",
        "        if (count !in 0..actualBuf.remaining()) throw java.nio.BufferUnderflowException()\n"
        "        val tBuf = ByteArray(count)\n",
    )
    replace_literal(
        f"{lib}/protocolhelpers/PacketRegistry.kt",
        "        val decoder = epdecoders[packet[typeOffset]]\n",
        "        if (typeOffset >= packet.size) throw PacketDecodeException(\"Packet of $endpoint has no type\")\n"
        "        val decoder = epdecoders[packet[typeOffset]]\n",
    )

    # The answers a watch gives when it connects.
    path = f"{lib}/services/SystemService.kt"
    replace_literal(
        path,
        "        val color = SInt(StructMapper()).also {",
        "        if (modelBytes.size < Int.SIZE_BYTES) return WatchColor.Unknown\n        val color = SInt(StructMapper()).also {",
    )
    for name, group in (("major", 1), ("minor", 2)):
        replace_literal(
            path,
            f"            val {name} = match.groupValues.get({group}).toInt()\n",
            f"            val {name} = match.groupValues.get({group}).toIntOrNull() ?: return null\n",
        )
    path = f"{lib}/connection/Negotiator.kt"
    replace_literal(path, "import kotlinx.coroutines.TimeoutCancellationException\n",
                    "import kotlinx.coroutines.CancellationException\nimport kotlinx.coroutines.TimeoutCancellationException\n")
    replace_literal(
        path,
        """        logger.w("negotiation timed out")
        null
    }
""",
        """        logger.w("negotiation timed out")
        null
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        // Orb: for example a firmware version that cannot be read.
        logger.w(e) { "negotiation failed" }
        null
    }
""",
    )

    # Messages of watchapps.
    path = f"{lib}/services/appmessage/AppMessageService.kt"
    replace_literal(
        path,
        "                    getReceivedMessagesChannel(it.uuid.get()).trySend(it.appMessageData())\n",
        """                    val message = try {
                        it.appMessageData()
                    } catch (e: Exception) {
                        logger.w { "Refusing a malformed AppMessage: ${e.message}" }
                        protocolHandler.send(AppMessage.AppMessageNACK(it.transactionId.get()))
                        return@onEach
                    }
                    getReceivedMessagesChannel(it.uuid.get(), wanted = false).trySend(message)
""",
    )
    replace_literal(
        path,
        "    private val receivedMessages = HashMap<Uuid, Channel<AppMessageData>>()\n",
        """    private val receivedMessages = LinkedHashMap<Uuid, Channel<AppMessageData>>()

    /** Orb: the apps whose messages something on the phone has asked for. */
    private val wantedMessages = HashSet<Uuid>()
""",
    )
    replace_literal(
        path,
        "return suspend { getReceivedMessagesChannel(appUuid) }",
        "return suspend { getReceivedMessagesChannel(appUuid, wanted = true) }",
    )
    replace_literal(
        path,
        """    private suspend fun getReceivedMessagesChannel(appUuid: Uuid): Channel<AppMessageData> {
        receivedMessages[appUuid]?.let { return it }

        return mapAccessMutex.withLock {
            receivedMessages.getOrPut(appUuid) { Channel(APPMESSAGE_BUFFER_SIZE) }
        }
    }
""",
        """    private suspend fun getReceivedMessagesChannel(appUuid: Uuid, wanted: Boolean): Channel<AppMessageData> =
        mapAccessMutex.withLock {
            if (wanted) wantedMessages += appUuid
            receivedMessages.getOrPut(appUuid) { Channel(APPMESSAGE_BUFFER_SIZE) }.also {
                // Orb: messages that arrive before the phone asks for them are kept, but only
                // those of the last apps. The watch picks the app id.
                val waiting = receivedMessages.keys.filter { it !in wantedMessages }
                if (waiting.size > MAX_WAITING_APPS) receivedMessages.remove(waiting.first())
            }
        }
""",
    )
    replace_literal(
        path,
        "private const val APPMESSAGE_BUFFER_SIZE = 16\n",
        """private const val APPMESSAGE_BUFFER_SIZE = 16
private const val MAX_WAITING_APPS = 32

/** Orb: how many messages may wait for an answer of the watch. */
internal const val MAX_UNANSWERED_MESSAGES = 32
""",
    )
    # Messages beyond that number wait here.
    replace_literal(path, "import kotlinx.coroutines.sync.Mutex\n", "import kotlinx.coroutines.sync.Mutex\nimport kotlinx.coroutines.sync.Semaphore\n")
    replace_literal(path, "import kotlinx.coroutines.sync.withLock\n", "import kotlinx.coroutines.sync.withLock\nimport kotlinx.coroutines.sync.withPermit\n")
    replace_literal(
        path,
        "    private val mapAccessMutex = Mutex()\n",
        "    private val mapAccessMutex = Mutex()\n    private val unanswered = Semaphore(MAX_UNANSWERED_MESSAGES)\n",
    )
    replace_literal(
        path,
        "    override suspend fun sendAppMessage(appMessageData: AppMessageData): AppMessageResult {\n",
        """    override suspend fun sendAppMessage(appMessageData: AppMessageData): AppMessageResult =
        unanswered.withPermit { sendAndWait(appMessageData) }

    private suspend fun sendAndWait(appMessageData: AppMessageData): AppMessageResult {
""",
    )

    # Voice sessions of a kind Orb does not know. The watch gives up on them by itself.
    path = f"{lib}/services/VoiceService.kt"
    replace_literal(path, "import kotlinx.coroutines.flow.map\n", "import kotlinx.coroutines.flow.mapNotNull\n")
    replace_literal(path, "        .map {\n            val uuidData", """        .mapNotNull {
            val sessionType = SessionType.entries.firstOrNull { type -> type.value == it.sessionType.get() }
                ?: return@mapNotNull null
            val uuidData""")
    replace_literal(
        path,
        """                sessionType = SessionType.entries.first {
                        type -> type.value == it.sessionType.get()
                },
""",
        "                sessionType = sessionType,\n",
    )

    # Health data.
    path = f"{lib}/health/parsers/HealthDataParser.kt"
    replace_literal(
        path,
        """    if (payload.isEmpty() || itemSize.toInt() == 0) {
        logger.w { "Cannot parse steps data: empty payload or zero item size" }
""",
        """    if (payload.isEmpty() || itemSize.toInt() < STEPS_HEADER_SIZE) {
        logger.w { "Cannot parse steps data: empty payload or item size $itemSize" }
""",
    )
    replace_literal(
        path,
        "if ((!SUPPORTED_STEP_VERSIONS.contains(version) && !isNewerVersion) || !fitsInItem) {",
        "if ((!SUPPORTED_STEP_VERSIONS.contains(version) && !isNewerVersion) || !fitsInItem ||\n"
        "            (recordNum > 0u && sampleSize < sampleSizeOf(version))) {",
    )
    replace_literal(
        path,
        """    if (payload.isEmpty() || itemSize.toInt() == 0) {
        logger.w { "Cannot parse overlay data: empty payload or zero item size" }
""",
        """    if (payload.isEmpty() || itemSize.toInt() < OVERLAY_HEADER_SIZE) {
        logger.w { "Cannot parse overlay data: empty payload or item size $itemSize" }
""",
    )
    replace_literal(
        path,
        "        if (type == null || !compatibleVersion) {\n",
        """        val hasActivity = version == 3.toUShort() || (version > 3.toUShort() && (type == OverlayType.Walk || type == OverlayType.Run))
        val fitsInItem = itemSize.toInt() >= OVERLAY_HEADER_SIZE + 12 + (if (hasActivity) 8 else 0)
        if (type == null || !compatibleVersion || !fitsInItem) {
""",
    )
    replace_literal(
        path,
        "private const val VERSION_FW_4_3_SAMPLE_SIZE = 16\n",
        """private const val VERSION_FW_4_3_SAMPLE_SIZE = 16
private const val STEPS_HEADER_SIZE = 9
private const val OVERLAY_HEADER_SIZE = 6

/** Orb: the bytes that are read of each sample. */
private fun sampleSizeOf(version: UShort): Int = when {
    version >= VERSION_FW_4_3 -> VERSION_FW_4_3_SAMPLE_SIZE
    version >= VERSION_FW_4_1 -> 15
    version >= VERSION_FW_4_0 -> 13
    version >= VERSION_FW_3_11 -> 12
    else -> 6
}
""",
    )

    # Health data for a session that is not open waits for it to open, up to a limit.
    path = f"{lib}/datalogging/HealthDataProcessor.kt"
    replace_literal(
        path,
        "            pendingData.getOrPut(sessionId) { mutableListOf() }\n",
        """            val waiting = pendingData.values.sumOf { items -> items.sumOf { it.payload.size + PENDING_ITEM_BYTES } }
            if (waiting + payload.size > MAX_PENDING_BYTES) {
                logger.w { "HEALTH_DATA: Discarding $waiting bytes for sessions that did not open" }
                pendingData.clear()
            }
            pendingData.getOrPut(sessionId) { mutableListOf() }
""",
    )
    replace_literal(
        path,
        "        private const val HEALTH_STEPS_TAG: UInt = 81u\n",
        """        /** Orb: what may wait for its session to open, with something for the list entry of each. */
        private const val MAX_PENDING_BYTES = 1024 * 1024
        private const val PENDING_ITEM_BYTES = 64

        private const val HEALTH_STEPS_TAG: UInt = 81u
""",
    )

    # Screenshots. The watch states the size, and Orb allocated it.
    path = f"{lib}/services/ScreenshotService.kt"
    replace_literal(
        path,
        '                            logger.v { "header: $header" }\n',
        """                            logger.v { "header: $header" }
                            check(parsedHeader.width in 1..MAX_SCREEN_SIDE && parsedHeader.height in 1..MAX_SCREEN_SIDE) {
                                "Screenshot of ${parsedHeader.width}x${parsedHeader.height}"
                            }
""",
    )
    replace_literal(
        path,
        "private const val BLACK = ",
        "/** Orb: the largest screen of a Pebble has 260 pixels on a side. */\nprivate const val MAX_SCREEN_SIDE = 1024\nprivate const val BLACK = ",
    )

    # Core dumps.
    path = f"{lib}/services/GetBytesService.kt"
    replace_literal(
        path,
        "            val imageInfo = messages.receive()\n",
        "            val imageInfo = withTimeoutOrNull(TIMEOUT) { messages.receive() }\n",
    )
    replace_literal(
        path,
        "            var bytesRemaining = numBytes\n",
        """            if (numBytes > MAX_BYTES) {
                logger.w("core dump of $numBytes bytes")
                return null
            }
            var bytesRemaining = numBytes
""",
    )
    replace_literal(
        path,
        """                    sink.write(bytes.asByteArray())
""",
        """                    if (bytes.size.toUInt() > bytesRemaining) {
                        logger.w("more bytes than expected")
                        return null
                    }
                    sink.write(bytes.asByteArray())
""",
    )
    replace_literal(
        path,
        "        private val TIMEOUT = 5.seconds\n",
        "        private val TIMEOUT = 5.seconds\n\n        /** Orb: far more than the memory of a watch. */\n"
        "        private const val MAX_BYTES = 32u * 1024u * 1024u\n",
    )

    # Logs.
    path = f"{lib}/services/LogDumpService.kt"
    replace_literal(
        path,
        "    private var successiveGenerationTimeouts = 0\n",
        "    private var successiveGenerationTimeouts = 0\n    private var logBytes = 0L\n",
    )
    replace_literal(
        path,
        "        SystemFileSystem.sink(tempLogFile).use { sink ->\n",
        "        logBytes = 0\n        SystemFileSystem.sink(tempLogFile).use { sink ->\n",
    )
    replace_literal(path, "} while (success)\n", "} while (success && generation < MAX_GENERATIONS && logBytes < MAX_LOG_BYTES)\n")
    replace_literal(path, "is LogDump.LogLine -> true\n", "is LogDump.LogLine -> logBytes < MAX_LOG_BYTES\n")
    replace_literal(
        path,
        "                        writeChannel.writeLine(logString)\n",
        "                        writeChannel.writeLine(logString)\n                        logBytes += logString.encodeToByteArray().size + 1\n",
    )
    replace_literal(
        path,
        "        private const val NUM_GENERATIONS_LEGACY = 4\n",
        """        private const val NUM_GENERATIONS_LEGACY = 4

        /** Orb: the number of a generation is one byte, and a watch keeps less than 1 MiB of logs. */
        private const val MAX_GENERATIONS = 256
        private const val MAX_LOG_BYTES = 8L * 1024 * 1024
""",
    )

    # Watchapps.
    replace_literal(
        f"{lib}/connection/endpointmanager/AppFetchProvider.kt",
        """                        } catch (e: IllegalArgumentException) {
                            logger.e(e) { "App install failed: ${e.message}" }
                        } catch (e: PutBytesService.PutBytesException) {
                            logger.e(e) { "App install failed: ${e.message}" }
                        } catch (e: IllegalStateException) {
                            logger.e(e) { "App install failed: ${e.message}" }
                        }
""",
        """                        } catch (e: Exception) {
                            // Orb: only the end of the connection ends this. A watch that stops
                            // answering is a CancellationException too.
                            currentCoroutineContext().ensureActive()
                            logger.e(e) { "App install failed: ${e.message}" }
                        }
""",
    )
    replace_literal(f"{lib}/connection/endpointmanager/AppFetchProvider.kt",
                    "import io.rebble.libpebblecommon.services.PutBytesService\n", "")
    replace_literal(f"{lib}/connection/endpointmanager/AppFetchProvider.kt",
                    "import kotlinx.coroutines.channels.consumeEach\n",
                    "import kotlinx.coroutines.channels.consumeEach\nimport kotlinx.coroutines.currentCoroutineContext\nimport kotlinx.coroutines.ensureActive\n")
    path = f"{lib}/locker/Locker.kt"
    replace_literal(path, "return pbwFor(uuid)?.getTextFile(page)?.let {", "return getAppFile(uuid, page)?.let {")
    replace_literal(
        path,
        "    override suspend fun getAppFile(uuid: Uuid, name: String): String? = pbwFor(uuid)?.getTextFile(name)\n",
        """    override suspend fun getAppFile(uuid: Uuid, name: String): String? = pbwFor(uuid)?.let { pbw ->
        try {
            pbw.getTextFile(name)
        } catch (e: IllegalStateException) {
            logger.w(e) { "$name of $uuid is too large" }
            null
        }
    }
"""
    )

    # The JSON decoder ends with an index out of bounds for some texts that are cut off in a
    # number. Every reader refuses such a file like other bad JSON.
    path = f"{lib}/disk/pbw/DiskUtil.kt"
    replace_literal(path, "import io.rebble.libpebblecommon.disk.readStringBounded\n",
                    "import io.rebble.libpebblecommon.disk.readStringBounded\nimport io.rebble.libpebblecommon.disk.refusingBadJson\n")
    replace_literal(path, "{ pbwJson.decodeFromString(source.readStringBounded(MAX_ZIP_JSON_BYTES)) }",
                    "{ refusingBadJson { pbwJson.decodeFromString(source.readStringBounded(MAX_ZIP_JSON_BYTES)) } }")
    replace_literal(path, "return pbwJson.decodeFromString(source.use { it.readStringBounded(MAX_ZIP_JSON_BYTES) })",
                    "return refusingBadJson { pbwJson.decodeFromString(source.use { it.readStringBounded(MAX_ZIP_JSON_BYTES) }) }")
    path = f"{lib}/disk/pbz/DiskUtil.kt"
    replace_literal(path, "import io.rebble.libpebblecommon.disk.readStringBounded\n",
                    "import io.rebble.libpebblecommon.disk.readStringBounded\nimport io.rebble.libpebblecommon.disk.refusingBadJson\n")
    replace_literal(path, "{pbzJson.decodeFromString(it.readStringBounded(MAX_ZIP_JSON_BYTES))}",
                    "{ refusingBadJson { pbzJson.decodeFromString(it.readStringBounded(MAX_ZIP_JSON_BYTES)) } }")
    replace_literal(
        "pebble/src/commonMain/kotlin/coredevices/pebble/services/PublishedLanguagePack.kt",
        "    val manifest = json.decodeFromString<LanguageManifest>(text)\n",
        """    val manifest = try {
        json.decodeFromString<LanguageManifest>(text)
    } catch (e: IndexOutOfBoundsException) {
        throw IllegalArgumentException("The catalog is cut off", e)
    }
""",
    )


def check_voice_sizes() -> None:
    """Take from a watch only the audio settings the Speex decoder is built for.

    The decoder itself and the frames are checked in the replaced SpeexAudioFrameDecoder.kt and
    in orb/speex. These edits refuse the session when it is set up: settings that are cut short
    or that the decoder does not support count as no settings, which both kinds of voice
    session already answer with a failure. An app UUID that is cut short does the same. The
    frames of a dictation are checked before either recognizer collects them.
    """
    path = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/voice/VoiceEncoderInfo.kt"
    replace_literal(
        path,
        """            val speexInfo = VoiceAttribute.SpeexEncoderInfo()
""",
        """            // Orb: the settings are 29 bytes. A shorter attribute is refused here.
            if (speexInfoData.size < VoiceLimits.SPEEX_INFO_BYTES) {
                Logger.withTag("VoiceEncoderInfo").w { "Voice session refused: Speex settings of ${speexInfoData.size} bytes" }
                return null
            }
            val speexInfo = VoiceAttribute.SpeexEncoderInfo()
""",
    )
    replace_literal(
        path,
        """            return Speex(
                sampleRate = speexInfo.sampleRate.get().toLong(),
                version = speexInfo.version.get(),
                bitRate = speexInfo.bitRate.get().toInt(),
                bitstreamVersion = speexInfo.bitstreamVersion.get().toInt(),
                frameSize = speexInfo.frameSize.get().toInt()
            )
""",
        """            val info = Speex(
                sampleRate = speexInfo.sampleRate.get().toLong(),
                version = speexInfo.version.get(),
                bitRate = speexInfo.bitRate.get().toInt(),
                bitstreamVersion = speexInfo.bitstreamVersion.get().toInt(),
                frameSize = speexInfo.frameSize.get().toInt()
            )
            // Orb: only the settings the decoder is built for.
            VoiceLimits.refusal(info)?.let {
                Logger.withTag("VoiceEncoderInfo").w { "Voice session refused: unsupported Speex $it" }
                return null
            }
            return info
""",
    )
    replace_literal(
        path,
        "import io.rebble.libpebblecommon.packets.VoiceAttribute\n",
        "import co.touchlab.kermit.Logger\nimport io.rebble.libpebblecommon.packets.VoiceAttribute\n",
    )

    path = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/services/VoiceService.kt"
    replace_literal(
        path,
        """            val uuid = if (uuidData != null) {
""",
        """            // Orb: a UUID that is cut short is not read, and its session gets no settings.
            val uuidCutShort = uuidData != null && uuidData.size < VoiceLimits.UUID_BYTES
            val uuid = if (uuidData != null && !uuidCutShort) {
""",
    )
    replace_literal(
        path,
        """                encoderInfo = VoiceEncoderInfo.fromProtocol(it.attributes)
""",
        """                encoderInfo = if (uuidCutShort) null else VoiceEncoderInfo.fromProtocol(it.attributes)
""",
    )
    replace_literal(
        path,
        "import io.rebble.libpebblecommon.voice.VoiceEncoderInfo\n",
        "import io.rebble.libpebblecommon.voice.VoiceEncoderInfo\nimport io.rebble.libpebblecommon.voice.VoiceLimits\n",
    )

    path = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/endpointmanager/audio/VoiceSessionManager.kt"
    replace_literal(
        path,
        """                            .forEach { emit(it) }
                    }
                    .onStart {
""",
        """                            .forEach { emit(it) }
                    }
                    // Orb: checks each frame's length and the length of the recording.
                    .let(VoiceLimits::recording)
                    .onStart {
""",
    )
    replace_literal(
        path,
        "import io.rebble.libpebblecommon.voice.TranscriptionWord\n",
        "import io.rebble.libpebblecommon.voice.TranscriptionWord\nimport io.rebble.libpebblecommon.voice.VoiceLimits\n",
    )


def remove_classic_pebblekit() -> None:
    """Remove Classic PebbleKit and retire its saved setting and permission."""
    base = "libpebble3/src"
    package = "kotlin/io/rebble/libpebblecommon"
    main = f"{base}/androidMain/kotlin/main.kt"
    module = f"{base}/androidMain/{package}/di/LibPebbleModule.android.kt"
    for path in (main, module):
        for name in ("PebbleKitClassicStartListeners", "PebbleKitProviderNotifier"):
            replace_literal(path, f"import io.rebble.libpebblecommon.pebblekit.classic.{name}\n", "")
    for name in ("PebbleKitClassicStartListeners", "PebbleKitProviderNotifier"):
        replace_literal(main, f"    koin.get<{name}>().init()\n", "")
    replace_literal(module, "    single { PebbleKitClassicStartListeners(get(), get(), get()) }\n", "")
    replace_literal(module, "    single { PebbleKitProviderNotifier(get<LibPebble>(), get(), get()) }\n", "")
    replace_literal(module, "import io.rebble.libpebblecommon.connection.LibPebble\n", "")
    edit("pebble/src/androidMain/AndroidManifest.xml",
         r'        <provider\n            android:authorities="com\.getpebble\.android\.provider\.basalt"\n'
         r'            android:name="io\.rebble\.libpebblecommon\.pebblekit\.classic\.PebbleKitProvider"\n'
         r'            tools:ignore="ExportedContentProvider"\n            android:exported="true" />\n', "")
    # Only the removed provider needed the tools namespace.
    replace_literal("pebble/src/androidMain/AndroidManifest.xml",
                    '\n    xmlns:tools="http://schemas.android.com/tools"', "")
    for source, suffix in (("commonMain", ""), ("androidMain", ".android"), ("iosMain", ".ios")):
        path = f"{base}/{source}/{package}/connection/endpointmanager/CompanionAppLifecycleManager{suffix}.kt"
        replace_literal(path, "    legacyPebbleKitEnabled: Boolean,\n", "")
        if source == "commonMain":
            replace_literal(path, "                    legacyPebbleKitEnabled = libPebbleConfigFlow.value.watchConfig.enableLegacyPebbleKit,\n", "")
            # An app without a companion must not leave a scope or message collector running.
            start = "            val appIncomingChannels = newApps.map { Channel<AppMessageData>(Channel.BUFFERED) }"
            end = """            activeAppScope.launch {
                device.inboundAppMessages(lockerEntry.id).collect { message ->
                    for (channel in appIncomingChannels) {
                        channel.trySend(message)
                    }
                }
            }"""
            edit(path, re.escape(start) + r"[\s\S]*?" + re.escape(end),
                 """            activeAppScope.startCompanionApps(newApps) { device.inboundAppMessages(lockerEntry.id) }""")
            replace_literal(path, "import io.rebble.libpebblecommon.services.appmessage.AppMessageData\n", "")
            for imported in ("channels.Channel", "flow.receiveAsFlow", "launch"):
                replace_literal(path, f"import kotlinx.coroutines.{imported}\n", "")
        if source == "androidMain":
            replace_literal(path, "import io.rebble.libpebblecommon.pebblekit.classic.PebbleKitClassic\n", "")
            replace_literal(path, "        legacyPebbleKitEnabled -> PebbleKitClassic(device, appInfo, pkjsRunning, connectionCoroutineScope)\n", "")

    replace_literal(f"{base}/commonMain/{package}/LibPebbleConfig.kt",
                    "    val enableLegacyPebbleKit: Boolean = true,\n", "")
    remove_setting("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt", "settings_legacy_pebblekit")
    replace_literal(f"{base}/commonMain/{package}/plugin/PluginPermissions.kt",
                    '    public const val LEGACY_PEBBLEKIT: String = "LegacyPebbleKit"\n', "")
    registry = f"{base}/commonMain/{package}/permissions/PermissionRegistry.kt"
    replace_literal(registry, "        PermissionDefinition(PluginPermissions.LEGACY_PEBBLEKIT, PermissionKind.Exfiltrating),\n", "")
    replace_literal(registry, "internal fun isLegacyImplicit(key: String, hasAndroidCompanion: Boolean): Boolean =\n"
                    "    key in LEGACY_PKJS || permissionOf(key) == PluginPermissions.PEBBLEKIT_2 ||\n"
                    "        (key == PluginPermissions.LEGACY_PEBBLEKIT && hasAndroidCompanion)",
                    "internal fun isLegacyImplicit(key: String): Boolean =\n"
                    "    key in LEGACY_PKJS || permissionOf(key) == PluginPermissions.PEBBLEKIT_2")
    replace_literal(registry, "internal fun legacyRequested(hasPkjs: Boolean, hasAndroidCompanion: Boolean): List<String> = buildList {\n"
                    "    if (hasPkjs) addAll(LEGACY_PKJS)\n"
                    "    if (hasAndroidCompanion) add(PluginPermissions.LEGACY_PEBBLEKIT)\n}",
                    "internal fun legacyRequested(hasPkjs: Boolean): List<String> =\n"
                    "    if (hasPkjs) LEGACY_PKJS else emptyList()\n\n"
                    "/** Old watchapp manifests can still declare retired built-in permissions. */\n"
                    'internal fun isRemovedPermission(key: String): Boolean = permissionOf(key) == "LegacyPebbleKit"')
    replace_literal(registry, "fun PluginPermission.keys(): List<String> {\n",
                    "fun PluginPermission.keys(): List<String> {\n    if (plugin == null && isRemovedPermission(name)) return emptyList()\n")
    replace_literal(registry, "fun List<PluginPermission>.describesRequired(): Boolean = any { it.required != null }",
                    "fun List<PluginPermission>.describesRequired(): Boolean = any { !(it.plugin == null && isRemovedPermission(it.name)) && it.required != null }")
    requested = f"{base}/commonMain/{package}/permissions/RequestedPermissions.kt"
    permissions = f"{base}/commonMain/{package}/permissions/AppPermissions.kt"
    for path in (requested, permissions):
        replace_literal(path, "    val hasAndroidCompanion: Boolean = false,\n", "")
    for line in ("        hasAndroidCompanion = hasAndroidCompanion,\n",
                 "    hasAndroidCompanion = companionsOf?.androidCompanion != null,\n",
                 "        hasAndroidCompanion = companions.android != null,\n"):
        replace_literal(requested, line, "")
    replace_literal(requested, "legacyRequested(hasPkjs, hasAndroidCompanion)", "legacyRequested(hasPkjs)")
    replace_literal(permissions, "    hasAndroidCompanion = androidCompanion != null,\n", "")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/LockerUtil.kt",
                    "    hasAndroidCompanion = companions.android != null,\n", "")
    replace_literal(permissions, "legacyRequested(hasPkjs = true, hasAndroidCompanion = true)", "legacyRequested(hasPkjs = true)")
    replace_literal(permissions, "isLegacyImplicit(permission, subject.hasAndroidCompanion)", "isLegacyImplicit(permission)")
    # Per-app reconciliation skips unchanged apps and uncached PBWs. Delete old rows once
    # for the whole database, before backfilling declarations in the startup coroutine.
    dao = f"{base}/commonMain/{package}/database/dao/LockerAppPermissionDao.kt"
    replace_literal(dao, '    @Query("DELETE FROM AppPermission WHERE appUuid = :appUuid")',
                    '''    @Query("DELETE FROM AppPermission WHERE permission = 'LegacyPebbleKit' OR permission LIKE 'LegacyPebbleKit/%'")
    suspend fun deleteRetiredPermissions()

    @Query("DELETE FROM AppPermission WHERE appUuid = :appUuid")''')
    locker = f"{base}/commonMain/{package}/locker/Locker.kt"
    flag = "PREF_KEY_HAVE_REMOVED_CLASSIC_PERMISSIONS"
    replace_literal(locker, '        private const val PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS',
                    f'        private const val {flag} = "have_removed_classic_permissions"\n'
                    '        private const val PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS')
    replace_literal(locker, "        private val WATCH_REMOVAL_TIMEOUT = 20.seconds",
                    f"""
        internal suspend fun removeRetiredPermissionsOnce(dao: LockerAppPermissionDao, settings: Settings) {{
            if (!settings.getBoolean({flag}, false)) {{
                dao.deleteRetiredPermissions()
                settings[{flag}] = true
            }}
        }}

        private val WATCH_REMOVAL_TIMEOUT = 20.seconds""")
    replace_literal(locker, """            appPermissionDao.deleteForRemovedApps()
        }
        // Permissions recorded before `declared` existed don't say which were declared.
        if (!settings.getBoolean(PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS, false)) {
            coroutineScope.launch {
                backfillAppInfo()
                settings[PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS] = true
            }
        }""", """            appPermissionDao.deleteForRemovedApps()
            removeRetiredPermissionsOnce(appPermissionDao, settings)
            // Permissions recorded before `declared` existed don't say which were declared.
            if (!settings.getBoolean(PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS, false)) {
                backfillAppInfo()
                settings[PREF_KEY_HAVE_BACKFILLED_DECLARED_PERMISSIONS] = true
            }
        }""")
    # Unknown keys are already denied before consulting saved grants. Only status views
    # and decision export need a known-key guard while startup cleanup is still pending.
    replace_literal(permissions, "rows.filterNot { config.disables(it.permission) }.mapNotNull { row ->",
                    "rows.mapNotNull { row ->\n    if (permissionKind(row.permission, pluginDefined) == null) return@mapNotNull null")
    replace_literal(permissions, "    if (config.disables(permission)) return PermissionDecision.Denied\n", "")
    replace_literal(permissions, "    val rows = rows.filterNot { config.disables(it.permission) }\n", "")
    replace_literal(permissions, "        dao.allFlow().map { rows -> rows.filter { it.granted != null } }",
                    """        combine(dao.allFlow(), installed.pluginPermissions()) { rows, defined ->
            rows.filter { it.granted != null && permissionKind(it.permission, defined) != null }
        }""")
    replace_literal(permissions, """    /** Lists [permission] for the user to allow, without asking. */
    suspend fun recordDenied(appUuid: Uuid, permission: String) {
        val now = clock.now().toEpochMilliseconds()
        dao.insertIfAbsent(listOf(LockerAppPermission(appUuid, permission, granted = false, requestedAtMs = now, decidedAtMs = now)))
    }

""", "")
    replace_literal(permissions, "/** While Legacy PebbleKit is switched off, it's never granted or listed. */\n"
                    "private fun WatchConfig.disables(permission: String) =\n"
                    "    permission == PluginPermissions.LEGACY_PEBBLEKIT && !enableLegacyPebbleKit\n\n", "")
    replace_literal(permissions, "        val config = watchConfig.value\n        val rows = dao.getByAppUuid(appUuid).filterNot { config.disables(it.permission) }",
                    "        val rows = dao.getByAppUuid(appUuid)")
    review = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/InstallReview.kt"
    replace_literal(review, "PluginPermissions.LEGACY_PEBBLEKIT, PluginPermissions.PEBBLEKIT_2 ->", "PluginPermissions.PEBBLEKIT_2 ->")
    edit(review, r"^    PluginPermissions\.LEGACY_PEBBLEKIT -> .*\n", "", expect=2)
    replace_literal(review, "import androidx.compose.material.icons.filled.Campaign\n", "")

    tests = f"{base}/commonTest/{package}/permissions/AppPermissionsTest.kt"
    replace_literal(tests, "    override suspend fun deleteForRemovedApps() {}",
                    """    override suspend fun deleteForRemovedApps() {}

    override suspend fun deleteRetiredPermissions() {
        rows.value = rows.value.filterKeys {
            it.second != "LegacyPebbleKit" && !it.second.startsWith("LegacyPebbleKit/")
        }
    }""")
    replace_literal(tests, "import io.rebble.libpebblecommon.plugin.PluginPermissions.LEGACY_PEBBLEKIT\n", "")
    replace_literal(tests, "    hasAndroidCompanion: Boolean = false,\n", "")
    replace_literal(tests, "PermissionSubject(APP, legacy, hasAndroidCompanion, hasCompanionApp, legacyForHealth)",
                    "PermissionSubject(APP, legacy, hasCompanionApp, legacyForHealth)")
    for method in ("legacyPebbleKitSwitchedOffIsDeniedHiddenAndNoWayOut",
                   "aLegacyAppKeepsPebbleKitOnlyWhenTheStoreListsAnAndroidCompanion",
                   "anAppThatDeclaresItsPermissionsIsAskedAboutPebbleKitWhateverTheStoreSays"):
        remove_kotlin_block(tests, rf"^    @Test\n    fun {method}\(")
    replace_literal(tests, ", hasAndroidCompanion = true", "")
    replace_literal(tests, ", LEGACY_PEBBLEKIT to false", "")


def match_permission_setting_label() -> None:
    """The policy help names the older-apps toggle by the label Orb gives it."""
    set_string('pebble', 'permissions_intro_older_apps',
               'Older apps, which weren\'t built for the Permissions system, ask before going online and '
               'before using your location. They can be made to ask for everything else too in Settings -&gt; Apps.',
               was='Older apps which weren\'t built for the Permissions system are not affected, unless you '
                   'choose to enforce permissions for them in Settings -&gt; Apps.')
    set_string('pebble', 'permissions_policy_details_intro',
               "Whichever you choose, you can review and change each app's permissions on its page. Apps built "
               'before permissions existed have their own setting, "Ask before older apps use other permissions".',
               was="Whichever you choose, you can review and change each app's permissions on its page. Apps built "
                   'before permissions existed have their own setting, "Ask before older apps use permissions".')


def keep_language_packs_from_files() -> None:
    """Core updates every language pack by itself. Orb leaves a pack from a file alone and has a switch.

    A watch says which locale and version a pack has, not where it came from. Orb therefore notes the
    packs it installs from its list, and LanguagePackUpdates replaces no other pack.
    """
    connection = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection"
    replace_literal(f"{connection}/PebbleDevice.kt",
                    "        public fun installLanguagePack(path: Path, name: String, activate: Boolean = true)\n", """\
        /** [onInstalled] runs after the watch has confirmed the install, and not at all if it fails or never starts. */
        public fun installLanguagePack(path: Path, name: String, activate: Boolean = true, onInstalled: suspend () -> Unit = {})
""")
    replace_literal(f"{connection}/FakeLibPebble.kt",
                    "    override fun installLanguagePack(path: Path, name: String, activate: Boolean) {",
                    "    override fun installLanguagePack(path: Path, name: String, activate: Boolean, "
                    "onInstalled: suspend () -> Unit) {")
    installer = f"{connection}/endpointmanager/LanguagePackInstaller.kt"
    replace_literal(installer, """\
        installLanguagePackInternal(null, url, name, activate)
    }

    override fun installLanguagePack(path: Path, name: String, activate: Boolean) {
        installLanguagePackInternal(path, null, name, activate)
""", """\
        installLanguagePackInternal(null, url, name, activate) {}
    }

    override fun installLanguagePack(path: Path, name: String, activate: Boolean, onInstalled: suspend () -> Unit) {
        installLanguagePackInternal(path, null, name, activate, onInstalled)
""")
    replace_literal(installer, """\
        name: String,
        activate: Boolean,
    ) {
""", """\
        name: String,
        activate: Boolean,
        onInstalled: suspend () -> Unit,
    ) {
""")
    # The state is still "installing" here, so no other install can start before this has run.
    replace_literal(installer, "                    addToExisting && activate && activateAddedPack(occupiedSlots)\n",
                    "                    onInstalled()\n"
                    "                    addToExisting && activate && activateAddedPack(occupiedSlots)\n")

    services = "pebble/src/commonMain/kotlin/coredevices/pebble/services"
    repository = f"{services}/LanguagePackRepository.kt"
    replace_literal(repository, """\
    private val appContext: AppContext,
) {
    private val logger = Logger.withTag("LanguagePackRepository")
""", """\
    private val appContext: AppContext,
    private val origin: LanguagePackOrigin,
    private val coreConfig: coredevices.util.CoreConfigFlow,
) {
    private val logger = Logger.withTag("LanguagePackRepository")
""")
    replace_literal(repository, """\
    private val autoUpdateAttempts = mutableSetOf<String>()
""", """\
    private val updates =
        LanguagePackUpdates(origin, { coreConfig.value.autoUpdateLanguagePacks }, ::prepareDownload)

    /** What the user chose in the list. */
    suspend fun install(watch: ConnectedPebbleDevice, pack: LanguagePack, activate: Boolean) {
        val severalPacks = ProtocolCapsFlag.SupportsMultipleLanguagePacks in watch.watchInfo.capabilities
        watch.installLanguagePack(prepareDownload(pack), pack.displayName(), activate) {
            origin.installedFromList(watch.identifier, pack, severalPacks)
        }
    }
""")
    replace_literal(repository, """\
                    // Lets a firmware update start first: they can't share PutBytes.
""", """\
                    coreConfig.flow.first { it.autoUpdateLanguagePacks }
                    // Lets a firmware update start first: they can't share PutBytes.
""")
    # The whole body, so that a change of Core's rule shows up at the next bump.
    replace_literal(repository, """\
        // Once per pack per process, so a version mismatch between manifest and pack can't reinstall on every connection.
        fun updateFor(locale: String, version: Int) = languagePackUpdate(available, locale, version)
            ?.takeIf { autoUpdateAttempts.add("${watch.identifier.asString}:${it.id}") }
        try {
            autoUpdateLock.withLock {
                if (ProtocolCapsFlag.SupportsMultipleLanguagePacks !in watch.watchInfo.capabilities) {
                    val installed = watch.installedLanguagePack ?: return
                    val update = updateFor(installed.isoLocal, installed.version) ?: return
                    logger.i { "Auto-updating ${installed.isoLocal} v${installed.version} to v${update.version}" }
                    watch.installLanguagePack(prepareDownload(update), update.displayName())
                    return
                }
                for (pack in watch.listLanguagePacks().filter { it.hasTranslation }) {
                    val update = updateFor(pack.locale, pack.version) ?: continue
                    logger.i { "Auto-updating ${pack.locale} v${pack.version} to v${update.version}" }
                    val path = prepareDownload(update)
                    // The watch adds a same-locale pack to a new slot.
                    if (!watch.removeLanguagePack(pack)) {
                        logger.w { "Couldn't remove ${pack.locale} to update it" }
                        continue
                    }
                    watch.installLanguagePack(path, update.displayName(), activate = pack.isActive)
                    val stillConnected = withTimeoutOrNull(5.minutes) {
                        watches.map { devices ->
                            devices.firstOrNull { it.identifier == watch.identifier } as? ConnectedPebbleDevice
                        }.dropWhile { it?.languagePackInstallState is LanguagePackInstallState.Idle }
                            .first { it == null || it.languagePackInstallState is LanguagePackInstallState.Idle }
                    }
                    if (stillConnected == null) return
                }
            }
""", """\
        try {
            autoUpdateLock.withLock {
                updates.update(
                    watch.identifier,
                    severalPacks = ProtocolCapsFlag.SupportsMultipleLanguagePacks in watch.watchInfo.capabilities,
                    available = available,
                    connected = watches.map { devices ->
                        devices.firstOrNull { it.identifier == watch.identifier } as? ConnectedPebbleDevice
                    },
                )
            }
""")
    edit(repository, r"^import (io\.rebble\.libpebblecommon\.connection\.endpointmanager\.LanguagePackInstallState|"
                     r"kotlinx\.coroutines\.flow\.dropWhile)\n", "", expect=2)
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt",
                    "    singleOf(::LanguagePackRepository)\n",
                    "    singleOf(::LanguagePackOrigin)\n    singleOf(::LanguagePackRepository)\n")
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt",
         r"^import coredevices\.pebble\.services\.LanguagePackRepository\n",
         "import coredevices.pebble.services.LanguagePackOrigin\n\\g<0>")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/LanguagePackDialogs.kt", """\
                            val path = languagePackRepository.prepareDownload(lp)
                            watch.installLanguagePack(path, lp.displayName(), activate)
""", """\
                            languagePackRepository.install(watch, lp, activate)
""")

    handler = "pebble/src/commonMain/kotlin/coredevices/pebble/PebbleDeepLinkHandler.kt"
    replace_literal(handler, """\
    private val firmwareUpdateUiTracker: FirmwareUpdateUiTracker,
) : PebbleDeepLinkHandler {
""", """\
    private val firmwareUpdateUiTracker: FirmwareUpdateUiTracker,
    private val languagePackOrigin: coredevices.pebble.services.LanguagePackOrigin,
) : PebbleDeepLinkHandler {
""")
    replace_literal(handler, """\
                libPebble.watches.first().filterIsInstance<ConnectedPebble.Language>().firstOrNull()
            if (connectedWatch == null) {
                logger.w { "handleLanguagePack: no connected watch" }
""", """\
                libPebble.watches.first().filterIsInstance<ConnectedPebbleDevice>().firstOrNull()
            if (connectedWatch == null) {
                logger.w { "handleLanguagePack: no connected watch" }
""")
    replace_literal(handler, """\
            connectedWatch.installLanguagePack(expected.file, expected.name)
""", """\
            languagePackOrigin.installedFromFile(connectedWatch.identifier)
            connectedWatch.installLanguagePack(expected.file, expected.name) {
                languagePackOrigin.installedFromFile(connectedWatch.identifier)
            }
""")

    replace_literal("util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt", """\
    val autoFirmwareUpdateWindow: QuietTimeSchedule? = null,
)
""", """\
    val autoFirmwareUpdateWindow: QuietTimeSchedule? = null,
    val autoUpdateLanguagePacks: Boolean = true,
)
""")
    add_strings("pebble", {
        "settings_auto_update_language_packs": "Update Language Packs Automatically",
        "settings_auto_update_language_packs_desc":
            "Install new versions of packs you chose from the list. Installing a pack from a file ends this for the watch.",
    })
    settings = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt"
    edit(settings, r"^import coreapp\.pebble\.generated\.resources\.settings_auto_update_pebbleos\n",
         "import coreapp.pebble.generated.resources.settings_auto_update_language_packs\n"
         "import coreapp.pebble.generated.resources.settings_auto_update_language_packs_desc\n\\g<0>")
    replace_literal(settings, """\
                basicSettingsToggleItem(
                    title = SettingsText(Res.string.settings_auto_update_pebbleos),
""", """\
                basicSettingsToggleItem(
                    title = SettingsText(Res.string.settings_auto_update_language_packs),
                    description = SettingsText(Res.string.settings_auto_update_language_packs_desc),
                    topLevelType = TopLevelType.Phone,
                    section = Section.General,
                    group = SettingsGroup.AutomaticFirmwareUpdatess,
                    keywords = "language pack translation update automatic",
                    checked = coreConfig.autoUpdateLanguagePacks,
                    onCheckChanged = {
                        coreConfigHolder.update(coreConfig.copy(autoUpdateLanguagePacks = it))
                    },
                ),
                basicSettingsToggleItem(
                    title = SettingsText(Res.string.settings_auto_update_pebbleos),
""")


def ask_services_for_less() -> None:
    """Leave out of Orb's own requests what the service does not need to answer them.

    Rebble's firmware service only picks the firmware by the watch's board. It copies the app
    version, the phone's platform and the account into its usage statistics
    (cohorts/api.py in https://github.com/pebble-dev/rebble-cohorts). Its boot service knows
    locales such as "en_US" and falls back to that one for every other value, so the phone's
    "en-US" or "de-CH" never made a difference (boot/stage2.py in
    https://github.com/pebble-dev/rebble-boot).
    """
    cohorts = "pebble/src/commonMain/kotlin/coredevices/pebble/firmware/Cohorts.kt"
    replace_literal(cohorts, """\
            "mobilePlatform" to platform,
            "mobileVersion" to appVersion.version,
            "mobileHardware" to platform,
            "pebbleAppVersion" to appVersion.version,
""", "")
    replace_literal(cohorts, "        val platform = bootConfigPlatform()\n", "")
    replace_literal(cohorts, "auth = HttpClientAuthType.PebbleOptional", "auth = HttpClientAuthType.None")
    replace_literal(cohorts, "    private val appVersion: CoreAppVersion,\n", "")
    replace_literal(cohorts, "import CoreAppVersion\n", "")
    replace_literal(cohorts, "import coredevices.pebble.account.bootConfigPlatform\n", "")

    boot_config = "pebble/src/commonMain/kotlin/coredevices/pebble/account/BootConfig.kt"
    replace_literal(boot_config,
                    '            appendQueryParameter("locale", Locale.current.toLanguageTag())\n', "")
    replace_literal(boot_config, "import androidx.compose.ui.text.intl.Locale\n", "")

    # Algolia, which runs the Rebble store's search, keeps statistics of the searches it answers
    # unless the request says not to (StoreSearchParams.kt).
    appstore = "pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreService.kt"
    replace_literal(appstore, """\
                searchParams = SearchParamsObject(
                    query = uuid,
                ),
""", """\
                searchParams = storeSearchParams(uuid),
""")
    replace_literal(appstore, """\
                searchParams = SearchParamsObject(
                    query = search,
""", """\
                searchParams = storeSearchParams(
                    query = search,
""")
    replace_literal(appstore, "import com.algolia.client.model.search.SearchParamsObject\n", "")


def see_only_launcher_apps() -> None:
    """Do without QUERY_ALL_PACKAGES, the permission to see every installed app.

    Core uses it for the list of apps whose notifications go to the watch. Orb sees the apps with an
    icon in the launcher through <queries>. Another app joins the list with its first notification.
    AppVisibility.kt decides what happens to the settings of apps that Orb can't see.
    """
    manifest = "libpebble3/src/androidMain/AndroidManifest.xml"
    replace_literal(manifest, """\
    <uses-permission android:name="android.permission.QUERY_ALL_PACKAGES" tools:ignore="QueryAllPackagesPermission"/>
""", "")
    replace_literal(manifest, "    <application>\n", """\
    <queries>
        <!-- The list of apps whose notifications go to the watch. -->
        <intent>
            <action android:name="android.intent.action.MAIN" />
            <category android:name="android.intent.category.LAUNCHER" />
        </intent>
    </queries>

    <application>
""")
    replace_literal("util/src/androidMain/AndroidManifest.xml", "</manifest>", """\
    <queries>
        <!-- The phone's speech recognizers, for dictation. -->
        <intent>
            <action android:name="android.speech.RecognitionService" />
        </intent>
    </queries>
</manifest>
""")

    sync = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationAppsSync.kt"
    replace_literal(sync, """\
        pm.getInstalledPackages(0).forEach { osPackage ->
            syncApp(pm, osPackage, existingApps.remove(osPackage.packageName), labelState)
        }
        existingApps.values
            .filter { !it.autoAdded }
            .forEach { app ->
                logger.d("deleting $app")
                notificationAppDao.markForDeletion(app.packageName)
            }
""", """\
        val launcherPackages = pm.launcherPackages()
        pm.getInstalledPackages(0).forEach { osPackage ->
            syncApp(pm, osPackage, existingApps.remove(osPackage.packageName), labelState,
                inLauncher = osPackage.packageName in launcherPackages)
        }
        val missing = missingApps(existingApps.values, firstNarrowSync = !settings.getBoolean(KEY_NARROW_VIEW, false))
        missing.keep.forEach { notificationAppDao.insertOrReplace(it) }
        missing.delete.forEach { app ->
            logger.d("deleting ${app.packageName.obfuscate(privateLogger)}")
            notificationAppDao.markForDeletion(app.packageName)
        }
        settings[KEY_NARROW_VIEW] = true
""")
    replace_literal(sync, "        syncApp(pm, osPackage, existing, labelState())\n", """\
        syncApp(pm, osPackage, existing, labelState(),
            inLauncher = packageName in pm.launcherPackages(packageName))
""")
    replace_literal(sync, """\
        labelState: LabelState,
    ) {
""", """\
        labelState: LabelState,
        inLauncher: Boolean,
    ) {
""")
    replace_literal(sync, """\
        val isSystemApp = (osApp.flags and ApplicationInfo.FLAG_SYSTEM) != 0 &&
            NotificationProperties.lookup(osApp.packageName) == null
""", "        val isSystemApp = isSystemApp(osApp.packageName, osApp.flags)\n")
    replace_literal(sync, "import android.content.pm.ApplicationInfo\n", "")
    replace_literal(sync, "                    autoAdded = false,\n", "                    autoAdded = !inLauncher,\n")
    replace_literal(sync, """\
                isSystemApp = isSystemApp,
            )
            if (existing""", """\
                isSystemApp = isSystemApp,
                inLauncher = inLauncher,
            )
            if (existing""")
    replace_literal(sync, """\
    isSystemApp: Boolean,
): NotificationAppItem = copy(
""", """\
    isSystemApp: Boolean,
    inLauncher: Boolean = true,
): NotificationAppItem = copy(
""")
    replace_literal(sync, "    autoAdded = false,\n)\n", "    autoAdded = !inLauncher,\n)\n")
    replace_literal(sync, """\
        private const val KEY_LABEL_LOCALES =""", """\
        private const val KEY_NARROW_VIEW = "notification_apps_launcher_view"
        private const val KEY_LABEL_LOCALES =""")
    replace_literal("libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/util/OtherPebbleAndroidApps.kt",
                    "    companion object {\n", """\
    companion object {
        /** They all have an icon in the launcher, so Orb sees each one that is installed. */
        fun isOtherPebbleApp(packageName: String): Boolean = OTHER_PEBBLE_APPS.any { it.pkg == packageName }

""")
    replace_literal("libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/database/entity/NotificationAppEntity.kt", """\
     * Set true for rows inserted by NotificationHandler in response to a notification from a
     * package not visible to PackageManager (typically a cross-profile or secondary-user app).
     * Used by the sync deletion sweep to avoid clobbering these rows on the next OS sync.
""", """\
     * Set true for apps that PackageManager may not show although they are installed: those of
     * other profiles and users, and those without an icon in the launcher.
     * Used by the sync deletion sweep to avoid clobbering these rows on the next OS sync.
""")

    # Android stamps each notification with its app's ApplicationInfo, so the first one of an app
    # that Orb has not seen tells its name and whether it belongs to the system. Orb can see the app
    # for a while afterwards and reads its channels then.
    handler = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/notification/NotificationHandler.kt"
    replace_literal(handler, """\
            // Likely an app from another profile which we can now insert
""", """\
            // An app from another profile, or one without an icon in the launcher
            @Suppress("DEPRECATION")
            val appInfo = (sbn.notification.extras?.getParcelable("android.appInfo") as? ApplicationInfo)
                ?.takeIf { it.packageName == sbn.packageName && sbn.user == Process.myUserHandle() }
            val isSystemApp = appInfo != null && isSystemApp(sbn.packageName, appInfo.flags)
""")
    replace_literal(handler, "                name = substituteName ?: sbn.packageName,\n", """\
                name = substituteName
                    ?: appInfo?.let { runCatching { context.packageManager.getApplicationLabel(it).toString() }.getOrNull() }
                    ?: sbn.packageName,
""")
    replace_literal(handler, "defaultMuteStateForPackage(sbn.packageName, isSystemApp = false)",
                    "defaultMuteStateForPackage(sbn.packageName, isSystemApp)")
    replace_literal(handler, "                isSystemApp = false,\n", "                isSystemApp = isSystemApp,\n")
    replace_literal(handler, """\
            notificationAppDao.insertOrReplace(newItem)
""", """\
            notificationAppDao.insertOrReplace(newItem)
            if (appInfo != null) onChannelChanged(sbn.packageName)
""")
    replace_literal(handler, "import android.content.Context\n",
                    "import android.content.Context\nimport android.content.pm.ApplicationInfo\n")
    replace_literal(handler, "import android.os.PowerManager\n",
                    "import android.os.PowerManager\nimport android.os.Process\n")


def ask_only_for_used_permissions() -> None:
    """Leave location and the calendar out of the permissions asked for while nothing uses them.

    Core asks for both either way. NeededPermissions.kt has the list. The calendar on the watch
    is on by default, so a new install is still asked for it.
    """
    delegate = "pebble/src/androidMain/kotlin/coredevices/pebble/PebbleAndroidDelegate.kt"
    remove_kotlin_block(delegate, r"^    companion object \{")
    replace_literal(delegate, "    }\n\n}", "    }\n}")
    edit(delegate, r"^    val requiredPermissions: Flow<Set<Permission>> = .*\n(?:        .*\n)*    \}\n", """\
    val requiredPermissions: Flow<Set<Permission>> = combine(
        libPebble.watches,
        libPebble.permissionRows(),
        libPebble.config,
    ) { watches, watchappPermissions, config ->
        neededPermissions(
            hasPairedWatch = watches.any { it is KnownPebbleDevice },
            scanNeedsLocation = scanPermission() == Permission.Location,
            watchappsUseLocation = watchappPermissions.useLocation(),
            calendarOnWatch = config.watchConfig.calendarPins,
        )
    }
""")
    replace_literal(delegate, "import coredevices.util.Permission\n", """\
import coredevices.pebble.permissions.neededPermissions
import coredevices.pebble.permissions.useLocation
import coredevices.pebble.ui.scanPermission
import coredevices.util.Permission
""")
    replace_literal(delegate, "import kotlinx.coroutines.flow.map\n", "import kotlinx.coroutines.flow.combine\n")

    permissions = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/permissions/AppPermissions.kt"
    replace_literal(permissions, """\
    public fun permissionDecisions(): Flow<List<LockerAppPermission>>
""", """\
    public fun permissionDecisions(): Flow<List<LockerAppPermission>>
    /** The same and what is still undecided, asked for or only declared. */
    public fun permissionRows(): Flow<List<LockerAppPermission>>
""")
    replace_literal(permissions, "    override fun permissionDecisions(): Flow<List<LockerAppPermission>> =\n", """\
    override fun permissionRows(): Flow<List<LockerAppPermission>> = dao.allFlow()

    override fun permissionDecisions(): Flow<List<LockerAppPermission>> =
""")
    replace_literal("libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/FakeLibPebble.kt",
                    "    override fun permissionDecisions(): Flow<List<LockerAppPermission>> = flowOf(emptyList())\n", """\
    override fun permissionDecisions(): Flow<List<LockerAppPermission>> = flowOf(emptyList())
    override fun permissionRows(): Flow<List<LockerAppPermission>> = flowOf(emptyList())
""")


def keep_languages_together() -> None:
    """Don't split the app bundle by language (tools/accrescent_apks.sh).

    Orb's language can be set apart from the phone's, and a split install would lack the others.
    This has no effect on the APK that assembleRelease builds.
    """
    replace_literal("androidApp/build.gradle.kts", "android {\n    dependenciesInfo {\n", """\
android {
    bundle {
        language {
            enableSplit = false
        }
    }
    dependenciesInfo {
""")


def set_webview_settings() -> None:
    """Say in the manifest and in the code how Orb's WebViews are set, instead of leaving it to defaults.

    The manifest opts the whole app out of WebView's usage metrics and of Safe Browsing lookups.
    tools/check_apk.py looks for both entries in the APK.

    Every WebView gets applyOrbSettings() (overlay, WebViewSettings.kt) right after it is made:
    the plugin engine, the script runner, the settings page and the sign-in with its pop-ups.
    The settings page comes from the WebView library, which copies its own values onto the view
    after Orb's factory has run, so the same values go into the library's state as well.
    WebViewSettingsTest reads the sources for all of this.

    Nothing in Orb switches WebView debugging on. Core's setting "PKJS Debugger" did, for every
    WebView of the process and in release builds too. The call and the setting go; the saved value
    stays in the configuration and does nothing on Android. tools/check_apk.py refuses an APK that
    names the call.

    The WebViews of an app can share a renderer process. When one dies, by a crash or because
    Android took it, Android asks every WebView that used it and ends the app unless each answers
    that it has dealt with it. Core answers for the script runner only. Orb answers for the others too:
    the plugin engine stops, the settings page closes and the sign-in ends as if cancelled. The
    script runner lets go of its view as well: nothing may be run in a view whose page is gone.
    WebViewRendererGoneTest reads the sources for it. WebViewCallsTest runs the plugin engine and
    the script runner with a stand-in for the WebView, for the settings and for this.
    """
    edit("androidApp/src/main/AndroidManifest.xml", r"^    </application>\n",
         '        <!-- WebView sends no usage metrics for Orb and looks no address up with Safe Browsing. -->\n'
         '        <meta-data\n'
         '            android:name="android.webkit.WebView.MetricsOptOut"\n'
         '            android:value="true" />\n'
         '        <meta-data\n'
         '            android:name="android.webkit.WebView.EnableSafeBrowsing"\n'
         '            android:value="false" />\n'
         "    </application>\n")

    js = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js"
    replace_literal(f"{js}/JsEngine.android.kt",
                    "        val view = WebView(appContext.context)\n",
                    "        val view = WebView(appContext.context)\n"
                    "        view.applyOrbSettings()\n")
    replace_literal(f"{js}/WebViewJsRunner.kt",
                    "        webView = WebView(context).also {\n",
                    "        webView = WebView(context).also {\n"
                    "            it.applyOrbSettings()\n")
    uses_settings = ("import io.rebble.libpebblecommon.connection.AppContext\n"
                     "import io.rebble.libpebblecommon.js.applyOrbSettings\n")
    page = "pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt"
    replace_literal(page, "import io.rebble.libpebblecommon.connection.AppContext\n", uses_settings)
    # After the profile, which has to be set before anything else is done with the WebView.
    replace_literal(page,
                    "    val profile = coredevices.pebble.config.ConfigPageProfile.openFor(this, uuid)\n",
                    "    val profile = coredevices.pebble.config.ConfigPageProfile.openFor(this, uuid)\n"
                    "    applyOrbSettings()\n")
    replace_literal("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt", """\
            androidWebSettings.domStorageEnabled = true
            iOSWebSettings.isInspectable = true
""", """\
            androidWebSettings.domStorageEnabled = true
            // The WebView library copies these onto the view after webViewFactory has set it up.
            allowFileAccessFromFileURLs = false
            allowUniversalAccessFromFileURLs = false
            androidWebSettings.allowFileAccess = false
            androidWebSettings.safeBrowsingEnabled = false
            // The library's own server of the app's files for pages stays off.
            androidWebSettings.enableSandbox = false
            iOSWebSettings.isInspectable = true
""")
    sign_in = "pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt"
    replace_literal(sign_in, "import androidx.webkit.WebViewCompat\n",
                    "import androidx.webkit.WebViewCompat\n"
                    "import io.rebble.libpebblecommon.js.applyOrbSettings\n")
    replace_literal(sign_in,
                    "        WebViewCompat.setProfile(this, PROFILE)\n",
                    "        WebViewCompat.setProfile(this, PROFILE)\n"
                    "        applyOrbSettings()\n")

    replace_literal(f"{js}/WebViewJsRunner.kt", """\
        if (libPebble.config.value.watchConfig.pkjsInspectable) {
            WebView.setWebContentsDebuggingEnabled(true) // Sadly sets globally for this process
        }
""", "")
    remove_setting("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt", "PKJS Debugger")

    replace_literal(f"{js}/WebViewJsRunner.kt", """\
            _readyState.value = false
            pageLoaded.complete(false)
            return true
""", """\
            _readyState.value = false
            pageLoaded.complete(false)
            // The page is gone with its process, so the view gets no more scripts.
            webView?.let { dead ->
                webView = null
                // Not from inside the view's own callback.
                android.os.Handler(android.os.Looper.getMainLooper()).post { dead.destroy() }
            }
            return true
""")
    replace_literal(f"{js}/WebViewJsRunner.kt", """\
            withContext(Dispatchers.Main) {
                // The WebView's own defaults to 'blob', which apps written against it expect.
""", """\
            withContext(Dispatchers.Main) {
                // The page may have gone while the script was read. It runs in that page or not at all.
                if (this@WebViewJsRunner.webView !== webView) return@withContext
                // The WebView's own defaults to 'blob', which apps written against it expect.
""")
    replace_literal(f"{js}/WebViewJsRunner.kt",
                    '        } ?: error("WebView not initialized")\n',
                    '        } ?: logger.w { "The page is gone; the app\'s script is not loaded" }\n')

    engine = f"{js}/JsEngine.android.kt"
    replace_literal(engine, "import android.webkit.JavascriptInterface\n",
                    "import android.webkit.JavascriptInterface\nimport android.webkit.RenderProcessGoneDetail\n")
    replace_literal(engine, "import io.rebble.libpebblecommon.connection.AppContext\n",
                    "import co.touchlab.kermit.Logger\nimport io.rebble.libpebblecommon.connection.AppContext\n"
                    "import kotlinx.coroutines.CancellableContinuation\n")
    replace_literal(engine, "import kotlin.coroutines.resume\n",
                    "import kotlin.coroutines.resume\nimport kotlin.coroutines.resumeWithException\n")
    replace_literal(engine, "    private var webView: WebView? = null\n", """\
    private var webView: WebView? = null

    // Scripts the WebView has not answered yet. They are let go when its renderer process dies.
    private val unanswered = java.util.concurrent.ConcurrentHashMap.newKeySet<CancellableContinuation<Unit>>()
""")
    replace_literal(engine, """\
            override fun shouldOverrideUrlLoading(v: WebView?, request: WebResourceRequest?) = true
""", """\
            override fun shouldOverrideUrlLoading(v: WebView?, request: WebResourceRequest?) = true

            // The renderer process is gone, by a crash or because Android took it. Android ends Orb
            // unless this answers true. The engine is over: the view is destroyed, start() fails if
            // it was still waiting for the page, and scripts that come later are dropped.
            override fun onRenderProcessGone(v: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                Logger.withTag("JsEngine").e { "WebView renderer gone (crashed=${detail?.didCrash()}); the engine stops" }
                if (webView === view) webView = null
                // Not from inside the view's own callback.
                android.os.Handler(android.os.Looper.getMainLooper()).post { view.destroy() }
                unanswered.toList().forEach { if (it.isActive) it.resume(Unit) }
                unanswered.clear()
                if (cont.isActive) cont.resumeWithException(IllegalStateException("The WebView renderer is gone"))
                return true
            }
""")
    replace_literal(engine, """\
    private suspend fun WebView.evalSuspend(js: String) = suspendCancellableCoroutine { cont ->
        evaluateJavascript(js) { if (cont.isActive) cont.resume(it) }
    }
""", """\
    private suspend fun WebView.evalSuspend(js: String) {
        // Stopped, or the renderer is gone: this view would never answer.
        if (webView !== this) return
        suspendCancellableCoroutine<Unit> { cont ->
            unanswered += cont
            cont.invokeOnCancellation { unanswered -= cont }
            evaluateJavascript(js) {
                unanswered -= cont
                if (cont.isActive) cont.resume(Unit)
            }
        }
    }
""")

    replace_literal(sign_in, "import android.view.Gravity\n",
                    "import android.view.Gravity\nimport android.webkit.RenderProcessGoneDetail\n")
    replace_literal(sign_in, """\
        webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
""", """\
        webViewClient = object : WebViewClient() {
            // The renderer process is gone, and with it every page of this sign-in. Android ends Orb
            // unless this answers true. The sign-in ends as if it had been cancelled, on the handler
            // for the reason given below.
            override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                handler.post { cancel() }
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
""")

    replace_literal(page, "import android.webkit.JavascriptInterface\n",
                    "import android.webkit.JavascriptInterface\nimport android.webkit.RenderProcessGoneDetail\n")
    replace_literal(page, "import androidx.compose.runtime.remember\n",
                    "import androidx.compose.runtime.remember\nimport androidx.compose.runtime.rememberUpdatedState\n")
    replace_literal(page, """\
internal actual fun rememberPlatformWebViewParams(mayLoad: (String) -> Boolean): PlatformWebViewParams? {
""", """\
internal actual fun rememberPlatformWebViewParams(
    mayLoad: (String) -> Boolean,
    onRendererGone: () -> Unit,
): PlatformWebViewParams? {
    val rendererGone = rememberUpdatedState(onRendererGone)
""")
    replace_literal(page, """\
                override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                    val url = request?.url
""", """\
                // The renderer process is gone, by a crash or because Android took it. Android ends Orb
                // unless this answers true. The page can't be used again, so the screen closes it.
                override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                    Logger.withTag("webViewFactory").e { "WebView renderer gone (crashed=${detail?.didCrash()}); the settings page closes" }
                    rendererGone.value()
                    return true
                }

                override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                    val url = request?.url
""")
    screen = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt"
    replace_literal(screen,
                    "internal expect fun rememberPlatformWebViewParams(mayLoad: (String) -> Boolean): PlatformWebViewParams?",
                    "internal expect fun rememberPlatformWebViewParams(\n"
                    "    mayLoad: (String) -> Boolean,\n"
                    "    onRendererGone: () -> Unit,\n"
                    "): PlatformWebViewParams?")
    replace_literal(screen, """\
        val platformParams = rememberPlatformWebViewParams(mayLoad)
""", """\
        // Set when the page's renderer process has died. Its WebView can't be used again: it leaves
        // the screen, which destroys it, and the visit ends.
        var rendererGone by remember { mutableStateOf(false) }
        LaunchedEffect(rendererGone) {
            if (rendererGone) withContext(Dispatchers.Main) { coreNav.goBack() }
        }
        val platformParams = rememberPlatformWebViewParams(mayLoad) { rendererGone = true }
""")
    replace_literal(screen, """\
                } else {
                    WebView(
""", """\
                } else if (!rendererGone) {
                    WebView(
""")
    replace_literal("pebble/src/iosMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.ios.kt",
                    "internal actual fun rememberPlatformWebViewParams(mayLoad: (String) -> Boolean): PlatformWebViewParams? = null",
                    "internal actual fun rememberPlatformWebViewParams(\n"
                    "    mayLoad: (String) -> Boolean,\n"
                    "    onRendererGone: () -> Unit,\n"
                    "): PlatformWebViewParams? = null")


def take_weather_from_the_phone() -> None:
    """Weather comes from a weather app on the phone, and no weather service is asked.

    The code is in overlay/pebble, package coredevices.pebble.weather.phone. This takes Core's
    service, the geocoder and Orb's own places out, and joins the new code to upstream's path to
    the watch. OpenWeather25Interceptor.kt and YahooWeatherInterceptor.kt are replaced.
    """
    pebble = "pebble/src/commonMain/kotlin/coredevices/pebble/"
    services = pebble + "services/PebbleWebServices.kt"
    remove_kotlin_block(services, r"^    override suspend fun getWeather\(.*\{")
    edit(services, r"^    suspend fun getWeather\(.*\n", "")
    edit(pebble + "ui/PreviewUtil.kt",
         r"^        override suspend fun getWeather\(\n(?:            .*\n){4}        \): WeatherResponse\? = null\n\n?", "")
    edit("pebble/build.gradle.kts", r"^ *implementation\(libs\.compass\..*\)\n", "", expect=4)

    # The setting. The old one is not read by this, so an update turns nothing on.
    replace_literal("util/src/commonMain/kotlin/coredevices/util/CoreConfig.kt",
                    "    val fetchWeather: Boolean = true,\n", """\
    /** Whether Orb asked a weather service. No longer written, and it turns nothing on: only the note
     * about weather after the update reads it. */
    val fetchWeather: Boolean = true,
    /** Weather from a weather app on this phone. It counts only with the marker of PhoneWeatherStore. */
    val phoneWeather: Boolean = false,
""")
    edit("util/src/commonMain/kotlin/coredevices/database/WeatherLocationEntity.kt",
         r"\nprivate const val HAVE_INSERTED_DEFAULT_WEATHER_LOCATION_KEY(?:.*\n)*.*\Z", "")
    replace_literal("util/src/commonMain/kotlin/coredevices/database/WeatherLocationEntity.kt",
                    'private val logger = Logger.withTag("WeatherLocationEntity")\n\n', "")

    delegate = pebble + "PebbleAppDelegate.kt"
    replace_literal(delegate, "            weatherLocationDao.insertDefaultWeatherLocationOnce(settings)\n", "")
    replace_literal(delegate, "    private val weatherLocationDao: WeatherLocationDao,\n    private val settings: Settings,\n", "")
    replace_literal(delegate, "weatherFetcher.fetchIfNotFetchedYet()", "weatherFetcher.update()")
    module = pebble + "watchModule.kt"
    replace_literal(module, "PebbleAppDelegate(" + ", ".join(["get()"] * 19) + ")",
                    "PebbleAppDelegate(" + ", ".join(["get()"] * 17) + ")")
    edit(module, r"^    single \{ Geocoder\(.*\n", "")
    replace_literal(module, "    factoryOf(::WeatherFetcher)\n    singleOf(::WeatherPlugin)\n", """\
    // One, because it lets one update of the watch finish before the next.
    singleOf(::WeatherFetcher)
    single { WeatherPlugin(get(), get(), get(), mappedAt = { get<PhoneWeatherStore>().mappedAt }) }
    singleOf(::PhoneWeatherStore)
    singleOf(::PhoneWeather)
    singleOf(::LocalWeatherAnswers)
""")
    replace_literal(module, "import coredevices.pebble.weather.YahooWeatherInterceptor\n", """\
import coredevices.pebble.weather.YahooWeatherInterceptor
import coredevices.pebble.weather.phone.LocalWeatherAnswers
import coredevices.pebble.weather.phone.PhoneWeather
import coredevices.pebble.weather.phone.PhoneWeatherStore
""")
    replace_literal("pebble/src/androidMain/kotlin/coredevices/pebble/watchModule.android.kt",
                    "    single<Platform> { Platform.Android }\n", """\
    single<Platform> { Platform.Android }
    single<coredevices.pebble.weather.phone.PhoneWeatherPlatform> {
        coredevices.pebble.weather.phone.AndroidPhoneWeather(get())
    }
""")
    replace_literal("pebble/src/iosMain/kotlin/coredevices/pebble/watchModule.ios.kt",
                    "    single<Platform> { Platform.IOS }\n", """\
    single<Platform> { Platform.IOS }
    single<coredevices.pebble.weather.phone.PhoneWeatherPlatform> { coredevices.pebble.weather.phone.NoPhoneWeather }
""")
    replace_literal("pebble/src/androidMain/AndroidManifest.xml",
                    '        <receiver android:name=".ui.TestActionReceiver" android:exported="false" />\n', """\
        <receiver android:name=".ui.TestActionReceiver" android:exported="false" />
        <!-- For weather apps. Orb enables it while weather is on. The flag keeps out an intent that
             names this class but not the action. -->
        <receiver
            android:name="coredevices.pebble.weather.phone.PhoneWeatherReceiver"
            android:enabled="false"
            android:exported="true"
            android:intentMatchingFlags="enforceIntentFilter">
            <intent-filter>
                <action android:name="nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER" />
            </intent-filter>
        </receiver>
""")

    # From the stored weather to the watch.
    fetcher = pebble + "weather/WeatherFetcher.kt"
    replace_literal(fetcher, "    private val systemGeolocation: SystemGeolocation,\n    private val coreConfigFlow", "    private val coreConfigFlow")
    replace_literal(fetcher, "    private val pebbleWebServices: PebbleWebServices,\n", "")
    replace_literal(fetcher, "    private val weatherLocationDao: WeatherLocationDao,\n    private val geocoder: Geocoder,\n",
                    "    private val store: PhoneWeatherStore,\n")
    replace_literal(fetcher, '        private const val SETTINGS_KEY_HAS_DONE_ONE_SYNC = "has_done_one_weather_sync"\n', "")
    replace_literal(fetcher, "        private val PLUGIN_READ_TIMEOUT = 45.seconds\n", "")
    replace_literal(fetcher, "                    fetchWeather(this)\n", "                    update()\n")
    replace_literal(fetcher, "        fetchIfNotFetchedYet()\n    }\n", "        update()\n    }\n")
    edit(fetcher, r"^    suspend fun fetchIfNotFetchedYet\(\) \{\n(?:.*\n)*?(?=    data class PinData\()", """\
    /**
     * Puts the weather that Orb last received on the watch, as it is at this moment. A place whose
     * weather is too old leaves the watch.
     */
    suspend fun update(): Unit = mutex.withLock {
        val config = coreConfigFlow.value
        if (!config.phoneWeather) return
        if (!config.weatherPinsV2) deletePinsLocked()
        val stored = store.weather.value ?: return
        val units = weatherUnit(libPebble.weatherInFahrenheit().first())
        val now = clock.now().epochSeconds
        val timeZone = TimeZone.currentSystemDefault()
        val weather = stored.places.mapIndexed { index, (key, place) ->
            LocationWithData(
                // Only the record for the watch gets the coordinates. The app's own row has none.
                StoredPlace(key, place).toRow(index).copy(latitude = place.latitude, longitude = place.longitude),
                place.at(now, stored.receivedAt, stored.firstDay, timeZone)?.toWeatherResponse(units, now, timeZone),
            )
        }
        if (config.weatherPinsV2) createTimelinePins(weather)
        updateBacklightColorSchedule(weather)
        store.markMapped(stored, now)
        libPebble.updateWeatherData(weather.mapNotNull { weatherAppData(it, units) })
    }

    /** Waits for an update that is running, so none comes after it. */
    suspend fun deletePins(): Unit = mutex.withLock { deletePinsLocked() }

    private fun deletePinsLocked() {
        Day.entries.forEach {
            libPebble.delete(it.dayUuid)
            libPebble.delete(it.nightUuid)
        }
    }

""")
    replace_literal(fetcher, "        val forecast: DailyForecast?,\n    )\n",
                    "        val forecast: DailyForecast?,\n        val updatedAt: Instant?,\n    )\n")
    for index in range(3):
        replace_literal(fetcher, f"PinData(it.location, it.data?.fcstdaily7?.data?.forecasts?.getOrNull({index}))",
                        f"PinData(it.location, it.data?.fcstdaily7?.data?.forecasts?.getOrNull({index}), it.data?.updatedAt())")
    replace_literal(fetcher, "    private suspend fun updateBacklightColorSchedule(", """\
    private fun WeatherResponse.updatedAt() = Instant.fromEpochSeconds(conditions.data.observation.obs_time)

    private suspend fun updateBacklightColorSchedule(""")
    replace_literal(fetcher, "        if (primaryForecast == null) {\n", """\
        val updatedAt = primaryLocation?.updatedAt
        // The pins stand at sunrise and sunset, which a weather app may leave out.
        if (primaryForecast == null || updatedAt == null || primaryForecast.sunriseRaw.isEmpty() || primaryForecast.sunsetRaw.isEmpty()) {
""")
    replace_literal(fetcher, "                location = primaryLocation.location.name,\n",
                    "                location = primaryLocation.location.name,\n                updatedAt = updatedAt,\n")
    replace_literal(fetcher, "            location = primaryLocation.location.name,\n            other",
                    "            location = primaryLocation.location.name,\n            updatedAt = updatedAt,\n            other")
    replace_literal(fetcher, "        location: String,\n        otherLocationsString: String?,\n",
                    "        location: String,\n        updatedAt: Instant,\n        otherLocationsString: String?,\n")
    replace_literal(fetcher, "lastUpdated { clock.now() }", "lastUpdated { updatedAt }")
    replace_literal(fetcher, "lastUpdateTimeUtcSecs = clock.now().epochSeconds", "lastUpdateTimeUtcSecs = current.obs_time")
    edit(fetcher, r"^fun GeocoderResult<Place>\.usefulName\(\)(?:.*\n)*?(?=internal enum class WeatherPinKind)", "")
    replace_literal(fetcher, "    in 5..8 -> WeatherType.LightSnow\n",
                    "    5 -> WeatherType.RainAndSnow\n    in 6..8 -> WeatherType.LightSnow\n")
    replace_literal(fetcher, "import coredevices.pebble.services.PebbleWebServices\n", """\
import coredevices.pebble.weather.phone.PhoneWeatherStore
import coredevices.pebble.weather.phone.StoredPlace
import coredevices.pebble.weather.phone.at
import coredevices.pebble.weather.phone.toWeatherResponse
""")

    # The forecast starts at the day it was last put on the watch, and not at the day it was made.
    plugin = pebble + "weather/WeatherPlugin.kt"
    replace_literal(plugin, "    private val libPebble: LibPebble,\n) : NativePlugin {", """\
    private val libPebble: LibPebble,
    /** When the entries were last made from the stored weather, if that is known. */
    private val mappedAt: () -> Long? = { null },
) : NativePlugin {""")
    replace_literal(plugin, "        val start = entry.forecastDayStart()\n",
                    "        val start = entry.forecastDayStart(mappedAt() ?: entry.lastUpdateTimeUtcSecs)\n")
    replace_literal(plugin, "        val hour = ((entry.lastUpdateTimeUtcSecs - entry.forecastDayStart()) / SECONDS_PER_HOUR).toInt()\n", """\
        val now = mappedAt() ?: entry.lastUpdateTimeUtcSecs
        val hour = ((now - entry.forecastDayStart(now)) / SECONDS_PER_HOUR).toInt()
""")
    replace_literal(plugin, "internal fun WeatherAppEntry.forecastDayStart(): Long {",
                    "internal fun WeatherAppEntry.forecastDayStart(at: Long = lastUpdateTimeUtcSecs): Long {")
    replace_literal(plugin, "offsetAt(Instant.fromEpochSeconds(lastUpdateTimeUtcSecs))", "offsetAt(Instant.fromEpochSeconds(at))")
    replace_literal(plugin, "    val local = lastUpdateTimeUtcSecs + offsetSec\n", "    val local = at + offsetSec\n")

    # The settings.
    settings = pebble + "ui/WatchSettingsScreen.kt"
    remove_setting(settings, "settings_enable_weather")
    edit(settings, r"^                run \{\n                    // Any plugin but the built-in one(?:.*\n)*?                \},\n",
         "                phoneWeatherSetting(),\n")
    edit(settings, r"^    val preferredSources by .*\n", "")
    edit(settings, r"^            preferredSources,\n", "")
    replace_literal(settings, "                    show = { coreConfig.fetchWeather }\n                ),\n                basicSettingsToggleItem(\n                    title = SettingsText(Res.string.settings_weather_pins)",
                    "                ),\n                basicSettingsToggleItem(\n                    title = SettingsText(Res.string.settings_weather_pins)")
    replace_literal(settings, "show = { coreConfig.fetchWeather }", "show = { coreConfig.phoneWeather }", expect=2)
    replace_literal(settings, "weatherFetcher.fetchWeather(this)", "weatherFetcher.update()")
    replace_literal(pebble + "ui/WatchPrefsScreen.kt", "weatherFetcher.fetchWeather(this)", "weatherFetcher.update()")
    # Orb takes no weather from the location any more. It is asked for on this page only for these two.
    set_string("composeApp", "onboarding_android_location",
               "Tap %1$s so that watchapps you allow can use your location. On Android 11 and older, finding a watch needs it too",
               was="Tap %1$s to get accurate weather, sunrise/sunset and other info")
    set_string("pebble", "settings_weather_refresh", "Background sync interval", was="Weather Refresh Interval")
    set_string("pebble", "settings_weather_locations_desc", "The places Orb last received from your weather app",
               was="Configure weather locations")
    set_string("pebble", "settings_prefs_auto_sun_times_desc",
               "Use the sunrise and sunset times for your location. This needs a weather app that sends them.",
               was="Use the sunrise and sunset times for your location")
    set_string("pebble", "settings_intercept_pkjs_weather", "Answer old weather requests on the phone",
               was="Use Pebble Weather Service when apps are broken")
    set_string("pebble", "settings_intercept_pkjs_weather_desc",
               "Watchapps that ask the old OpenWeatherMap or Yahoo services about a place near one of yours get the weather "
               "Orb last received. The watchapp needs the internet and the location permission.",
               was="If old apps are using a broken weather API, attempt to use the Pebble Weather Service instead "
                   "(will only work for some apps which use OpenWeather API)")

    # Imports that nothing uses any more.
    for path, imports in {
        delegate: """com.russhwolf.settings.Settings coredevices.database.WeatherLocationDao
            coredevices.database.insertDefaultWeatherLocationOnce""",
        module: """coredevices.pebble.weather.TimeoutPlatformGeocoder dev.jordond.compass.geocoder.Geocoder
            dev.jordond.compass.geocoder.mobile.MobilePlatformGeocoder""",
        fetcher: """androidx.compose.ui.text.intl.Locale coredevices.database.WeatherLocationDao
            dev.jordond.compass.Place dev.jordond.compass.geocoder.Geocoder
            dev.jordond.compass.geocoder.GeocoderResult io.rebble.libpebblecommon.plugin.PluginCaller
            io.rebble.libpebblecommon.plugin.PluginMetadata io.rebble.libpebblecommon.plugin.PluginRegistry
            io.rebble.libpebblecommon.plugin.SourceUpdate
            io.rebble.libpebblecommon.util.GeolocationPositionResult
            io.rebble.libpebblecommon.util.SystemGeolocation kotlin.time.Duration.Companion.seconds
            kotlinx.coroutines.CoroutineScope kotlinx.coroutines.async kotlinx.coroutines.awaitAll
            kotlinx.datetime.offsetAt""",
        settings: """coredevices.pebble.weather.WeatherPlugin io.rebble.libpebblecommon.plugin.PluginMetadata
            io.rebble.libpebblecommon.plugin.PluginRegistry""",
        services: "coredevices.pebble.weather.WeatherResponse coredevices.util.WeatherUnit",
        pebble + "ui/PreviewUtil.kt": "coredevices.pebble.weather.WeatherResponse coredevices.util.WeatherUnit",
        "util/src/commonMain/kotlin/coredevices/database/WeatherLocationEntity.kt":
            """co.touchlab.kermit.Logger com.russhwolf.settings.Settings kotlinx.coroutines.GlobalScope
            kotlinx.coroutines.launch""",
    }.items():
        for name in imports.split():
            replace_literal(path, f"import {name}\n", "")

    # Start and background work.
    app = "composeApp/src/commonMain/kotlin/coredevices/coreapp/CommonAppDelegate.kt"
    replace_literal(app, "            weatherFetcher.init()\n", "            phoneWeather.start()\n")
    replace_literal(app, "weatherFetcher.fetchWeather(scope)", "weatherFetcher.update()")
    replace_literal(app, "    private val weatherFetcher: WeatherFetcher,\n",
                    "    private val weatherFetcher: WeatherFetcher,\n    private val phoneWeather: PhoneWeather,\n")
    replace_literal(app, "import coredevices.pebble.weather.WeatherFetcher\n",
                    "import coredevices.pebble.weather.WeatherFetcher\nimport coredevices.pebble.weather.phone.PhoneWeather\n")
    replace_literal("composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt",
                    "        scheduleBackgroundJob(AppContext(this), coreConfigHolder.config.value)\n", """\
        scheduleBackgroundJob(AppContext(this), coreConfigHolder.config.value)
        keepWeatherCurrent(this, coreConfigHolder.config)
""")

    # Watchapps. The weather interceptors are asked only after the checks of an ordinary request.
    library = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/"
    manager = library + "js/HttpInterceptor.kt"
    replace_literal(manager, """\
    private val interceptors: List<HttpInterceptor>,
    private val dataUsage: DataUsageRecorder,
) {
""", """\
    /** Asked before the network check, because they check their own permissions. */
    private val interceptors: List<HttpInterceptor>,
    private val dataUsage: DataUsageRecorder,
    /** Asked only through [answerAboutPlace]. */
    private val aboutPlaces: List<HttpInterceptor> = emptyList(),
    private val mayUseLocation: suspend (appUuid: Uuid) -> Boolean = { false },
) {
""")
    replace_literal(manager, "        timeline: RemoteTimelineEmulator,\n", """\
        /** The [RemoteTimelineEmulator]. */
        timeline: HttpInterceptor,
""")
    replace_literal(manager, """\
        dataUsage: DataUsageRecorder,
    ) : this(listOf(timeline) + injectedHttpInterceptors.interceptors, dataUsage)
""", """\
        dataUsage: DataUsageRecorder,
        permissions: AppPermissions,
    ) : this(
        listOf(timeline),
        dataUsage,
        injectedHttpInterceptors.interceptors,
        permissions::mayUseLocation,
    )
""")
    replace_literal(manager, """\
    suspend fun onIntercepted(url: String, method: String, body: String?, appUuid: Uuid): InterceptResponse {
        val interceptor = interceptors.firstOrNull { it.shouldIntercept(url) }
""", """\
    /**
     * An answer about one of the user's places, or null, and then the request goes its ordinary way.
     * For after the network check. The location permission comes before the places are looked at: a
     * watchapp without it must not see from the answer whether a place is there.
     */
    suspend fun answerAboutPlace(url: String, method: String, body: String?, appUuid: Uuid): InterceptResponse? {
        if (aboutPlaces.isEmpty() || !mayUseLocation(appUuid)) return null
        return aboutPlaces.firstOrNull { it.shouldIntercept(url) }?.onIntercepted(url, method, body, appUuid)
    }

    suspend fun onIntercepted(url: String, method: String, body: String?, appUuid: Uuid): InterceptResponse {
        val interceptor = interceptors.firstOrNull { it.shouldIntercept(url) }
""")
    replace_literal(manager, "import io.rebble.libpebblecommon.permissions.DataUsageRecorder\n", """\
import io.rebble.libpebblecommon.permissions.AppPermissions
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.permissions.PermissionDecision
""")
    replace_literal(manager, "import io.rebble.libpebblecommon.permissions.requestBytes\n",
                    "import io.rebble.libpebblecommon.permissions.requestBytes\nimport io.rebble.libpebblecommon.plugin.PluginPermissions\n")
    replace_literal(library + "di/LibPebbleModule.kt", "get<InjectedPKJSHttpInterceptors>(), get()) }",
                    "get<InjectedPKJSHttpInterceptors>(), get(), get()) }")
    requests = library + "js/XMLHTTPRequestManager.kt"
    replace_literal(requests, """\
                    val response = httpInterceptorManager.onIntercepted(url, method.value, data?.decodeToString(), appUuid)
                    return Outcome.Response(
                        headersJson = Json.encodeToString<Map<String, String>>(emptyMap()),
                        status = response.status,
                        statusText = if (response.status == 200) "OK" else "Error",
                        bodyJson = Json.encodeToString(response.result),
                    )
                }
""", """\
                    return httpInterceptorManager.onIntercepted(url, method.value, data?.decodeToString(), appUuid).toOutcome()
                }
""")
    replace_literal(requests, """\
                    return Outcome.Error(notAllowed = true)
                }
                val response = try {
""", """\
                    return Outcome.Error(notAllowed = true)
                }
                httpInterceptorManager.answerAboutPlace(url, method.value, data?.decodeToString(), appUuid)?.let {
                    return it.toOutcome()
                }
                val response = try {
""")
    replace_literal(requests, "private sealed interface Outcome {\n", """\
private fun InterceptResponse.toOutcome() = Outcome.Response(
    headersJson = Json.encodeToString<Map<String, String>>(emptyMap()),
    status = status,
    statusText = if (status == 200) "OK" else "Error",
    bodyJson = Json.encodeToString(result),
)

private sealed interface Outcome {
""")

    # The watch library.
    replace_literal(library + "connection/LibPebble.kt",
                    "    public fun updateWeatherData(weatherData: List<WeatherLocationData>)\n", """\
    public fun updateWeatherData(weatherData: List<WeatherLocationData>)

    /** Takes all weather off the watch, and the coordinates out of what is still stored until the watch has done so. */
    public suspend fun clearWeatherData() {
        updateWeatherData(emptyList())
    }
""")
    file = APP / manager
    file.write_text(file.read_text().rstrip("\n") + """

/** Only what the user has said already: nobody is asked, and it does not count as a use. */
internal suspend fun AppPermissions.mayUseLocation(appUuid: Uuid): Boolean =
    query(appUuid, PluginPermissions.LOCATION) == PermissionDecision.Granted
""")
    weather = library + "weather/WeatherManager.kt"
    replace_literal(weather, "        libPebbleCoroutineScope.launch {\n", """\
        // Started here, so that updates get the lock in the order in which they were called.
        libPebbleCoroutineScope.launch(start = CoroutineStart.UNDISPATCHED) { store(weatherData) }
    }

    override suspend fun clearWeatherData() {
        store(emptyList())
        weatherAppEntryDao.clearCoordinates()
    }

    private suspend fun store(weatherData: List<WeatherLocationData>) {
        updates.withLock {
""")
    replace_literal(weather, "    override val currentWeather:", "    private val updates = Mutex()\n\n    override val currentWeather:")
    replace_literal(weather, "import kotlinx.coroutines.flow.Flow\nimport kotlinx.coroutines.launch\n", """\
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
""")
    replace_literal(library + "database/dao/WeatherAppRealDao.kt",
                    '    @Query("SELECT * FROM WeatherAppEntryEntity WHERE deleted = 0")\n    fun getAllFlow()', '''\
    /** Also in rows that are only marked as deleted: they stay until the watch has been told. */
    @Query("UPDATE WeatherAppEntryEntity SET latitude = NULL, longitude = NULL")
    suspend fun clearCoordinates()

    @Query("SELECT * FROM WeatherAppEntryEntity WHERE deleted = 0")
    fun getAllFlow()''')
    blob = library + "connection/endpointmanager/blobdb/BlobDB.kt"
    replace_literal(blob, "        val database = insertDatabaseFor(db.databaseId(), params)\n        if (notificationConfigFlow.value.obfuscateContent) {",
                    "        val database = insertDatabaseFor(db.databaseId(), params)\n        if (hidesContent(db.databaseId(), notificationConfigFlow.value.obfuscateContent)) {")
    replace_literal(blob, """\
        val keyString = key.keyAsString(db.databaseId())
        if (notificationConfigFlow.value.obfuscateContent) {
            logger.d("delete:""", """\
        val keyString = key.keyAsString(db.databaseId())
        if (hidesContent(db.databaseId(), notificationConfigFlow.value.obfuscateContent)) {
            logger.d("delete:""")
    file = APP / blob
    file.write_text(file.read_text().rstrip("\n") + """

/** Weather names the user's places and where they are, so no setting puts it into the log. */
internal fun hidesContent(database: BlobDatabase, obfuscate: Boolean): Boolean =
    obfuscate || database == BlobDatabase.Weather
""")


def bound_js_bridge() -> None:
    """Check every call that watchapp scripts, plugins and settings pages can make into the app.

    docs/js-bridge.md lists the functions with their limits. The list the code works by is
    BRIDGE_CALLS (overlay, BridgeCalls.kt), and a call it does not name is refused. BridgeInventoryTest
    compares both with the code and with the hostile calls of the tests.

    Core's classes lose @JavascriptInterface: only the overlay's Guarded* classes carry it. The
    counts below are exact, so a function that Core adds stops this script and has to be looked at.
    """
    common = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"
    android = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js"
    for name, functions in (("WebViewPKJSInterface", 5), ("WebViewPrivatePKJSInterface", 23),
                            ("WebViewJSLocalStorageInterface", 6), ("WebViewGeolocationInterface", 5)):
        edit(f"{android}/{name}.kt", r"^    @JavascriptInterface\n", "", expect=functions)
        edit(f"{android}/{name}.kt", r"^import android\.webkit\.JavascriptInterface\n", "")

    # The script runner's WebView.
    runner = f"{android}/WebViewJsRunner.kt"
    replace_literal(runner, "    private val nativeEvals = Channel<String>(Channel.UNLIMITED)\n",
                    "    private val nativeEvals = ScriptQueue()\n"
                    "    private val guard = BridgeGuard(scope)\n")
    replace_literal(runner, "nativeEvals.trySend(it)", "nativeEvals.add(it)", expect=2)
    replace_literal(runner, "for (js in nativeEvals) webView?.evaluateJavascript(js, null)",
                    "nativeEvals.runAnswered { js, ran -> webView?.evaluateJavascript(js) { ran() } ?: ran() }")
    replace_literal(runner, """\
            Pair(API_NAMESPACE, publicJsInterface),
            Pair(PRIVATE_API_NAMESPACE, privateJsInterface),
            Pair("_localStorage", localStorageInterface),
            Pair("_PebbleGeo", geolocationInterface),
            Pair(JsEngine.DISPATCH_NAMESPACE, JsEngine.Dispatcher(listOf(webSockets, xhr))),
""", """\
            Pair(API_NAMESPACE, GuardedPebble(guard, publicJsInterface)),
            Pair(PRIVATE_API_NAMESPACE, GuardedPrivatePebble(guard, privateJsInterface, privateJsInterface::startupScriptHasLoaded)),
            Pair("_localStorage", GuardedLocalStorage(guard, localStorageInterface)),
            Pair("_PebbleGeo", GuardedGeolocation(guard, geolocationInterface)),
            Pair(JsEngine.DISPATCH_NAMESPACE, JsEngine.Dispatcher(listOf(webSockets, xhr).map { GuardedInterface(it, guard) })),
""")
    replace_literal(runner, "        _readyState.value = false\n        nativeEvalJob?.cancel()\n",
                    "        _readyState.value = false\n        guard.close()\n        nativeEvalJob?.cancel()\n")
    replace_literal(runner, "settings.databaseEnabled = true", "settings.databaseEnabled = false")
    replace_literal(runner, "                webView.evaluateJavascript(PKJS_FETCH_JS, null)\n",
                    "                webView.evaluateJavascript(PKJS_FETCH_JS, null)\n"
                    "                webView.evaluateJavascript(PKJS_ISOLATION_JS, null)\n")

    # The plugin engine.
    engine = f"{android}/JsEngine.android.kt"
    replace_literal(engine, "Dispatcher(interfaces), DISPATCH_NAMESPACE",
                    "Dispatcher(interfaces.map { it as? GuardedInterface ?: GuardedInterface(it, BridgeGuard()) }), DISPATCH_NAMESPACE")
    path = APP / engine
    text = path.read_text()
    start = text.index("    internal class Dispatcher(interfaces: List<JsEngineInterface>) {\n")
    end = text.index("    internal companion object {\n")
    path.write_text(text[:start] + """\
    internal class Dispatcher(interfaces: List<GuardedInterface>) {
        private val guarded = GuardedDispatch(interfaces)

        @JavascriptInterface
        fun dispatch(name: String?, method: String?, argsJson: String?): String? = guarded.dispatch(name, method, argsJson)
    }

""" + text[end:])
    edit(engine, r"^import kotlinx\.serialization\.json\.\w+\n", "", expect=6)
    replace_literal(engine, "                      return raw === null",
                    "                      if (raw === '${GuardedDispatch.REFUSED}') throw new TypeError('$name.' + m + ': the call was refused');\n"
                    "                      return raw === null")

    plugin = f"{common}/plugin/JsPlugin.kt"
    replace_literal(plugin, "import io.rebble.libpebblecommon.js.BASE64_JS\n",
                    "import io.rebble.libpebblecommon.js.BASE64_JS\n"
                    "import io.rebble.libpebblecommon.js.BridgeGuard\n"
                    "import io.rebble.libpebblecommon.js.BridgeRates\n"
                    "import io.rebble.libpebblecommon.js.GuardedInterface\n"
                    "import io.rebble.libpebblecommon.js.ScriptQueue\n"
                    "import io.rebble.libpebblecommon.js.forScripts\n"
                    "import io.rebble.libpebblecommon.js.isFullOfJobs\n")
    replace_literal(plugin, "import kotlinx.coroutines.cancelAndJoin\n",
                    "import kotlinx.coroutines.cancel\nimport kotlinx.coroutines.cancelAndJoin\n")
    replace_literal(plugin, "    private val sessionLock = Mutex()\n", """\
    /** Of the plugin, not of a session: a session lasts for one request. */
    private val rates = BridgeRates()

    /** Pins and notifications: a session that asked for them can be over before they are written. */
    private val writes = scope.forScripts(name)

    private fun write(block: suspend CoroutineScope.() -> Unit) {
        if (!isFullOfJobs(writes)) writes.launch(block = block)
    }

    private val sessionLock = Mutex()
""")
    replace_literal(plugin, "        val evals = Channel<String>(Channel.UNLIMITED)\n",
                    "        val evals = ScriptQueue()\n"
                    "        // What this session starts ends with it, and a failure in it ends nothing else.\n"
                    "        val scope = scope.forScripts(name)\n"
                    "        val guard = BridgeGuard(scope, rates)\n")
    replace_literal(plugin, "evals.trySend(js)", "evals.add(js)", expect=8)
    replace_literal(plugin, "            sourcesBridge, permissionsBridge,\n        )\n        val engine",
                    "            sourcesBridge, permissionsBridge,\n        ).map { GuardedInterface(it, guard) }\n        val engine")
    replace_literal(plugin, "scope.launch { for (js in evals) engine.eval(js) },\n",
                    "scope.launch { evals.run { engine.eval(it) } }, guard, scope,\n")
    replace_literal(plugin, """\
        private val evals: Channel<String>,
        private val pump: Job,
""", """\
        private val evals: ScriptQueue,
        private val pump: Job,
        private val guard: BridgeGuard,
        private val scope: CoroutineScope,
""")
    replace_literal(plugin, "            evals.close()\n", "            guard.close()\n            evals.close()\n")
    replace_literal(plugin, "            pump.cancelAndJoin()\n            engine.stop()\n",
                    "            pump.cancelAndJoin()\n            scope.cancel()\n            engine.stop()\n")
    replace_literal(plugin, "                session.start()\n                awaitReply",
                    "                // A script that never comes to its end would keep every later request waiting.\n"
                    "                withTimeoutOrNull(REQUEST_TIMEOUT) { session.start() } ?: return@withLock null\n"
                    "                awaitReply")
    replace_literal(plugin, "            session.start()\n            runningApps.started(pluginUuid)\n",
                    "            withTimeoutOrNull(REQUEST_TIMEOUT) { session.start() } ?: error(\"the script did not come to its end\")\n"
                    "            runningApps.started(pluginUuid)\n")
    for call in ("timeline.showNotification", "if (timeline.mayAddPins", "timeline.deletePin"):
        replace_literal(plugin, f"scope.launch {{ {call}", f"write {{ {call}")
    replace_literal(plugin, "import kotlinx.coroutines.channels.Channel\n", "")

    promises = f"{common}/plugin/PromiseJsBridge.kt"
    replace_literal(promises, "import io.rebble.libpebblecommon.js.JsEngineInterface\n",
                    "import io.rebble.libpebblecommon.js.BridgeLimits\n"
                    "import io.rebble.libpebblecommon.js.ByteBudget\n"
                    "import io.rebble.libpebblecommon.js.JsEngineInterface\n")
    replace_literal(promises, "import kotlinx.coroutines.launch\n",
                    "import kotlinx.coroutines.launch\n"
                    "import kotlinx.coroutines.sync.Semaphore\n"
                    "import kotlinx.coroutines.sync.withPermit\n")
    replace_literal(promises, "    protected abstract suspend fun handle(", """\
    private val carried = ByteBudget(BridgeLimits.PROMISE_CHARS)
    private val atOnce = Semaphore(BridgeLimits.PROMISES_AT_ONCE)

    private fun failure(id: Int, code: String, message: String) {
        val payload = buildJsonObject {
            put("error", buildJsonObject {
                put("code", code)
                put("message", message)
            })
        }
        eval("globalThis.$replyFunction($id,$payload)")
    }

    protected abstract suspend fun handle(""")
    replace_literal(promises, "        bridgeScope.launch {\n            val response = try {\n"
                    "                buildJsonObject { put(\"result\", handle(parse(requestJson))) }\n"
                    "            } catch (error: Exception) {\n", """\
        if (bridgeJob.children.take(BridgeLimits.PROMISES).count() >= BridgeLimits.PROMISES || !carried.take(requestJson.length.toLong())) {
            failure(id, PluginErrors.RATE_LIMITED, "too many calls at once")
            return null
        }
        bridgeScope.launch {
            val response = try {
                buildJsonObject { put("result", atOnce.withPermit { handle(parse(requestJson)) }) }
            } catch (error: Throwable) {
""")
    replace_literal(promises, "            eval(\"globalThis.$replyFunction($id,$response)\")\n        }\n", """\
            val answer = "globalThis.$replyFunction($id,$response)"
            if (answer.length > BridgeLimits.ANSWER_CHARS) failure(id, PluginErrors.INVALID_ARGS, "the answer is too long") else eval(answer)
        }.invokeOnCompletion { carried.give(requestJson.length.toLong()) }
""")
    replace_literal(promises, "errorCode(error: Exception)", "errorCode(error: Throwable)")

    replace_literal(f"{common}/storage/SecureStorage.kt", "    suspend fun remove(key: String)\n",
                    "    suspend fun remove(key: String)\n\n    /** How many values there are. */\n    suspend fun count(): Int = 0\n")
    replace_literal("libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/storage/KeystoreSecureStorage.kt",
                    "    override suspend fun destroy()",
                    "    override suspend fun count(): Int = withContext(Dispatchers.IO) { prefs.all.size }\n\n"
                    "    override suspend fun destroy()")
    replace_literal(f"{common}/plugin/PluginSecureStorageJsBridge.kt", "                storage.set(key, value)\n", """\
                require(key.length <= BridgeLimits.NAME && value.length <= BridgeLimits.SMALL) { "the key or the value is too long" }
                require(storage.get(key) != null || storage.count() < BridgeLimits.SECRETS) { "secure storage is full" }
                storage.set(key, value)
""")
    replace_literal(f"{common}/plugin/PluginSecureStorageJsBridge.kt", "import io.rebble.libpebblecommon.storage.SecureStorage\n",
                    "import io.rebble.libpebblecommon.js.BridgeLimits\nimport io.rebble.libpebblecommon.storage.SecureStorage\n")

    files = f"{common}/plugin/files/PluginFileSystemJsBridge.kt"
    replace_literal(files, "import io.rebble.libpebblecommon.plugin.PluginErrors\n",
                    "import io.rebble.libpebblecommon.js.BridgeLimits\nimport io.rebble.libpebblecommon.plugin.PluginErrors\n")
    replace_literal(files, "    private suspend fun entryOperation(", """\
    private fun tooBig() = IllegalArgumentException("more than ${BridgeLimits.FILE_BYTES} bytes, or too much at once")

    /** One file at a time in memory. */
    private val reading = Mutex()

    private suspend fun readWithin(scope: String, path: List<String>): ByteArray {
        if ((fileSystem.stat(scope, path)?.size ?: 0) > BridgeLimits.FILE_BYTES) throw tooBig()
        return fileSystem.read(scope, path)
    }

    private suspend fun entryOperation(""")
    replace_literal(files, "            \"read\" -> {\n                val bytes = fileSystem.read(scope, path)\n",
                    "            \"read\" -> reading.withLock {\n                val bytes = readWithin(scope, path)\n")
    replace_literal(files, """\
                val stream = WritableStream(handle, path)
                if (request.flag("keepExistingData")) stream.buffer.write(fileSystem.read(scope, path))
                JsonPrimitive(streamsLock.withLock { (nextStream++).also { streams[it] = stream } })
""", """\
                val stream = WritableStream(handle, path)
                val existing = if (request.flag("keepExistingData")) reading.withLock { readWithin(scope, path) } else ByteArray(0)
                JsonPrimitive(streamsLock.withLock {
                    if (streams.size >= BridgeLimits.OPEN_FILE_STREAMS) throw tooBig()
                    makeRoom(stream, existing.size.toLong())
                    stream.buffer.write(existing)
                    (nextStream++).also { streams[it] = stream }
                })
""")
    replace_literal(files, "    private var nextStream = 1\n", """\
    private var nextStream = 1

    /** Before [stream] comes to hold [size] bytes. All streams are kept in memory until they are closed. */
    private fun makeRoom(stream: WritableStream, size: Long) {
        val others = streams.values.sumOf { if (it === stream) 0L else it.buffer.size }
        if (size > BridgeLimits.FILE_BYTES || others + size > BridgeLimits.FILE_STREAM_BYTES_IN_ALL) throw tooBig()
    }

    private suspend fun append(stream: WritableStream, bytes: ByteArray) = streamsLock.withLock {
        makeRoom(stream, stream.buffer.size + bytes.size)
        stream.buffer.write(bytes)
    }
""")
    replace_literal(files, "text != null -> stream.buffer.write(text.encodeToByteArray())",
                    "text != null -> append(stream, if (text.length > BridgeLimits.FILE_BYTES) throw tooBig() else text.encodeToByteArray())")
    replace_literal(files, "data != null -> stream.buffer.write(decodeBase64(data))", "data != null -> append(stream, decodeBase64(data))")
    replace_literal(files, "                    stream.truncate(size)\n", """\
                    streamsLock.withLock {
                        makeRoom(stream, size)
                        stream.truncate(size)
                    }
""")
    replace_literal(files, "    private fun decodeBase64(data: String): ByteArray = try {\n        Base64.decode(data)\n",
                    "    private fun decodeBase64(data: String): ByteArray = try {\n"
                    "        if (data.length > BridgeLimits.FILE_BYTES / 3 * 4 + 4) throw tooBig()\n"
                    "        Base64.decode(data)\n")

    # The size asked for above is 0 where the app that offers the file does not give one.
    replace_literal("libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/plugin/files/PluginFileSystem.android.kt",
                    "use { it.readBytes() }", "use { it.readAtMost() }")

    # Functions both engines share.
    storage = f"{common}/js/JSLocalStorageInterface.kt"
    replace_literal(storage, """\
    open fun setItem(key: Any?, value: Any?) {
        settings.putString(key?.toString() ?: "null", value?.toString() ?: "null")
        setLength(settings.keys.size)
    }
""", """\
    /** False if there is no room for it. */
    open fun setItem(key: Any?, value: Any?): Boolean {
        val name = key?.toString() ?: "null"
        val text = value?.toString() ?: "null"
        if (!hasRoomFor(settings, name, text)) return false
        settings.putString(name, text)
        setLength(settings.keys.size)
        return true
    }

    /** Everything at once; asking key by key goes through the whole store for each one. */
    fun snapshot(): Map<String, String> =
        settings.keys.mapNotNull { key -> settings.getStringOrNull(key)?.let { key to it } }.toMap()
""")
    replace_literal(f"{android}/WebViewJSLocalStorageInterface.kt", """\
    public fun setItem(key: String?, value: String?) {
        iface.setItem(key, value)
    }
""", """\
    public fun setItem(key: String?, value: String?): Boolean = iface.setItem(key, value)

    /** Not for scripts. */
    public fun snapshot(): Map<String, String> = iface.snapshot()
""")
    # `=== false`: the settings page's own storage answers undefined.
    replace_literal(f"{android}/WebViewJSLocalStorageInterface.kt",
                    "setItem: function(key, value) { native.setItem(String(key), String(value)); },",
                    "setItem: function(key, value) {\n"
                    "                        if (native.setItem(String(key), String(value)) === false) {\n"
                    "                            throw new DOMException('localStorage is full', 'QuotaExceededError');\n"
                    "                        }\n"
                    "                    },")
    replace_literal(f"{common}/js/JsEngineLocalStorage.kt",
                    '"setItem" -> { setItem(args.getOrNull(0), args.getOrNull(1)); null }',
                    '"setItem" -> setItem(args.getOrNull(0), args.getOrNull(1))')
    replace_literal(f"{common}/js/JsEngineLocalStorage.kt",
                    "setItem: function (key, value) { native.setItem(String(key), String(value)); },",
                    "setItem: function (key, value) {\n"
                    "              if (!native.setItem(String(key), String(value))) {\n"
                    "                var full = new Error('localStorage is full');\n"
                    "                full.name = 'QuotaExceededError';\n"
                    "                throw full;\n"
                    "              }\n"
                    "            },")

    location = f"{common}/js/GeolocationInterface.kt"
    replace_literal(location, "interval.coerceAtLeast(200.0).milliseconds",
                    "(if (interval.isNaN()) 500.0 else interval).coerceIn(200.0, 86_400_000.0).milliseconds")
    replace_literal(location, "    private val watchLock = SynchronizedObject()\n",
                    "    private val watchLock = SynchronizedObject()\n    private val positionRequests = atomic(0)\n")
    replace_literal(location, "import kotlinx.atomicfu.locks.SynchronizedObject\n",
                    "import kotlinx.atomicfu.atomic\nimport kotlinx.atomicfu.locks.SynchronizedObject\n")
    replace_literal(location, "        val highAccuracyBool = highAccuracy > 0\n        scope.launch {\n"
                    "            if (!geolocationPermissionGranted()) {\n", """\
        val highAccuracyBool = highAccuracy > 0
        if (positionRequests.incrementAndGet() > BridgeLimits.POSITION_REQUESTS) {
            positionRequests.decrementAndGet()
            scope.launch { triggerPositionResultGet(id.toInt(), GeolocationPositionResult.Error("Too many requests at once")) }
            return id.toInt()
        }
        scope.launch {
            if (!geolocationPermissionGranted()) {
""")
    replace_literal(location, "systemGeolocation.getCurrentPosition(maxAge, timeout, highAccuracyBool))\n        }\n",
                    "systemGeolocation.getCurrentPosition(maxAge, timeout, highAccuracyBool))\n"
                    "        }.invokeOnCompletion { positionRequests.decrementAndGet() }\n")

    xhr = f"{common}/js/XMLHTTPRequestManager.kt"
    replace_literal(xhr, """\
        val id = ++lastInstance
        instances[id] = XHRInstance(id)
        id
    }
""", """\
        // Kept from open() on, not from here: a script can make objects without end.
        ++lastInstance
    }
""")
    replace_literal(xhr, "                args[4].toString(),\n                args[5].toString()\n",
                    "                args.getOrNull(4)?.toString().orEmpty(),\n                args.getOrNull(5)?.toString().orEmpty()\n")
    replace_literal(xhr, "        val instance = synchronized(lock) { instances.getOrPut(instanceId.toInt()) { XHRInstance(instanceId.toInt()) } }\n", """\
        val instance = synchronized(lock) {
            check(!closed) { "The session is over" }
            val number = instanceId.toInt()
            // Opened and never sent, the oldest first.
            fun makeWay() = instances.entries.firstOrNull { it.key != number && it.value.requestJob == null }?.also { it.value.forget() } != null
            if (number !in instances && instances.size >= BridgeLimits.OPEN_REQUESTS) check(makeWay()) { "Too many requests" }
            instances.getOrPut(number) { XHRInstance(number) }.also {
                it.letGo()
                while (!it.hold(url.length + user.length + password.length)) if (!makeWay()) {
                    it.forget()
                    error("The requests hold too much")
                }
            }
        }
""")
    replace_literal(xhr, "        return instance(instanceId)?.send(bytes, responseTypeNullable)\n", "")
    replace_literal(xhr, "        val responseTypeNullable = responseType.ifEmpty { null }\n", """\
        val responseTypeNullable = responseType.ifEmpty { null }
        val instance = instance(instanceId)
        // One object can be sent again while its last request runs, so the requests are counted and not the objects.
        val size = (data?.toString()?.length ?: 0) + (instance?.holds ?: 0L)
        val mayRun = running.incrementAndGet() <= BridgeLimits.RUNNING_REQUESTS
        // The script hears of it either way, as of a request that failed.
        if (instance == null || !mayRun || !held.take(size)) {
            running.decrementAndGet()
            return (instance ?: XHRInstance(instanceId.toInt())).fail()
        }
        val before = instance.requestJob
        fun ended() {
            running.decrementAndGet()
            held.give(size)
        }
        try {
            return instance.send(asBytes(data, binary), responseTypeNullable)
        } finally {
            // A synchronous request is over, and so is one that could not be started.
            val job = instance.requestJob?.takeIf { it !== before }
            if (job == null) ended() else job.invokeOnCompletion { ended() }
        }
    }

    private fun asBytes(data: Any?, binary: Boolean): ByteArray? {
""")
    replace_literal(xhr, "        val bytes = when (data) {\n", "        return when (data) {\n")
    replace_literal(xhr, "    private val instances = mutableMapOf<Int, XHRInstance>()\n",
                    "    private val instances = mutableMapOf<Int, XHRInstance>()\n"
                    "    private var closed = false\n"
                    "    private val running = atomic(0)\n"
                    "    /** Addresses, headers and bodies of the requests that are open or running, in characters. */\n"
                    "    private val held = ByteBudget(BridgeLimits.REQUEST_CHARS_IN_ALL)\n"
                    "    private val reading = ByteBudget(BridgeLimits.RESPONSE_BYTES_IN_ALL)\n")
    replace_literal(xhr, "        fun setRequestHeader(header: String, value: Any) {\n",
                    "        fun setRequestHeader(header: String, value: Any) {\n"
                    "            check(header in headers || headers.size < BridgeLimits.REQUEST_HEADERS) { \"Too many headers\" }\n"
                    "            val old = headers[header]?.let { header.length + it.toString().length } ?: 0\n"
                    "            check(hold(header.length + value.toString().length - old)) { \"The requests hold too much\" }\n")
    replace_literal(xhr, "        /** For a synchronous request, the outcome", """\
        var holds = 0L
            private set

        /** False if there is no room for [more] characters. */
        fun hold(more: Int): Boolean = synchronized(lock) { held.take(more.toLong()).also { if (it) holds += more } }

        fun letGo() = synchronized(lock) {
            held.give(holds)
            holds = 0
        }

        /** Not sent at all. */
        fun fail(): String? {
            val outcome = Outcome.Error(notAllowed = false)
            if (async) {
                deliver(outcome)
                return null
            }
            settled.value = true
            forget()
            return outcome.toSyncResult()
        }

        /** For a synchronous request, the outcome""")
    replace_literal(xhr, "            val wireBytes = WireBytes()\n",
                    "            val wireBytes = WireBytes()\n            val allotment = Allotment(reading)\n")
    replace_literal(xhr, "noRedirectClient.requestCheckingRedirects(url, method, headers, ::checkAccess) {\n",
                    "noRedirectClient.executeCheckingRedirects(url, method, headers, ::checkAccess, read = { it.receive(allotment) }) {\n")
    replace_literal(xhr, "val raw = response.bodyAsBytes()", "val raw = response.body.getOrThrow()")
    replace_literal(xhr, "gunzip(raw) else raw", "gunzipWithin(allotment, raw) else raw")
    replace_literal(xhr, "(response.charset() ?: Charsets.UTF_8)", "(response.charset ?: Charsets.UTF_8)")
    replace_literal(xhr, "                return Outcome.Response(responseHeaders, response.status.value, response.status.description, body)\n",
                    "                if (responseHeaders.length + body.length > BridgeLimits.ANSWER_CHARS) return Outcome.Error(notAllowed = false)\n"
                    "                return Outcome.Response(responseHeaders, response.status.value, response.status.description, body)\n")
    replace_literal(xhr, "suspend fun executeAndForgetSize(): Outcome = try { execute() } finally { wireBytes.take() }\n", """\
suspend fun executeAndForgetSize(): Outcome = try {
                execute()
            } catch (e: Throwable) {
                // Only the request's own end is one. A connection can break off with the same exception.
                currentCoroutineContext().ensureActive()
                logger.w { "A request failed with ${e::class.simpleName}" }
                Outcome.Error(notAllowed = false)
            } finally {
                wireBytes.take()
                allotment.giveBack()
            }
""")
    replace_literal(xhr, "runBlocking(Dispatchers.IO) { executeAndForgetSize() }", """\
runBlocking(Dispatchers.IO) {
                    withTimeoutOrNull(syncTimeout) { executeAndForgetSize() } ?: Outcome.Timeout
                }""")
    replace_literal(xhr, "synchronized(lock) { instances.values.toList().also { instances.clear() } }",
                    "synchronized(lock) {\n            closed = true\n            instances.values.toList().also { instances.clear() }\n        }")
    replace_literal(xhr, "        if (instances[id] === this) instances.remove(id)\n",
                    "        if (instances[id] === this) instances.remove(id)\n        letGo()\n")
    replace_literal(xhr, "private fun gunzip(bytes: ByteArray): ByteArray = GzipSource(Buffer().write(bytes)).buffer().readByteArray()\n\n", "")
    replace_literal(xhr, """\
    block: HttpRequestBuilder.() -> Unit,
): HttpResponse {
""", """\
    block: HttpRequestBuilder.() -> Unit,
): HttpResponse = executeCheckingRedirects(url, method, headers, checkAccess, { it }, block)

/** As above. [read] gets the last response while it still comes in; nothing reads the ones before. */
internal suspend fun <T : Any> HttpClient.executeCheckingRedirects(
    url: String,
    method: HttpMethod,
    headers: Map<String, Any>,
    checkAccess: suspend (url: String, headers: Map<String, Any>) -> PluginNetworkVerdict,
    read: suspend (HttpResponse) -> T,
    block: HttpRequestBuilder.() -> Unit,
): T {
""")
    replace_literal(xhr, "        val response = request {\n            block()\n", """\
        var next: Url? = null
        val answer = prepareRequest {
            block()
""")
    replace_literal(xhr, """\
        }
        val location = response.headers[HttpHeaders.Location]
        if (response.status.value !in REDIRECT_STATUSES || location == null ||
            (method != HttpMethod.Get && method != HttpMethod.Head) || redirects++ >= MAX_REDIRECTS
        ) return response
        val next = URLBuilder(target).apply {
            parameters.clear()
            fragment = ""
            takeFrom(location)
        }.build()
        if (target.protocol.isSecure() && !next.protocol.isSecure()) return response
        val verdict = checkAccess(next.toString(), headers)
        if (verdict is PluginNetworkVerdict.Denied) throw RedirectDeniedException(verdict.reason)
        target = next
""", """\
        }.execute { response ->
            next = redirectTarget(target, method, response)?.takeIf { redirects++ < MAX_REDIRECTS }
            if (next == null) read(response) else null
        }
        if (answer != null) return answer
        val following = next!!
        val verdict = checkAccess(following.toString(), headers)
        if (verdict is PluginNetworkVerdict.Denied) throw RedirectDeniedException(verdict.reason)
        target = following
""")
    replace_literal(xhr, "/** Internally  */\n", """\
/** Where [response] sends the request on to; null if it is the answer itself. */
private fun redirectTarget(from: Url, method: HttpMethod, response: HttpResponse): Url? {
    val location = response.headers[HttpHeaders.Location]
    if (response.status.value !in REDIRECT_STATUSES || location == null ||
        (method != HttpMethod.Get && method != HttpMethod.Head)
    ) return null
    val next = URLBuilder(from).apply {
        parameters.clear()
        fragment = ""
        takeFrom(location)
    }.build()
    return next.takeUnless { from.protocol.isSecure() && !it.protocol.isSecure() }
}

/** Internally  */
""")
    replace_literal(xhr, '    private val jsTarget: String = "XMLHttpRequest",\n',
                    '    private val jsTarget: String = "XMLHttpRequest",\n'
                    "    private val syncTimeout: kotlin.time.Duration = BridgeLimits.SYNC_REQUEST_SECONDS.seconds,\n")
    replace_literal(xhr, "import io.ktor.client.request.request\n", "import io.ktor.client.request.prepareRequest\n")
    replace_literal(xhr, "import io.ktor.client.statement.bodyAsBytes\n", "")
    replace_literal(xhr, "import io.ktor.http.charset\n", "")
    replace_literal(xhr, "import okio.Buffer\nimport okio.GzipSource\nimport okio.buffer\n", "")
    replace_literal(xhr, "import kotlinx.coroutines.runBlocking\n",
                    "import kotlinx.coroutines.currentCoroutineContext\nimport kotlinx.coroutines.ensureActive\n"
                    "import kotlinx.coroutines.runBlocking\nimport kotlinx.coroutines.withTimeoutOrNull\n")
    replace_literal(xhr, "import kotlin.uuid.Uuid\n", "import kotlin.time.Duration.Companion.seconds\nimport kotlin.uuid.Uuid\n")

    sockets = f"{common}/js/WebSocketManager.kt"
    replace_literal(sockets, "            check(instances.size < 16) { \"Too many sockets\" }\n",
                    "            check(!closed) { \"The session is over\" }\n"
                    "            check(instances.size < 16) { \"Too many sockets\" }\n")
    replace_literal(sockets, "    private val instances = mutableMapOf<Int, Instance>()\n",
                    "    private val instances = mutableMapOf<Int, Instance>()\n    private var closed = false\n")
    replace_literal(sockets, "synchronized(lock) { instances.values.toList().also { instances.clear() } }",
                    "synchronized(lock) {\n            closed = true\n            instances.values.toList().also { instances.clear() }\n        }")
    replace_literal(sockets, "Frame.Close(CloseReason(code.toShort(), reason))",
                    "Frame.Close(CloseReason(closeCode(code).toShort(), cutToBytes(reason)))")
    replace_literal(sockets, "        private val overflow = atomic(false)\n",
                    "        private val overflow = atomic(false)\n"
                    "        private var queuedBytes = 0L\n"
                    "        private var ran = false\n"
                    "        private var over = false\n")
    replace_literal(sockets, "                            ws.send(frame)\n",
                    "                            ws.send(frame)\n"
                    "                            sent(frame.data.size)\n")
    replace_literal(sockets, "            if (outgoing.trySend(frame).isFailure && overflow.compareAndSet(false, true)) {\n",
                    "            if ((!queue(frame.data.size) || outgoing.trySend(frame).isFailure) && overflow.compareAndSet(false, true)) {\n")
    replace_literal(sockets, "            } catch (e: Exception) {\n                logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.FAILED, url) }\n",
                    "            } catch (e: Throwable) {\n                logger.w { pkjsNetworkLog(PkjsNetworkLogCategory.FAILED, url) }\n")

    replace_literal(sockets, "    private val lock = SynchronizedObject()\n",
                    "    private val lock = SynchronizedObject()\n"
                    "    private val queuedInAll = ByteBudget(BridgeLimits.SOCKET_QUEUED_BYTES_IN_ALL)\n")
    replace_literal(sockets, "        private suspend fun run() {\n", """\
        private fun queue(bytes: Int): Boolean = synchronized(lock) {
            if (over || queuedBytes + bytes > BridgeLimits.SOCKET_QUEUED_BYTES || !queuedInAll.take(bytes.toLong())) return@synchronized false
            queuedBytes += bytes
            true
        }

        private fun sent(bytes: Int) = synchronized(lock) {
            if (!over) {
                queuedBytes -= bytes
                queuedInAll.give(bytes.toLong())
            }
        }

        /** Also of a socket that was closed before run() began. */
        private fun end() {
            val neverRan = synchronized(lock) {
                over = true
                queuedInAll.give(queuedBytes)
                queuedBytes = 0
                if (instances[id] === this) instances.remove(id)
                !ran
            }
            if (neverRan) eval("$js._onClose($ABNORMAL_CLOSURE, '', false)")
        }

        private suspend fun run() {
            synchronized(lock) { ran = true }
""")
    replace_literal(sockets, """\
                    try { connection.join() } finally { revocation.cancel() }
                }
            }
""", """\
                    try { connection.join() } finally { revocation.cancel() }
                }
            }.also { it.invokeOnCompletion { end() } }
""")

    # What a watchapp's script can start in the app.
    # With a plain Job, one job that failed ended all others, and the script was never answered again.
    replace_literal(f"{common}/js/PKJSApp.kt", "connectionScope + Job() + ", "connectionScope + SupervisorJob() + ")
    replace_literal(f"{common}/js/PKJSApp.kt", "import kotlinx.coroutines.Job\n", "import kotlinx.coroutines.Job\nimport kotlinx.coroutines.SupervisorJob\n")
    private = f"{common}/js/PrivatePKJSInterface.kt"
    replace_literal(private, """\
        val request = AppMessageRequest(jsonAppMessage)
        val job = scope.launch(Dispatchers.IO) {
            val result = request.state.filterIsInstance<AppMessageRequest.State.Sent>().first().result
""", """\
        if (waitingAppMessages.incrementAndGet() > BridgeLimits.WAITING_APP_MESSAGES) {
            waitingAppMessages.decrementAndGet()
            logger.w { "Too many AppMessages at once" }
            scope.launch { sendAppMessageNack(-1) }
            return -1
        }
        val request = AppMessageRequest(jsonAppMessage)
        // The id the script was given, for a message that turns out to be wrong only after that.
        val given = CompletableDeferred<Int>()
        val job = scope.launch(Dispatchers.IO) {
            val end = request.state.first { it is AppMessageRequest.State.Sent || it is AppMessageRequest.State.DataError }
            if (end !is AppMessageRequest.State.Sent) {
                sendAppMessageNack(given.await())
                return@launch
            }
            val result = end.result
""")
    replace_literal(private, "        try {\n            if (!outgoingAppMessages.tryEmit(request)) {\n",
                    "        job.invokeOnCompletion { waitingAppMessages.decrementAndGet() }\n"
                    "        try {\n            if (!outgoingAppMessages.tryEmit(request)) {\n")
    replace_literal(private, "                    transactionId.transactionId.toInt()\n",
                    "                    transactionId.transactionId.toInt().also { given.complete(it) }\n")
    replace_literal(private, """\
        scope.launch {
            val result = httpInterceptorManager.onIntercepted(url, method, body, uuid)
            jsRunner.signalInterceptResponse(callbackId, result)
        }
""", """\
        val size = callbackId.length + url.length + (body?.length ?: 0).toLong()
        if (!intercepted.take(size)) {
            scope.launch { jsRunner.signalInterceptResponse(callbackId, InterceptResponse.ERROR) }
            return
        }
        scope.launch {
            val result = try {
                httpInterceptorManager.onIntercepted(url, method, body, uuid)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                logger.w { "An intercepted request failed with ${e::class.simpleName}" }
                InterceptResponse.ERROR
            }
            jsRunner.signalInterceptResponse(callbackId, result)
        }.invokeOnCompletion { intercepted.give(size) }
""")
    replace_literal(private, "    private val sourceDispatcher = ",
                    "    private val intercepted = ByteBudget(BridgeLimits.INTERCEPTED_CHARS)\n"
                    "    private val waitingAppMessages = atomic(0)\n    private val sourceDispatcher = ")
    replace_literal(private, "import kotlinx.coroutines.CoroutineScope\n",
                    "import kotlinx.atomicfu.atomic\nimport kotlinx.coroutines.CancellationException\nimport kotlinx.coroutines.CompletableDeferred\nimport kotlinx.coroutines.CoroutineScope\n")
    replace_literal(private, "import kotlinx.coroutines.flow.filterIsInstance\n", "")

    pkjs = f"{common}/js/PKJSApp.kt"
    replace_literal(pkjs, 'logger.d { "Sending app message: ${request.data}" }', 'logger.d { "Sending app message (${request.data.length} characters)" }')
    # Anything else ended the flow, and with it every later message of the app.
    replace_literal(pkjs, '            } catch (e: IllegalArgumentException) {\n                logger.e(e) { "Invalid app message data" }\n',
                    '            } catch (e: Exception) {\n                logger.e { "Invalid app message data (${e::class.simpleName})" }\n')
    replace_literal(pkjs, """\
        if (!jsRunner.mayOpen(received)) return null
        val state = externalConfig.begin()
        return io.ktor.http.URLBuilder(received).apply {
""", """\
        // The script made this address up. One that can't be read must not end the app.
        val address = try {
            if (!jsRunner.mayOpen(received)) return null
            io.ktor.http.URLBuilder(received)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logger.e { "The configuration URL can't be read" }
            return null
        }
        val state = externalConfig.begin()
        return address.apply {
""")
    replace_literal(f"{common}/js/JsRunner.kt", '        if (scheme != "http" && scheme != "https") return true\n',
                    '        if (scheme != "http" && scheme != "https") return scheme == "data"\n')

    timeline = f"{common}/js/RemoteTimelineEmulator.kt"
    replace_literal(timeline, "    override val servedLocally: Boolean = true\n",
                    "    override val servedLocally: Boolean = true\n    private val rates = AppRates()\n")
    replace_literal(timeline, "PluginPermissions.SHOW_NOTIFICATIONS) == PermissionDecision.Granted\n",
                    "PluginPermissions.SHOW_NOTIFICATIONS) == PermissionDecision.Granted &&\n"
                    "            rates.take(appUuid, BridgeRate.Notifications)\n")
    replace_literal(timeline, "        if (method == \"PUT\" || method == \"POST\") {\n", """\
        // Here the call's own allowance does not count: any request to the address gets this far.
        if (!rates.take(appUuid, BridgeRate.Pins)) return InterceptResponse(result = "", status = 429)
        if (method == "PUT" || method == "POST") {
""")
    replace_literal(timeline, "//        logger.v { \"insertPin: pinJson=$pinJson\" }\n", """\
        // It also comes as the body of a request to the timeline's web address.
        if (pinJson.length > BridgeLimits.SMALL || !jsonWithinDepth(pinJson)) {
            logger.w { "Refused a pin that is too big" }
            return
        }
""")
    replace_literal(timeline, "        val existingPin = timelinePinRealDao.getPinsForWatchapp(appUuid).find { it.backingId == pin.id }\n", """\
        val pins = timelinePinRealDao.getPinsForWatchapp(appUuid)
        val existingPin = pins.find { it.backingId == pin.id }
""")
    replace_literal(timeline, '        logger.v { "inserting pin ${timelinePin.itemId} (${pin.id})" }\n', """\
        logger.v { "inserting pin ${timelinePin.itemId} (${pin.id})" }
        // An app keeps its newest ones; the watch shows a few days only.
        if (existingPin == null && pins.size >= BridgeLimits.PINS_PER_APP) {
            pins.sortedBy { it.content.timestamp.instant }.take(pins.size - BridgeLimits.PINS_PER_APP + 1)
                .forEach { timelinePinRealDao.markForDeletionWithReminders(it.itemId, timelineReminderRealDao) }
        }
""")
    replace_literal(timeline, "        pin.reminders?.forEach { reminder ->\n", "        pin.reminders?.take(BridgeLimits.REMINDERS_PER_PIN)?.forEach { reminder ->\n")

    # A script asks for hosts by name, and each one asked for becomes a row.
    replace_literal(f"{common}/permissions/AppPermissions.kt",
                    "        if (row == null) {\n            val declaredBy = rows.associateBy",
                    "        if (row == null) {\n"
                    "            if (rows.size >= io.rebble.libpebblecommon.js.BridgeLimits.PERMISSION_ROWS) return\n"
                    "            val declaredBy = rows.associateBy")

    subscriptions = f"{common}/plugin/SourceDispatcher.kt"
    replace_literal(subscriptions, "        val request = try {\n", """\
        subscriptions.entries.removeAll { !it.value.isActive }
        if (subscriptions.size >= io.rebble.libpebblecommon.js.BridgeLimits.SUBSCRIPTIONS) {
            scope.launch { emitError(subscriptionId, PluginErrors.RATE_LIMITED, "too many subscriptions") }
            return
        }
        val request = try {
""")
    actions = f"{common}/plugin/ActionDispatcher.kt"
    replace_literal(actions, "        val request = try {\n", """\
        val size = requestJson.length.toLong()
        if (!carried.take(size)) {
            scope.launch { respond(callId, ActionResult.error(PluginErrors.RATE_LIMITED, "too many actions at once")) }
            return
        }
        val request = try {
""")
    replace_literal(actions, '            logger.w(e) { "invokeAction: malformed request" }\n',
                    '            carried.give(size)\n            logger.w { "invokeAction: malformed request" }\n')
    replace_literal(actions, "            respond(callId, run(request))\n        }\n",
                    "            respond(callId, run(request))\n        }.invokeOnCompletion { carried.give(size) }\n")
    replace_literal(actions, '    private val logger = Logger.withTag("ActionDispatcher")\n',
                    '    private val logger = Logger.withTag("ActionDispatcher")\n\n'
                    "    /** Requests that wait for a plugin or for the user. */\n"
                    "    private val carried = io.rebble.libpebblecommon.js.ByteBudget(io.rebble.libpebblecommon.js.BridgeLimits.ACTION_CHARS)\n")
    for dispatcher in (subscriptions, actions):
        replace_literal(dispatcher, "catch (e: SerializationException)", "catch (e: IllegalArgumentException)")
        replace_literal(dispatcher, "import kotlinx.serialization.SerializationException\n", "")

    # The settings page: both listeners run on the main thread, in the scope of the screen.
    page = "pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageBridge.kt"
    replace_literal(page, "    fun onCall(json: String) {\n", """\
    fun onCall(json: String) {
        try {
            if (gate.admits(json)) handle(json) else logger.w { "Refused a call from the config page" }
        } catch (e: Throwable) {
            logger.w { "A call from the config page failed with ${e::class.simpleName}" }
        }
    }

    private val gate = io.rebble.libpebblecommon.js.ConfigPageGate()
    private var running = 0

    /** A call that takes its time. A failure is the page's to hear of: in this scope it would end the app. */
    private fun launchCall(id: Int, block: suspend CoroutineScope.() -> Unit) {
        if (running >= io.rebble.libpebblecommon.js.ConfigPageGate.RUNNING_CALLS) {
            reply(id, error("too many calls at once"))
            return
        }
        running++
        scope.launch {
            try {
                block()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                logger.w { "A call from the config page failed with ${e::class.simpleName}" }
                reply(id, error("the call failed"))
            }
        }.invokeOnCompletion { running-- }
    }

    private fun handle(json: String) {
""")
    edit(page, r"^(                )scope\.launch \{", r"\1launchCall(call.id) {", expect=6)
    replace_literal(page, "return@launch\n", "return@launchCall\n")


def sign_in_in_own_process() -> None:
    """Show web sign-ins in a process of their own, apart from watchapp scripts and settings pages.

    Core shows them in a dialog of the app's process, where one renderer process can serve every
    WebView. The new process, its page and the way back are in the overlay, WebSignInProcess.kt.
    The page's view stays Core's, in WebSignIn.android.kt.

    The application class runs in every process of an app, so it stops there before it starts Orb a
    second time. Android starts content providers, and with them the initializers of the libraries,
    in the app's main process only.

    tools/check_apk.py checks the process in the APK, WebSignInProcessTest the code, and
    WebSignInProcessDeviceTest (overlay, androidApp/src/androidTest) looks at the processes on a device.
    """
    replace_literal("pebble/src/androidMain/AndroidManifest.xml", "    </application>\n", """\
        <!-- The one page of the sign-in's process, in a task of its own that recents doesn't list. -->
        <activity
            android:name="coredevices.pebble.config.WebSignInActivity"
            android:process=":signin"
            android:exported="false"
            android:launchMode="singleInstance"
            android:taskAffinity=""
            android:excludeFromRecents="true"
            android:configChanges="orientation|screenSize|screenLayout|keyboardHidden|mnc|colorMode|density|fontScale|fontWeightAdjustment|keyboard|layoutDirection|locale|mcc|navigation|smallestScreenSize|touchscreen|uiMode"
            android:theme="@android:style/Theme.Black.NoTitleBar.Fullscreen"
            android:windowSoftInputMode="adjustResize" />
        <!-- In Orb's own process: what the page above asks for its task and gives its answer to. -->
        <service android:name="coredevices.pebble.config.WebSignInService" android:exported="false" />
    </application>
""")

    sign_in = "pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt"
    edit(sign_in, r"^private suspend fun capture\((?:.*\n)*?    \}\n\n(?=private class WebSignInView\()", "")
    replace_literal(sign_in, "private class WebSignInView(", "internal class WebSignInView(")
    replace_literal(sign_in, "{ capture(uiContext.activity, request, title, cancelLabel) }",
                    "{ signInInOwnProcess(uiContext.activity, request, title, cancelLabel) }")
    edit(sign_in, r"^import (?:androidx\.activity\.(?:ComponentDialog|OnBackPressedCallback)"
                  r"|kotlinx\.coroutines\.suspendCancellableCoroutine|kotlin\.coroutines\.resume)\n", "", expect=4)
    replace_literal(sign_in, "// Android WebViews share one process-global cookie jar, so the sign-in runs in a dedicated WebView\n"
                             "// profile with its own jar instead.",
                    "// Android WebViews share one process-global cookie jar, so the sign-in runs in its own process\n"
                    "// (WebSignInProcess.kt), and there in a dedicated WebView profile.\n//")
    replace_literal(sign_in, 'private const val PROFILE = "web-sign-in"\n', "private const val PROFILE = SIGN_IN_PROFILE\n")
    replace_literal(sign_in, "    ConfigPageProfile.supported\n",
                    "    ConfigPageProfile.supported &&\n"
                    "        hasOwnWebViewFolder(org.koin.mp.KoinPlatform.getKoin().get<android.content.Context>())\n")
    # What a page writes to its console can hold a token, and WebView copies it to Android's log.
    replace_literal(sign_in, "        webChromeClient = object : WebChromeClient() {\n",
                    "        webChromeClient = object : WebChromeClient() {\n"
                    "            override fun onConsoleMessage(message: ConsoleMessage?) = true // Not into Android's log.\n\n")
    replace_literal(sign_in, "import android.webkit.RenderProcessGoneDetail\n",
                    "import android.webkit.ConsoleMessage\nimport android.webkit.RenderProcessGoneDetail\n")

    application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    replace_literal(application, "        super.onCreate()\n        coredevices.util.deleteWebPageLeftovers(this)\n",
                    "        super.onCreate()\n"
                    "        if (coredevices.pebble.config.startedForWebSignIn(this)) return\n"
                    "        coredevices.util.deleteWebPageLeftovers(this)\n")
    # WebView keeps a list of visited sites there. Orb's own preferences are not for that process either.
    replace_literal(application, "    override fun onCreate() {\n        super.onCreate()\n",
                    "    override fun getSharedPreferences(name: String?, mode: Int): android.content.SharedPreferences =\n"
                    "        super.getSharedPreferences(coredevices.pebble.config.preferencesOfThisProcess(name), mode)\n\n"
                    "    override fun onCreate() {\n        super.onCreate()\n")
    # They write to Orb's log file, which only a started Orb has.
    for call in ("onLowMemory", "onTerminate"):
        replace_literal(application, f"        super.{call}()\n", f"        super.{call}()\n        if (!koinStarted) return\n")

    gradle = "androidApp/build.gradle.kts"
    replace_literal(gradle, '    androidTestImplementation(project(":libpebble3"))\n',
                    '    androidTestImplementation(project(":libpebble3"))\n'
                    '    androidTestImplementation(project(":pebble"))\n')


def fit_delegate_call() -> None:
    """Core passes PebbleAppDelegate's dependencies positionally; Orb's removals leave 19."""
    edit("pebble/src/commonMain/kotlin/coredevices/pebble/watchModule.kt",
         r"PebbleAppDelegate\((?:get\(\), ){23}get\(\)\)",
         "PebbleAppDelegate(" + ", ".join(["get()"] * 19) + ")")


def reset() -> None:
    # The submodule's Git directory can live outside this worktree. Restore files with a
    # temporary index here, without writing shared Git metadata or moving HEAD.
    with tempfile.TemporaryDirectory(prefix=".orb-reset-", dir=ROOT) as directory:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index")}
        for args in (("read-tree", "HEAD"), ("checkout-index", "--all", "--force"),
                     ("clean", "-fd")):
            subprocess.run(["git", "-C", str(APP), *args], env=env, check=True,
                           capture_output=True, text=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--extra-abi", action="append", default=[], metavar="ABI")
    args = parser.parse_args()
    try:
        if args.check:
            check_pin(read_version()[0])
            check_replaced()
            print("Pin and replaced-file hashes are current.")
        else:
            if args.reset:
                reset()
            apply(args.extra_abi)
    except ApplyError as error:
        print(f"apply.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
