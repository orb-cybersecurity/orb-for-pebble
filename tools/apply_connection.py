"""Keep Core's connection path, checking phone bonds and explicit failures."""


def apply(parent):
    r = parent.replace_literal
    lib = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/"
    android = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/"
    r(lib + "connection/TransportConnector.kt", "    ConnectionStatus,", "    ConnectionStatus,\n    PairAgain,")
    r(lib + "connection/bt/ble/transport/GattClient.kt",
      "internal interface ConnectedGattClient : AutoCloseable {",
      "internal interface ConnectedGattClient : AutoCloseable {\n    suspend fun phoneBondForSession(): Boolean? = isBonded()")
    r(lib + "connection/bt/ble/transport/impl/KableGattClient.kt", "    override suspend fun isBonded()",
      "    override suspend fun phoneBondForSession(): Boolean? = io.rebble.libpebblecommon.connection.bt.phoneHasBond(identifier)\n\n    override suspend fun isBonded()")
    r(lib + "connection/bt/ble/pebble/PebbleBle.kt", "        var useReversed = false",
      """        if (io.rebble.libpebblecommon.connection.bt.confirmPhoneBond { device.phoneBondForSession() } == false) {
            return PebbleConnectionResult.Failed(ConnectionFailureReason.PairAgain)
        }

        var useReversed = false""")
    r(android + "connection/bt/classic/transport/AndroidBtClassicConnector.kt",
      "        connectionCoroutineScope.launch(Dispatchers.IO) {",
      """        if (io.rebble.libpebblecommon.connection.bt.confirmPhoneBond {
                io.rebble.libpebblecommon.connection.bt.phoneHasBond(identifier)
            } == false) {
            _disconnected.complete(ConnectionFailureReason.PairAgain)
            return ClassicConnectionResult.Failure
        }
        connectionCoroutineScope.launch(Dispatchers.IO) {""")
    r(lib + "connection/bt/classic/pebble/PebbleBtClassic.kt",
      "ClassicConnectionResult.Failure -> PebbleConnectionResult.Failed(ConnectionFailureReason.ClassicConnectionFailed)",
      """ClassicConnectionResult.Failure -> PebbleConnectionResult.Failed(
                if (connector.disconnected.isCompleted) connector.disconnected.await()
                else ConnectionFailureReason.ClassicConnectionFailed,
            )""")
    path = lib + "connection/WatchManager.kt"
    # A state update that meets another one runs again. It must publish the connection it has already started.
    r(path, """        updateWatch(identifier = identifier) { watch ->
            val connectionExists = activeConnections.contains(identifier)
""", """        var started: ConnectionScope? = null
        updateWatch(identifier = identifier) { watch ->
            started?.let { return@updateWatch if (it.closed.load()) null else watch.copy(activeConnection = it) }
            val connectionExists = activeConnections.contains(identifier)
""")
    r(path, "            val pebbleConnector: PebbleConnector = connectionKoinScope.pebbleConnector\n",
      "            started = connectionKoinScope\n            val pebbleConnector: PebbleConnector = connectionKoinScope.pebbleConnector\n")
    test = "libpebble3/src/androidHostTest/kotlin/io/rebble/libpebblecommon/connection/WatchManagerTest.kt"
    r(test, "    private fun create(scope: CoroutineScope): WatchManager {", "    private var duringCreation: () -> Unit = {}\n\n    private fun create(scope: CoroutineScope): WatchManager {")
    r(test, "            override fun createScope(props: ConnectionScopeProperties): ConnectionScope {",
      "            override fun createScope(props: ConnectionScopeProperties): ConnectionScope {\n                duringCreation().also { duringCreation = {} }")
    r(test, "    @Test\n    fun knownWatchesPresentOnceLoaded()", """    @Test
    fun aConnectionIsPublishedWhenTheWatchChangesWhileItStarts() = runTest(timeout = 5.seconds) {
        val watchManager = create(backgroundScope)
        watchManager.init()
        yield()
        watchManager.addScanResult(PebbleScanResult(identifier, name, 0, null))
        var changed = false
        duringCreation = {
            changed = true
            watchManager.addScanResult(PebbleScanResult(identifier, name, -40, null))
        }
        watchManager.requestConnection(identifier)
        // Only a published connection shows its progress.
        watchManager.watches.first { it.any { it is ConnectingPebbleDevice && it.negotiating } }
        assertEquals(true, changed)
        assertEquals(1, totalConnections)
    }

    @Test
    fun knownWatchesPresentOnceLoaded()""")
    r(path, "    val connectionFailureInfo: ConnectionFailureInfo?,",
      "    val connectionFailureInfo: ConnectionFailureInfo?,\n    val pairingRequired: Boolean = false,")
    r(path, "            connectionFailureInfo = connectionFailureInfo,",
      "            connectionFailureInfo = connectionFailureInfo,\n            pairingRequired = pairingRequired,")
    r(path, "            val pebbleConnector: PebbleConnector = connectionKoinScope.pebbleConnector",
      """            val pebbleConnector: PebbleConnector = connectionKoinScope.pebbleConnector
            connectionScope.launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
                io.rebble.libpebblecommon.connection.bt.watchPairingFailures(identifier, appContext, bondRestored = {
                    updateWatch(identifier) { it.copy(pairingRequired = false) }
                }) {
                    updateWatch(identifier) { it.copy(pairingRequired = true) }
                    pebbleConnector.disconnect()
                }
            }""")
    r(path, "                pebbleConnector.disconnected.disconnected.await()\n                logger.d(\"got disconnection (before connection)\")",
      """                val reason = pebbleConnector.disconnected.disconnected.await()
                if (reason == ConnectionFailureReason.PairAgain) device.updateFailureReason(reason)
                logger.d("got disconnection (before connection)")""")
    r(path, "                    connectionFailureInfo = failureInfo,",
      """                    connectionFailureInfo = failureInfo,
                    pairingRequired = it.pairingRequired || newReason == ConnectionFailureReason.PairAgain,""")
    r(path, "if (newProps != device.knownWatchProps)", "if (newProps != device.knownWatchProps || device.connectionFailureInfo != null || device.pairingRequired)")
    r(path, "                                    connectionFailureInfo = null,",
      "                                    connectionFailureInfo = null,\n                                    pairingRequired = false,")
    r(lib + "connection/PebbleDevice.kt", "    public val connectionFailureInfo: ConnectionFailureInfo?",
      "    public val connectionFailureInfo: ConnectionFailureInfo?\n    public val pairingRequired: Boolean get() = false")
    path = lib + "connection/RealPebbleDevice.kt"
    r(path, "        reversePpogVersion: ReversePpogVersion?,",
      "        reversePpogVersion: ReversePpogVersion?,\n        pairingRequired: Boolean = false,")
    r(path, "            connectionFailureInfo = connectionFailureInfo,",
      "            connectionFailureInfo = connectionFailureInfo,\n            pairingRequired = pairingRequired,")
    r(path, "    override val connectionFailureInfo: ConnectionFailureInfo?,",
      "    override val connectionFailureInfo: ConnectionFailureInfo?,\n    override val pairingRequired: Boolean = false,")
    path = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchesScreen.kt"
    r(path, "    val failureInfo = watch.connectionFailureInfo", """    val failureInfo = watch.connectionFailureInfo
    if (watch !is CommonConnectedDevice && watch.pairingRequired) {
        ConnectionFailureGuidanceButton(
            appContext = appContext,
            pebbleFeatures = pebbleFeatures,
            buttonText = "Pair again",
            dialogTitle = "Pair again",
            dialogText = "The phone reported a pairing problem. Pair the watch again in Bluetooth settings. Orb will keep trying to connect.",
        )
    }""")
    # Core draws the plus in white, also on the light button.
    r(path, "                                tint = Color.White,\n                            )\n                        }\n                    },\n                ) {\n                    val uiContext",
      "                                tint = if (addFabExpanded) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onPrimaryContainer,\n                            )\n                        }\n                    },\n                ) {\n                    val uiContext")
