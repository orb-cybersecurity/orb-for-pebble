package coredevices.pebble.config

import android.app.Activity
import android.app.Application
import android.app.Service
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.Binder
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.os.Parcel
import android.os.Process
import android.os.RemoteException
import android.view.View
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.ProcessGlobalConfig
import androidx.webkit.WebViewFeature
import coredevices.util.WEB_SIGN_IN_FOLDER
import coredevices.util.WEB_SIGN_IN_PREFERENCES
import coredevices.util.deleteWebSignInLeftovers
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File

/*
 * Sign-in pages run in a process of their own, so that the process that draws them (WebView's
 * renderer) is never the one that runs watchapp scripts, plugins and settings pages.
 *
 * WebSignInActivity is the only thing in that process. It asks Orb's process what to show and hands
 * the cookies back over a binder: they go from one process of Orb to the other, and never into an
 * intent, a file or a log. Whichever process dies, the sign-in ends as if it had been cancelled.
 *
 * The process ends with its page. Its WebView folder and preferences are deleted before it starts and
 * after it ends.
 */

/** As the manifest has it for [WebSignInActivity]. tools/check_apk.py looks for it in the APK. */
internal const val WEB_SIGN_IN_PROCESS = ":signin"

internal fun isWebSignInProcess(name: String) = name.endsWith(WEB_SIGN_IN_PROCESS)

private fun processName(): String =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) Application.getProcessName()
    else File("/proc/self/cmdline").readText().substringBefore('\u0000')

/** Whether this is the sign-in's process and its WebView has an empty folder of its own. */
private var mayShowPage = false

private var isSignInProcess = false

/**
 * The name under which the application class opens the preferences [name]. WebView notes there which
 * sites it was at, whatever its folder is, so in the sign-in's process they are files of their own.
 */
fun preferencesOfThisProcess(name: String?): String? = if (isSignInProcess) WEB_SIGN_IN_PREFERENCES + name else name

/**
 * Whether Android started this process for a sign-in page. The application class runs in it too,
 * and must then start nothing else: no database, no Bluetooth, no jobs and no log file.
 *
 * Two processes can't use one WebView folder, so this names another one, which has to happen before
 * anything loads WebView.
 */
fun startedForWebSignIn(application: Application): Boolean {
    if (!isWebSignInProcess(processName())) return false
    isSignInProcess = true
    if (deleteWebSignInLeftovers(application) && hasOwnWebViewFolder(application)) {
        ProcessGlobalConfig.apply(ProcessGlobalConfig().setDataDirectorySuffix(application, WEB_SIGN_IN_FOLDER))
        mayShowPage = true
    }
    return true
}

/** False only on Android 8 with a WebView of that time. */
internal fun hasOwnWebViewFolder(context: Context) =
    WebViewFeature.isStartupFeatureSupported(context, WebViewFeature.STARTUP_FEATURE_SET_DATA_DIRECTORY_SUFFIX)

private const val START = IBinder.FIRST_CALL_TRANSACTION
private const val ANSWER = IBinder.FIRST_CALL_TRANSACTION + 1
private const val CLOSE = IBinder.FIRST_CALL_TRANSACTION + 2

/** One call between the two processes. False if the other one is gone or refused the call. */
private fun IBinder.call(code: Int, flags: Int = 0, write: (Parcel) -> Unit = {}, read: (Parcel) -> Unit = {}): Boolean {
    val data = Parcel.obtain()
    val reply = Parcel.obtain()
    return try {
        write(data)
        transact(code, data, reply, flags).also { if (it) read(reply) }
    } catch (_: RemoteException) {
        false
    } finally {
        data.recycle()
        reply.recycle()
    }
}

