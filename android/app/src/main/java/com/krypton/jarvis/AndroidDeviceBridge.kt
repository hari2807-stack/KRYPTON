package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.Settings
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject
import java.lang.ref.WeakReference

/**
 * Official Android API execution layer for KRYPTON Phase 20.
 *
 * Uses only public SDK APIs: CameraManager, AudioManager, Settings.System,
 * PackageManager, BatteryManager, Build, and public Settings/VIEW intents.
 * Does not use root, hidden APIs, or silent radio toggles.
 */
class AndroidDeviceBridge private constructor(private val app: Context) {

    @Volatile
    private var flashlightOn: Boolean = false

    @Volatile
    var hostActivity: WeakReference<Activity>? = null

    fun execute(raw: String): String {
        val command = try {
            JSONObject(raw)
        } catch (_: Exception) {
            return errorJson("device", "Invalid JSON command.").toString()
        }
        return execute(command).toString()
    }

    fun execute(command: JSONObject): JSONObject {
        val op = command.optString("op").ifBlank { command.optString("capability") }
        return when (op) {
            "flashlight" -> flashlight(command)
            "volume" -> volume(command)
            "brightness" -> brightness(command)
            "wifi" -> openSettingsPanel("wifi", command.opt("on"))
            "bluetooth" -> openSettingsPanel("bluetooth", command.opt("on"))
            "hotspot" -> openSettingsPanel("hotspot", command.opt("on"))
            "open_settings" -> openSettingsPanel(command.optString("panel", "settings"), null)
            "open_app" -> openApp(command.optString("name"), command.optString("package"))
            "open_url" -> openUrl(command.optString("url"))
            "device_status" -> deviceStatus()
            "permission_status" -> permissionStatus(command.optString("permission"))
            "request_permission" -> requestPermission(command.optString("permission"))
            "snapshot" -> deviceStatus().put("capability", "snapshot")
            else -> errorJson(op.ifBlank { "device" }, "Unknown device capability `$op`.")
        }
    }

    fun snapshot(): JSONObject = deviceStatus()

    fun health(): JSONObject {
        return JSONObject()
            .put("status", "ok")
            .put("android_bound", true)
            .put("runtime", "android")
            .put("bridge", "loopback")
            .put("package", app.packageName)
    }

    private fun flashlight(command: JSONObject): JSONObject {
        if (app.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            return JSONObject()
                .put("status", "needs_permission")
                .put("capability", "flashlight")
                .put("direct", true)
                .put("executed", false)
                .put("permission", Manifest.permission.CAMERA)
                .put("permission_intent", Manifest.permission.CAMERA)
                .put("flashlight", flashlightOn)
                .put("message", "Grant Camera permission to control the flashlight.")
        }
        val cameraId = torchCameraId()
            ?: return unavailable("flashlight", "No camera flash is available on this device.")
        val mode = command.optString("mode")
        val requested = if (mode.equals("toggle", ignoreCase = true)) {
            !flashlightOn
        } else if (command.has("on") && !command.isNull("on")) {
            command.optBoolean("on", true)
        } else {
            true
        }
        return try {
            cameraManager.setTorchMode(cameraId, requested)
            flashlightOn = requested
            JSONObject()
                .put("status", "executed")
                .put("capability", "flashlight")
                .put("direct", true)
                .put("executed", true)
                .put("flashlight", flashlightOn)
                .put("on", flashlightOn)
                .put("message", if (flashlightOn) "Flashlight on." else "Flashlight off.")
        } catch (exc: Exception) {
            unavailable("flashlight", "CameraManager.setTorchMode failed: ${exc.message}")
        }
    }

