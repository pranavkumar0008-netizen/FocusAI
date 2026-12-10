import unittest
from pathlib import Path
from unittest.mock import patch

import main


class PackagedRuntimeTests(unittest.TestCase):
    def test_production_ui_serves_dashboard_and_assets(self):
        root = Path("bundled-ui")
        with (
            patch.object(main, "FRONTEND_DIST_DIRECTORY", root),
            patch.object(main, "send_from_directory", return_value="served"),
            patch.object(Path, "is_file", return_value=True),
        ):
            client = main.app.test_client()
            response = client.get("/", base_url="http://127.0.0.1:5000")
            asset = client.get("/assets/app.js", base_url="http://127.0.0.1:5000")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, b"served")
            self.assertEqual(asset.data, b"served")

    def test_spa_fallback_does_not_mask_api_or_missing_assets(self):
        root = Path("bundled-ui")
        with (
            patch.object(main, "FRONTEND_DIST_DIRECTORY", root),
            patch.object(main, "send_from_directory", return_value="index"),
            patch.object(Path, "is_file", new=lambda path: path.name == "index.html"),
        ):
            client = main.app.test_client()
            page = client.get("/settings", base_url="http://127.0.0.1:5000")
            api = client.get("/api/missing", base_url="http://127.0.0.1:5000")
            asset = client.get("/missing.js", base_url="http://127.0.0.1:5000")
            self.assertEqual(page.status_code, 200)
            self.assertEqual(api.status_code, 404)
            self.assertEqual(asset.status_code, 404)

    def test_unbuilt_development_root_remains_backend_json(self):
        with patch.object(main, "FRONTEND_DIST_DIRECTORY", None):
            response = main.app.test_client().get("/", base_url="http://127.0.0.1:5000")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["app"], "FocusAI")

    def test_same_origin_is_allowed_and_unknown_origin_is_rejected(self):
        origin = "http://127.0.0.1:5000"
        with (
            patch.object(main, "FRONTEND_DIST_DIRECTORY", Path("bundled-ui")),
            patch.object(
                main,
                "_ALLOWED_WEB_ORIGINS",
                main._ALLOWED_WEB_ORIGINS | {origin},
            ),
        ):
            client = main.app.test_client()
            local = client.get(
                "/api/status",
                base_url=origin,
                headers={"Origin": origin},
                environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
            )
            untrusted = client.get(
                "/api/status",
                base_url=origin,
                headers={"Origin": "http://example.invalid"},
                environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
            )
        self.assertEqual(local.status_code, 200)
        self.assertEqual(untrusted.status_code, 403)


if __name__ == "__main__":
    unittest.main()
