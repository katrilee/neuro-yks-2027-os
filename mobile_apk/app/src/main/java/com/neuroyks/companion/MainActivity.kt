package com.neuroyks.companion

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.ConsoleMessage
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.FileInputStream
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : ComponentActivity(), SyncManager.Listener {

    private lateinit var webView: WebView
    private lateinit var rootContainer: android.widget.FrameLayout
    private lateinit var app: NeuroApp
    private lateinit var otaUpdater: OtaUpdater
    private val askedNotifPerm = AtomicBoolean(false)
    private var webReady = false
    private var pendingNotifAction: String? = null
    private var timerReceiverRegistered = false
    private val timerBroadcastReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val stateJson = intent?.getStringExtra(FocusTimerService.EXTRA_STATE_JSON)
                ?: app.timerStore.get().toJson().toString()
            pushNativeTimerToJs(stateJson)
        }
    }
    private val pollHandler = Handler(Looper.getMainLooper())
    private val livePollRunnable = object : Runnable {
        override fun run() {
            if (webReady) app.syncManager.requestAsyncSync(forceFullPull = false)
            pollHandler.postDelayed(this, LIVE_POLL_INTERVAL_MS)
        }
    }

    private val notifPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { /* graceful no-op */ }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)

        app = application as NeuroApp
        app.syncManager.listener = this
        otaUpdater = OtaUpdater(this, app.store).apply {
            onEvent = { evJson -> emitOtaEvent(evJson) }
        }

        webView = WebView(this).apply {
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.parseColor("#131417"))
            overScrollMode = WebView.OVER_SCROLL_NEVER
        }

        val settings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.cacheMode = WebSettings.LOAD_DEFAULT
        settings.mediaPlaybackRequiresUserGesture = false
        settings.setSupportZoom(false)
        settings.builtInZoomControls = false
        settings.displayZoomControls = false
        settings.textZoom = 100
        settings.useWideViewPort = true
        settings.loadWithOverviewMode = true
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE

        webView.addJavascriptInterface(
            AndroidBridge(this, app.store, app.syncManager, otaUpdater),
            "AndroidBridge"
        )

        webView.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(consoleMessage: ConsoleMessage?): Boolean {
                if (consoleMessage != null) {
                    android.util.Log.d(
                        "NeuroJS",
                        "[${consoleMessage.messageLevel()}] ${consoleMessage.sourceId()}:${consoleMessage.lineNumber()} -> ${consoleMessage.message()}"
                    )
                }
                return true
            }
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(
                view: WebView?,
                request: WebResourceRequest?
            ): WebResourceResponse? {
                val uri = request?.url ?: return null
                val host = uri.host?.lowercase().orEmpty()

                // Avoid blocking offline startup on Google Fonts CDN requests
                if (host == "fonts.googleapis.com" || host == "fonts.gstatic.com") {
                    return WebResourceResponse(
                        "text/css",
                        "UTF-8",
                        ByteArrayInputStream(ByteArray(0))
                    )
                }

                if (host != LOCAL_HOST) return null
                return serveLocalPath(uri.path ?: "/")
            }

            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?
            ): Boolean {
                val uri = request?.url ?: return false
                val host = uri.host?.lowercase().orEmpty()
                if (host == LOCAL_HOST) return false
                openExternalUrl(uri.toString())
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                webReady = true
                // Apply safe area insets & trigger non-blocking background sync + silent OTA check
                view?.post { ViewCompat.requestApplyInsets(rootContainer) }
                // Reconcile timer state from authoritative native store (handles shade Pause/Resume while killed)
                val snap = app.timerStore.get()
                if (snap.active) {
                    pushNativeTimerToJs(snap.toJson().toString())
                }
                dispatchPendingNotifAction()
                app.syncManager.requestAsyncSync(forceFullPull = false)
                otaUpdater.checkAsync(manual = false)
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                // Suppress ugly default WebView error screen for non-critical external loads
            }
        }

        rootContainer = android.widget.FrameLayout(this).apply {
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.parseColor("#131417"))
            addView(webView)
        }
        setContentView(rootContainer)

        ViewCompat.setOnApplyWindowInsetsListener(rootContainer) { v, insets ->
            val sys = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(sys.left, sys.top, sys.right, sys.bottom)
            WindowInsetsCompat.CONSUMED
        }

        applySystemBarTheme("dark")
        applyKeepScreenOn(app.store.getSettings().keepScreenOn)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (!webReady) {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                    return
                }
                webView.evaluateJavascript("Boolean(window.__neuroHandleBack && window.__neuroHandleBack());") { res ->
                    if (res != "true") {
                        moveTaskToBack(true)
                    }
                }
            }
        })

        captureNotifIntent(intent)
        webView.loadUrl("https://$LOCAL_HOST/index.html")
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        captureNotifIntent(intent)
        if (webReady) {
            dispatchPendingNotifAction()
        }
    }

    private fun captureNotifIntent(intent: Intent?) {
        val action = intent?.getStringExtra(FocusTimerService.EXTRA_NOTIF_ACTION) ?: return
        intent.removeExtra(FocusTimerService.EXTRA_NOTIF_ACTION)
        if (action == "finish") {
            val snap = app.timerStore.pauseForFinishFromNotification()
            if (snap.active) {
                FocusTimerService.syncFromStore(applicationContext, true)
            }
        }
        pendingNotifAction = action
    }

    private fun dispatchPendingNotifAction() {
        val action = pendingNotifAction ?: return
        pendingNotifAction = null
        val stateJson = app.timerStore.get().toJson().toString()
        runOnUiThread {
            if (!webReady) {
                pendingNotifAction = action
                return@runOnUiThread
            }
            val aQ = JSONObject.quote(action)
            val sQ = JSONObject.quote(stateJson)
            webView.evaluateJavascript(
                "window.__neuroOnNotifAction && window.__neuroOnNotifAction($aQ, $sQ);",
                null
            )
        }
    }

    fun pushNativeTimerToJs(stateJson: String) {
        runOnUiThread {
            if (!webReady) return@runOnUiThread
            val sQ = JSONObject.quote(stateJson)
            webView.evaluateJavascript(
                "window.__neuroSyncNativeTimer && window.__neuroSyncNativeTimer($sQ);",
                null
            )
        }
    }

    override fun onResume() {
        super.onResume()
        app.syncManager.listener = this
        otaUpdater.onEvent = { evJson -> emitOtaEvent(evJson) }
        if (!timerReceiverRegistered) {
            val filter = IntentFilter(FocusTimerService.BROADCAST_TIMER_CHANGED)
            ContextCompat.registerReceiver(
                this,
                timerBroadcastReceiver,
                filter,
                ContextCompat.RECEIVER_NOT_EXPORTED
            )
            timerReceiverRegistered = true
        }
        pollHandler.removeCallbacks(livePollRunnable)
        pollHandler.postDelayed(livePollRunnable, LIVE_POLL_INTERVAL_MS)
        if (webReady) {
            val snap = app.timerStore.get()
            if (snap.active) pushNativeTimerToJs(snap.toJson().toString())
            dispatchPendingNotifAction()
            app.syncManager.requestAsyncSync(forceFullPull = false)
            otaUpdater.checkAsync(manual = false)
        }
    }

    override fun onPause() {
        super.onPause()
        pollHandler.removeCallbacks(livePollRunnable)
        if (timerReceiverRegistered) {
            runCatching { unregisterReceiver(timerBroadcastReceiver) }
            timerReceiverRegistered = false
        }
        // Flush active stopwatch state locally on backgrounding
        if (webReady) {
            runCatching {
                webView.evaluateJavascript("if (typeof persistSessionToDisk === 'function') persistSessionToDisk(false);", null)
            }
        }
    }

    override fun onDestroy() {
        pollHandler.removeCallbacks(livePollRunnable)
        if (timerReceiverRegistered) {
            runCatching { unregisterReceiver(timerBroadcastReceiver) }
            timerReceiverRegistered = false
        }
        otaUpdater.onEvent = null
        if (app.syncManager.listener === this) {
            app.syncManager.listener = null
        }
        webView.destroy()
        super.onDestroy()
    }

    private fun serveLocalPath(rawPath: String): WebResourceResponse {
        val cleanPath = if (rawPath == "/" || rawPath.isBlank()) "/index.html" else rawPath
        if (cleanPath == "/favicon.ico") {
            return WebResourceResponse("image/png", null, ByteArrayInputStream(ByteArray(0)))
        }
        val mediaPrefixes = listOf("/quiz-crops/", "/test-snapshots/", "/radar-previews/", "/quiz-pdfs/")
        for (prefix in mediaPrefixes) {
            if (cleanPath.startsWith(prefix)) {
                val bucket = prefix.trim('/')
                val fileName = cleanPath.removePrefix(prefix)
                return serveMedia(bucket, fileName)
            }
        }

        val assetRel = "web/" + cleanPath.trimStart('/')
        if (assetRel.contains("..")) return notFoundResponse()
        return try {
            val stream = assets.open(assetRel)
            WebResourceResponse(mimeFor(assetRel), "UTF-8", stream)
        } catch (exc: Exception) {
            android.util.Log.w("NeuroJS", "404 asset=$assetRel err=${exc.message}")
            notFoundResponse()
        }
    }

    private fun serveMedia(bucket: String, fileName: String): WebResourceResponse {
        if (!app.store.isSafeSegment(bucket) || !app.store.isSafeSegment(fileName)) {
            return notFoundResponse()
        }
        val mime = mimeFor(fileName)

        // 1. Cached locally from PC sync
        app.store.getCachedMediaFile(bucket, fileName)?.let { cached ->
            return runCatching {
                WebResourceResponse(mime, null, FileInputStream(cached))
            }.getOrElse { notFoundResponse() }
        }

        // 2. Bundled offline asset (e.g. quiz-crops shipped inside APK)
        runCatching {
            val stream = assets.open("media/$bucket/$fileName")
            return WebResourceResponse(mime, null, stream)
        }

        // 3. On-demand download & cache when PC is reachable
        val downloaded = app.syncManager.downloadAndCacheMedia(bucket, fileName)
        if (downloaded != null && downloaded.isNotEmpty()) {
            return WebResourceResponse(mime, null, ByteArrayInputStream(downloaded))
        }

        return notFoundResponse()
    }

    private fun notFoundResponse(): WebResourceResponse {
        return WebResourceResponse(
            "text/plain",
            "UTF-8",
            404,
            "Not Found",
            mapOf("Cache-Control" to "no-store"),
            ByteArrayInputStream(ByteArray(0))
        )
    }

    private fun mimeFor(path: String): String {
        val low = path.lowercase()
        return when {
            low.endsWith(".html") -> "text/html"
            low.endsWith(".css") -> "text/css"
            low.endsWith(".js") || low.endsWith(".mjs") -> "application/javascript"
            low.endsWith(".json") || low.endsWith(".webmanifest") -> "application/json"
            low.endsWith(".svg") -> "image/svg+xml"
            low.endsWith(".png") -> "image/png"
            low.endsWith(".webp") -> "image/webp"
            low.endsWith(".jpg") || low.endsWith(".jpeg") -> "image/jpeg"
            low.endsWith(".pdf") -> "application/pdf"
            low.endsWith(".woff2") -> "font/woff2"
            else -> "application/octet-stream"
        }
    }

    fun applySystemBarTheme(theme: String) {
        runOnUiThread {
            val isLight = theme == "light"
            val bg = if (isLight) Color.parseColor("#F4F2EC") else Color.parseColor("#131417")
            window.decorView.setBackgroundColor(bg)
            if (::rootContainer.isInitialized) rootContainer.setBackgroundColor(bg)
            webView.setBackgroundColor(bg)
            val ctrl = WindowInsetsControllerCompat(window, window.decorView)
            ctrl.isAppearanceLightStatusBars = isLight
            ctrl.isAppearanceLightNavigationBars = isLight
        }
    }

    fun applyKeepScreenOn(enabled: Boolean) {
        runOnUiThread {
            if (enabled) {
                window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            } else {
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
    }

    fun ensureNotificationPermissionOnce() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return
        if (askedNotifPerm.compareAndSet(false, true)) {
            runOnUiThread {
                notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    fun openExternalUrl(url: String) {
        runOnUiThread {
            runCatching {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                startActivity(intent)
            }
        }
    }

    override fun onSyncStatusChanged(statusJson: String) {
        runOnUiThread {
            if (!webReady) return@runOnUiThread
            val quoted = JSONObject.quote(statusJson)
            webView.evaluateJavascript("window.__neuroOnSyncStatus && window.__neuroOnSyncStatus($quoted);", null)
        }
    }

    override fun onSyncCompleted(infoJson: String) {
        runOnUiThread {
            if (!webReady) return@runOnUiThread
            val quoted = JSONObject.quote(infoJson)
            webView.evaluateJavascript("window.__neuroOnSyncComplete && window.__neuroOnSyncComplete($quoted);", null)
        }
    }

    override fun onTestResult(resultJson: String) {
        runOnUiThread {
            if (!webReady) return@runOnUiThread
            val quoted = JSONObject.quote(resultJson)
            webView.evaluateJavascript("window.__neuroOnTestResult && window.__neuroOnTestResult($quoted);", null)
        }
    }

    private fun emitOtaEvent(eventJson: String) {
        runOnUiThread {
            if (!webReady) return@runOnUiThread
            val quoted = JSONObject.quote(eventJson)
            webView.evaluateJavascript("window.__neuroOnOtaEvent && window.__neuroOnOtaEvent($quoted);", null)
        }
    }

    companion object {
        private const val LOCAL_HOST = "neuro-yks.local"
        private const val LIVE_POLL_INTERVAL_MS = 45_000L
    }
}