/** One sign-in, as Orb's process sees it. [page] stands for the process that shows it. */
internal class OpenWebSignIn(
    val request: WebSignInRequest,
    val title: String,
    val cancelLabel: String,
    private val deleteLeftovers: () -> Unit,
) : IBinder.DeathRecipient {
    val answer = CompletableDeferred<Map<String, String>?>()

    /** Complete once the page's process has ended and nothing of it is left on the disk. */
    val gone = CompletableDeferred<Unit>()

    // Held until it dies: Android forgets who waits for a death when the binder is collected.
    var page: IBinder? = null
        private set
    var pid = 0
        private set

    /** Gives the sign-in to the first page that asks for it, while it is open. */
    @Synchronized fun claim(by: IBinder, byPid: Int): Boolean {
        if (page != null || answer.isCompleted) return false
        try {
            by.linkToDeath(this, 0)
        } catch (_: RemoteException) {
            return false
        }
        page = by
        pid = byPid
        return true
    }

    /** Takes the answer of the page that has the sign-in: exactly the cookies asked for, or null for a cancelled one. */
    @Synchronized fun answer(by: IBinder, cookies: Map<String, String>?) {
        if (page != by) return
        answer.complete(cookies?.takeIf { it.keys == request.cookies.toSet() })
    }

    @Synchronized fun close() {
        answer.complete(null)
        page?.call(CLOSE, IBinder.FLAG_ONEWAY)
    }

    override fun binderDied() {
        answer.complete(null)
        deleteLeftovers()
        gone.complete(Unit)
    }
}

/** Orb's side of the binder. */
private object WebSignInDesk : Binder() {
    @Volatile var open: OpenWebSignIn? = null

    override fun onTransact(code: Int, data: Parcel, reply: Parcel?, flags: Int): Boolean {
        if (code != START && code != ANSWER) return super.onTransact(code, data, reply, flags)
        if (getCallingUid() != Process.myUid()) return false
        val page = data.readStrongBinder() ?: return false
        val signIn = open ?: return false
        if (code == START) {
            if (reply == null || !signIn.claim(page, getCallingPid())) return false
            reply.writeString(signIn.request.url)
            reply.writeStringList(signIn.request.cookies)
            reply.writeString(signIn.request.domain)
            reply.writeString(signIn.title)
            reply.writeString(signIn.cancelLabel)
        } else {
            val names = data.createStringArrayList()
            val values = data.createStringArrayList()
            signIn.answer(page, if (names == null || values == null) null else names.zip(values).toMap())
        }
        return true
    }
}

/**
 * Gives [WebSignInActivity] the binder. While a page is open it is bound to this service, so Android
 * keeps Orb's process running and doesn't freeze it behind the page.
 */
class WebSignInService : Service() {
    override fun onBind(intent: Intent): IBinder = WebSignInDesk
}

/** The last sign-in, until its process has ended. It holds the cookies it was answered with. */
@Volatile private var previous: OpenWebSignIn? = null

/** Shows the sign-in in its own process and waits for its end. One at a time, on the main thread. */
internal suspend fun signInInOwnProcess(
    activity: Activity,
    request: WebSignInRequest,
    title: String,
    cancelLabel: String,
): Map<String, String>? {
    // The next page needs a new process: this one's memory and folder hold the last sign-in.
    previous?.takeIf { it.page != null && !it.gone.isCompleted }?.let {
        Process.killProcess(it.pid)
        withTimeoutOrNull(END_TIMEOUT_MS) { it.gone.await() } ?: return null
    }
    val application = activity.application
    lateinit var signIn: OpenWebSignIn
    signIn = OpenWebSignIn(request, title, cancelLabel) {
        deleteWebSignInLeftovers(application)
        if (previous === signIn) previous = null
    }
    fun show() = activity.startActivity(Intent(activity, WebSignInActivity::class.java))
    // The page has a task of its own, as Orb's launcher icon would close it in Orb's. So whoever
    // comes back to Orb, from an app with a one-time code say, is taken on to the page.
    val comingBack = object : Application.ActivityLifecycleCallbacks {
        private var shownAgain = false

        override fun onActivityResumed(resumed: Activity) {
            if (resumed !== activity || signIn.answer.isCompleted) return
            // It was started twice and never asked for the sign-in, so it can't start.
            if (signIn.page == null && shownAgain) return signIn.close()
            shownAgain = true
            show()
        }

        override fun onActivityCreated(activity: Activity, savedInstanceState: Bundle?) = Unit
        override fun onActivityStarted(activity: Activity) = Unit
        override fun onActivityPaused(activity: Activity) = Unit
        override fun onActivityStopped(activity: Activity) = Unit
        override fun onActivitySaveInstanceState(activity: Activity, outState: Bundle) = Unit
        override fun onActivityDestroyed(activity: Activity) = Unit
    }
    previous = signIn
    WebSignInDesk.open = signIn
    application.registerActivityLifecycleCallbacks(comingBack)
    return try {
        show()
        signIn.answer.await()
    } finally {
        application.unregisterActivityLifecycleCallbacks(comingBack)
        WebSignInDesk.open = null
        signIn.close()
    }
}

