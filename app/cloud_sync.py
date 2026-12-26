#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Always-On Two-Way Cloud Sync Engine (PC <-> Cloudflare Workers + D1)

Generic multi-student template:
  - Reads your personal endpoint & keys from vault/cloud_sync.json (gitignored!).
  - Supports generic `student_key` (and falls back to legacy `arda_key` if present).
  - Works 24/7 even when the PC is completely OFF via your own Cloudflare Worker (`*.workers.dev`).
  - Uses deterministic SHA-256 content hashing so D1 is only written when vault data actually changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import auto_pipeline  # noqa: E402
import engine  # noqa: E402
import mastery_engine  # noqa: E402
import mobile_sync  # noqa: E402
import pdf_radar  # noqa: E402
import tablet_bridge  # noqa: E402
import test_analysis_core  # noqa: E402


def _cfg_path() -> Path:
    return engine.VAULT_DIR / "cloud_sync.json"


def _state_meta_path() -> Path:
    return engine.VAULT_DIR / "cloud_sync_state.json"


def get_student_key(cfg: dict[str, Any] | None) -> str:
    if not cfg:
        return ""
    return str(cfg.get("student_key") or cfg.get("arda_key") or "").strip()


def load_sync_cfg() -> dict[str, Any] | None:
    p = _cfg_path()
    if not p.exists():
        return None
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if cfg.get("sync_url") and cfg.get("admin_key") and get_student_key(cfg):
            return cfg
    except Exception:
        pass
    return None


def init_sync_cfg(sync_url: str, d1_database: str, d1_database_id: str, worker_name: str = "") -> dict[str, Any]:
    existing = load_sync_cfg()
    student_key = get_student_key(existing) or secrets.token_urlsafe(24)
    admin_key = (existing or {}).get("admin_key") or secrets.token_urlsafe(32)
    cfg = {
        "worker_name": worker_name or (existing or {}).get("worker_name") or "neuro-yks-sync",
        "sync_url": sync_url.strip().rstrip("/"),
        "d1_database": d1_database.strip(),
        "d1_database_id": d1_database_id.strip(),
        "student_key": student_key,
        "admin_key": admin_key,
        "created_at": (existing or {}).get("created_at") or datetime.now().isoformat(timespec="seconds"),
    }
    p = _cfg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return cfg


def _load_sync_meta() -> dict[str, Any]:
    p = _state_meta_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_sync_meta(meta: dict[str, Any]) -> None:
    p = _state_meta_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def _strip_ephemeral(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _strip_ephemeral(v)
            for k, v in obj.items()
            if k not in ("server_time", "generated_at", "synced_at", "version")
        }
    if isinstance(obj, list):
        return [_strip_ephemeral(x) for x in obj]
    return obj


