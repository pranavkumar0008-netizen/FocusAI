"""FocusAI desktop application: one window, a tray icon, and the local API."""

import logging
import sys
import threading

import pystray
from PIL import Image, ImageDraw
from waitress import create_server
import webview
import win32api
import win32con
import win32event
import winerror

from database_path import app_data_directory
from device_routes import start_phone_sync_if_enabled
from logging_config import configure_logging
import main


URL = "http://127.0.0.1:5000"
logger = logging.getLogger("focusai")


def tray_image():
    # Drawn large so the Windows icon stays sharp at every size.
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    scene = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(scene)
    for y in range(256):
        mix = y / 255
        draw.line((0, y, 256, y), fill=(
            round(44 + 110 * mix), round(94 + 4 * mix), round(156 - 6 * mix), 255,
        ))
    draw.ellipse((66, 62, 190, 186), fill=(255, 194, 74, 255))
    draw.ellipse((-70, 150, 200, 420), fill=(20, 26, 51, 255))
    draw.ellipse((100, 164, 360, 424), fill=(20, 26, 51, 255))
    mask = Image.new("L", (256, 256), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 255, 255), radius=68, fill=255)
    image.paste(scene, (0, 0), mask)
    return image


def show_error(message):
    win32api.MessageBox(0, message, "FocusAI", win32con.MB_ICONERROR)


class DesktopApp:
    def __init__(self, show_event):
        self.show_event = show_event
        self.quitting = False
        self.window = None
        self.tray = None

    def show(self, *_):
        self.window.show()
        self.window.restore()

    def quit(self, *_):
        self.quitting = True
        self.tray.stop()
        self.window.destroy()

    def on_closing(self):
        """Closing hides the window; monitoring continues until Quit."""
        if self.quitting:
            return True
        # Hiding inside the closing event would deadlock the window thread.
        threading.Thread(target=self.window.hide, daemon=True).start()
        return False

    def toggle_monitoring(self, *_):
        try:
            main.set_monitoring_enabled(not main._monitoring_enabled)
        except Exception:
            logger.exception("Monitoring could not be changed from the tray.")

    def watch_for_second_launch(self):
        while not self.quitting:
            if win32event.WaitForSingleObject(self.show_event, 1000) == win32event.WAIT_OBJECT_0:
                self.show()

    def run(self, hidden=False):
        webview.settings["ALLOW_DOWNLOADS"] = True
        self.window = webview.create_window(
            "FocusAI", URL, width=1180, height=820, min_size=(420, 560), hidden=hidden,
        )
        self.window.events.closing += self.on_closing
        self.tray = pystray.Icon("FocusAI", tray_image(), "FocusAI", pystray.Menu(
            pystray.MenuItem("Open FocusAI", self.show, default=True),
            pystray.MenuItem(
                "Monitoring", self.toggle_monitoring,
                checked=lambda _: main._monitoring_enabled,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit),
        ))
        self.tray.run_detached()
        threading.Thread(target=self.watch_for_second_launch, daemon=True).start()
        try:
            webview.start(
                private_mode=False, storage_path=str(app_data_directory() / "webview")
            )
        finally:
            self.quitting = True
            self.tray.stop()


def run():
    configure_logging()
    show_event = win32event.CreateEvent(None, False, False, r"Local\FocusAI.Show")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        win32event.SetEvent(show_event)
        return 0
    if main.FRONTEND_DIST_DIRECTORY is None:
        show_error("The FocusAI interface is missing. Build the frontend first.")
        return 1
    try:
        # Bind first so a busy port cannot start collection.
        server = create_server(main.app, host="127.0.0.1", port=5000, threads=8)
    except OSError:
        show_error("FocusAI could not start because port 5000 is in use. "
                   "Close the other program or FocusAI window and try again.")
        return 1
    main.app.config["DESKTOP_APP"] = True
    try:
        main.start_app_services()
        start_phone_sync_if_enabled()
        threading.Thread(target=server.run, daemon=True, name="FocusAIServer").start()
        DesktopApp(show_event).run(hidden="--hidden" in sys.argv)
    except Exception:
        logger.exception("FocusAI stopped unexpectedly.")
        show_error("FocusAI could not start. Details are in the FocusAI log file.")
        return 1
    finally:
        main.shutdown_app_services()
        server.close()
    return 0


if __name__ == "__main__":
    sys.exit(run())
