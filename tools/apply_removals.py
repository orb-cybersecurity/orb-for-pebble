"""Remove retired connection and settings features from the applied Android app."""

import shutil


def apply(parent) -> None:
    """Run after the earlier overlay edits and before unused strings are removed."""
    _remove_developer_connection(parent)
    _remove_settings_sign_in(parent)
    _quiet_logging(parent)


def _remove_developer_connection(parent) -> None:
    library = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"
    ui = "pebble/src/commonMain/kotlin/coredevices/pebble/ui"

    parent.replace_literal(f"{library}/LibPebbleConfig.kt", "    val lanDevConnection: Boolean = false,\n", "")
    device = f"{library}/connection/PebbleDevice.kt"
    parent.replace_literal(device, "    ConnectedPebble.Battery,\n    ConnectedPebble.DevConnection\n", "    ConnectedPebble.Battery\n")
    parent.remove_kotlin_block(device, r"^    public interface DevConnection \{")
    parent.edit(device, r"^        internal val devConnection: DevConnection,?\n", "", expect=2)

    real = f"{library}/connection/RealPebbleDevice.kt"
    parent.replace_literal(real, "    ConnectedPebble.DevConnection by services.devConnection,\n", "")
    parent.replace_literal(real, "    ConnectedPebble.CoreDump by services.coreDump,\n    ConnectedPebble.DevConnection by services.devConnection {", "    ConnectedPebble.CoreDump by services.coreDump {")

    connector = f"{library}/connection/TransportConnector.kt"
    parent.edit(connector, r"^import io\.rebble\.libpebblecommon\.connection\.devconnection\.DevConnectionManager\n", "")
    parent.edit(connector, r"^    private val devConnectionManager: DevConnectionManager,\n", "")
    parent.edit(connector, r"^        devConnectionManager\.init\(\)\n", "")
    parent.edit(connector, r"^\s*devConnection = devConnectionManager,\n", "", expect=2)

    fake = f"{library}/connection/FakeLibPebble.kt"
    parent.edit(fake, r"^    override suspend fun (start|stop)DevConnection\(\) \{\}\n", "", expect=4)
    parent.edit(fake, r"^    override val devConnection(Active|Error): StateFlow<[^\n]+\n", "", expect=4)
    parent.replace_literal(f"{library}/connection/endpointmanager/FirmwareUpdater.kt", "    DevConnection,\n", "")

    module = f"{library}/di/LibPebbleModule.kt"
    parent.edit(module, r"^import io\.rebble\.libpebblecommon\.connection\.devconnection\.\w+\n", "", expect=3)
    parent.edit(module, r"^                singleOf\(::DevConnection(Server|Resumer)\)\n", "", expect=2)
    parent.remove_kotlin_block(module, r"^                    scoped \{(?=\n                        DevConnectionManager\()")
    parent.edit(module, r"RealPebbleConnector\(\s*(?:get\(\),\s*){33}\)",
                "RealPebbleConnector(\n" +
                "".join("                            " + "get(), " * 3 + "get(),\n" for _ in range(8)) +
                "                        )")

    settings = f"{ui}/WatchSettingsScreen.kt"
    parent.remove_setting(settings, "settings_lan_dev_connection")
    watches = f"{ui}/WatchesScreen.kt"
    parent.remove_kotlin_block(watches, r"^\s*if \(watch is ConnectedPebble\.DevConnection\) \{", expect=2)
    parent.replace_literal(watches, "expect fun getIPAddress(): Pair<String?, String?>\n", "")
    parent.replace_literal(watches, "import androidx.compose.material.icons.outlined.DeveloperBoard\n", "")

    for platform in ("android", "ios"):
        file = f"pebble/src/{platform}Main/kotlin/coredevices/pebble/ui/WatchesScreen.{platform}.kt"
        parent.remove_kotlin_block(file, r"^actual fun getIPAddress\(\): Pair<String\?, String\?> \{")
        if platform == "android":
            parent.replace_literal(file, "import java.net.NetworkInterface\n", "")
        else:
            parent.replace_literal(file, "@OptIn(ExperimentalForeignApi::class)\n", "")
            parent.edit(file, r"^import (kotlinx\.cinterop|platform\.(darwin|posix))\.[^\n]+\n", "", expect=21)

    parent.edit("libpebble3/build.gradle.kts", r"^            implementation\(libs\.ktor\.server\.(core|cio|websockets)\)\n", "", expect=3)
    parent.edit("gradle/libs.versions.toml", r"^ktor-server-(core|netty|websockets|cio) = [^\n]+\n", "", expect=4)

    for source in ("commonMain", "androidMain", "iosMain"):
        directory = parent.APP / f"libpebble3/src/{source}/kotlin/io/rebble/libpebblecommon/connection/devconnection"
        if not directory.is_dir():
            raise parent.ApplyError(f"{directory.relative_to(parent.APP)}: expected the retired transport directory")
        shutil.rmtree(directory)
    _remove_old_overlay(parent, "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/devconnection/LanConnectionLifecycleTest.kt")


