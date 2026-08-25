package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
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
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        webView = findViewById(R.id.webview)

        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        status.visibility = View.VISIBLE
        status.text = getString(R.string.agent_starting)

        voice = VoiceController(this)
        voice.create()
        voice.attach(webView)

        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = true
        settings.allowContentAccess = true
        settings.allowFileAccess = false
        settings.allowFileAccessFromFileURLs = false
        settings.allowUniversalAccessFromFileURLs = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
        }
        webView.addJavascriptInterface(voice.JsBridge(), "KryptonAndroidVoice")
        webView.addJavascriptInterface(AppBridge(), "KryptonAndroid")
        webView.webViewClient = WebViewClient()
        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                val needed = ArrayList<String>()
                if (request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE) &&
                    checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED
                ) {
                    needed.add(Manifest.permission.RECORD_AUDIO)
                }
                if (request.resources.contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE) &&
                    checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED
                ) {
                    needed.add(Manifest.permission.CAMERA)
                }
                if (needed.isNotEmpty()) {
                    pendingWebPermission = request
                    requestPermissions(needed.toTypedArray(), MEDIA_REQUEST)
                    return
                }
                runOnUiThread { grantWebResources(request) }
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?,
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                    putExtra(
                        Intent.EXTRA_MIME_TYPES,
                        arrayOf(
                            "image/*",
                            "application/pdf",
                            "text/*",
                            "application/json",
                            "text/csv",
                            "text/markdown",
                            "application/javascript",
                            "*/*",
                        ),
                    )
                }
                return try {
                    startActivityForResult(Intent.createChooser(intent, "Attach file"), FILE_CHOOSER_REQUEST)
                    true
                } catch (_: Exception) {
                    this@MainActivity.filePathCallback = null
                    filePathCallback?.onReceiveValue(null)
                    false
                }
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
        if (::webView.isInitialized) {
            webView.evaluateJavascript(
                "(function(){if(window.KryptonHands&&window.KryptonHands.stop){window.KryptonHands.stop();}if(window.KryptonReleaseMedia){window.KryptonReleaseMedia();}return true;})()",
                null,
            )
        }
        super.onPause()
    }

    override fun onStop() {
        if (::voice.isInitialized) voice.onPause()
        super.onStop()
    }

    override fun onDestroy() {
        filePathCallback?.onReceiveValue(null)
        filePathCallback = null
        if (::voice.isInitialized) voice.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != FILE_CHOOSER_REQUEST) return
        val callback = filePathCallback
        filePathCallback = null
        if (callback == null) return
        if (resultCode != RESULT_OK || data == null) {
            callback.onReceiveValue(null)
            return
        }
        val uris = ArrayList<Uri>()
        data.clipData?.let { clip ->
            for (index in 0 until clip.itemCount) {
                clip.getItemAt(index)?.uri?.let { uris.add(it) }
            }
        }
        data.data?.let { uri ->
            if (uri !in uris) uris.add(uri)
        }
        uris.forEach { uri ->
            try {
                contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            } catch (_: Exception) {
            }
        }
        callback.onReceiveValue(if (uris.isEmpty()) null else uris.toTypedArray())
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (::webView.isInitialized) {
            webView.evaluateJavascript(
                "(function(){if(window.KryptonExit&&window.KryptonExit.request){window.KryptonExit.request();return true;}return false;})()",
            ) { result ->
                if (result == "false" || result == "null") confirmExitNative()
            }
        } else {
            confirmExitNative()
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == VOICE_REQUEST) {
            val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
            val request = pendingWebPermission
            pendingWebPermission = null
            if (::voice.isInitialized) voice.onPermissionResult(granted)
            if (request != null) {
                if (granted) grantWebResources(request) else request.deny()
            }
            if (!granted) {
                status.visibility = View.VISIBLE
                status.text = getString(R.string.voice_permission_denied)
            }
            return
        }
        if (requestCode == MEDIA_REQUEST) {
            val request = pendingWebPermission
            pendingWebPermission = null
            if (request == null) return
            val allowed = request.resources.filter { resource ->
                when (resource) {
                    PermissionRequest.RESOURCE_AUDIO_CAPTURE ->
                        checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
                    PermissionRequest.RESOURCE_VIDEO_CAPTURE ->
                        checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                    else -> true
                }
            }
            if (allowed.isNotEmpty()) {
                request.grant(allowed.toTypedArray())
            } else {
                request.deny()
            }
        }
    }

    private fun grantWebResources(request: PermissionRequest) {
        val allowed = request.resources.filter { resource ->
            when (resource) {
                PermissionRequest.RESOURCE_AUDIO_CAPTURE ->
                    checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
                PermissionRequest.RESOURCE_VIDEO_CAPTURE ->
                    checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                else -> true
            }
        }
        if (allowed.isNotEmpty()) request.grant(allowed.toTypedArray()) else request.deny()
    }

    private fun confirmExitNative() {
        AlertDialog.Builder(this)
            .setMessage(getString(R.string.exit_confirm))
            .setNegativeButton(getString(R.string.exit_cancel), null)
            .setPositiveButton(getString(R.string.exit_yes)) { _, _ -> shutdownAndFinish() }
            .show()
    }

    private fun shutdownAndFinish() {
        if (::webView.isInitialized) {
            webView.evaluateJavascript(
                "(function(){if(window.KryptonHands&&window.KryptonHands.stop){window.KryptonHands.stop();}if(window.KryptonReleaseMedia){window.KryptonReleaseMedia();}return true;})()",
                null,
            )
        }
        if (::voice.isInitialized) voice.destroy()
        try {
            stopService(Intent(this, AgentService::class.java))
        } catch (_: Exception) {
        }
        finish()
    }

    private inner class AppBridge {
        @JavascriptInterface
        fun exitApp() {
            runOnUiThread { shutdownAndFinish() }
        }

        @JavascriptInterface
        fun saveSecret(name: String?, value: String?) {
            val key = name?.trim().orEmpty()
            if (key.isEmpty()) return
            SecureStore.put(this@MainActivity, key, value ?: "")
        }
    }

    private fun waitForAgentThenLoad() {
        thread(name = "krypton-wait-agent", isDaemon = true) {
            var tries = 0
            while (tries < 80) {
                if (agentHealthy()) {
                    runOnUiThread {
                        status.visibility = View.GONE
                        status.text = getString(R.string.agent_ready)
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

    companion object {
        const val AGENT_URL = "http://127.0.0.1:8000/"
        const val VOICE_REQUEST = 21
        const val MEDIA_REQUEST = 22
        const val FILE_CHOOSER_REQUEST = 23
    }
}
