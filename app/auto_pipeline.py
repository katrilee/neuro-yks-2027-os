#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Autonomous PDF Change & Test Completion Auto-Analysis Pipeline

Runs silently inside app/server.py at ZERO AI token cost:
  1) Tracks per-page stroke deltas across XNotes live manifests & local books_sync/ PDFs
     (vault/page_delta_state.json).
  2) Debounces edits for 20 seconds so mid-solution writing never triggers early capture.
  3) Resolves the narrowest matching TOC test range, captures 165 DPI annotated snapshots,
     runs deterministic tick/empty zone scanning, and auto-attaches answer keys
     (JSON for vector-text books or 3x cropped strip PNG for scanned PDFs).
  4) Logs every event in vault/auto_events.json so the UI displays a calm, non-blocking
     activity feed and the coach brief immediately picks up ready packets.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
VAULT_DIR = ROOT_DIR / "vault"
DELTA_STATE_JSON = VAULT_DIR / "page_delta_state.json"
AUTO_EVENTS_JSON = VAULT_DIR / "auto_events.json"
TOC_MAP_JSON = VAULT_DIR / "books_toc_map.json"

DEBOUNCE_SECONDS = 20.0
MIN_STROKE_DELTA = 3
MAX_EVENTS = 40

_LOCK = threading.RLock()
_PENDING: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return dict(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return dict(default)


def _save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _default_events_doc() -> dict[str, Any]:
    return {
        "enabled": True,
        "debounce_seconds": int(DEBOUNCE_SECONDS),
        "events": [],
        "updated_at": _now_iso(),
    }


def read_events_doc() -> dict[str, Any]:
    with _LOCK:
        doc = _load_json(AUTO_EVENTS_JSON, _default_events_doc())
        if "enabled" not in doc:
            doc["enabled"] = True
        if "events" not in doc:
            doc["events"] = []
        return doc


def set_enabled(enabled: bool) -> dict[str, Any]:
    with _LOCK:
        doc = read_events_doc()
        doc["enabled"] = bool(enabled)
        doc["updated_at"] = _now_iso()
        _save_json_atomic(AUTO_EVENTS_JSON, doc)
        return {"ok": True, "enabled": doc["enabled"]}


def _push_event(
    kind: str,
    title: str,
    detail: str,
    book_file: str | None = None,
    page_range: str | None = None,
    review_id: str | None = None,
    answer_key_mode: str | None = None,
    status: str = "ready",
) -> dict[str, Any]:
    with _LOCK:
        doc = read_events_doc()
        ev = {
            "id": f"auto_{uuid.uuid4().hex[:8]}",
            "timestamp": _now_iso(),
            "kind": kind,
            "status": status,
            "title": title,
            "detail": detail,
            "book_file": book_file,
            "page_range": page_range,
            "review_id": review_id,
            "answer_key_mode": answer_key_mode,
        }
        doc["events"].insert(0, ev)
        doc["events"] = doc["events"][:MAX_EVENTS]
        doc["updated_at"] = _now_iso()
        _save_json_atomic(AUTO_EVENTS_JSON, doc)
        return ev


def compute_page_deltas(
    filename: str,
    page_strokes: dict[str, int] | dict[int, int],
    min_delta: int = MIN_STROKE_DELTA,
    seed_only: bool = False,
) -> list[int]:
    """
    Compares {page_1based: stroke_count} against persistent vault/page_delta_state.json
    and returns sorted pages whose stroke count increased by >= min_delta.
    On first sight of a book (no baseline yet), seeds baseline without firing false positives
    unless seed_only=False is explicitly forced after baseline exists.
    """
    norm_new = {str(int(k)): int(v) for k, v in (page_strokes or {}).items() if int(v) >= 0}
    with _LOCK:
        state = _load_json(DELTA_STATE_JSON, {"books": {}})
        books = state.setdefault("books", {})
        prev = books.get(filename)
        if prev is None or seed_only:
            books[filename] = {
                "page_strokes": norm_new,
                "seeded_at": _now_iso(),
                "updated_at": _now_iso(),
            }
            _save_json_atomic(DELTA_STATE_JSON, state)
            return []

        prev_map = prev.get("page_strokes") or {}
        changed_pages: list[int] = []
        for p_str, new_cnt in norm_new.items():
            old_cnt = int(prev_map.get(p_str, 0))
            if new_cnt - old_cnt >= min_delta:
                changed_pages.append(int(p_str))

        if changed_pages or norm_new != prev_map:
            prev["page_strokes"] = norm_new
            prev["updated_at"] = _now_iso()
            _save_json_atomic(DELTA_STATE_JSON, state)

        return sorted(set(changed_pages))


def _narrowest_toc_entry(book_file: str, page_1based: int) -> dict[str, Any] | None:
    toc = _load_json(TOC_MAP_JSON, {})
    book = toc.get(book_file)
    if not book:
        return None
    containing = [
        e for e in book.get("entries", [])
        if int(e.get("page", 0)) <= page_1based <= int(e.get("end_page", e.get("page", 0)))
    ]
    if not containing:
        return None
    return min(containing, key=lambda e: int(e.get("end_page", e["page"])) - int(e["page"]))


def _group_changed_pages_to_range(book_file: str, pages: list[int]) -> tuple[str, dict[str, Any] | None]:
    if not pages:
        return "", None
    anchor = pages[-1]
    entry = _narrowest_toc_entry(book_file, anchor)
    if entry and (int(entry.get("end_page", entry["page"])) - int(entry["page"]) <= 4):
        sp = int(entry["page"])
        ep = int(entry.get("end_page", sp))
        pr = f"s. {sp}–{ep}" if sp != ep else f"s. {sp}"
        return pr, entry
    p_min, p_max = min(pages), max(pages)
    if p_max - p_min > 3:
        p_min = max(p_max - 3, p_min)
    pr = f"s. {p_min}–{p_max}" if p_min != p_max else f"s. {p_min}"
    return pr, entry


def enqueue_pdf_change(
    filename: str,
    page_strokes: dict[str, int] | dict[int, int] | None = None,
    explicit_pages: list[int] | None = None,
    now_ts: float | None = None,
) -> list[int]:
    """Queues newly inked pages into the 20s debounce buffer. Returns detected changed pages."""
    if not read_events_doc().get("enabled", True):
        return []
    if explicit_pages is not None:
        changed = sorted({int(p) for p in explicit_pages if int(p) > 0})
    elif page_strokes is not None:
        changed = compute_page_deltas(filename, page_strokes)
    else:
        changed = []

    if not changed:
        return []

    t = time.time() if now_ts is None else now_ts
    with _LOCK:
        item = _PENDING.get(filename)
        if item:
            item["pages"] = sorted(set(item["pages"]) | set(changed))
            item["last_change_ts"] = t
        else:
            _PENDING[filename] = {
                "filename": filename,
                "pages": changed,
                "first_change_ts": t,
                "last_change_ts": t,
                "trigger": "auto_pdf",
            }
    return changed


def enqueue_mission_done(mission: dict[str, Any], duration_seconds: int = 0) -> bool:
    """Queues automatic post-test capture whenever a mission is marked done via arena or checkbox."""
    if not read_events_doc().get("enabled", True):
        return False
    pr = str(mission.get("page_range") or "")
    subj = str(mission.get("subject") or "")
    if not pr or "Basılı" in pr or "Soru ·" in pr or "Deneme" in subj:
        if "PDF" not in pr:
            return False
    if mission.get("skipped"):
        return False
    if duration_seconds and duration_seconds < 60:
        return False

    import mastery_engine  # local sibling
    def _run() -> None:
        try:
            res = mastery_engine.capture_test_review(
                book_file=mission.get("book_file"),
                source=mission.get("source"),
                topic_id=mission.get("topic_id"),
                topic_text=mission.get("title"),
                page_range=pr,
                trigger="auto_mission",
            )
            if res.get("ok"):
                rev = res.get("review") or {}
                ak = rev.get("answer_key") or {}
                ak_mode = ak.get("mode")
                _push_event(
                    kind="auto_mission",
                    title=f"{rev.get('book_name') or mission.get('source')} — {rev.get('test_name') or mission.get('title')}",
                    detail=f"Görev tamamlandı · {rev.get('page_range')} otomatik yakalandı"
                    + (f" · Anahtar ({'JSON' if ak_mode == 'json' else 'PNG'}) bağlı" if ak_mode else ""),
                    book_file=rev.get("book_file"),
                    page_range=rev.get("page_range"),
                    review_id=rev.get("id"),
                    answer_key_mode=ak_mode,
                    status="ready",
                )
        except Exception as exc:
            mastery_engine._log_capture_error("auto_mission_capture", exc)

    threading.Thread(target=_run, daemon=True, name="auto-mission-capture").start()
    return True


def flush_ready_jobs(now_ts: float | None = None, debounce_seconds: float = DEBOUNCE_SECONDS) -> list[dict[str, Any]]:
    """Processes any debounced PDF page-delta jobs whose quiet period has elapsed."""
    if not read_events_doc().get("enabled", True):
        return []
    t = time.time() if now_ts is None else now_ts
    ready: list[dict[str, Any]] = []
    with _LOCK:
        for fname, item in list(_PENDING.items()):
            if t - item["last_change_ts"] >= debounce_seconds:
                ready.append(_PENDING.pop(fname))

    processed: list[dict[str, Any]] = []
    if not ready:
        return processed

    import mastery_engine  # local sibling
    for job in ready:
        fname = job["filename"]
        pages = job["pages"]
        pr, entry = _group_changed_pages_to_range(fname, pages)
        if not pr:
            continue
        try:
            res = mastery_engine.capture_test_review(
                book_file=fname,
                topic_id=(entry or {}).get("topic_id"),
                topic_text=(entry or {}).get("test"),
                page_range=pr,
                trigger="auto_pdf",
            )
            if res.get("ok"):
                rev = res.get("review") or {}
                ak = rev.get("answer_key") or {}
                ak_mode = ak.get("mode")
                ev = _push_event(
                    kind="auto_pdf",
                    title=f"{rev.get('book_name') or fname} — {rev.get('test_name') or pr}",
                    detail=f"Yeni çizim algılandı ({', '.join(f's.{p}' for p in pages[:4])}) · "
                    f"{rev.get('ink_telemetry', {}).get('flagged_count', 0)} tik'siz/boş bölge"
                    + (f" · Anahtar ({'JSON' if ak_mode == 'json' else 'PNG'}) hazır" if ak_mode else ""),
                    book_file=fname,
                    page_range=rev.get("page_range") or pr,
                    review_id=rev.get("id"),
                    answer_key_mode=ak_mode,
                    status="ready",
                )
                processed.append(ev)
        except Exception as exc:
            mastery_engine._log_capture_error(f"auto_pdf_flush:{fname}", exc)

    return processed


def get_status() -> dict[str, Any]:
    with _LOCK:
        doc = read_events_doc()
        pending_list = [
            {
                "filename": v["filename"],
                "pages": v["pages"],
                "waiting_sec": max(0, int(DEBOUNCE_SECONDS - (time.time() - v["last_change_ts"]))),
            }
            for v in _PENDING.values()
        ]
    return {
        "ok": True,
        "enabled": doc.get("enabled", True),
        "debounce_seconds": int(DEBOUNCE_SECONDS),
        "pending_queue": pending_list,
        "events": doc.get("events", [])[:15],
        "updated_at": doc.get("updated_at"),
    }


def extract_page_strokes_from_manifest(manifest: dict[str, Any]) -> dict[str, int]:
    """Builds {page_1based_str: stroke_count} from an XNotes manifest dict."""
    out: dict[str, int] = {}
    for idx, pg in enumerate(manifest.get("pages") or []):
        pnum = (int(pg["pdf_page"]) + 1) if pg.get("pdf_page") is not None else (idx + 1)
        items = pg.get("items") or []
        if items:
            out[str(pnum)] = len(items)
    return out
