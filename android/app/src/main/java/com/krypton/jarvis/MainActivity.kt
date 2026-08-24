package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Bundle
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
    private var pendingWebPermission: PermissionRequest? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        webView = findViewById(R.id.webview)

        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        status.text = getString(R.string.agent_starting)

        voice = VoiceController(this)
        voice.create()
        voice.attach(webView)

        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        webView.addJavascriptInterface(voice.JsBridge(), "KryptonAndroidVoice")
        webView.webViewClient = WebViewClient()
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

    private fun waitForAgentThenLoad() {
        thread(name = "krypton-wait-agent", isDaemon = true) {
            var tries = 0
            while (tries < 80) {
                if (agentHealthy()) {
                    runOnUiThread {
                        status.text = getString(R.string.agent_ready)
                        webView.loadUrl(AGENT_URL)
                    }
                    return@thread
                }
                val err = AgentService.lastError
                if (err.isNotBlank()) {
                    runOnUiThread { status.text = getString(R.string.agent_start_failed, err) }
                    return@thread
                }
                tries += 1
                try {
                    Thread.sleep(250)
                } catch (_: InterruptedException) {
                    return@thread
                }
            }
            runOnUiThread { status.text = getString(R.string.agent_start_timeout) }
        }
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

    companion object {
        const val AGENT_URL = "http://127.0.0.1:8000/"
        const val VOICE_REQUEST = 21
    }
}
