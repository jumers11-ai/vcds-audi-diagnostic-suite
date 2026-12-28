package com.openvag.diag

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * JSONL session log, mirroring the live trip logs the Python scanner writes.
 * Stays in app-private storage: nothing leaves the device unless exported.
 */
class SessionLog(context: Context) {

    private val dir = File(context.getExternalFilesDir(null) ?: context.filesDir, "sessions")
    private val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
    private val file: File

    init {
        dir.mkdirs()
        file = File(dir, "session-$stamp.jsonl")
    }

    val path: String get() = file.absolutePath

    @Synchronized
    fun append(kind: String, payload: Map<String, Any?>) {
        try {
            val o = JSONObject()
            o.put("ts", System.currentTimeMillis())
            o.put("kind", kind)
            payload.forEach { (k, v) -> o.put(k, v ?: JSONObject.NULL) }
            file.appendText(o.toString() + "\n")
        } catch (e: Exception) {
            // Logging must never break a diagnostic session.
        }
    }

    fun listSessions(): List<File> =
        dir.listFiles()?.sortedByDescending { it.lastModified() } ?: emptyList()
}
