package com.krypton.jarvis

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.webkit.JavascriptInterface
import android.webkit.WebView
import org.json.JSONObject
import java.lang.ref.WeakReference
import java.util.Locale
import java.util.UUID

/**
 * Android-native continuous voice: SpeechRecognizer + TextToSpeech.
 * Primary voice path on device. Web Speech is only a desktop fallback.
 */
class VoiceController(activity: Activity) : TextToSpeech.OnInitListener {

    private val activityRef = WeakReference(activity)
    private val main = Handler(Looper.getMainLooper())
    private var tts: TextToSpeech? = null
    private var recognizer: SpeechRecognizer? = null
    private var webView: WeakReference<WebView>? = null

    @Volatile var voiceMode: Boolean = false
        private set
    @Volatile var paused: Boolean = false
        private set
    @Volatile var permissionDenied: Boolean = false
        private set
    @Volatile var ttsReady: Boolean = false
        private set
    @Volatile var ttsEnabled: Boolean = false
        private set

    private var destroyed = false
    private var listening = false
    private var speaking = false
    private var processing = false
    private var pendingListen = false
    private var lastTranscript = ""
    private var lastTranscriptAt = 0L
    private var lastUtteranceId = ""
    private var restartAttempts = 0
    @Volatile private var speechLocale: Locale = Locale.US
    @Volatile private var forceSpeak = false
    private var audioFocusRequest: AudioFocusRequest? = null
    private var hasAudioFocus = false
    private var pendingSpeakText: String? = null
    private var pendingSpeakForce = false

    fun attach(view: WebView) {
        webView = WeakReference(view)
    }

    fun create() {
        // Do not create SpeechRecognizer or TTS until they are actually used.
        // Holding either at Activity start pauses other apps' media on several OEMs.
    }

    fun onResume() {
        if (destroyed) return
        if (voiceMode && !paused && !speaking && !processing) {
            main.postDelayed({ startListeningInternal() }, 280)
        }
    }

    fun onPause() {
        stopListeningInternal()
        pendingListen = false
        destroyRecognizer()
        stopSpeakingInternal()
        abandonAudioFocus()
        if (!voiceMode) {
            releaseTtsIfIdle()
        }
    }

    fun destroy() {
        destroyed = true
        voiceMode = false
        pendingListen = false
        main.removeCallbacksAndMessages(null)
        stopListeningInternal()
        try {
            tts?.stop()
        } catch (_: Exception) {
        }
        try {
            tts?.shutdown()
        } catch (_: Exception) {
        }
        tts = null
        abandonAudioFocus()
        destroyRecognizer()
        webView = null
    }

