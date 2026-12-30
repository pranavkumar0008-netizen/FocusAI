package com.focusai.mobile

import android.annotation.SuppressLint
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** The PC answered, but refused the request. */
class PcException(val status: Int, message: String) : IOException(message)

/** Accepts exactly one certificate: the one whose fingerprint was in the QR code. */
@SuppressLint("CustomX509TrustManager")
class PinnedTrustManager(private val sha256: String) : X509TrustManager {
    override fun checkServerTrusted(chain: Array<X509Certificate>?, authType: String?) {
        val certificate = chain?.firstOrNull() ?: throw CertificateException("No certificate")
        if (fingerprint(certificate.encoded) != sha256) {
            throw CertificateException("This is not the PC you connected to")
        }
    }

    override fun checkClientTrusted(chain: Array<X509Certificate>?, authType: String?) =
        throw CertificateException("Not supported")

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

    companion object {
        fun fingerprint(encoded: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(encoded)
                .joinToString("") { "%02x".format(it) }
    }
}

/** Blocking calls to the FocusAI PC. Use from a background thread. */
class PcClient(
    private val hosts: List<String>,
    private val port: Int,
    certificateSha256: String,
    private val token: String? = null,
) {
    constructor(pc: PairedPc) : this(pc.hosts, pc.port, pc.certificateSha256, pc.token)

    private val sockets = SSLContext.getInstance("TLS").apply {
        init(null, arrayOf(PinnedTrustManager(certificateSha256)), null)
    }.socketFactory

    fun get(path: String) = request("GET", path, null)
    fun post(path: String, body: JSONObject = JSONObject()) = request("POST", path, body)

    private fun request(method: String, path: String, body: JSONObject?): JSONObject {
        var failure: IOException? = null
        for (host in hosts) {
            try {
                return send(host, method, path, body)
            } catch (error: PcException) {
                throw error
            } catch (error: IOException) {
                failure = error
            }
        }
        throw IOException("Your PC can't be reached. Check that both are on the same Wi-Fi.", failure)
    }

    // The name on the certificate is irrelevant: the exact certificate is pinned.
    @SuppressLint("BadHostnameVerifier")
    private fun send(host: String, method: String, path: String, body: JSONObject?): JSONObject {
        val connection = URL("https", host, port, path).openConnection() as HttpsURLConnection
        try {
            connection.sslSocketFactory = sockets
            connection.setHostnameVerifier { _, _ -> true }
            connection.connectTimeout = 4000
            connection.readTimeout = 10000
            connection.instanceFollowRedirects = false
            connection.requestMethod = method
            token?.let { connection.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val status = connection.responseCode
            val stream = if (status < 400) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val reply = try {
                JSONObject(text)
            } catch (_: JSONException) {
                JSONObject()
            }
            if (status >= 400) {
                throw PcException(status, reply.optString("error").ifBlank { "Your PC refused the request." })
            }
            return reply
        } finally {
            connection.disconnect()
        }
    }
}
