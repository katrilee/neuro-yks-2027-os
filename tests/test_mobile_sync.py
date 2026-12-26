#!/usr/bin/env python3
"""
Isolated end-to-end tests for app/mobile_sync.py and app/server.py auth/sync endpoints.
Uses a temporary copy of vault/ so live student data is NEVER mutated.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
sys.path.insert(0, str(APP_DIR))

import engine  # noqa: E402
import mobile_sync  # noqa: E402
import server  # noqa: E402


class MobileSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_vault = engine.VAULT_DIR
        self._tmpdir = Path(tempfile.mkdtemp(prefix="neuro_sync_test_"))
        shutil.copytree(self._orig_vault, self._tmpdir / "vault")
        engine.VAULT_DIR = self._tmpdir / "vault"
        # Reset mobile sync config inside temp vault
        cfg_p = engine.VAULT_DIR / "mobile_sync.json"
        if cfg_p.exists():
            cfg_p.unlink()
        self.cfg = mobile_sync.load_sync_cfg()
        self.token = self.cfg["token"]

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NeuroHandler)
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        engine.VAULT_DIR = self._orig_vault
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _req(self, path: str, method: str = "GET", body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            return e.code, json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}

    def test_loopback_desktop_and_forwarded_auth_enforcement(self) -> None:
        # 1. Desktop loopback works with zero token
        code, data = self._req("/api/version")
        self.assertEqual(code, 200)
        self.assertIn("version", data)

        # 2. Reverse-proxied (Cloudflare Tunnel / forwarded) request without token MUST be 401
        code, data = self._req("/api/sync/pull", headers={"X-Forwarded-For": "203.0.113.10"})
        self.assertEqual(code, 401)
        code, data = self._req("/api/state", headers={"CF-Connecting-IP": "203.0.113.10"})
        self.assertEqual(code, 401)

        # 3. Ping works without token and never leaks token
        code, ping = self._req("/api/sync/ping", headers={"X-Forwarded-For": "203.0.113.10"})
        self.assertEqual(code, 200)
        self.assertTrue(ping["ok"])
        self.assertFalse(ping["auth_ok"])
        self.assertNotIn("token", ping)

        # 4. Ping & pull WITH valid token succeed even when proxied
        code, ping_ok = self._req(
            "/api/sync/ping",
            headers={"X-Forwarded-For": "203.0.113.10", "X-Neuro-Token": self.token},
        )
        self.assertEqual(code, 200)
        self.assertTrue(ping_ok["auth_ok"])

        code, bundle = self._req(
            "/api/sync/pull?include_decks=0",
            headers={"CF-Connecting-IP": "203.0.113.10", "X-Neuro-Token": self.token},
        )
        self.assertEqual(code, 200)
        self.assertTrue(bundle["ok"])
        self.assertIn("state", bundle)
        self.assertIn("media_index", bundle)

    def test_idempotent_push_flow_and_mission_toggle(self) -> None:
        before_sessions = len(engine.read_vault("sessions")["sessions"])
        before_mins = engine.read_vault("profile")["gamification"]["stats"]["total_focus_minutes"]
        sprint = engine.read_vault("sprint")
        target_mid = next((m["id"] for m in sprint["missions"] if not m.get("done")), None)
        if not target_mid:
            target_mid = "m_synth_today"
            sprint["missions"].append({
                "id": target_mid, "order_step": 1, "category": "main",
                "subject": "Matematik", "source": "Test", "title": "Sentetik Test Görevi",
                "detail": "Temp vault testi", "xp": 50, "gold": 30, "load_points": 20,
                "boss_id": None, "boss_damage": 0, "done": False, "completed_at": None,
                "topic_id": None, "est_minutes": 30,
            })
            engine.write_vault("sprint", sprint)
        self.assertIsNotNone(target_mid)

        ops = [
            {
                "client_op_id": "op_test_flow_001",
                "path": "/api/flow/log",
                "body": {
                    "subject": "AYT Matematik",
                    "source": "Orijinal AYT Mat",
                    "topic": "Offline Test Oturumu",
                    "duration_seconds": 1800,
                    "feeling": "flow",
                    "mission_id": target_mid,
                    "mission_outcome": "done",
                    "complete_mission": True,
                    "client_date": "2026-12-25",
                    "ended_at": "2026-12-25T19:00:00",
                    "note": "Telefondan çevrimdışı tamamlandı",
                },
            },
            {
                "client_op_id": "op_test_lock_001",
                "path": "/api/phone-lock",
                "body": {"active": True},
            },
            {
                "client_op_id": "op_test_chk_001",
                "path": "/api/checkin",
                "body": {"energy": 8, "friction": "Yok", "note": "Mobil test"},
            },
        ]

        headers = {"X-Forwarded-For": "198.51.100.7", "X-Neuro-Token": self.token}
        code, res1 = self._req(
            "/api/sync/push",
            method="POST",
            body={"device_id": "test_phone", "device_name": "Test Android", "ops": ops, "include_bundle": True},
            headers=headers,
        )
        self.assertEqual(code, 200)
        self.assertEqual(res1["applied"], 3)
        self.assertEqual(res1["skipped_duplicates"], 0)
        self.assertEqual(res1["failed"], 0)
        self.assertTrue(all(r["confirmed"] for r in res1["results"]))

        after_sessions = len(engine.read_vault("sessions")["sessions"])
        after_mins = engine.read_vault("profile")["gamification"]["stats"]["total_focus_minutes"]
        self.assertEqual(after_sessions, before_sessions + 1)
        self.assertEqual(after_mins, before_mins + 30)
        self.assertTrue(engine.read_vault("profile")["gamification"]["phone_lock_active"])

        after_m = next(m for m in engine.read_vault("sprint")["missions"] if m["id"] == target_mid)
        self.assertTrue(after_m["done"])

        # Re-send EXACT same batch — MUST be 100% idempotent (zero duplicate minutes/sessions!)
        code, res2 = self._req(
            "/api/sync/push",
            method="POST",
            body={"device_id": "test_phone", "device_name": "Test Android", "ops": ops, "include_bundle": False},
            headers=headers,
        )
        self.assertEqual(code, 200)
        self.assertEqual(res2["applied"], 0)
        self.assertEqual(res2["skipped_duplicates"], 3)
        self.assertEqual(len(engine.read_vault("sessions")["sessions"]), before_sessions + 1)
        self.assertEqual(engine.read_vault("profile")["gamification"]["stats"]["total_focus_minutes"], before_mins + 30)

        # Toggle mission explicit desired done=True when already done -> no accidental uncheck!
        code, res3 = self._req(
            "/api/sync/push",
            method="POST",
            body={
                "device_id": "test_phone",
                "ops": [{"client_op_id": "op_test_toggle_idem", "path": "/api/mission/toggle", "body": {"mission_id": target_mid, "done": True}}],
                "include_bundle": False,
            },
            headers=headers,
        )
        self.assertEqual(code, 200)
        self.assertEqual(res3["applied"], 1)
        self.assertTrue(next(m for m in engine.read_vault("sprint")["missions"] if m["id"] == target_mid)["done"])

    def test_cross_day_mission_reconciliation(self) -> None:
        ds = json.loads((engine.VAULT_DIR / "daily_schedule.json").read_text(encoding="utf-8"))
        active_date = ds.get("active_date")
        other_mid = None
        for d in ds.get("days", []):
            if d.get("date") != active_date:
                for m in d.get("missions", []):
                    if not m.get("done"):
                        other_mid = m["id"]
                        break
            if other_mid:
                break
        if not other_mid:
            other_mid = "m_synth_future"
            ds.setdefault("days", []).append({
                "date": "2027-01-15", "day_num": 2, "weekday_short": "Cum", "label": "15 Oca",
                "tag": "normal", "theme_title": "Test", "note": "", "est_minutes": 30,
                "rolled_out_count": 0,
                "missions": [{
                    "id": other_mid, "order_step": 1, "category": "main",
                    "subject": "Geometri", "source": "Test", "title": "Cross-day sentetik",
                    "detail": "", "xp": 40, "gold": 25, "load_points": 15,
                    "boss_id": None, "boss_damage": 0, "done": False, "completed_at": None,
                    "topic_id": None, "est_minutes": 15,
                }],
            })
            (engine.VAULT_DIR / "daily_schedule.json").write_text(json.dumps(ds, ensure_ascii=False, indent=2), encoding="utf-8")

        res = mobile_sync.apply_sync_ops(
            [{
                "client_op_id": "op_cross_day_1",
                "path": "/api/flow/log",
                "body": {
                    "subject": "TYT-AYT Geometri",
                    "topic": "Cross-day offline task",
                    "duration_seconds": 900,
                    "feeling": "flow",
                    "mission_id": other_mid,
                    "mission_outcome": "done",
                    "complete_mission": True,
                },
            }],
            include_bundle=False,
        )
        self.assertEqual(res["applied"], 1)
        ds_after = json.loads((engine.VAULT_DIR / "daily_schedule.json").read_text(encoding="utf-8"))
        found = None
        for d in ds_after.get("days", []):
            for m in d.get("missions", []):
                if m.get("id") == other_mid:
                    found = m
        self.assertIsNotNone(found)
        self.assertTrue(found["done"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