def _remove_settings_sign_in(parent) -> None:
    ui = "pebble/src/commonMain/kotlin/coredevices/pebble/ui"
    bridge = "pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageBridge.kt"

    parent.edit(bridge,
                r"^    /\*\* Runs a full-screen web sign-in;[^\n]+\n"
                r"    // Written on the main thread[^\n]+\n    @Volatile\n"
                r"    var webSignIn:[^\n]+\n\n",
                "    @Volatile\n    var unsupportedSignIn: (() -> Unit)? = null\n\n")
    parent.remove_kotlin_block(bridge, r'^            "webSignIn" -> \{')
    parent.replace_literal(bridge, '            "showFilePicker" -> {\n',
                           '            "webSignIn" -> launchCall(call.id) {\n'
                           '                unsupportedSignIn?.invoke()\n'
                           '                reply(call.id, error(UNSUPPORTED_SIGN_IN_MESSAGE))\n'
                           '            }\n'
                           '            "showFilePicker" -> {\n')
    parent.edit(bridge,
                r"^  /\*\*\n   \* Show the provider's real sign-in page full-screen,[\s\S]*?^  };\n",
                "  global.Pebble.webSignIn = function () {\n"
                "    return call('webSignIn').then(function () {\n"
                "      throw new Error('Orb does not support sign-in to other sites.');\n"
                "    });\n"
                "  };\n")
    parent.replace_literal(bridge, "/** The name the page-side shim calls into. */\n",
                           'const val UNSUPPORTED_SIGN_IN_MESSAGE = "Orb does not support sign-in to other sites."\n\n'
                           "/** The name the page-side shim calls into. */\n")
    parent.replace_literal(bridge, 'logger.w { "no webview attached; dropped $js" }',
                           'logger.w { "No settings page is attached; dropped its reply" }')

    screen = f"{ui}/WatchappSettingsScreen.kt"
    parent.edit(screen, r"^import coredevices\.pebble\.config\.(performWebSignIn|webSignInSupported)\n", "", expect=2)
    parent.edit(screen, r"^import (io\.rebble\.libpebblecommon\.connection\.AppContext|kotlinx\.coroutines\.flow\.flowOf)\n", "", expect=2)
    parent.edit(screen, r"^        val appContext: AppContext = koinInject\(\)\n        val debugBuild = remember \{ appContext\.isDebugBuild\(\) \}\n", "")
    parent.edit(screen, r"^        val webSignInApp by remember\(webViewUuid\) \{\n(?:.*\n)*?        \}\.collectAsState\(null\)\n", "")
    parent.remove_kotlin_block(screen, r"^        LaunchedEffect\(bridge, webSignInApp, uiContext, debugBuild\) \{")
    parent.replace_literal(screen, "import coreapp.util.generated.resources.cancel\n",
                           "import coreapp.util.generated.resources.cancel\nimport coreapp.util.generated.resources.ok\n")
    parent.replace_literal(screen, "        var linkRequest by remember { mutableStateOf<LinkRequest?>(null) }\n", """\
        var showSignInNotice by remember { mutableStateOf(false) }
        DisposableEffect(bridge) {
            bridge.unsupportedSignIn = { showSignInNotice = true }
            onDispose { bridge.unsupportedSignIn = null }
        }
        if (showSignInNotice) {
            AlertDialog(
                onDismissRequest = { showSignInNotice = false },
                text = { Text(coredevices.pebble.config.UNSUPPORTED_SIGN_IN_MESSAGE) },
                confirmButton = {
                    TextButton(onClick = { showSignInNotice = false }) { Text(stringResource(UtilRes.string.ok)) }
                },
            )
        }
        var linkRequest by remember { mutableStateOf<LinkRequest?>(null) }
""")

    locker = f"{ui}/LockerUtil.kt"
    parent.edit(locker, r"^/\*\*\n \* Our store only publishes \[AppCapability\.WebSignIn\][\s\S]*?^ \*/\n", "")
    parent.remove_kotlin_block(locker, r"^fun LockerWrapper\.mayUseWebSignIn\(debugBuild: Boolean\): Boolean \{")
    parent.replace_literal("libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/locker/LockerWrapper.kt", '    WebSignIn("web_sign_in"),\n', "")
    parent.edit(f"{ui}/LockerAppScreen.kt", r"^    AppCapability\.WebSignIn -> Res\.string\.locker_capability_web_sign_in(?:_description)?\n", "", expect=2)
    parent.replace_literal(f"{ui}/LockerAppScreen.kt", "    AppCapability.WebSignIn -> Icons.Default.AccountCircle\n", "")

    manifest = "pebble/src/androidMain/AndroidManifest.xml"
    parent.edit(manifest,
                r"^        <!-- The one page of the sign-in's process[^\n]+\n"
                r"        <activity\n            android:name=\"coredevices\.pebble\.config\.WebSignInActivity\"[\s\S]*?"
                r"        <service android:name=\"coredevices\.pebble\.config\.WebSignInService\" android:exported=\"false\" />\n", "")
    application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    parent.replace_literal(application, "        if (coredevices.pebble.config.startedForWebSignIn(this)) return\n", "")
    parent.replace_literal(application,
                           "    override fun getSharedPreferences(name: String?, mode: Int): android.content.SharedPreferences =\n"
                           "        super.getSharedPreferences(coredevices.pebble.config.preferencesOfThisProcess(name), mode)\n\n", "")

    for source, name in (
        ("commonMain", "config/WebSignIn.kt"),
        ("androidMain", "config/WebSignIn.android.kt"),
        ("iosMain", "config/WebSignIn.ios.kt"),
        ("commonTest", "config/WebSignInDomainMatchTest.kt"),
        ("commonTest", "ui/WebSignInGateTest.kt"),
    ):
        file = parent.APP / f"pebble/src/{source}/kotlin/coredevices/pebble/{name}"
        if not file.is_file():
            raise parent.ApplyError(f"{file.relative_to(parent.APP)}: expected the retired sign-in source")
        file.unlink()
    for path in (
        "pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignInProcess.kt",
        "pebble/src/androidHostTest/kotlin/coredevices/pebble/config/WebSignInProcessTest.kt",
        "androidApp/src/androidTest/kotlin/coredevices/coreapp/WebSignInProcessDeviceTest.kt",
    ):
        _remove_old_overlay(parent, path)


def _quiet_logging(parent) -> None:
    logging = "composeApp/src/commonMain/kotlin/coredevices/coreapp/util/logging.kt"
    parent.replace_literal(logging, "fun initLogging() {\n", "fun initLogging() {\n    Logger.setMinSeverity(Severity.Warn)\n")
    parent.replace_literal(logging,
                           "    override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {\n",
                           "    override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {\n"
                           "        if (severity < Severity.Warn) return\n")
    parent.replace_literal(logging,
                           'println("Failed to enqueue log message (channel closed or full): $message")',
                           'println("Failed to enqueue log message (channel closed or full)")')
    parent.replace_literal(logging,
                           "    ) {\n        runBlocking(logScope.coroutineContext) {\n",
                           "    ) {\n        if (severity < Severity.Warn) return\n        runBlocking(logScope.coroutineContext) {\n")
    application = "composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt"
    parent.replace_literal(application, "        super.onCreate()\n", "        super.onCreate()\n        Logger.setMinSeverity(Severity.Warn)\n")


def _remove_old_overlay(parent, path: str) -> None:
    """Also clean up older applied trees when the former overlay file is still present."""
    (parent.APP / path).unlink(missing_ok=True)
