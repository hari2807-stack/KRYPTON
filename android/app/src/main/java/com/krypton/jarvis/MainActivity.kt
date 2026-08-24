package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.TextView
import java.lang.ref.WeakReference
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var webView: WebView
    private lateinit var voice: VoiceController
    private var splash: View? = null
    private var splashStatus: TextView? = null
    private var pendingWebPermission: PermissionRequest? = null
    private var pageLoaded = false
    private var agentReady = false
    private var splashHidden = false
    private val main = Handler(Looper.getMainLooper())
    private val createdAt = System.currentTimeMillis()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        webView = findViewById(R.id.webview)
        splash = findViewById(R.id.splash)
        splashStatus = findViewById(R.id.splash_status)

        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        status.text = getString(R.string.agent_starting)
        splashStatus?.text = getString(R.string.agent_starting)

        voice = VoiceController(this)
        voice.create()
        voice.attach(webView)

        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        webView.addJavascriptInterface(voice.JsBridge(), "KryptonAndroidVoice")
        webView.addJavascriptInterface(ExitBridge(), "KryptonAndroidShell")
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                pageLoaded = true
                maybeHideSplash()
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                val needsAudio = request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                if (needsAudio && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    pendingWebPermission = request
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), VOICE_REQUEST)
                    return
                }
                runOnUiThread { request.grant(request.resources) }
            }
        }
        waitForAgentThenLoad()
    }

    override fun onResume() {
        super.onResume()
        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        if (::voice.isInitialized) voice.onResume()
    }

    override fun onPause() {
        if (::voice.isInitialized) voice.onPause()
        super.onPause()
    }

    override fun onDestroy() {
        if (::voice.isInitialized) voice.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        confirmExit()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == VOICE_REQUEST) {
            val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
            val request = pendingWebPermission
            pendingWebPermission = null
            if (::voice.isInitialized) voice.onPermissionResult(granted)
            if (granted && request != null) {
                request.grant(request.resources)
            } else {
                request?.deny()
                if (!granted) {
                    status.text = getString(R.string.voice_permission_denied)
                }
            }
        }
    }

    private fun confirmExit() {
        AlertDialog.Builder(this)
            .setMessage(R.string.exit_title)
            .setNegativeButton(R.string.exit_cancel) { dialog, _ -> dialog.dismiss() }
            .setPositiveButton(R.string.exit_confirm) { _, _ -> finishAffinity() }
            .setCancelable(true)
            .show()
    }

    private fun waitForAgentThenLoad() {
        thread(name = "krypton-wait-agent", isDaemon = true) {
            var tries = 0
            while (tries < 80) {
                if (agentHealthy()) {
                    runOnUiThread {
                        agentReady = true
                        status.text = getString(R.string.agent_ready)
                        splashStatus?.text = getString(R.string.splash_ready)
                        webView.loadUrl(AGENT_URL)
                    }
                    return@thread
                }
                val err = AgentService.lastError
                if (err.isNotBlank()) {
                    runOnUiThread {
                        status.visibility = View.VISIBLE
                        status.text = getString(R.string.agent_start_failed, err)
                        splashStatus?.text = getString(R.string.agent_start_failed, err)
                    }
                    return@thread
                }
                tries += 1
                try {
                    Thread.sleep(250)
                } catch (_: InterruptedException) {
                    return@thread
                }
            }
            runOnUiThread {
                status.visibility = View.VISIBLE
                status.text = getString(R.string.agent_start_timeout)
                splashStatus?.text = getString(R.string.agent_start_timeout)
            }
        }
    }

    private fun maybeHideSplash() {
        if (splashHidden || !pageLoaded) return
        val elapsed = System.currentTimeMillis() - createdAt
        val wait = (MIN_SPLASH_MS - elapsed).coerceAtLeast(0L)
        main.postDelayed({
            if (splashHidden) return@postDelayed
            splashHidden = true
            splash?.animate()?.alpha(0f)?.setDuration(420)?.withEndAction {
                splash?.visibility = View.GONE
            }?.start()
        }, wait)
    }

    private fun agentHealthy(): Boolean {
        return try {
            val conn = URL(AGENT_URL + "health").openConnection() as HttpURLConnection
            conn.connectTimeout = 400
            conn.readTimeout = 400
            conn.requestMethod = "GET"
            conn.responseCode == 200
        } catch (_: Exception) {
            false
        }
    }

    inner class ExitBridge {
        @android.webkit.JavascriptInterface
        fun confirmExit() {
            runOnUiThread { this@MainActivity.confirmExit() }
        }
    }

    companion object {
        const val AGENT_URL = "http://127.0.0.1:8000/"
        const val VOICE_REQUEST = 21
        const val MIN_SPLASH_MS = 1400L
    }
}
