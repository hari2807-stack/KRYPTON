package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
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
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        webView = findViewById(R.id.webview)

        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        status.visibility = View.GONE

        voice = VoiceController(this)
        voice.create()
        voice.attach(webView)

        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = true
        settings.mediaPlaybackRequiresUserGesture = false
        webView.addJavascriptInterface(voice.JsBridge(), "KryptonAndroidVoice")
        webView.addJavascriptInterface(HostBridge(), "KryptonAndroid")
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                status.visibility = View.GONE
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                val needsAudio = request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                val needsCamera = request.resources.contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE)
                val missing = mutableListOf<String>()
                if (needsAudio && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    missing += Manifest.permission.RECORD_AUDIO
                }
                if (needsCamera && checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                    missing += Manifest.permission.CAMERA
                }
                if (missing.isNotEmpty()) {
                    pendingWebPermission = request
                    requestPermissions(missing.toTypedArray(), VOICE_REQUEST)
                    return
                }
                runOnUiThread { request.grant(request.resources) }
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?,
            ): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = filePathCallback
                return try {
                    startActivityForResult(fileChooserParams?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                        type = "*/*"
                        addCategory(Intent.CATEGORY_OPENABLE)
                        putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                    }, FILE_REQUEST)
                    true
                } catch (_: Exception) {
                    fileCallback = null
                    filePathCallback?.onReceiveValue(null)
                    false
                }
            }
        }
        waitForAgentThenLoad()
    }

    override fun onBackPressed() {
        AlertDialog.Builder(this)
            .setMessage(R.string.exit_prompt)
            .setNegativeButton(R.string.exit_cancel) { dialog, _ -> dialog.dismiss() }
            .setPositiveButton(R.string.exit_confirm) { _, _ -> finish() }
            .show()
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != FILE_REQUEST) return
        val result = WebChromeClient.FileChooserParams.parseResult(resultCode, data)
        fileCallback?.onReceiveValue(result)
        fileCallback = null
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
            val granted = grantResults.isNotEmpty() && grantResults.all { it == PackageManager.PERMISSION_GRANTED }
            val request = pendingWebPermission
            pendingWebPermission = null
            if (::voice.isInitialized && permissions.contains(Manifest.permission.RECORD_AUDIO)) {
                val audioGranted = permissions.indices.any {
                    permissions[it] == Manifest.permission.RECORD_AUDIO && grantResults.getOrNull(it) == PackageManager.PERMISSION_GRANTED
                }
                voice.onPermissionResult(audioGranted)
            }
            if (granted && request != null) {
                request.grant(request.resources)
            } else {
                request?.deny()
                if (!granted) {
                    status.visibility = View.VISIBLE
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
                        status.visibility = View.GONE
                        webView.loadUrl(AGENT_URL)
                    }
                    return@thread
                }
                val err = AgentService.lastError
                if (err.isNotBlank()) {
                    runOnUiThread {
                        status.visibility = View.VISIBLE
                        status.text = getString(R.string.agent_start_failed, err)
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
            }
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

    inner class HostBridge {
        @JavascriptInterface
        fun exit() {
            runOnUiThread { finish() }
        }

        @JavascriptInterface
        fun confirmExit() {
            runOnUiThread { onBackPressed() }
        }
    }

    companion object {
        const val AGENT_URL = "http://127.0.0.1:8000/"
        const val VOICE_REQUEST = 21
        const val FILE_REQUEST = 22
    }
}
