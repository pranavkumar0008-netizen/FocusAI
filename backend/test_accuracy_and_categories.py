"""Regression tests for focus-time accuracy, idle handling, and categories."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import baseline
import database
import database_path
import focus_engine
import main
from trends import build_trends


class TemporaryDatabaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        environment = patch.dict(os.environ, {
            database_path.DATABASE_PATH_ENV: str(Path(folder.name) / "test.db")
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(focus_engine.set_custom_rules, [])
        database.init_database()

    def rows(self):
        conn = database.get_connection()
        try:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM activity_log ORDER BY id"
            )]
        finally:
            conn.close()

    def insert(self, process, title, start, seconds, is_open=False):
        conn = database.get_connection()
        try:
            conn.execute(
                "INSERT INTO activity_log (process, window_title, start_time, "
                "end_time, duration_seconds) VALUES (?, ?, ?, ?, ?)",
                (process, title, start.isoformat(timespec="seconds"),
                 None if is_open else (start + timedelta(seconds=seconds)).isoformat(
                     timespec="seconds"), seconds),
            )
            conn.commit()
        finally:
            conn.close()


class FocusTimeAccuracyTests(TemporaryDatabaseTest):
    def test_long_focus_is_counted(self):
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.insert("Code.exe", "main.py", midnight, 45 * 60)
        self.assertEqual(database.get_today_stats()["focus_seconds"], 45 * 60)
        self.assertTrue(baseline.calculate_baseline()["data_available"])

    def test_sleep_gap_is_not_counted(self):
        now = datetime.now()
        self.insert("Code.exe", "main.py", now - timedelta(hours=8), 600, is_open=True)
        database.log_activity("Code.exe", "main.py")
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["duration_seconds"], 600)
        self.assertIsNotNone(rows[0]["end_time"])
        self.assertEqual(rows[1]["duration_seconds"], 0)

    def test_idle_closes_the_record_when_input_stopped(self):
        now = datetime.now()
        self.insert("Code.exe", "main.py", now - timedelta(minutes=20), 1200, is_open=True)
        self.assertTrue(database.close_open_activity_for_idle(300, now=now))
        self.assertEqual(self.rows()[0]["duration_seconds"], 900)

    def collect(self, process, title, idle):
        with patch.object(main, "get_latest_active_window", return_value={
            "process": process, "title": title, "available": True,
        }), patch.object(main, "get_idle_seconds", return_value=idle):
            main.collect_current_behavior()
        return main.get_current_behavior()

    def test_collector_stops_logging_while_away(self):
        self.assertEqual(self.collect("Code.exe", "main.py", 0)["status"], "active")
        self.assertEqual(self.collect("Code.exe", "main.py", 400)["status"], "idle")
        self.collect("Code.exe", "main.py", 401)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(rows[0]["end_time"])

    def test_watching_a_lecture_is_not_treated_as_away(self):
        behavior = self.collect(
            "chrome.exe", "Physics lecture 4 - YouTube - Google Chrome", 900
        )
        self.assertEqual(behavior["status"], "active")
        self.assertEqual(behavior["focus_state"], "focused")

    def test_session_statistics_follow_new_activity(self):
        now = datetime.now()
        self.insert("Code.exe", "a", now - timedelta(minutes=30), 60)
        self.assertEqual(database.get_session_stats()["focus_session_count"], 1)
        self.insert("chrome.exe", "Reddit", now - timedelta(minutes=10), 60)
        self.assertEqual(database.get_session_stats()["distraction_session_count"], 1)


class TrendTests(TemporaryDatabaseTest):
    def test_activity_is_split_across_midnight_and_hours(self):
        now = datetime(2026, 3, 4, 12, 0)  # Wednesday
        self.insert("Code.exe", "a", datetime(2026, 3, 3, 23, 30), 3600)
        trends = build_trends(now)
        by_date = {day["date"]: day["focused"] for day in trends["days"]}
        self.assertEqual(len(by_date), 7)
        self.assertEqual(by_date["2026-03-03"], 1800)
        self.assertEqual(by_date["2026-03-04"], 1800)
        self.assertEqual(trends["focus_heatmap_seconds"][1][23], 1800)
        self.assertEqual(trends["focus_heatmap_seconds"][2][0], 1800)
        self.assertEqual(trends["today"]["segments"], [
            {"state": "focused", "start_minute": 0.0, "end_minute": 30.0},
        ])
        self.assertEqual(trends["today"]["longest_focus_seconds"], 1800)
        self.assertEqual(trends["today"]["apps"][0]["seconds"], 1800)
        self.assertEqual(main.app.test_client().get("/api/trends").status_code, 200)


class ClassificationTests(TemporaryDatabaseTest):
    def test_built_in_categories(self):
        cases = {
            ("Cursor.exe", "app.py"): "focused",
            ("WINWORD.EXE", "Report"): "focused",
            ("brave.exe", "Funny cats - YouTube - Brave"): "distracted",
            ("chrome.exe", "Python full course - YouTube - Google Chrome"): "focused",
            ("chrome.exe", "netflix.com clone - GitHub - Google Chrome"): "focused",
            ("chrome.exe", "Home / X.com"): "distracted",
            ("chrome.exe", "How to use github | Reddit"): "distracted",
            ("explorer.exe", "Downloads"): "neutral",
            (None, None): "neutral",
        }
        for (process, title), expected in cases.items():
            with self.subTest(process=process, title=title):
                self.assertEqual(
                    focus_engine.classify_activity(process, title), expected
                )

    def test_user_rules_win_apply_to_history_and_can_be_removed(self):
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.insert("spotify.exe", "Song", midnight, 60)
        client = main.app.test_client()

        def save(state):
            return client.post("/api/categories", json={
                "kind": "app", "pattern": "Spotify.exe", "state": state,
            })

        self.assertEqual(database.get_today_stats()["distraction_seconds"], 0)
        self.assertEqual(save("distracted").status_code, 200)
        self.assertEqual(database.get_today_stats()["distraction_seconds"], 60)
        focus_engine.set_custom_rules([])
        database.init_database()  # A restart reloads saved rules.
        self.assertEqual(database.get_today_stats()["distraction_seconds"], 60)
        self.assertEqual(save(None).get_json(), {"rules": []})
        self.assertEqual(database.get_today_stats()["distraction_seconds"], 0)
        self.assertEqual(save("great").status_code, 400)

    def test_corrections_target_the_site_not_the_browser(self):
        self.assertEqual(
            focus_engine.activity_target(
                "chrome.exe", "My page - Example Wiki - Google Chrome"),
            {"kind": "site", "pattern": "example wiki"},
        )
        self.assertEqual(
            focus_engine.activity_target("Code.exe", "secret.txt"),
            {"kind": "app", "pattern": "code.exe"},
        )
        self.assertIsNone(focus_engine.activity_target("Unknown", ""))


if __name__ == "__main__":
    unittest.main()