def _compute_payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(_strip_ephemeral(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _api_post(cfg: dict[str, Any], route: str, payload: dict[str, Any], timeout: int = 25) -> dict[str, Any]:
    url = cfg["sync_url"].rstrip("/") + "/api/sync/" + route.lstrip("/")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {cfg['admin_key']}",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "NeuroYKSPC/2.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def pull_and_apply(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_sync_cfg()
    if not cfg:
        return {"ok": False, "error": "vault/cloud_sync.json yok"}
    pulled = _api_post(cfg, "admin/pull", {})
    events = pulled.get("events") or []
    if not events:
        return {"ok": True, "pulled_events": 0, "applied_events": 0, "skipped_events": 0}

    ops = [
        {
            "client_op_id": str(ev.get("id") or ""),
            "path": str(ev.get("path") or ""),
            "body": ev.get("body") if isinstance(ev.get("body"), dict) else {},
        }
        for ev in events
        if ev.get("id")
    ]
    res = mobile_sync.apply_sync_ops(ops, device_id="cloud_d1", device_name="Telefon (Bulut)", include_bundle=False)
    ack_ids = [r["client_op_id"] for r in (res.get("results") or []) if r.get("confirmed") and r.get("client_op_id")]
    if ack_ids:
        _api_post(cfg, "admin/ack", {"event_ids": ack_ids})

    return {
        "ok": True,
        "pulled_events": len(events),
        "applied_events": int(res.get("applied") or 0),
        "skipped_events": int(res.get("skipped_duplicates") or 0),
        "acked": len(ack_ids),
    }


def push_state(cfg: dict[str, Any] | None = None, force: bool = False) -> dict[str, Any]:
    cfg = cfg or load_sync_cfg()
    if not cfg:
        return {"ok": False, "error": "vault/cloud_sync.json yok"}
    state = engine.get_full_state()
    decks = test_analysis_core.list_quiz_decks()
    deck_map: dict[str, Any] = {}
    deck_hashes: dict[str, str] = {}
    for d in decks:
        did = d.get("id")
        if did:
            full_d = test_analysis_core.get_quiz_deck(did)
            if full_d:
                deck_map[did] = full_d
                deck_hashes[did] = hashlib.sha256(
                    json.dumps(full_d, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()[:12]

    extras = {
        "radar": {"radar": pdf_radar.get_radar_state(), "bridge": tablet_bridge.get_bridge_status()},
        "mastery": {"ok": True, "mastery": mastery_engine.get_mastery_state()},
        "books_toc": {"ok": True, "books": test_analysis_core.get_books_toc_with_decks()},
        "auto_status": {**auto_pipeline.get_status(), "bridge": tablet_bridge.get_bridge_status()},
        "deck_hashes": deck_hashes,
    }
    content_hash = _compute_payload_hash({"state": state, "extras": extras, "decks": decks, "deck_hashes": deck_hashes})
    version = f"h_{content_hash}"

    meta = _load_sync_meta()
    if not force and meta.get("last_pushed_hash") == content_hash:
        return {"ok": True, "skipped": True, "version": version, "decks_pushed": 0}

    prev_deck_hashes = meta.get("deck_hashes") if isinstance(meta.get("deck_hashes"), dict) else {}
    changed_decks = deck_map if force else {
        did: dk for did, dk in deck_map.items() if prev_deck_hashes.get(did) != deck_hashes.get(did)
    }

    res = _api_post(cfg, "admin/push", {
        "version": version,
        "state": state,
        "extras": extras,
        "decks": decks,
        "deck_map": changed_decks,
    })
    if res.get("ok"):
        _save_sync_meta({
            "last_pushed_hash": content_hash,
            "version": version,
            "deck_hashes": deck_hashes,
            "last_pushed_at": res.get("synced_at") or datetime.now().isoformat(timespec="seconds"),
        })
    return {
        "ok": bool(res.get("ok")),
        "skipped": False,
        "version": version,
        "synced_at": res.get("synced_at"),
        "decks_pushed": len(changed_decks),
    }


def push_release_meta(meta_path: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_sync_cfg()
    if not cfg:
        return {"ok": False, "error": "vault/cloud_sync.json yok"}
    release_obj = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    res = _api_post(cfg, "admin/push", {"latest_release": release_obj})
    return {"ok": bool(res.get("ok")), "versionCode": release_obj.get("versionCode"), "synced_at": res.get("synced_at")}


def sync_now(force_push: bool = True) -> dict[str, Any]:
    cfg = load_sync_cfg()
    if not cfg:
        return {"ok": False, "error": "vault/cloud_sync.json yok"}
    pull_res = pull_and_apply(cfg)
    push_res = push_state(cfg, force=(force_push or pull_res.get("applied_events", 0) > 0))
    return {"ok": True, "pull": pull_res, "push": push_res}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="NEURO-YKS 2027 OS — Two-Way Cloud Sync")
    parser.add_argument("cmd", choices=["init", "sync", "pull", "push", "status", "push-release"], default="sync", nargs="?")
    parser.add_argument("--sync-url", default="", help="Your Cloudflare Worker HTTPS URL")
    parser.add_argument("--d1-db", default="neuro-yks-db", help="D1 database name")
    parser.add_argument("--d1-id", default="", help="D1 database UUID")
    parser.add_argument("--worker-name", default="neuro-yks-sync", help="Cloudflare Worker name")
    parser.add_argument("--meta", default="", help="Path to release-meta.json for push-release")
    parser.add_argument("--force", action="store_true", help="Force full push even if hash unchanged")
    args = parser.parse_args()

    if args.cmd == "init":
        if not args.sync_url:
            print("HATA: --sync-url https://<worker>.workers.dev gerekli.")
            sys.exit(1)
        cfg = init_sync_cfg(args.sync_url, args.d1_db, args.d1_id, args.worker_name)
        print(json.dumps({"ok": True, "sync_url": cfg["sync_url"], "d1_database": cfg["d1_database"]}, ensure_ascii=False, indent=2))
        return

    cfg = load_sync_cfg()
    if not cfg:
        print("HATA: vault/cloud_sync.json yok. Önce scripts/setup-cloud.ps1 veya 'python app/cloud_sync.py init --sync-url ...' çalıştır.")
        sys.exit(1)

    if args.cmd == "status":
        print(json.dumps({"sync_url": cfg["sync_url"], "worker_name": cfg.get("worker_name"), "meta": _load_sync_meta()}, ensure_ascii=False, indent=2))
    elif args.cmd == "pull":
        print(json.dumps(pull_and_apply(cfg), ensure_ascii=False, indent=2))
    elif args.cmd == "push":
        print(json.dumps(push_state(cfg, force=args.force), ensure_ascii=False, indent=2))
    elif args.cmd == "push-release":
        if not args.meta:
            print("HATA: --meta release-meta.json gerekli.")
            sys.exit(1)
        print(json.dumps(push_release_meta(Path(args.meta), cfg), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(sync_now(force_push=args.force), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
