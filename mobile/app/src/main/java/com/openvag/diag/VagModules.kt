package com.openvag.diag

import android.content.Context
import org.json.JSONObject

/**
 * VAG UDS request/response CAN ID map, generated from docs/vag_uds_can_ids.md.
 * Engine control is 0x7E0/0x7E8; every other module has its own pair.
 */
data class VagModule(
    val name: String,
    val request: String,
    val response: String,
    val requestAll: String,
    val responseAll: String
) {
    /** Strips the ODIS "LL_...UDS" wrapper for display. */
    val friendlyName: String
        get() = name.removePrefix("LL_").removeSuffix("UDS")
            .replace(Regex("(?<=[a-z])(?=[A-Z])"), " ")
            .trim()
}

object VagModules {
    /** Modules offered first on the scan screen. */
    val COMMON_REQUEST_IDS = listOf("0x7E0", "0x7E1", "0x713", "0x714", "0x710", "0x715", "0x70E")

    fun load(context: Context): List<VagModule> = try {
        val root = JSONObject(
            context.assets.open("vag_uds_modules.json").bufferedReader().use { it.readText() }
        )
        val arr = root.getJSONArray("modules")
        (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            VagModule(
                name = o.optString("name"),
                request = o.optString("request"),
                response = o.optString("response"),
                requestAll = o.optString("requestAll"),
                responseAll = o.optString("responseAll")
            )
        }
    } catch (e: Exception) {
        emptyList()
    }
}