    override fun onInit(status: Int) {
        ttsReady = status == TextToSpeech.SUCCESS
        if (ttsReady) {
            applyTtsVoice(Locale.US)
            try {
                tts?.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
            } catch (_: Exception) {
            }
            tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {
                    main.post {
                        speaking = true
                        emitState("SPEAKING")
                    }
                }

                override fun onDone(utteranceId: String?) {
                    main.post { finishSpeaking(utteranceId) }
                }

                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) {
                    main.post { finishSpeaking(utteranceId) }
                }

                override fun onError(utteranceId: String?, errorCode: Int) {
                    main.post { finishSpeaking(utteranceId) }
                }
            })
            pendingSpeakText?.let { queued ->
                val force = pendingSpeakForce
                pendingSpeakText = null
                pendingSpeakForce = false
                speakInternal(queued, force)
            }
        } else {
            pendingSpeakText = null
            pendingSpeakForce = false
            speaking = false
            emitError("tts-unavailable", "Android TTS is not ready.")
            emit("onSpeakDone", "true")
        }
        emitState(currentState())
        emitEngine()
    }

    fun available(): Boolean {
        val act = activityRef.get() ?: return false
        return !destroyed && SpeechRecognizer.isRecognitionAvailable(act)
    }

    fun requestPermissionIfNeeded(): Boolean {
        val act = activityRef.get() ?: return false
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            permissionDenied = false
            return true
        }
        act.requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), MainActivity.VOICE_REQUEST)
        return false
    }

    fun onPermissionResult(granted: Boolean) {
        permissionDenied = !granted
        if (granted) {
            rebuildRecognizer()
            emit("onPermission", "true")
            if (voiceMode && !paused) startListeningInternal()
        } else {
            voiceMode = false
            stopListeningInternal()
            emit("onPermission", "false")
            emitError("not-allowed", "Microphone permission denied. Use the text composer.")
            emitState("IDLE")
        }
    }

    fun setVoiceMode(on: Boolean) {
        main.post {
            voiceMode = on
            paused = false
            processing = false
            if (!on) {
                pendingListen = false
                forceSpeak = false
                stopListeningInternal()
                stopSpeakingInternal()
                destroyRecognizer()
                abandonAudioFocus()
                emitState("IDLE")
            } else {
                if (!requestPermissionIfNeeded()) {
                    emitState("IDLE")
                    return@post
                }
                if (!available()) {
                    emitError("service-not-allowed", "Android speech recognition is not available. Use the text composer.")
                    voiceMode = false
                    emitState("IDLE")
                    return@post
                }
                ensureTts()
                startListeningInternal()
            }
        }
    }

    fun startListeningFromJs() {
        main.post {
            processing = false
            startListeningInternal()
        }
    }

    fun stopListeningFromJs() {
        main.post { stopListeningInternal() }
    }

    fun pauseFromJs() {
        main.post {
            paused = true
            pendingListen = false
            stopListeningInternal()
            stopSpeakingInternal()
            emitState("PAUSED")
        }
    }

    fun speakFromJs(text: String) {
        main.post { speakInternal(text, false) }
    }

    fun speakForcedFromJs(text: String) {
        main.post { speakInternal(text, true) }
    }

    fun setTtsEnabled(on: Boolean) {
        main.post {
            ttsEnabled = on
            if (!on) {
                stopSpeakingInternal(emitDone = true)
            }
        }
    }

    fun stopSpeakingFromJs() {
        main.post { stopSpeakingInternal(emitDone = true) }
    }

    private fun startListeningInternal() {
        if (destroyed || !voiceMode || paused || speaking || processing) return
        val act = activityRef.get() ?: return
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissionIfNeeded()
            return
        }
        if (!available()) {
            emitError("service-not-allowed", "Speech recognition is unavailable.")
            return
        }
        if (recognizer == null) rebuildRecognizer()
        val rec = recognizer ?: return
        if (listening) return
        stopSpeakingInternal()
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, speechLocale.toString())
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, speechLocale.toLanguageTag())
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, act.packageName)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1800L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1200L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 400L)
        }
        try {
            listening = true
            rec.startListening(intent)
            emitState("LISTENING")
        } catch (_: Exception) {
            listening = false
            scheduleRecover(500)
        }
    }

    private fun stopListeningInternal() {
        listening = false
        try {
            recognizer?.stopListening()
        } catch (_: Exception) {
        }
        try {
            recognizer?.cancel()
        } catch (_: Exception) {
        }
    }

    private fun speakInternal(text: String, force: Boolean = false) {
        val clean = text.trim()
        processing = false
        stopListeningInternal()
        forceSpeak = force
        if (clean.isEmpty() || (!ttsEnabled && !force)) {
            speaking = false
            emit("onSpeakDone", "true")
            autoListenAfterTts()
            return
        }
        ensureTts()
        val engine = tts
        if (engine == null || !ttsReady) {
            pendingSpeakText = clean
            pendingSpeakForce = force
            speaking = true
            emitState("SPEAKING")
            return
        }
        lastUtteranceId = UUID.randomUUID().toString()
        speaking = true
        emitState("SPEAKING")
        requestTransientFocus()
        applyTtsVoice(localeForText(clean))
        val params = Bundle()
        val chunks = clean.split(Regex("(?<=[.!?।])\\s+")).map { it.trim() }.filter { it.isNotEmpty() }
        val spokenChunks = if (chunks.size <= 1) listOf(clean) else chunks.take(8)
        val ok = try {
            var code = TextToSpeech.ERROR
            spokenChunks.forEachIndexed { index, chunk ->
                val id = if (index == spokenChunks.lastIndex) lastUtteranceId else "${lastUtteranceId}-$index"
                val mode = if (index == 0) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
                code = engine.speak(chunk, mode, params, id)
            }
            code
        } catch (_: Exception) {
            TextToSpeech.ERROR
        }
        if (ok != TextToSpeech.SUCCESS) {
            speaking = false
            emit("onSpeakDone", "true")
            autoListenAfterTts()
        }
    }

    private fun stopSpeakingInternal(emitDone: Boolean = false) {
        val wasSpeaking = speaking
        speaking = false
        forceSpeak = false
        val hadPending = pendingSpeakText != null
        pendingSpeakText = null
        try {
            tts?.stop()
        } catch (_: Exception) {
        }
        if (emitDone && (hadPending || wasSpeaking)) {
            emit("onSpeakDone", "true")
        }
        if (!voiceMode && !listening) abandonAudioFocus()
    }

    private fun finishSpeaking(utteranceId: String?) {
        if (utteranceId != null && lastUtteranceId.isNotEmpty() && utteranceId != lastUtteranceId) return
        speaking = false
        forceSpeak = false
        emit("onSpeakDone", "true")
        if (!voiceMode) abandonAudioFocus()
        autoListenAfterTts()
    }

    private fun autoListenAfterTts() {
        if (destroyed || !voiceMode || paused || speaking || processing) {
            if (!voiceMode || paused) emitState(if (paused) "PAUSED" else "IDLE")
            return
        }
        emitState("IDLE")
        // after-tts: return to LISTENING only once utterance completion has fired.
        main.postDelayed({ startListeningInternal() }, 280)
    }

    private fun audioManager(): AudioManager? {
        val act = activityRef.get() ?: return null
        return act.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    }

    private fun requestTransientFocus() {
        val am = audioManager() ?: return
        if (hasAudioFocus) return
        try {
            val attrs = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
            val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(attrs)
                .setAcceptsDelayedFocusGain(false)
                .setWillPauseWhenDucked(false)
                .setOnAudioFocusChangeListener { }
                .build()
            audioFocusRequest = req
            hasAudioFocus = am.requestAudioFocus(req) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        } catch (_: Exception) {
            hasAudioFocus = false
        }
    }

    private fun abandonAudioFocus() {
        val am = audioManager() ?: return
        try {
            val req = audioFocusRequest
            if (req != null) am.abandonAudioFocusRequest(req)
        } catch (_: Exception) {
        }
        audioFocusRequest = null
        hasAudioFocus = false
    }

    private fun ensureTts() {
        if (destroyed || tts != null) return
        val act = activityRef.get() ?: return
        ttsReady = false
        tts = TextToSpeech(act.applicationContext, this)
    }

    private fun releaseTtsIfIdle() {
        if (voiceMode || speaking) return
        pendingSpeakText = null
        pendingSpeakForce = false
        try {
            tts?.stop()
        } catch (_: Exception) {
        }
        try {
            tts?.shutdown()
        } catch (_: Exception) {
        }
        tts = null
        ttsReady = false
    }

    private fun rebuildRecognizer() {
        destroyRecognizer()
        val act = activityRef.get() ?: return
        if (!SpeechRecognizer.isRecognitionAvailable(act)) return
        recognizer = SpeechRecognizer.createSpeechRecognizer(act).also {
            it.setRecognitionListener(listener)
        }
    }

    private fun destroyRecognizer() {
        listening = false
        try {
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
    }

    private fun scheduleRecover(delayMs: Long) {
        if (!voiceMode || paused || destroyed || speaking || processing) return
        restartAttempts += 1
        val wait = if (restartAttempts > 4) delayMs.coerceAtLeast(1600) else delayMs
        pendingListen = true
        main.postDelayed({
            pendingListen = false
            startListeningInternal()
        }, wait)
    }

    private fun currentState(): String {
        return when {
            paused -> "PAUSED"
            speaking -> "SPEAKING"
            processing -> "PROCESSING"
            listening -> "LISTENING"
            voiceMode -> "IDLE"
            else -> "IDLE"
        }
    }

    private fun emitState(state: String) {
        emit("onState", JSONObject.quote(state))
    }

    private fun emitEngine() {
        val payload = JSONObject()
            .put("engine", "android-native")
            .put("stt", available())
            .put("tts", ttsReady)
            .put("permissionDenied", permissionDenied)
            .toString()
        emit("onEngine", payload)
    }

    private fun emitError(code: String, message: String) {
        val payload = JSONObject()
            .put("error", code)
            .put("message", message)
            .toString()
        emit("onError", payload)
    }

    private fun emit(fn: String, args: String) {
        val view = webView?.get() ?: return
        val js = "window.KryptonNativeVoice&&window.KryptonNativeVoice.$fn($args)"
        view.post {
            try {
                view.evaluateJavascript(js, null)
            } catch (_: Exception) {
            }
        }
    }

    private val listener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {
            restartAttempts = 0
            emitState("LISTENING")
        }

        override fun onBeginningOfSpeech() {}

        override fun onRmsChanged(rmsdB: Float) {}

        override fun onBufferReceived(buffer: ByteArray?) {}

        override fun onEndOfSpeech() {}

        override fun onError(error: Int) {
            listening = false
            if (!voiceMode || paused || speaking) return
            val code = when (error) {
                SpeechRecognizer.ERROR_AUDIO -> "audio"
                SpeechRecognizer.ERROR_CLIENT -> "aborted"
                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "not-allowed"
                SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "network"
                SpeechRecognizer.ERROR_NO_MATCH -> "no-speech"
                SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "busy"
                SpeechRecognizer.ERROR_SERVER -> "server"
                SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "no-speech"
                else -> "error"
            }
            if (code == "not-allowed") {
                permissionDenied = true
                voiceMode = false
                emitError("not-allowed", "Microphone permission denied. Use the text composer.")
                emitState("IDLE")
                return
            }
            emitError(code, "Recognition error $error")
            val delay = when (code) {
                "no-speech" -> 450L
                "busy" -> 700L
                "network" -> 900L
                else -> 600L
            }
            scheduleRecover(delay)
        }

        override fun onResults(results: Bundle?) {
            listening = false
            val spoken = results
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
                .orEmpty()
            if (spoken.isEmpty()) {
                scheduleRecover(400)
                return
            }
            val now = System.currentTimeMillis()
            if (spoken.equals(lastTranscript, ignoreCase = true) && now - lastTranscriptAt < 1600) {
                scheduleRecover(400)
                return
            }
            lastTranscript = spoken
            lastTranscriptAt = now
            processing = true
            emitState("PROCESSING")
            emit("onTranscript", JSONObject.quote(spoken))
        }

        override fun onPartialResults(partialResults: Bundle?) {}

        override fun onEvent(eventType: Int, params: Bundle?) {}
    }

    inner class JsBridge {
        @JavascriptInterface
        fun available(): Boolean = this@VoiceController.available()

        @JavascriptInterface
        fun engine(): String = "android-native"

        @JavascriptInterface
        fun ttsReady(): Boolean = ttsReady

        @JavascriptInterface
        fun permissionDenied(): Boolean = permissionDenied

        @JavascriptInterface
        fun startListening() {
            startListeningFromJs()
        }

        @JavascriptInterface
        fun stopListening() {
            stopListeningFromJs()
        }

        @JavascriptInterface
        fun speak(text: String?) {
            speakFromJs(text ?: "")
        }

        @JavascriptInterface
        fun speakForced(text: String?) {
            speakForcedFromJs(text ?: "")
        }

        @JavascriptInterface
        fun stopSpeaking() {
            stopSpeakingFromJs()
        }

        @JavascriptInterface
        fun setVoiceMode(on: Boolean) {
            this@VoiceController.setVoiceMode(on)
        }

        @JavascriptInterface
        fun pause() {
            pauseFromJs()
        }

        @JavascriptInterface
        fun setTtsEnabled(on: Boolean) {
            this@VoiceController.setTtsEnabled(on)
        }

        @JavascriptInterface
        fun setLanguage(code: String?) {
            setLanguageFromJs(code ?: "auto")
        }

        @JavascriptInterface
        fun requestPermission() {
            main.post { requestPermissionIfNeeded() }
        }
    }

    fun setLanguageFromJs(code: String) {
        val next = when (code.trim().lowercase()) {
            "hi", "hi-in", "hindi", "hinglish" -> Locale("hi", "IN")
            "en", "en-us", "english" -> Locale.US
            else -> speechLocale
        }
        speechLocale = if (code.trim().lowercase() in setOf("auto", "")) speechLocale else next
        if (code.trim().lowercase() in setOf("hi", "hi-in", "hindi", "hinglish", "en", "en-us", "english")) {
            speechLocale = next
        }
        main.post { applyTtsVoice(speechLocale) }
    }

    private fun localeForText(text: String): Locale {
        val hindi = text.any { it in '\u0900'..'\u097F' } ||
            Regex("\\b(hai|kya|namaste|kaise|bhai|theek|accha|yaar)\\b", RegexOption.IGNORE_CASE).containsMatchIn(text)
        return if (hindi || speechLocale.language == "hi") Locale("hi", "IN") else Locale.US
    }

    private fun applyTtsVoice(locale: Locale) {
        val engine = tts ?: return
        try {
            val result = engine.setLanguage(locale)
            if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
                engine.language = Locale.US
            }
        } catch (_: Exception) {
            try { engine.language = Locale.US } catch (_: Exception) {}
        }
        try {
            engine.setPitch(0.9f)
            engine.setSpeechRate(0.96f)
        } catch (_: Exception) {}
        try {
            val voices = engine.voices ?: return
            val lang = locale.language
            val ranked = voices.sortedByDescending { voice ->
                val name = voice.name.lowercase()
                var score = voice.quality
                if (voice.locale.language.equals(lang, ignoreCase = true)) score += 40
                if (name.contains("male") || name.contains("ravi") || name.contains("david") || name.contains("daniel") ||
                    name.contains("thomas") || name.contains("mark")
                ) score += 28
                if (name.contains("tpd") || name.contains("iol") || name.contains("rbc") || name.contains("fis") ||
                    name.contains("-hid") || name.contains("hmd")
                ) score += 32
                if (name.contains("female") || name.contains("woman") || name.contains("zira") || name.contains("samantha") ||
                    name.contains("sfg") || name.contains("tpf") || name.contains("cfn")
                ) score -= 50
                try {
                    if (voice.latency > 0) score -= voice.latency / 50
                } catch (_: Exception) {
                }
                if (voice.isNetworkConnectionRequired) score -= 8
                score
            }
            if (ranked.isNotEmpty()) engine.voice = ranked.first()
        } catch (_: Exception) {
        }
    }
}
