"""Dashboard routes for categories, paired phones, and combined usage."""

import json
import logging
import platform

from flask import jsonify, request
import segno

from database import (
    get_app_setting,
    get_category_rules,
    save_category_rule,
    set_app_setting,
)
from devices import (
    PAIRING_CODE_TTL_SECONDS,
    get_mobile_summary,
    list_devices,
    pairing_codes,
    remove_device,
)
from sync_server import SyncServer, create_sync_app, local_addresses


logger = logging.getLogger("focusai")
sync_server = SyncServer()
_sync_app = None


def start_phone_sync_if_enabled():
    """Resume phone sync at startup only if the user turned it on before."""
    try:
        if _sync_app is None or get_app_setting("phone_sync") != "on":
            return False
        sync_server.start(_sync_app)
        return True
    except Exception:
        # Phone sync is optional; the dashboard must still start.
        logger.exception("Phone sync could not start.")
        return False


def stop_phone_sync():
    pairing_codes.cancel()
    sync_server.stop()


def _status():
    return {
        "enabled": sync_server.running,
        "computer_name": platform.node(),
        "devices": list_devices(),
        "today": get_mobile_summary(),
    }


def register_device_routes(app, on_categories_changed, start_focus=None, end_focus=None):
    global _sync_app
    _sync_app = create_sync_app(start_focus, end_focus)

    @app.route("/api/categories", methods=["GET", "POST"])
    def categories():
        if request.method == "POST":
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or set(data) != {"kind", "pattern", "state"}:
                return jsonify({"error": "Provide an app or site and its category."}), 400
            try:
                save_category_rule(data["kind"], data["pattern"], data["state"])
            except ValueError as error:
                return jsonify({"error": str(error)}), 400
            on_categories_changed()
        return jsonify({"rules": get_category_rules()})

    @app.get("/api/devices")
    def devices():
        return jsonify(_status())

    @app.post("/api/devices/sync")
    def set_phone_sync():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
            return jsonify({"error": "Provide enabled as true or false."}), 400
        if data["enabled"]:
            try:
                sync_server.start(_sync_app)
            except Exception:
                logger.exception("Phone sync could not start.")
                return jsonify({
                    "error": "Phone connection could not start. Port 5443 may be in use."
                }), 503
        else:
            stop_phone_sync()
        set_app_setting("phone_sync", "on" if data["enabled"] else "off")
        return jsonify(_status())

    @app.post("/api/devices/pairing")
    def create_pairing():
        if not sync_server.running:
            return jsonify({"error": "Turn on phone connection first."}), 409
        addresses = local_addresses()
        if not addresses:
            return jsonify({"error": "Connect this PC to Wi-Fi or a local network first."}), 409
        payload = json.dumps({
            "v": 1,
            "name": platform.node(),
            "hosts": addresses[:4],
            "port": sync_server.port,
            "cert": sync_server.fingerprint,
            "code": pairing_codes.create(),
        }, separators=(",", ":"))
        response = jsonify({
            "qr_svg": segno.make(payload, error="m").svg_data_uri(scale=5, border=3),
            "expires_in_seconds": PAIRING_CODE_TTL_SECONDS,
        })
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/devices/remove")
    def delete_device():
        data = request.get_json(silent=True)
        device_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(device_id, str) or not remove_device(device_id):
            return jsonify({"error": "That phone is not paired."}), 404
        return jsonify(_status())
