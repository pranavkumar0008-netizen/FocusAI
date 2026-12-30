package com.focusai.mobile

import android.content.Context
import androidx.core.content.edit
import org.json.JSONArray

data class PairedPc(
    val name: String,
    val hosts: List<String>,
    val port: Int,
    val certificateSha256: String,
    val token: String,
)

/** App-private storage for the paired PC and how far usage has been synced. */
class PcStore(context: Context) {
    private val preferences = context.getSharedPreferences("pc", Context.MODE_PRIVATE)

    fun load(): PairedPc? {
        val token = preferences.getString("token", null) ?: return null
        return PairedPc(
            preferences.getString("name", null) ?: "your PC",
            JSONArray(preferences.getString("hosts", "[]")).strings(),
            preferences.getInt("port", 0),
            preferences.getString("cert", null).orEmpty(),
            token,
        )
    }

    fun save(pc: PairedPc) = preferences.edit {
        putString("name", pc.name)
        putString("hosts", JSONArray(pc.hosts).toString())
        putInt("port", pc.port)
        putString("cert", pc.certificateSha256)
        putString("token", pc.token)
        // Only share usage from the moment the user connects.
        putLong("cursor", System.currentTimeMillis())
    }

    fun clear() = preferences.edit { clear() }

    var cursor: Long
        get() = preferences.getLong("cursor", System.currentTimeMillis())
        set(value) = preferences.edit { putLong("cursor", value) }

    var lastSync: Long
        get() = preferences.getLong("last_sync", 0)
        set(value) = preferences.edit { putLong("last_sync", value) }
}
