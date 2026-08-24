package com.krypton.jarvis

import android.app.Application

class KryptonApp : Application() {
    lateinit var bridge: AndroidDeviceBridge
        private set
    lateinit var server: BridgeServer
        private set

    override fun onCreate() {
        super.onCreate()
        bridge = AndroidDeviceBridge.init(this)
        server = BridgeServer(bridge)
        server.start()
    }
}
