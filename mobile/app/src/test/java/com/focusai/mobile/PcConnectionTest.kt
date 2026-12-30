package com.focusai.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.IOException

/** Runs against the PC's real sync service when FOCUSAI_TEST_PAIRING is set. The README explains how. */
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

        assertEquals(100, readState(client.get("/sync/state")).score)

        // A minute of the ten minute focus session that the PC has recorded.
        val began = System.currentTimeMillis() - 300_000
        val session = UsageSession("com.instagram.android", began, began + 60_000, true)
        val record = JSONObject().put("id", session.id).put("package", session.packageName)
            .put("label", "Instagram").put("state", State.DISTRACTED.key).put("started_at_ms", session.startMs)
            .put("duration_seconds", session.seconds)
        val upload = JSONObject().put("records", JSONArray().put(record)).put("allowed", true)
        assertEquals(1, client.post("/sync/usage", upload).getInt("stored"))
        client.post("/sync/usage", upload)

        val synced = readState(client.get("/sync/state"))
        assertEquals(90, synced.score)
        assertEquals(60, synced.phoneInFocusSeconds)
        assertEquals(Mode.entries.toList(), synced.modes)

        // A choice made on the phone is judged the same way by the PC.
        fun choose(state: State): PcState {
            val choice = JSONObject().put("package", "com.instagram.android").put("state", state.key)
            client.post("/sync/categories", JSONObject().put("categories", JSONArray().put(choice)))
            val reply = client.get("/sync/state")
            assertEquals(mapOf("com.instagram.android" to state), readCategories(reply.getJSONObject("categories")))
            return readState(reply)
        }
        assertEquals(100, choose(State.FOCUSED).score)
        assertEquals(90, choose(State.DISTRACTED).score)

        Mode.entries.forEach { mode ->
            client.post("/sync/session/start", JSONObject().put("duration_minutes", 25).put("mode", mode.key))
            val state = readState(client.get("/sync/state"))
            assertEquals(mode, state.session!!.mode)
            assertEquals(mode.listens, state.microphone)
            assertTrue(state.session.remainingMs in 1_480_000..1_500_000)
            client.post("/sync/session/end")
            assertFalse(readState(client.get("/sync/state")).microphone)
        }

        client.post("/sync/unpair")
        val refused = assertThrows(PcException::class.java) { client.get("/sync/state") }
        assertEquals(401, refused.status)
    }
}
