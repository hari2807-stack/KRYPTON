package com.krypton.jarvis

import android.app.Activity
import android.os.Bundle
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.TextView
import java.lang.ref.WeakReference

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var webView: WebView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        status = findViewById(R.id.status)
        webView = findViewById(R.id.webview)

        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
        status.text = getString(R.string.bridge_ready)

        webView.webViewClient = WebViewClient()
        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        webView.loadUrl(AGENT_URL)
        status.postDelayed({
            if (webView.url == AGENT_URL || webView.url?.startsWith("http://127.0.0.1:8000") == true) {
                return@postDelayed
            }
            status.text = getString(R.string.agent_hint)
        }, 2500)
    }

    override fun onResume() {
        super.onResume()
        val app = application as KryptonApp
        app.bridge.hostActivity = WeakReference(this)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
    }

    companion object {
        const val AGENT_URL = "http://127.0.0.1:8000/"
    }
}
