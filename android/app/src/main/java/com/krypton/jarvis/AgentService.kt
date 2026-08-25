package com.krypton.jarvis

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * In-process KRYPTON agent. Serves the bundled frontend and local reasoner on
 * 127.0.0.1:8000 so the APK does not need a separately running Python server.
 */
class AgentService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
        startForeground(NOTIFICATION_ID, notification("Starting local KRYPTON agent…"))
        if (started.compareAndSet(false, true)) {
            thread(name = "krypton-embedded-agent", isDaemon = true) {
                try {
                    if (!Python.isStarted()) {
                        Python.start(AndroidPlatform(applicationContext))
                    }
                    val dataDir = File(filesDir, "krypton-data").apply { mkdirs() }
                    val www = extractWww()
                    val py = Python.getInstance()
                    py.getModule("krypton_android").callAttr(
                        "start",
                        dataDir.absolutePath,
                        www.absolutePath,
                        "127.0.0.1",
                        8000,
                    )
                } catch (exc: Exception) {
                    lastError = exc.message ?: "Embedded agent failed to start."
                    val manager = getSystemService(NotificationManager::class.java)
                    manager.notify(NOTIFICATION_ID, notification("Local agent failed: $lastError"))
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_NOT_STICKY
    }

    private fun extractWww(): File {
        val dest = File(filesDir, "www")
        copyAssetDir(this, "www", dest)
        return dest
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(CHANNEL_ID, "KRYPTON agent", NotificationManager.IMPORTANCE_MIN)
        channel.setShowBadge(false)
        channel.setSound(null, null)
        channel.enableVibration(false)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            channel.setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    private fun notification(text: String): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            builder.setCategory(Notification.CATEGORY_SERVICE)
        }
        builder.setDefaults(0)
        return builder
            .setContentTitle("KRYPTON")
            .setContentText(text)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setOngoing(true)
            .setSound(null)
            .setOnlyAlertOnce(true)
            .build()
    }

    companion object {
        const val CHANNEL_ID = "krypton-agent"
        const val NOTIFICATION_ID = 21
        private val started = AtomicBoolean(false)

        @Volatile
        var lastError: String = ""

        fun copyAssetDir(context: Context, assetPath: String, dest: File) {
            dest.mkdirs()
            val children = context.assets.list(assetPath) ?: return
            for (name in children) {
                val childAsset = if (assetPath.isEmpty()) name else "$assetPath/$name"
                val nested = context.assets.list(childAsset)
                if (nested != null && nested.isNotEmpty()) {
                    copyAssetDir(context, childAsset, File(dest, name))
                } else {
                    context.assets.open(childAsset).use { input ->
                        File(dest, name).outputStream().use { output -> input.copyTo(output) }
                    }
                }
            }
        }
    }
}