    private fun volume(command: JSONObject): JSONObject {
        val audio = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        var percent = if (command.has("percent") && !command.isNull("percent")) {
            command.optInt("percent")
        } else if (command.has("on") && !command.isNull("on") && !command.optBoolean("on")) {
            0
        } else {
            ((audio.getStreamVolume(AudioManager.STREAM_MUSIC) * 100.0) / max).toInt()
        }
        percent = percent.coerceIn(0, 100)
        val index = Math.round(percent * max / 100.0f)
        return try {
            audio.setStreamVolume(AudioManager.STREAM_MUSIC, index, 0)
            val applied = Math.round(audio.getStreamVolume(AudioManager.STREAM_MUSIC) * 100.0f / max)
            JSONObject()
                .put("status", "executed")
                .put("capability", "volume")
                .put("direct", true)
                .put("executed", true)
                .put("stream", "STREAM_MUSIC")
                .put("volume_percent", applied)
                .put("message", "Media volume set to $applied percent.")
        } catch (exc: Exception) {
            unavailable("volume", "AudioManager.setStreamVolume failed: ${exc.message}")
        }
    }

    private fun brightness(command: JSONObject): JSONObject {
        if (!Settings.System.canWrite(app)) {
            val result = launchIntent(
                capability = "brightness",
                intent = Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS).setData(
                    Uri.parse("package:${app.packageName}")
                ),
                settingsAction = Settings.ACTION_MANAGE_WRITE_SETTINGS,
                reason = "WRITE_SETTINGS is required to change brightness. Opening the official grant panel.",
            )
            if (command.has("percent") && !command.isNull("percent")) {
                result.put("requested_percent", command.optInt("percent"))
            }
            return result
        }
        val percent = if (command.has("percent") && !command.isNull("percent")) {
            command.optInt("percent")
        } else {
            currentBrightnessPercent()
        }.coerceIn(0, 100)
        val androidValue = Math.round(percent * 255 / 100.0f)
        return try {
            Settings.System.putInt(app.contentResolver, Settings.System.SCREEN_BRIGHTNESS_MODE, Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL)
            Settings.System.putInt(app.contentResolver, Settings.System.SCREEN_BRIGHTNESS, androidValue)
            hostActivity?.get()?.window?.let { window ->
                val layout = window.attributes
                layout.screenBrightness = percent / 100f
                window.attributes = layout
                window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
            JSONObject()
                .put("status", "executed")
                .put("capability", "brightness")
                .put("direct", true)
                .put("executed", true)
                .put("brightness_percent", percent)
                .put("android_value", androidValue)
                .put("message", "Brightness set to $percent percent.")
        } catch (exc: Exception) {
            unavailable("brightness", "Settings.System brightness write failed: ${exc.message}")
        }
    }

    private fun openSettingsPanel(panel: String, requested: Any?): JSONObject {
        val key = panel.trim().lowercase().ifBlank { "settings" }
        val action = settingsAction(key)
        val reason = when (key) {
            "wifi", "wi-fi" -> "Android 10+ blocks third-party Wi-Fi toggles. Opening official Wi-Fi settings."
            "bluetooth" -> "Modern Android APIs do not allow a normal app to silently enable Bluetooth. Opening official Bluetooth settings."
            "hotspot", "tether", "tethering" -> "Hotspot/tethering is privileged. Opening official tethering settings."
            else -> "Opening official Android settings panel `$action`."
        }
        val capability = when (key) {
            "wifi", "wi-fi", "bluetooth", "hotspot", "tether", "tethering" ->
                if (key in setOf("tether", "tethering")) "hotspot" else key.replace("wi-fi", "wifi")
            else -> "open_settings"
        }
        val result = launchIntent(
            capability = capability,
            intent = Intent(action),
            settingsAction = action,
            reason = reason,
            panel = key,
        )
        if (requested is Boolean) {
            result.put("requested", requested)
        }
        return result
    }

