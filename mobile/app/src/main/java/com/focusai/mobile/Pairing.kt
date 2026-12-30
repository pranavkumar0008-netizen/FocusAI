package com.focusai.mobile

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Everything the phone needs from the QR code shown on the PC. */
data class PairingCode(
    val computerName: String,
    val hosts: List<String>,
    val port: Int,
    val certificateSha256: String,
    val code: String,
)

/** Returns null when the scanned code is not a FocusAI pairing code. */
fun parsePairingCode(text: String): PairingCode? = try {
    val json = JSONObject(text)
    val hosts = json.getJSONArray("hosts").strings()
    val certificate = json.getString("cert").lowercase()
    if (json.getInt("v") != 1 || hosts.isEmpty() || !hosts.all(::isPrivateIpv4) ||
        !Regex("[0-9a-f]{64}").matches(certificate) || json.getInt("port") !in 1..65535
    ) {
        null
    } else {
        PairingCode(
            json.optString("name").ifBlank { "your PC" }, hosts, json.getInt("port"),
            certificate, json.getString("code"),
        )
    }
} catch (_: JSONException) {
    null
}

fun JSONArray.strings(): List<String> = List(length()) { getString(it) }

/** A pairing code may only point at the local network. */
fun isPrivateIpv4(host: String): Boolean {
    val parts = host.split(".").map { part ->
        part.toIntOrNull()?.takeIf { it in 0..255 && it.toString() == part } ?: return false
    }
    if (parts.size != 4) return false
    return parts[0] == 10 || (parts[0] == 172 && parts[1] in 16..31) ||
        (parts[0] == 192 && parts[1] == 168)
}
