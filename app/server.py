#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Local Two-Way Web Server (Zero External Dependencies)
Serves app/web/ on http://127.0.0.1:8727 and exposes JSON REST endpoints
that read/write directly to vault/*.json via app/engine.py.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
sys.path.insert(0, str(APP_DIR))

import auto_pipeline  # noqa: E402
import cloud_sync  # noqa: E402
import engine  # noqa: E402
import mastery_engine  # noqa: E402
import mobile_sync  # noqa: E402
import pdf_radar  # noqa: E402
import tablet_bridge  # noqa: E402
import test_analysis_core  # noqa: E402

HOST = "0.0.0.0"
DEFAULT_PORT = 8727


def start_pdf_watcher_thread() -> None:
    """
    Background watcher:
      1) Detects newly synced PDFs/.xnote/.sdocx in books_sync/ every 4s.
      2) Every 8s, checks tablet /sdcard/YKS_KITAPLAR via Wi-Fi ADB and pulls ONLY the 1MB
         XNotes ZipTail (0.2s!) whenever you draw on a page — zero 600MB transfers!
    """
    def _loop() -> None:
        last_sig = ""
        tick = 0
        while True:
            try:
                pdf_radar.BOOKS_DIR.mkdir(parents=True, exist_ok=True)
                now_t = time.time()
                items = []
                any_writing = False
                for p in pdf_radar.BOOKS_DIR.rglob("*"):
                    if not p.is_file() or ".stversions" in p.parts:
                        continue
                    if p.name.startswith(".") or p.name.endswith(".pulltmp") or p.name.endswith(".tmp"):
                        any_writing = True
                        continue
                    if p.suffix.lower() in (".pdf", ".xnote", ".sdocx"):
                        st = p.stat()
                        if now_t - st.st_mtime < 2.0:
                            any_writing = True
                            continue
                        items.append(f"{p.name}:{st.st_mtime_ns}:{st.st_size}")
                if not any_writing:
                    sig = "|".join(sorted(items))
                    if sig != last_sig:
                        last_sig = sig
                        pdf_radar.scan_books_dir(force=False)

                # Tick 0 immediately + every 2nd tick (~8s): Live Wi-Fi XNotes ZipTail check (auto-discovers tablet IP!)
                if tick == 0 or tick % 2 == 0:
                    tablet_bridge.sync_xnote_tails_from_tablet(force=False)
                # Flush any debounced (20s quiet) PDF ink-delta auto-analysis jobs
                auto_pipeline.flush_ready_jobs()
                tick += 1
            except Exception as exc:
                mastery_engine._log_capture_error("watcher_loop", exc)
            time.sleep(4.0)

    threading.Thread(target=_loop, daemon=True, name="pdf-radar-watcher").start()


def start_cloud_sync_thread() -> None:
    """Pulls phone actions from Cloudflare D1 and pushes hash-verified DB deltas every 12s."""
    def _loop() -> None:
        time.sleep(2.5)
        while True:
            try:
                cc = cloud_sync.load_sync_cfg()
                if cc:
                    pull_res = cloud_sync.pull_and_apply(cc)
                    force = int(pull_res.get("applied_events", 0)) > 0
                    cloud_sync.push_state(cc, force=force)
            except Exception as exc:
                print(f"[NEURO-CLOUD] Uyari: {exc}")
            time.sleep(12.0)

    threading.Thread(target=_loop, daemon=True, name="neuro-cloud-sync").start()


class NeuroHandler(BaseHTTPRequestHandler):
    server_version = "NeuroYKS/2.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Clean concise console log
        print(f"[NEURO-OS] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    def _extract_token(self, query_params: dict[str, list[str]] | None = None) -> str | None:
        tok = self.headers.get("X-Neuro-Token")
        if tok:
            return tok.strip()
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        if query_params and "token" in query_params and query_params["token"]:
            return str(query_params["token"][0]).strip()
        return None

    def _is_trusted_loopback(self) -> bool:
        if self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For"):
            return False
        return mobile_sync.is_loopback_address(self.client_address[0] if self.client_address else None)

    def _require_auth(self, query_params: dict[str, list[str]] | None = None) -> bool:
        if self._is_trusted_loopback():
            return True
        if mobile_sync.verify_token(self._extract_token(query_params)):
            return True
        self._send_json(
            {"ok": False, "error": "Eşleştirme anahtarı (token) gerekli veya geçersiz."},
            HTTPStatus.UNAUTHORIZED,
        )
        return False

    def _add_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Neuro-Token, Authorization")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._add_cors_headers()
        self.end_headers()

    def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_cors_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "/index.html"
        target = (WEB_DIR / rel_path.lstrip("/")).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        mime = mime or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime = f"{mime}; charset=utf-8"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            # Public minimal handshake (verifies pairing token if supplied)
            if path == "/api/sync/ping":
                tok = self._extract_token(qs)
                auth_ok = self._is_trusted_loopback() or mobile_sync.verify_token(tok)
                port = self.server.server_port if hasattr(self.server, "server_port") else DEFAULT_PORT
                payload = {
                    "ok": True,
                    "app": "neuro-yks-27",
                    "version": engine.get_vault_version(),
                    "server_time": mobile_sync.datetime.now().isoformat(timespec="seconds"),
                    "auth_ok": auth_ok,
                    "requires_token": not self._is_trusted_loopback(),
                }
                if auth_ok:
                    payload.update(mobile_sync.get_lan_urls(port))
                self._send_json(payload)
                return

            # Enforce pairing token for all remote/LAN API & private media requests
            is_private_path = path.startswith((
                "/api/",
                "/quiz-crops/",
                "/radar-previews/",
                "/test-snapshots/",
                "/quiz-pdfs/",
            ))
            if is_private_path and not self._require_auth(qs):
                return

            if path == "/api/sync/pull":
                inc_decks = qs.get("include_decks", ["1"])[0] != "0"
                self._send_json(mobile_sync.build_sync_bundle(include_decks=inc_decks))
            elif path.startswith("/api/sync/deck/"):
                deck_id = Path(path.removeprefix("/api/sync/deck/")).name
                deck = test_analysis_core.get_quiz_deck(deck_id)
                if not deck:
                    self._send_json({"ok": False, "error": "Sunum bulunamadı"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "deck": deck})
            elif path == "/api/mobile/info":
                port = self.server.server_port if hasattr(self.server, "server_port") else DEFAULT_PORT
                self._send_json(mobile_sync.get_mobile_info(port=port, include_token=True))
            elif path == "/api/cloud/status":
                cc = cloud_sync.load_sync_cfg()
                self._send_json({"ok": True, "configured": bool(cc), "sync_url": cc.get("sync_url") if cc else None})
            elif path == "/api/state":
                self._send_json(engine.get_full_state())
            elif path == "/api/version":
                self._send_json({"version": engine.get_vault_version()})
            elif path == "/api/brief":
                self._send_json({"brief": engine.coach_brief()})
            elif path == "/api/radar":
                self._send_json({
                    "radar": pdf_radar.get_radar_state(),
                    "bridge": tablet_bridge.get_bridge_status(),
                })
            elif path == "/api/mastery":
                self._send_json({"ok": True, "mastery": mastery_engine.get_mastery_state()})
            elif path == "/api/decks":
                self._send_json({"ok": True, "decks": test_analysis_core.list_quiz_decks()})
            elif path == "/api/books/toc":
                self._send_json({"ok": True, "books": test_analysis_core.get_books_toc_with_decks()})
            elif path == "/api/flow/active":
                self._send_json({"ok": True, "active_session": engine.read_active_session()})
            elif path == "/api/auto/status":
                self._send_json({
                    **auto_pipeline.get_status(),
                    "bridge": tablet_bridge.get_bridge_status(),
                })
            elif path.startswith("/api/deck/"):
                deck_id = Path(path.removeprefix("/api/deck/")).name
                deck = test_analysis_core.get_quiz_deck(deck_id)
                if not deck:
                    self._send_json({"ok": False, "error": "Sunum bulunamadı"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "deck": deck})
            elif path.startswith("/quiz-crops/"):
                fname = Path(path.removeprefix("/quiz-crops/")).name
                target = (test_analysis_core.QUIZ_CROPS_DIR / fname).resolve()
                if not str(target).startswith(str(test_analysis_core.QUIZ_CROPS_DIR.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Crop Not Found")
                    return
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif path.startswith("/radar-previews/"):
                fname = Path(path.removeprefix("/radar-previews/")).name
                target = (pdf_radar.PREVIEWS_DIR / fname).resolve()
                if not str(target).startswith(str(pdf_radar.PREVIEWS_DIR.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Preview Not Found")
                    return
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif path.startswith("/test-snapshots/"):
                fname = Path(path.removeprefix("/test-snapshots/")).name
                target = (mastery_engine.SNAPSHOTS_DIR / fname).resolve()
                if not str(target).startswith(str(mastery_engine.SNAPSHOTS_DIR.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Snapshot Not Found")
                    return
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif path.startswith("/quiz-pdfs/"):
                fname = Path(path.removeprefix("/quiz-pdfs/")).name
                target = (mastery_engine.QUIZ_PDFS_DIR / fname).resolve()
                if not str(target).startswith(str(mastery_engine.QUIZ_PDFS_DIR.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Quiz PDF Not Found")
                    return
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="{fname}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            else:
                self._serve_static(path)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path.startswith("/api/") and not self._require_auth(qs):
                return
            body = self._read_json_body()
            if path == "/api/sync/push":
                ops = body.get("ops") if isinstance(body.get("ops"), list) else []
                res = mobile_sync.apply_sync_ops(
                    ops=ops,
                    device_id=str(body.get("device_id") or "android"),
                    device_name=str(body.get("device_name") or "Android Telefon"),
                    include_bundle=bool(body.get("include_bundle", True)),
                )
            elif path == "/api/mobile/remote-url":
                res = mobile_sync.set_remote_url(str(body.get("remote_url") or ""))
            elif path == "/api/cloud/sync":
                res = cloud_sync.sync_now(force_push=True)
                res["state"] = engine.get_full_state()
            elif path == "/api/phone-lock":
                res = engine.toggle_phone_lock(body.get("active"))
            elif path == "/api/spark":
                res = engine.complete_spark()
            elif path == "/api/mission/toggle":
                res = engine.toggle_mission(body["mission_id"])
                if res.get("ok"):
                    m_obj = next((x for x in (res.get("state", {}).get("sprint", {}).get("missions") or []) if x.get("id") == body["mission_id"]), None)
                    if m_obj and m_obj.get("done"):
                        auto_pipeline.enqueue_mission_done(m_obj)
            elif path == "/api/auto/toggle":
                res = auto_pipeline.set_enabled(bool(body.get("enabled", True)))
                res["auto"] = auto_pipeline.get_status()
                res["state"] = engine.get_full_state()
            elif path == "/api/sprint/week":
                res = engine.switch_sprint_week(int(body["week"]))
            elif path == "/api/daily/select":
                res = engine.select_daily_date(body["date"])
            elif path == "/api/daily/carryover":
                res = engine.carry_over_day(body["date"])
            elif path == "/api/flow/save":
                res = engine.save_active_session(body)
            elif path == "/api/flow/clear":
                res = engine.clear_active_flow(keep_park=bool(body.get("keep_park", True)))
            elif path == "/api/flow/log":
                outcome = str(body.get("mission_outcome") or ("done" if body.get("complete_mission", True) else "partial")).strip().lower()
                dur_sec = int(body.get("duration_seconds", 60))
                req_page_range = body.get("page_range")
                res = engine.log_flow_session(
                    subject=body["subject"],
                    source=body.get("source", ""),
                    topic=body.get("topic", ""),
                    duration_seconds=dur_sec,
                    feeling=body.get("feeling", "flow"),
                    note=body.get("note", ""),
                    mission_id=body.get("mission_id"),
                    complete_mission=bool(body.get("complete_mission", True)),
                    topic_id=body.get("topic_id"),
                    started_at=body.get("started_at"),
                    ended_at=body.get("ended_at"),
                    paused_seconds=int(body.get("paused_seconds", 0)),
                    kill_boss=bool(body.get("kill_boss", False)),
                    mission_outcome=outcome,
                    stopped_page=body.get("stopped_page"),
                    page_range=req_page_range,
                )
                # Auto-capture XNotes ONLY for completed tests >= 90s (never skip/partial or <90s accidental clicks!)
                if res.get("ok") and outcome == "done" and dur_sec >= 90:
                    sess_obj = res.get("session") or {}
                    pr_for_cap = sess_obj.get("page_range") or req_page_range
                    is_physical_or_exam = (
                        not pr_for_cap
                        or "Basılı" in str(pr_for_cap)
                        or "Soru ·" in str(pr_for_cap)
                        or "Deneme" in str(sess_obj.get("subject", ""))
                    )
                    if not is_physical_or_exam or "PDF" in str(pr_for_cap):
                        auto_pipeline.enqueue_mission_done(
                            {
                                "source": sess_obj.get("source"),
                                "topic_id": sess_obj.get("topic_id"),
                                "title": sess_obj.get("topic"),
                                "page_range": pr_for_cap,
                                "subject": sess_obj.get("subject"),
                            },
                            duration_seconds=dur_sec,
                        )
                        res["auto_capture_started"] = True
            elif path == "/api/notes/resolve":
                res = engine.resolve_session_notes(body.get("session_ids"))
            elif path == "/api/mastery/review/dismiss":
                res = mastery_engine.dismiss_review(
                    review_id=body["review_id"],
                    reason=body.get("reason", "Kapatıldı"),
                )
                res["state"] = engine.get_full_state()
            elif path == "/api/session/log":
                res = engine.log_session(
                    subject=body["subject"],
                    source=body.get("source", ""),
                    topic=body.get("topic", ""),
                    correct=int(body.get("correct", 0)),
                    wrong=int(body.get("wrong", 0)),
                    blank=int(body.get("blank", 0)),
                    minutes=int(body.get("minutes", 20)),
                    mode=body.get("mode"),
                    note=body.get("note", ""),
                )
            elif path == "/api/mistake/add":
                res = engine.add_mistake(
                    subject=body["subject"],
                    topic=body["topic"],
                    source=body.get("source", ""),
                    reason=body.get("reason", "bilgi_eksigi"),
                    note=body.get("note", ""),
                )
            elif path == "/api/mistake/review":
                res = engine.review_mistake(
                    mistake_id=body["mistake_id"],
                    success=bool(body.get("success", True)),
                )
            elif path == "/api/exam/add":
                res = engine.add_exam(
                    exam_type=body["exam_type"],
                    name=body["name"],
                    breakdown=body["breakdown"],
                    exam_date=body.get("date"),
                    note=body.get("note", ""),
                )
            elif path == "/api/topic/update":
                res = engine.update_topic(
                    topic_id=body["topic_id"],
                    progress=body.get("progress"),
                    cycle=bool(body.get("cycle", False)),
                )
            elif path == "/api/saga/toggle":
                res = engine.toggle_saga_stone(
                    stone_id=body["stone_id"],
                    done=body.get("done"),
                )
            elif path == "/api/shop/buy":
                res = engine.buy_reward(body["item_id"])
            elif path == "/api/shop/add":
                res = engine.add_shop_item(
                    name=body["name"],
                    cost=int(body["cost"]),
                    timer_minutes=int(body.get("timer_minutes", 20)),
                    icon=body.get("icon", "🎁"),
                )
            elif path == "/api/burnout/brake":
                res = engine.pull_smart_brake()
            elif path == "/api/checkin":
                res = engine.log_checkin(
                    energy=int(body.get("energy", 6)),
                    friction=body.get("friction", ""),
                    note=body.get("note", ""),
                )
            elif path == "/api/radar/scan":
                pdf_radar.scan_books_dir(force=bool(body.get("force", False)))
                if tablet_bridge.list_adb_devices():
                    tablet_bridge.sync_xnote_tails_from_tablet(force=True)
                res = {
                    "ok": True,
                    "radar": pdf_radar.get_radar_state(),
                    "bridge": tablet_bridge.get_bridge_status(),
                }
            elif path == "/api/tablet/syncthing":
                res = tablet_bridge.start_syncthing(open_browser=bool(body.get("open_browser", False)))
                res["bridge"] = tablet_bridge.get_bridge_status()
            elif path == "/api/tablet/install-apk":
                res = tablet_bridge.install_tablet_apk(body.get("serial"))
                res["bridge"] = tablet_bridge.get_bridge_status()
            elif path == "/api/tablet/wifi":
                res = tablet_bridge.connect_wireless(body.get("address"))
                res["bridge"] = tablet_bridge.get_bridge_status()
            elif path == "/api/tablet/pull":
                # First do instant 0.2s XNotes ZipTail sync; fallback to full pull only for brand-new books
                res = tablet_bridge.sync_xnote_tails_from_tablet(body.get("serial"), force=True)
                res["bridge"] = tablet_bridge.get_bridge_status()
            elif path == "/api/tablet/scrcpy":
                res = tablet_bridge.launch_scrcpy()
            elif path == "/api/tablet/playstore":
                res = tablet_bridge.open_play_store_annotator(body.get("app", "xodo"))
            elif path == "/api/mastery/capture":
                res = mastery_engine.capture_test_review(
                    book_file=body.get("book_file"),
                    source=body.get("source"),
                    topic_id=body.get("topic_id"),
                    topic_text=body.get("topic"),
                    hint_page=int(body["page"]) if body.get("page") else None,
                )
                res["state"] = engine.get_full_state()
            elif path == "/api/mastery/gap/add":
                res = mastery_engine.record_gap(
                    subject=body["subject"],
                    topic_id=body.get("topic_id"),
                    topic_name=body.get("topic_name", body["subject"]),
                    kazanim=body["kazanim"],
                    question_type=body.get("question_type", "Kavram / Tanım Karışıklığı"),
                    root_cause=body.get("root_cause", "bilgi_eksigi"),
                    golden_rule=body.get("golden_rule", ""),
                    source=body.get("source", ""),
                    page=int(body["page"]) if body.get("page") else None,
                    question_no=int(body["question_no"]) if body.get("question_no") else None,
                    user_answer=body.get("user_answer"),
                    correct_answer=body.get("correct_answer"),
                    outcome=body.get("outcome", "wrong"),
                    review_id=body.get("review_id"),
                    sync_to_loot=bool(body.get("sync_to_loot", True)),
                )
                res["state"] = engine.get_full_state()
            elif path == "/api/mastery/quiz/submit":
                res = mastery_engine.submit_quiz(
                    quiz_id=body["quiz_id"],
                    answers=body.get("answers", {}),
                )
            elif path == "/api/mastery/quiz/reset":
                res = mastery_engine.reset_quiz(quiz_id=body["quiz_id"])
                res["state"] = engine.get_full_state()
            elif path == "/api/mastery/quiz/send-tablet":
                res = mastery_engine.export_quiz_pdf(
                    quiz_id=body["quiz_id"],
                    send_to_tablet=True,
                )
                res["state"] = engine.get_full_state()
            elif path == "/api/deck/crop":
                res = test_analysis_core.crop_quiz_questions(quiz_id=body["quiz_id"])
            elif path == "/api/deck/second-round":
                res = test_analysis_core.request_second_round(
                    quiz_id=body.get("quiz_id"),
                    topic_id=body.get("topic_id"),
                )
                res["state"] = engine.get_full_state()
            elif path == "/api/guided/request":
                res = test_analysis_core.request_guided_lesson(
                    book_file=body["book_file"],
                    book_name=body.get("book_name", body["book_file"]),
                    test_name=body["test_name"],
                    page_range=body.get("page_range", ""),
                    start_page=int(body["start_page"]) if body.get("start_page") else None,
                    end_page=int(body["end_page"]) if body.get("end_page") else None,
                    topic_id=body.get("topic_id"),
                    subject=body.get("subject", ""),
                    unit=body.get("unit", ""),
                )
                res["books"] = test_analysis_core.get_books_toc_with_decks()
                res["state"] = engine.get_full_state()
            elif path == "/api/guided/prepare":
                res = test_analysis_core.prepare_clean_book_test(
                    book_file=body["book_file"],
                    start_page=int(body["start_page"]),
                    end_page=int(body["end_page"]),
                    prefix=body.get("prefix", "gl"),
                )
            else:
                self._send_json({"ok": False, "error": "Endpoint bulunamadı"}, HTTPStatus.NOT_FOUND)
                return

            self._send_json(res)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NEURO-YKS 2027 OS Local Server")
    parser.add_argument("--host", default=HOST, help="Bind address (default 0.0.0.0 for LAN/mobile sync)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    # Ensure mobile pairing token exists immediately on boot
    mobile_sync.load_sync_cfg()
    start_pdf_watcher_thread()
    start_cloud_sync_thread()
    server = ThreadingHTTPServer((args.host, args.port), NeuroHandler)
    local_url = f"http://127.0.0.1:{args.port}"
    lan_info = mobile_sync.get_lan_urls(args.port)
    print("=" * 60)
    print(f"  NEURO-YKS 2027 OS AKTIF -> {local_url}")
    print(f"  Telefon/LAN Senkron     -> {lan_info['primary_lan_url']}")
    print(f"  Veri Kasasi (Vault)     -> {engine.VAULT_DIR}")
    print("  Kapatmak icin Ctrl+C")
    print("=" * 60)

    if not args.no_browser:
        webbrowser.open(local_url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[NEURO-OS] Sunucu guvenle kapatildi.")
        server.server_close()


if __name__ == "__main__":
    main()
