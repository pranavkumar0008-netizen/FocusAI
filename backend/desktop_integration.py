"""Optional 'start with Windows' setting, available only in the desktop app."""

import sys

from flask import current_app, jsonify, request


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "FocusAI"


def startup_command():
    # Only the packaged app has a stable executable to register.
    return f'"{sys.executable}" --hidden' if getattr(sys, "frozen", False) else None


def autostart_enabled():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == startup_command()
    except FileNotFoundError:
        return False


def set_autostart(enabled):
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def register_desktop_routes(app):
    @app.route("/api/desktop", methods=["GET", "POST"])
    def desktop():
        available = bool(current_app.config.get("DESKTOP_APP") and startup_command())
        if request.method == "POST":
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or type(data.get("autostart")) is not bool:
                return jsonify({"error": "Provide autostart as true or false."}), 400
            if not available:
                return jsonify({"error": "This is available only in the desktop app."}), 409
            try:
                set_autostart(data["autostart"])
            except OSError:
                return jsonify({"error": "Windows did not allow this change."}), 503
        return jsonify({
            "available": available,
            "autostart": autostart_enabled() if available else False,
        })
