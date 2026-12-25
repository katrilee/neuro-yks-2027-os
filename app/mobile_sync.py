#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Mobile Companion Bidirectional Sync Layer (Zero External Dependencies)

Provides:
  - Cryptographic pairing token management (vault/mobile_sync.json)
  - LAN / VPN / configured remote endpoint discovery
  - Idempotent outbox replay (deduplicated by client_op_id)
  - Cross-day mission reconciliation for offline-completed tasks
  - Compact snapshot bundle export for the Android APK companion
"""

from __future__ import annotations

import ipaddress
import json
import secrets
import socket
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import auto_pipeline
import engine
import mastery_engine
import pdf_radar
import tablet_bridge
import test_analysis_core

SYNC_CFG_LOCK = threading.RLock()
MAX_PROCESSED_OPS = 2000
DEFAULT_PORT = 8727


def _sync_cfg_path() -> Path:
    return engine.VAULT_DIR / "mobile_sync.json"


def _default_sync_cfg() -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "token": secrets.token_urlsafe(24),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "remote_url": "",
        "devices": {},
        "processed_ops": {},  # client_op_id -> {path, ts, ok}
        "last_push_at": None,
        "last_pull_at": None,
        "total_ops_applied": 0,
    }


def load_sync_cfg() -> dict[str, Any]:
    with SYNC_CFG_LOCK:
        p = _sync_cfg_path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("token"):
                    data.setdefault("devices", {})
                    data.setdefault("processed_ops", {})
                    data.setdefault("remote_url", "")
                    return data
            except Exception:
                pass
        cfg = _default_sync_cfg()
        save_sync_cfg(cfg)
        return cfg


def save_sync_cfg(cfg: dict[str, Any]) -> None:
    with SYNC_CFG_LOCK:
        p = _sync_cfg_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        # Keep processed_ops bounded so JSON stays compact forever
        ops = cfg.get("processed_ops") or {}
        if len(ops) > MAX_PROCESSED_OPS:
            ordered = sorted(ops.items(), key=lambda kv: str((kv[1] or {}).get("ts") or ""))
            cfg["processed_ops"] = dict(ordered[-MAX_PROCESSED_OPS:])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)


def get_pairing_token() -> str:
    return str(load_sync_cfg()["token"])


def verify_token(provided: str | None) -> bool:
    if not provided:
        return False
    expected = get_pairing_token()
    return secrets.compare_digest(str(provided).strip(), expected)


def is_loopback_address(ip_str: str | None) -> bool:
    if not ip_str:
        return False
    clean = ip_str.strip()
    if clean.startswith("::ffff:"):
        clean = clean[7:]
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return clean in ("localhost",)


def get_lan_urls(port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Detects primary LAN IPv4 (192.168.x.x / 10.x.x.x) plus VPN/secondary interfaces."""
    candidates: list[str] = []
    # Preferred route IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            candidates.append(ip)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in candidates:
                candidates.append(ip)
    except Exception:
        pass

    def _score(ip: str) -> tuple[int, str]:
        if ip.startswith("192.168."):
            return (0, ip)
        if ip.startswith("10."):
            return (1, ip)
        if ip.startswith("172."):
            return (2, ip)
        if ip.startswith("26."):  # Radmin VPN
            return (3, ip)
        return (4, ip)

    candidates.sort(key=_score)
    urls = [f"http://{ip}:{port}" for ip in candidates]
    cfg = load_sync_cfg()
    remote_url = str(cfg.get("remote_url") or "").strip().rstrip("/")
    return {
        "primary_lan_url": urls[0] if urls else f"http://127.0.0.1:{port}",
        "lan_urls": urls,
        "remote_url": remote_url,
    }


