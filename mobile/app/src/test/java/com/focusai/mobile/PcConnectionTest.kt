package com.focusai.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.IOException

/** Runs against a real FocusAI sync service when FOCUSAI_TEST_PAIRING is set. */
class PcConnectionTest {
    @Test
    fun pairsUploadsAndControlsTheTimer() {
        val payload = System.getenv("FOCUSAI_TEST_PAIRING")
        assumeTrue(payload != null)
        val code = JSONObject(payload!!)
        val hosts = code.getJSONArray("hosts").strings()
        val port = code.getInt("port")
        val certificate = code.getString("cert")
        val pairing = JSONObject().put("code", code.getString("code")).put("name", "Test phone")

        // An impostor PC must be refused before the pairing code is sent.
        assertThrows(IOException::class.java) {
            PcClient(hosts, port, "0".repeat(64)).post("/sync/pair", pairing)
        }
        val token = PcClient(hosts, port, certificate).post("/sync/pair", pairing).getString("token")
        val client = PcClient(PairedPc("PC", hosts, port, certificate, token))

        val session = UsageSession("com.instagram.android", System.currentTimeMillis() - 60_000, System.currentTimeMillis(), true)
        val record = JSONObject().put("id", session.id).put("package", session.packageName)
            .put("label", "Instagram").put("started_at_ms", session.startMs)
            .put("duration_seconds", session.seconds)
        val upload = JSONObject().put("records", JSONArray().put(record))
        assertEquals(1, client.post("/sync/usage", upload).getInt("stored"))
        client.post("/sync/usage", upload)

        client.post("/sync/session/start", JSONObject().put("duration_minutes", 25))
        val state = client.get("/sync/state")
        assertTrue(state.getJSONObject("session").getLong("remaining_ms") in 1_480_000..1_500_000)
        assertTrue(state.getJSONObject("phone").getInt("total_seconds") <= 60)
        client.post("/sync/session/end")

        client.post("/sync/unpair")
        val refused = assertThrows(PcException::class.java) { client.get("/sync/state") }
        assertEquals(401, refused.status)
    }
}
