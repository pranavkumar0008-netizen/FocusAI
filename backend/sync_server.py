"""Encrypted sync service for paired phones on the local network.

This is a separate app from the dashboard API on purpose: phones can only
reach the few routes below, and every route except pairing needs a token.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import logging
import os
import socket
import threading

from cheroot.ssl.builtin import BuiltinSSLAdapter
from cheroot.wsgi import Server
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from flask import Flask, g, jsonify, request

from database import FOCUS_DURATION_OPTIONS, get_today_stats
from database_path import app_data_directory
from devices import (
    DeviceValidationError,
    authenticate_device,
    get_mobile_summary,
    pairing_codes,
    register_device,
    remove_device,
    save_usage,
    session_for_phone,
)


SYNC_PORT = 5443
MAX_BODY_BYTES = 512 * 1024
logger = logging.getLogger("focusai")


def ensure_certificate(directory=None):
    """Create this PC's TLS identity once and return (cert, key, fingerprint)."""
    directory = directory or app_data_directory() / "sync"
    cert_path = directory / "certificate.pem"
    key_path = directory / "private-key.pem"
    if not (cert_path.is_file() and key_path.is_file()):
        directory.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "FocusAI Desktop")])
        now = datetime.now(timezone.utc)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(
                x509.SubjectAlternativeName([x509.DNSName("focusai.local")]), False
            )
            .sign(key, hashes.SHA256())
        )
        descriptor = os.open(
            key_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600
        )
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ))
        cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    certificate = x509.load_pem_x509_certificate(cert_path.read_bytes())
    fingerprint = hashlib.sha256(
        certificate.public_bytes(serialization.Encoding.DER)
    ).hexdigest()
    return cert_path, key_path, fingerprint


def local_addresses():
    """Return this PC's private IPv4 addresses, the default route's first."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # Connecting a UDP socket selects a route; it sends nothing.
            probe.connect(("10.255.255.255", 1))
            found.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        found.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    result = []
    for address in found:
        parsed = ipaddress.ip_address(address)
        if (
            parsed.is_private and not parsed.is_loopback
            and not parsed.is_link_local and address not in result
        ):
            result.append(address)
    return result


def create_sync_app(start_focus, end_focus):
    sync_app = Flask("focusai_sync")
    sync_app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES

    @sync_app.before_request
    def require_paired_phone():
        try:
            address = ipaddress.ip_address(request.remote_addr or "")
        except ValueError:
            address = None
        if address is None or not (address.is_private or address.is_loopback):
            return jsonify({"error": "Local network only."}), 403
        if request.path == "/sync/pair":
            return None
        header = request.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        g.device = authenticate_device(token)
        if g.device is None:
            return jsonify({"error": "This phone is not paired."}), 401
        return None

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    @sync_app.post("/sync/pair")
    def pair():
        data = body()
        if not pairing_codes.redeem(data.get("code")):
            return jsonify({"error": "This code has expired. Show a new one on your PC."}), 403
        try:
            device_id, token = register_device(data.get("name"))
        except DeviceValidationError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"device_id": device_id, "token": token}), 201

    @sync_app.get("/sync/state")
    def state():
        today = get_today_stats()
        phone = get_mobile_summary()
        return jsonify({
            "session": session_for_phone(),
            "focus_duration_options": list(FOCUS_DURATION_OPTIONS),
            "desktop": {
                "focus_seconds": today["focus_seconds"],
                "distraction_seconds": today["distraction_seconds"],
            },
            "phone": {
                "total_seconds": phone["total_seconds"],
                "distracted_seconds": phone["distracted_seconds"],
                "during_focus": phone["during_focus"],
            },
        })

    @sync_app.post("/sync/usage")
    def usage():
        try:
            stored = save_usage(g.device["id"], body().get("records"))
        except DeviceValidationError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"stored": stored})

    @sync_app.post("/sync/session/start")
    def start_session():
        minutes = body().get("duration_minutes")
        if type(minutes) is not int or minutes not in FOCUS_DURATION_OPTIONS:
            return jsonify({"error": "Choose one of the available durations."}), 400
        if start_focus(minutes) is None:
            return jsonify({"error": "A timer is already running."}), 409
        return jsonify({"session": session_for_phone()}), 201

    @sync_app.post("/sync/session/end")
    def end_session():
        if end_focus() is None:
            return jsonify({"error": "There is no active timer."}), 404
        return jsonify({"session": None})

    @sync_app.post("/sync/unpair")
    def unpair():
        remove_device(g.device["id"])
        return jsonify({"unpaired": True})

    return sync_app


class SyncServer:
    """Start and stop the phone service without affecting the dashboard."""

    def __init__(self, port=SYNC_PORT, host="0.0.0.0"):
        self.port = port
        self.host = host
        self.fingerprint = None
        self._server = None
        self._thread = None
        self._lock = threading.Lock()

    @property
    def running(self):
        return self._server is not None

    def start(self, wsgi_app, certificate_directory=None):
        with self._lock:
            if self._server is not None:
                return
            cert, key, fingerprint = ensure_certificate(certificate_directory)
            server = Server((self.host, self.port), wsgi_app, numthreads=4)
            server.ssl_adapter = BuiltinSSLAdapter(str(cert), str(key))
            # Bind here so a busy port is reported to the caller.
            server.prepare()
            self.port = server.bind_addr[1]
            self.fingerprint = fingerprint
            self._server = server
            self._thread = threading.Thread(
                target=server.serve, daemon=True, name="FocusAIPhoneSync"
            )
            self._thread.start()
            logger.info("Phone sync is available on port %s.", self.port)

    def stop(self):
        with self._lock:
            server, self._server = self._server, None
            thread, self._thread = self._thread, None
        if server is not None:
            server.stop()
            if thread is not None:
                thread.join(timeout=5)
