package com.krypton.jarvis

import android.app.Application
import android.content.Intent
import android.os.Build
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

class KryptonApp : Application() {
    lateinit var bridge: AndroidDeviceBridge
        private set
    lateinit var server: BridgeServer
        private set

    override fun onCreate() {
        super.onCreate()
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
        bridge = AndroidDeviceBridge.init(this)
        server = BridgeServer(bridge)
        server.start()
        val agent = Intent(this, AgentService::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            startForegroundService(agent)
        } else {
            startService(agent)
        }
    }
}