def get_mobile_info(port: int = DEFAULT_PORT, include_token: bool = True) -> dict[str, Any]:
    cfg = load_sync_cfg()
    urls = get_lan_urls(port)
    info: dict[str, Any] = {
        "ok": True,
        "app": "neuro-yks-27",
        "version": engine.get_vault_version(),
        "server_time": datetime.now().isoformat(timespec="seconds"),
        **urls,
        "last_push_at": cfg.get("last_push_at"),
        "last_pull_at": cfg.get("last_pull_at"),
        "total_ops_applied": int(cfg.get("total_ops_applied") or 0),
        "devices": cfg.get("devices") or {},
    }
    if include_token:
        info["token"] = cfg["token"]
    return info


def set_remote_url(remote_url: str) -> dict[str, Any]:
    cfg = load_sync_cfg()
    clean = (remote_url or "").strip().rstrip("/")
    cfg["remote_url"] = clean
    save_sync_cfg(cfg)
    return {"ok": True, "remote_url": clean}


def _mark_mission_in_daily_schedule_if_missing(
    mission_id: str,
    outcome: str,
    duration_sec: int,
    stopped_page: str | None = None,
    note: str = "",
) -> bool:
    """If an offline-completed mission rolled over to another day on PC, reconcile it cleanly."""
    if not mission_id:
        return False
    ds_path = engine.VAULT_DIR / "daily_schedule.json"
    if not ds_path.exists():
        return False
    try:
        ds = json.loads(ds_path.read_text(encoding="utf-8"))
        changed = False
        for day in ds.get("days", []):
            for m in day.get("missions", []):
                if m.get("id") != mission_id:
                    continue
                if outcome == "done" and not m.get("done"):
                    m["done"] = True
                    m["completed_at"] = engine.now_iso()
                    m.pop("in_progress_sec", None)
                    m.pop("stopped_page", None)
                    changed = True
                elif outcome == "skip" and not m.get("done"):
                    m["done"] = True
                    m["skipped"] = True
                    m["completed_at"] = engine.now_iso()
                    m.pop("in_progress_sec", None)
                    if note.strip():
                        m["last_note"] = note.strip()
                    changed = True
                elif outcome == "partial" and not m.get("done"):
                    m["in_progress_sec"] = int(m.get("in_progress_sec", 0)) + max(0, int(duration_sec))
                    if stopped_page:
                        m["stopped_page"] = stopped_page
                    if note.strip():
                        m["last_note"] = note.strip()
                    changed = True
                break
        if changed:
            tmp = ds_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(ds, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(ds_path)
            return True
    except Exception:
        pass
    return False


def _mission_exists_in_active_sprint(mission_id: str | None) -> bool:
    if not mission_id:
        return False
    try:
        sprint = engine.read_vault("sprint")
        return any(m.get("id") == mission_id for m in (sprint.get("missions") or []))
    except Exception:
        return False


def _execute_single_op(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Executes one mobile outbox mutation against the authoritative PC vault engine."""
    if path == "/api/phone-lock":
        return engine.toggle_phone_lock(body.get("active"))

    if path == "/api/spark":
        return engine.complete_spark()

    if path == "/api/mission/toggle":
        mid = str(body["mission_id"])
        desired_done = body.get("done")
        if _mission_exists_in_active_sprint(mid):
            if desired_done is not None:
                sprint = engine.read_vault("sprint")
                cur_m = next((x for x in (sprint.get("missions") or []) if x.get("id") == mid), None)
                if cur_m and bool(cur_m.get("done")) == bool(desired_done):
                    return {"ok": True, "mission": cur_m, "already_in_state": True}
            res = engine.toggle_mission(mid)
            if res.get("ok"):
                m_obj = next(
                    (x for x in (res.get("state", {}).get("sprint", {}).get("missions") or []) if x.get("id") == mid),
                    None,
                )
                if m_obj and m_obj.get("done"):
                    auto_pipeline.enqueue_mission_done(m_obj)
            return res
        # Cross-day fallback: toggle directly in daily_schedule.json
        outcome = "done" if desired_done is not False else "partial"
        ok = _mark_mission_in_daily_schedule_if_missing(mid, outcome, 0)
        return {"ok": ok, "cross_day_reconciled": ok}

    if path == "/api/daily/select":
        return engine.select_daily_date(str(body["date"]))

    if path == "/api/daily/carryover":
        return engine.carry_over_day(str(body["date"]))

    if path == "/api/sprint/week":
        return engine.switch_sprint_week(int(body["week"]))

    if path == "/api/flow/save":
        return engine.save_active_session(body)

    if path == "/api/flow/clear":
        return engine.clear_active_flow(keep_park=bool(body.get("keep_park", True)))

    if path == "/api/flow/log":
        outcome = str(
            body.get("mission_outcome") or ("done" if body.get("complete_mission", True) else "partial")
        ).strip().lower()
        dur_sec = max(5 if outcome == "skip" else 10, int(body.get("duration_seconds", 60)))
        req_page_range = body.get("page_range")
        mid = body.get("mission_id")
        in_active_sprint = _mission_exists_in_active_sprint(mid)
        res = engine.log_flow_session(
            subject=str(body["subject"]),
            source=str(body.get("source", "")),
            topic=str(body.get("topic", "")),
            duration_seconds=dur_sec,
            feeling=str(body.get("feeling", "flow")),
            note=str(body.get("note", "")),
            mission_id=mid if in_active_sprint else None,
            complete_mission=bool(body.get("complete_mission", True)),
            topic_id=body.get("topic_id"),
            started_at=body.get("started_at"),
            ended_at=body.get("ended_at"),
            paused_seconds=int(body.get("paused_seconds", 0)),
            kill_boss=bool(body.get("kill_boss", False)),
            mission_outcome=outcome,
            stopped_page=body.get("stopped_page"),
            page_range=req_page_range,
            client_date=body.get("client_date") or (str(body.get("ended_at"))[:10] if body.get("ended_at") else None),
        )
        # Reconcile mission across days if it rolled over while phone was offline
        if res.get("ok") and mid and not in_active_sprint:
            _mark_mission_in_daily_schedule_if_missing(
                mid,
                outcome,
                dur_sec,
                stopped_page=body.get("stopped_page"),
                note=str(body.get("note", "")),
            )
            res["cross_day_reconciled"] = True
        # Trigger background XNotes capture only for real completed PDF tests >= 90s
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
        return res

    if path == "/api/notes/resolve":
        return engine.resolve_session_notes(body.get("session_ids"))

    if path == "/api/mastery/review/dismiss":
        return mastery_engine.dismiss_review(
            review_id=str(body["review_id"]),
            reason=str(body.get("reason", "Kapatıldı")),
        )

    if path == "/api/session/log":
        return engine.log_session(
            subject=str(body["subject"]),
            source=str(body.get("source", "")),
            topic=str(body.get("topic", "")),
            correct=int(body.get("correct", 0)),
            wrong=int(body.get("wrong", 0)),
            blank=int(body.get("blank", 0)),
            minutes=int(body.get("minutes", 20)),
            mode=body.get("mode"),
            note=str(body.get("note", "")),
        )

    if path == "/api/mistake/add":
        return engine.add_mistake(
            subject=str(body["subject"]),
            topic=str(body["topic"]),
            source=str(body.get("source", "")),
            reason=str(body.get("reason", "bilgi_eksigi")),
            note=str(body.get("note", "")),
        )

    if path == "/api/mistake/review":
        return engine.review_mistake(
            mistake_id=str(body["mistake_id"]),
            success=bool(body.get("success", True)),
        )

    if path == "/api/exam/add":
        return engine.add_exam(
            exam_type=str(body["exam_type"]),
            name=str(body["name"]),
            breakdown=dict(body["breakdown"]),
            exam_date=body.get("date"),
            note=str(body.get("note", "")),
        )

    if path == "/api/topic/update":
        return engine.update_topic(
            topic_id=str(body["topic_id"]),
            progress=body.get("progress"),
            cycle=bool(body.get("cycle", False)),
        )

    if path == "/api/saga/toggle":
        return engine.toggle_saga_stone(
            stone_id=str(body["stone_id"]),
            done=body.get("done"),
        )

    if path == "/api/shop/buy":
        return engine.buy_reward(str(body["item_id"]))

    if path == "/api/shop/add":
        return engine.add_shop_item(
            name=str(body["name"]),
            cost=int(body["cost"]),
            timer_minutes=int(body.get("timer_minutes", 20)),
            icon=str(body.get("icon", "🎁")),
        )

    if path == "/api/burnout/brake":
        return engine.pull_smart_brake()

    if path == "/api/checkin":
        return engine.log_checkin(
            energy=int(body.get("energy", 6)),
            friction=str(body.get("friction", "")),
            note=str(body.get("note", "")),
        )

    if path == "/api/mastery/quiz/submit":
        return mastery_engine.submit_quiz(
            quiz_id=str(body["quiz_id"]),
            answers=dict(body.get("answers", {})),
        )

    if path == "/api/mastery/quiz/reset":
        return mastery_engine.reset_quiz(quiz_id=str(body["quiz_id"]))

    if path == "/api/auto/toggle":
        res = auto_pipeline.set_enabled(bool(body.get("enabled", True)))
        res["auto"] = auto_pipeline.get_status()
        return res

    if path == "/api/deck/second-round":
        return test_analysis_core.request_second_round(
            quiz_id=body.get("quiz_id"),
            topic_id=body.get("topic_id"),
        )

    if path == "/api/guided/request":
        return test_analysis_core.request_guided_lesson(
            book_file=str(body["book_file"]),
            book_name=str(body.get("book_name", body["book_file"])),
            test_name=str(body["test_name"]),
            page_range=str(body.get("page_range", "")),
            start_page=int(body["start_page"]) if body.get("start_page") else None,
            end_page=int(body["end_page"]) if body.get("end_page") else None,
            topic_id=body.get("topic_id"),
            subject=str(body.get("subject", "")),
            unit=str(body.get("unit", "")),
        )

    return {"ok": False, "error": f"Desteklenmeyen senkron komutu: {path}"}


def _strip_heavy_state(res: dict[str, Any]) -> dict[str, Any]:
    """Removes embedded full-state blobs from per-op results so batch responses stay tiny."""
    if not isinstance(res, dict):
        return {"ok": bool(res)}
    out = dict(res)
    out.pop("state", None)
    out.pop("books", None)
    return out


def apply_sync_ops(
    ops: list[dict[str, Any]],
    device_id: str = "android",
    device_name: str = "Telefon",
    include_bundle: bool = True,
) -> dict[str, Any]:
    cfg = load_sync_cfg()
    processed = cfg.setdefault("processed_ops", {})
    results: list[dict[str, Any]] = []
    applied = 0
    skipped = 0
    failed = 0
    now = datetime.now().isoformat(timespec="seconds")

    for op in ops:
        op_id = str(op.get("client_op_id") or "").strip()
        path = str(op.get("path") or "").strip()
        body = op.get("body") if isinstance(op.get("body"), dict) else {}
        if not op_id or not path:
            results.append({"client_op_id": op_id, "ok": False, "error": "Eksik op_id/path", "permanent": True})
            failed += 1
            continue
        if op_id in processed:
            skipped += 1
            results.append({
                "client_op_id": op_id,
                "ok": True,
                "duplicate": True,
                "confirmed": True,
            })
            continue
        try:
            raw_res = _execute_single_op(path, body)
            ok = bool(raw_res.get("ok", True))
            if ok:
                processed[op_id] = {"path": path, "ts": now, "device_id": device_id}
                applied += 1
                results.append({
                    "client_op_id": op_id,
                    "ok": True,
                    "confirmed": True,
                    "summary": _strip_heavy_state(raw_res),
                })
            else:
                failed += 1
                err_msg = str(raw_res.get("error") or "İşlem uygulanamadı")
                permanent = "Desteklenmeyen" in err_msg or "bulunamadı" in err_msg.lower()
                if permanent:
                    # Mark rejected permanent ops so the phone won't retry infinitely
                    processed[op_id] = {"path": path, "ts": now, "device_id": device_id, "rejected": err_msg}
                results.append({
                    "client_op_id": op_id,
                    "ok": False,
                    "error": err_msg,
                    "permanent": permanent,
                    "confirmed": permanent,
                })
        except KeyError as exc:
            failed += 1
            err_msg = f"Eksik alan: {exc}"
            processed[op_id] = {"path": path, "ts": now, "device_id": device_id, "rejected": err_msg}
            results.append({
                "client_op_id": op_id,
                "ok": False,
                "error": err_msg,
                "permanent": True,
                "confirmed": True,
            })
        except Exception as exc:
            failed += 1
            results.append({
                "client_op_id": op_id,
                "ok": False,
                "error": str(exc),
                "permanent": False,
                "confirmed": False,
            })

    cfg["last_push_at"] = now
    cfg["total_ops_applied"] = int(cfg.get("total_ops_applied") or 0) + applied
    cfg.setdefault("devices", {})[device_id] = {
        "name": device_name,
        "last_seen_at": now,
        "last_applied": applied,
        "last_skipped": skipped,
    }
    save_sync_cfg(cfg)

    resp: dict[str, Any] = {
        "ok": True,
        "applied": applied,
        "skipped_duplicates": skipped,
        "failed": failed,
        "results": results,
        "version": engine.get_vault_version(),
        "server_time": now,
    }
    if include_bundle:
        resp["bundle"] = build_sync_bundle(include_decks=False, touch_pull=False)
    return resp


def _list_media_dir(src: Path) -> list[dict[str, Any]]:
    if not src.exists():
        return []
    out = []
    for f in sorted(src.iterdir()):
        if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".pdf"):
            out.append({"name": f.name, "size": f.stat().st_size})
    return out


def build_sync_bundle(include_decks: bool = True, touch_pull: bool = True) -> dict[str, Any]:
    """Builds the authoritative read snapshot synced to the mobile APK."""
    now = datetime.now().isoformat(timespec="seconds")
    state = engine.get_full_state()
    radar = {"radar": pdf_radar.get_radar_state(), "bridge": tablet_bridge.get_bridge_status()}
    mastery = {"ok": True, "mastery": mastery_engine.get_mastery_state()}
    decks = test_analysis_core.list_quiz_decks()
    books_toc = {"ok": True, "books": test_analysis_core.get_books_toc_with_decks()}
    auto_status = {**auto_pipeline.get_status(), "bridge": tablet_bridge.get_bridge_status()}
    active_session = {"ok": True, "active_session": engine.read_active_session()}

    bundle: dict[str, Any] = {
        "ok": True,
        "version": state.get("version"),
        "server_time": now,
        "state": state,
        "radar": radar,
        "mastery": mastery,
        "decks": {"ok": True, "decks": decks},
        "books_toc": books_toc,
        "auto_status": auto_status,
        "flow_active": active_session,
        "media_index": {
            "quiz-crops": _list_media_dir(test_analysis_core.QUIZ_CROPS_DIR),
            "test-snapshots": _list_media_dir(mastery_engine.SNAPSHOTS_DIR),
            "radar-previews": _list_media_dir(pdf_radar.PREVIEWS_DIR),
            "quiz-pdfs": _list_media_dir(mastery_engine.QUIZ_PDFS_DIR),
        },
    }
    if include_decks:
        full_decks: dict[str, Any] = {}
        for dk in decks:
            did = dk.get("id")
            if not did:
                continue
            full_dk = test_analysis_core.get_quiz_deck(did)
            if full_dk:
                full_decks[did] = {"ok": True, "deck": full_dk}
        bundle["deck_details"] = full_decks

    if touch_pull:
        cfg = load_sync_cfg()
        cfg["last_pull_at"] = now
        save_sync_cfg(cfg)

    return bundle
