package com.krypton.jarvis

import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.charset.StandardCharsets
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * Loopback-only JSON bridge so the existing local Python agent can call
 * official Android APIs without a cloud server.
 */
class BridgeServer(private val bridge: AndroidDeviceBridge) {
    private val running = AtomicBoolean(false)
    private var server: ServerSocket? = null

    fun start() {
        if (!running.compareAndSet(false, true)) return
        thread(name = "krypton-android-bridge", isDaemon = true) {
            try {
                val socket = ServerSocket(AndroidDeviceBridge.BRIDGE_PORT, 8, InetAddress.getByName(AndroidDeviceBridge.BRIDGE_HOST))
                server = socket
                while (running.get()) {
                    val client = try {
                        socket.accept()
                    } catch (_: Exception) {
                        break
                    }
                    thread(name = "krypton-bridge-client", isDaemon = true) {
                        handle(client)
                    }
                }
            } catch (_: Exception) {
                running.set(false)
            }
        }
    }

    fun stop() {
        running.set(false)
        try {
            server?.close()
        } catch (_: Exception) {
        }
    }

    private fun handle(client: Socket) {
        client.soTimeout = 8000
        client.use { socket ->
            val input = BufferedReader(InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8))
            val requestLine = input.readLine() ?: return
            val parts = requestLine.split(" ")
            if (parts.size < 2) {
                write(socket, 400, """{"status":"denied","reason":"Malformed request"}""")
                return
            }
            val method = parts[0]
            val path = parts[1].substringBefore("?")
            var contentLength = 0
            while (true) {
                val header = input.readLine() ?: break
                if (header.isEmpty()) break
                val idx = header.indexOf(':')
                if (idx > 0 && header.substring(0, idx).equals("Content-Length", ignoreCase = true)) {
                    contentLength = header.substring(idx + 1).trim().toIntOrNull() ?: 0
                }
            }
            val body = if (contentLength > 0) {
                val chars = CharArray(contentLength)
                var read = 0
                while (read < contentLength) {
                    val n = input.read(chars, read, contentLength - read)
                    if (n < 0) break
                    read += n
                }
                String(chars, 0, read)
            } else {
                ""
            }
            when {
                method == "GET" && path == "/health" -> write(socket, 200, bridge.health().toString())
                method == "GET" && (path == "/snapshot" || path == "/") -> write(socket, 200, bridge.snapshot().toString())
                method == "POST" && path == "/execute" -> {
                    val payload = if (body.isBlank()) JSONObject() else JSONObject(body)
                    write(socket, 200, bridge.execute(payload).toString())
                }
                else -> write(socket, 404, """{"status":"denied","reason":"Unknown bridge path"}""")
            }
        }
    }

    private fun write(socket: Socket, status: Int, body: String) {
        val reason = if (status == 200) "OK" else if (status == 404) "Not Found" else "Bad Request"
        val bytes = body.toByteArray(StandardCharsets.UTF_8)
        val writer = BufferedWriter(OutputStreamWriter(socket.getOutputStream(), StandardCharsets.UTF_8))
        writer.write("HTTP/1.1 $status $reason\r\n")
        writer.write("Content-Type: application/json; charset=utf-8\r\n")
        writer.write("Content-Length: ${bytes.size}\r\n")
        writer.write("Connection: close\r\n\r\n")
        writer.flush()
        socket.getOutputStream().write(bytes)
        socket.getOutputStream().flush()
    }
}