    private fun openApp(name: String, packageName: String): JSONObject {
        val label = name.trim().lowercase()
        val pkg = packageName.trim().ifBlank { knownPackage(label) ?: label }
        val launch = app.packageManager.getLaunchIntentForPackage(pkg)
        if (launch == null) {
            return JSONObject()
                .put("status", "not_installed")
                .put("capability", "open_app")
                .put("direct", true)
                .put("executed", false)
                .put("app", label.ifBlank { name })
                .put("package", pkg)
                .put("message", "App `${label.ifBlank { name }}` is not installed.")
        }
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            app.startActivity(launch)
            JSONObject()
                .put("status", "executed")
                .put("capability", "open_app")
                .put("direct", true)
                .put("executed", true)
                .put("app", label.ifBlank { name })
                .put("package", pkg)
                .put("intent", JSONObject()
                    .put("action", Intent.ACTION_MAIN)
                    .put("category", Intent.CATEGORY_LAUNCHER)
                    .put("package", pkg))
                .put("message", "Opened `$pkg`.")
        } catch (exc: Exception) {
            unavailable("open_app", "Unable to launch `$pkg`: ${exc.message}")
        }
    }

    private fun openUrl(raw: String): JSONObject {
        val url = normalizeHttpUrl(raw)
            ?: return JSONObject()
                .put("status", "denied")
                .put("capability", "open_url")
                .put("direct", false)
                .put("executed", false)
                .put("reason", "Only http(s) URLs can be opened. Autonomous website actions are not allowed.")
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            app.startActivity(intent)
            JSONObject()
                .put("status", "executed")
                .put("capability", "open_url")
                .put("direct", true)
                .put("executed", true)
                .put("url", url)
                .put("intent", JSONObject().put("action", Intent.ACTION_VIEW).put("url", url))
                .put("browsed", false)
                .put("autonomous", false)
                .put("message", "Opened $url in the device browser. No further site actions were taken.")
        } catch (exc: Exception) {
            unavailable("open_url", "Unable to open URL: ${exc.message}")
        }
    }

    private fun deviceStatus(): JSONObject {
        val battery = app.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val audio = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        val volume = Math.round(audio.getStreamVolume(AudioManager.STREAM_MUSIC) * 100.0f / max)
        val apps = JSONArray()
        installedLauncherPackages().forEach { apps.put(it) }
        val network = networkSnapshot()
        val memory = memorySnapshot()
        return JSONObject()
            .put("status", "executed")
            .put("capability", "device_status")
            .put("direct", true)
            .put("executed", true)
            .put("runtime", "android")
            .put("android_bound", true)
            .put("bridge", "android-native")
            .put("model", Build.MODEL)
            .put("manufacturer", Build.MANUFACTURER)
            .put("android_version", Build.VERSION.RELEASE)
            .put("sdk", Build.VERSION.SDK_INT)
            .put("battery_percent", battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY))
            .put("charging", battery.isCharging)
            .put("flashlight", flashlightOn)
            .put("volume_percent", volume)
            .put("brightness_percent", currentBrightnessPercent())
            .put("wifi_enabled", JSONObject.NULL)
            .put("wifi_connected", network.opt("wifi_connected"))
            .put("network_type", network.opt("network_type"))
            .put("memory_available_mb", memory.opt("available_mb"))
            .put("memory_total_mb", memory.opt("total_mb"))
            .put("bluetooth_enabled", JSONObject.NULL)
            .put("hotspot_enabled", JSONObject.NULL)
            .put("permissions", JSONObject()
                .put(Manifest.permission.CAMERA, app.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
                .put("android.permission.WRITE_SETTINGS", Settings.System.canWrite(app)))
            .put("installed_apps", apps)
            .put("message", "Read permitted device information only.")
    }

    private fun networkSnapshot(): JSONObject {
        val payload = JSONObject()
            .put("wifi_connected", JSONObject.NULL)
            .put("network_type", JSONObject.NULL)
        return try {
            val cm = app.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            val network = cm.activeNetwork
            val caps = network?.let { cm.getNetworkCapabilities(it) }
            if (caps == null) {
                payload.put("network_type", "offline")
                payload.put("wifi_connected", false)
                return payload
            }
            val wifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
            val cellular = caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
            val ethernet = caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
            payload.put("wifi_connected", wifi)
            payload.put(
                "network_type",
                when {
                    wifi -> "wifi"
                    cellular -> "cellular"
                    ethernet -> "ethernet"
                    else -> "other"
                },
            )
            payload
        } catch (_: Exception) {
            payload
        }
    }

    private fun memorySnapshot(): JSONObject {
        val payload = JSONObject()
            .put("available_mb", JSONObject.NULL)
            .put("total_mb", JSONObject.NULL)
        return try {
            val am = app.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
            val info = ActivityManager.MemoryInfo()
            am.getMemoryInfo(info)
            payload.put("available_mb", Math.round(info.availMem / 1024.0 / 1024.0))
            payload.put("total_mb", Math.round(info.totalMem / 1024.0 / 1024.0))
            payload
        } catch (_: Exception) {
            payload
        }
    }

    private fun permissionStatus(permission: String): JSONObject {
        val granted = when (permission) {
            "android.permission.WRITE_SETTINGS" -> Settings.System.canWrite(app)
            else -> app.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
        }
        return JSONObject()
            .put("status", "ok")
            .put("permission", permission)
            .put("granted", granted)
    }

    private fun requestPermission(permission: String): JSONObject {
        if (permission.isBlank()) {
            return errorJson("request_permission", "permission name is required")
        }
        val current = permissionStatus(permission)
        if (current.optBoolean("granted")) {
            return JSONObject()
                .put("status", "ok")
                .put("permission", permission)
                .put("granted", true)
        }
        if (permission == "android.permission.WRITE_SETTINGS") {
            return launchIntent(
                capability = "request_permission",
                intent = Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS).setData(Uri.parse("package:${app.packageName}")),
                settingsAction = Settings.ACTION_MANAGE_WRITE_SETTINGS,
                reason = "Android requires the user to grant WRITE_SETTINGS in the official Settings panel.",
            ).put("permission", permission).put("granted", false)
        }
        val activity = hostActivity?.get()
        if (activity != null && permission == Manifest.permission.CAMERA) {
            activity.runOnUiThread {
                activity.requestPermissions(arrayOf(Manifest.permission.CAMERA), CAMERA_REQUEST)
            }
            return JSONObject()
                .put("status", "needs_permission")
                .put("capability", "request_permission")
                .put("permission", permission)
                .put("granted", false)
                .put("executed", false)
                .put("message", "Waiting for the user to confirm the Android permission dialog.")
        }
        val details = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
            .setData(Uri.parse("package:${app.packageName}"))
        return launchIntent(
            capability = "request_permission",
            intent = details,
            settingsAction = Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            reason = "Open official app settings so the user can grant `$permission`.",
        ).put("permission", permission).put("granted", false)
    }

    private fun launchIntent(
        capability: String,
        intent: Intent,
        settingsAction: String,
        reason: String,
        panel: String? = null,
    ): JSONObject {
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val resolved = intent.resolveActivity(app.packageManager)
        if (resolved == null && settingsAction == "android.settings.TETHER_SETTINGS") {
            return launchIntent(
                capability = capability,
                intent = Intent(Settings.ACTION_WIRELESS_SETTINGS),
                settingsAction = Settings.ACTION_WIRELESS_SETTINGS,
                reason = reason,
                panel = panel,
            )
        }
        if (resolved == null) {
            return unavailable(capability, "No activity can handle `$settingsAction`.")
        }
        return try {
            app.startActivity(intent)
            val payload = JSONObject()
                .put("status", "opens_system_ui")
                .put("capability", capability)
                .put("direct", false)
                .put("executed", false)
                .put("settings_action", settingsAction)
                .put("intent", JSONObject().put("action", settingsAction).apply {
                    if (panel != null) put("panel", panel)
                })
                .put("reason", reason)
                .put("message", reason)
            if (panel != null) payload.put("panel", panel)
            payload
        } catch (exc: Exception) {
            unavailable(capability, "Unable to open `$settingsAction`: ${exc.message}")
        }
    }

    private fun settingsAction(panel: String): String {
        return when (panel) {
            "wifi", "wi-fi" -> Settings.ACTION_WIFI_SETTINGS
            "wireless" -> Settings.ACTION_WIRELESS_SETTINGS
            "bluetooth" -> Settings.ACTION_BLUETOOTH_SETTINGS
            "hotspot", "tether", "tethering" -> "android.settings.TETHER_SETTINGS"
            "display", "brightness" -> Settings.ACTION_DISPLAY_SETTINGS
            "sound" -> Settings.ACTION_SOUND_SETTINGS
            "apps", "app" -> Settings.ACTION_APPLICATION_SETTINGS
            "location" -> Settings.ACTION_LOCATION_SOURCE_SETTINGS
            "battery" -> Settings.ACTION_BATTERY_SAVER_SETTINGS
            "write_settings" -> Settings.ACTION_MANAGE_WRITE_SETTINGS
            else -> Settings.ACTION_SETTINGS
        }
    }

    private fun knownPackage(label: String): String? {
        return when (label) {
            "youtube", "yt" -> "com.google.android.youtube"
            "chrome", "browser" -> "com.android.chrome"
            "settings" -> "com.android.settings"
            "camera" -> "com.android.camera2"
            "github" -> "com.github.android"
            "maps" -> "com.google.android.apps.maps"
            "gmail" -> "com.google.android.gm"
            "phone" -> "com.android.dialer"
            "messages" -> "com.google.android.apps.messaging"
            else -> null
        }
    }

    private fun installedLauncherPackages(): List<String> {
        val query = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val resolved = app.packageManager.queryIntentActivities(query, 0)
        return resolved.map { it.activityInfo.packageName }.distinct().sorted()
    }

    private fun currentBrightnessPercent(): Int {
        return try {
            val raw = Settings.System.getInt(app.contentResolver, Settings.System.SCREEN_BRIGHTNESS)
            Math.round(raw * 100.0f / 255.0f).coerceIn(0, 100)
        } catch (_: Exception) {
            50
        }
    }

    private fun torchCameraId(): String? {
        var fallback: String? = null
        try {
            for (id in cameraManager.cameraIdList) {
                val characteristics = cameraManager.getCameraCharacteristics(id)
                val flash = characteristics.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
                if (!flash) continue
                val facing = characteristics.get(CameraCharacteristics.LENS_FACING)
                if (facing == CameraCharacteristics.LENS_FACING_BACK) return id
                if (fallback == null) fallback = id
            }
        } catch (_: Exception) {
            return fallback
        }
        return fallback
    }

    private val cameraManager: CameraManager
        get() = app.getSystemService(Context.CAMERA_SERVICE) as CameraManager

    private fun unavailable(capability: String, reason: String): JSONObject {
        return JSONObject()
            .put("status", "unavailable")
            .put("capability", capability)
            .put("direct", false)
            .put("executed", false)
            .put("reason", reason)
            .put("message", reason)
    }

    private fun errorJson(capability: String, reason: String): JSONObject {
        return JSONObject()
            .put("status", "denied")
            .put("capability", capability)
            .put("executed", false)
            .put("reason", reason)
    }

    private fun normalizeHttpUrl(raw: String): String? {
        var text = raw.trim()
        if (text.isEmpty()) return null
        if (" " in text && "://" !in text) return null
        if (!text.contains("://") && text.matches(Regex("[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}(/.*)?"))) {
            text = "https://$text"
        }
        val uri = try {
            Uri.parse(text)
        } catch (_: Exception) {
            return null
        }
        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null
        if (uri.host.isNullOrBlank()) return null
        return text
    }

    companion object {
        const val CAMERA_REQUEST = 20
        const val BRIDGE_HOST = "127.0.0.1"
        const val BRIDGE_PORT = 8765

        @Volatile
        private var instance: AndroidDeviceBridge? = null

        @JvmStatic
        fun getInstance(): AndroidDeviceBridge {
            return instance ?: throw IllegalStateException("AndroidDeviceBridge is not initialized")
        }

        fun init(context: Context): AndroidDeviceBridge {
            val created = AndroidDeviceBridge(context.applicationContext)
            instance = created
            return created
        }
    }
}