private const val END_TIMEOUT_MS = 5_000L

/**
 * The sign-in page, in its own process. It is not exported and gets nothing in its intent. Without an
 * open sign-in, as when Android restores it after its process was killed, it closes at once.
 */
class WebSignInActivity : ComponentActivity() {
    private var orb: IBinder? = null
    private var view: WebSignInView? = null

    /** Stands for this page in Orb's process. */
    private val page = object : Binder() {
        override fun onTransact(code: Int, data: Parcel, reply: Parcel?, flags: Int): Boolean {
            if (code != CLOSE) return super.onTransact(code, data, reply, flags)
            if (getCallingUid() != Process.myUid()) return false
            runOnUiThread { finishAndRemoveTask() }
            return true
        }
    }

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName, service: IBinder) = start(service)

        // Orb's process is gone, and with it the page that asked.
        override fun onServiceDisconnected(name: ComponentName) = finishAndRemoveTask()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(null)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                view?.handleBack() ?: end(null)
            }
        })
        if (!bindService(Intent(this, WebSignInService::class.java), connection, BIND_AUTO_CREATE)) finishAndRemoveTask()
    }

    private fun start(service: IBinder) {
        if (orb != null || isFinishing) return
        orb = service
        var asked: WebSignInRequest? = null
        var title = ""
        var cancelLabel = ""
        service.call(START, write = { it.writeStrongBinder(page) }) {
            asked = WebSignInRequest(it.readString()!!, it.createStringArrayList()!!, it.readString()!!)
            title = it.readString()!!
            cancelLabel = it.readString()!!
        }
        val request = asked
        if (request == null || !mayShowPage) return end(null)
        view = WebSignInView(this, request, title, cancelLabel, onCaptured = { end(it) }, onCancelled = { end(null) }).also {
            setContentView(it.rootView)
            keepClearOfBarsAndKeyboard(it.rootView)
            it.load()
        }
    }

    /** Android 15 draws an app under the system bars and the keyboard unless it makes room itself. */
    private fun keepClearOfBarsAndKeyboard(root: View) =
        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val taken = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime(),
            )
            root.setPadding(taken.left, taken.top, taken.right, taken.bottom)
            WindowInsetsCompat.CONSUMED
        }

    /** Tells Orb's process how the sign-in ended, before it comes to the front again. */
    private fun end(cookies: Map<String, String>?) {
        orb?.call(ANSWER, write = {
            it.writeStrongBinder(page)
            it.writeStringList(cookies?.keys?.toList())
            it.writeStringList(cookies?.values?.toList())
        })
        finishAndRemoveTask()
    }

    override fun onDestroy() {
        super.onDestroy()
        view?.dispose()
        // Nothing of the sign-in stays in memory, and the next one starts with a new process.
        Process.killProcess(Process.myPid())
    }
}
