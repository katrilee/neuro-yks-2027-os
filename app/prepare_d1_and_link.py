#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Generic Private APK Download Link + Chunked Cloudflare D1 Seed Generator.

Reads your own Worker URL & keys from vault/cloud_sync.json (gitignored!).
Chunks large JSON values into <= 30,000-char SQL statements to stay safely below D1's 100 KB SQL limit.
Zero personal vault files are modified and zero secrets are echoed!
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
APK_PATH = ROOT_DIR / "NEURO-YKS-27.apk"
DL_CFG_PATH = ROOT_DIR / "vault" / "apk_download.json"

sys.path.insert(0, str(APP_DIR))

import auto_pipeline  # noqa: E402
import cloud_sync  # noqa: E402
import engine  # noqa: E402
import mastery_engine  # noqa: E402
import pdf_radar  # noqa: E402
import tablet_bridge  # noqa: E402
import test_analysis_core  # noqa: E402


def _read_version_props() -> dict[str, str]:
    p = ROOT_DIR / "mobile_apk" / "app" / "version.properties"
    out = {"VERSION_CODE": "1", "VERSION_NAME": "1.2.0", "GITHUB_RELEASE_REPO": ""}
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def _sql_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _load_or_create_dl_token(rotate: bool = False) -> str:
    if not rotate and DL_CFG_PATH.exists():
        try:
            obj = json.loads(DL_CFG_PATH.read_text(encoding="utf-8"))
            tok = str(obj.get("dl_token") or "").strip()
            if len(tok) >= 24:
                return tok
        except Exception:
            pass
    return secrets.token_urlsafe(24)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--rotate-token", action="store_true")
    parser.add_argument("--changelog", default="İlk bulut ve bildirim destekli sürüm.")
    parser.add_argument("--out-sql", default="")
    args = parser.parse_args()

    cc = cloud_sync.load_sync_cfg()
    if not cc:
        raise RuntimeError("vault/cloud_sync.json yok. Önce scripts/setup-cloud.ps1 çalıştır.")
    if not APK_PATH.exists():
        raise FileNotFoundError(f"APK bulunamadı: {APK_PATH}. Önce 'python app/build_apk.py' çalıştır.")

    size_bytes = APK_PATH.stat().st_size
    size_mb = round(size_bytes / (1024 * 1024), 2)
    if size_bytes > 24 * 1024 * 1024:
        raise RuntimeError(f"APK boyutu Cloudflare Workers 25 MiB limitini aşıyor: {size_mb} MB")

    sha256_hex = hashlib.sha256(APK_PATH.read_bytes()).hexdigest().lower()
    base_url = str(cc["sync_url"]).rstrip("/")
    dl_token = _load_or_create_dl_token(rotate=args.rotate_token)
    dl_url = f"{base_url}/dl/{dl_token}/NEURO-YKS-27.apk"

    vp = _read_version_props()
    ver_code = int(vp["VERSION_CODE"])
    ver_name = vp["VERSION_NAME"]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Export clean read-only vault snapshot
    state = engine.get_full_state()
    decks = test_analysis_core.list_quiz_decks()
    deck_map: dict[str, dict] = {}
    deck_hashes: dict[str, str] = {}
    for d in decks:
        did = d.get("id")
        if not did:
            continue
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
    content_hash = cloud_sync._compute_payload_hash({"state": state, "extras": extras, "decks": decks, "deck_hashes": deck_hashes})
    cloud_version = f"h_{content_hash}"

    release_meta = {
        "versionCode": ver_code,
        "versionName": ver_name,
        "changelog": args.changelog,
        "apkDownloadUrl": dl_url,
        "sha256Hex": sha256_hex,
    }

    kv_entries: list[tuple[str, str]] = [
        ("version", cloud_version),
        ("state", json.dumps(state, ensure_ascii=False, separators=(",", ":"))),
        ("extras", json.dumps(extras, ensure_ascii=False, separators=(",", ":"))),
        ("decks", json.dumps(decks, ensure_ascii=False, separators=(",", ":"))),
        ("latest_release", json.dumps(release_meta, ensure_ascii=False, separators=(",", ":"))),
    ]
    for did, dk in deck_map.items():
        clean_id = "".join(c for c in did if c.isalnum() or c in "_-")
        if clean_id:
            kv_entries.append((f"deck:{clean_id}", json.dumps(dk, ensure_ascii=False, separators=(",", ":"))))

    # Chunk large JSON safely under D1's 100 KB raw SQL statement limit
    lines: list[str] = []
    sizes: dict[str, int] = {}
    CHUNK_CHARS = 30_000
    for k, v in kv_entries:
        sizes[k] = len(v.encode("utf-8"))
        first = v[:CHUNK_CHARS]
        lines.append(
            "INSERT INTO kv_state (key, value, updated_at) VALUES "
            f"({_sql_str(k)}, {_sql_str(first)}, {_sql_str(now_iso)}) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;"
        )
        for idx in range(CHUNK_CHARS, len(v), CHUNK_CHARS):
            part = v[idx : idx + CHUNK_CHARS]
            lines.append(f"UPDATE kv_state SET value = value || {_sql_str(part)} WHERE key = {_sql_str(k)};")

    sql_path = Path(args.out_sql) if args.out_sql else Path(tempfile.gettempdir()) / "neuro_yks_d1_seed.sql"
    sql_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Stage APK into gitignored worker_api/public/dl/<dl_token>/NEURO-YKS-27.apk
    pub_dir = ROOT_DIR / "worker_api" / "public"
    if pub_dir.exists():
        shutil.rmtree(pub_dir)
    apk_dst = pub_dir / "dl" / dl_token / "NEURO-YKS-27.apk"
    apk_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(APK_PATH, apk_dst)

    DL_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    DL_CFG_PATH.write_text(
        json.dumps(
            {
                "dl_token": dl_token,
                "download_url": dl_url,
                "version_code": ver_code,
                "version_name": ver_name,
                "sha256": sha256_hex,
                "size_mb": size_mb,
                "updated_at": now_iso,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    cloud_sync._save_sync_meta({
        "last_pushed_hash": content_hash,
        "version": cloud_version,
        "deck_hashes": deck_hashes,
        "last_pushed_at": now_iso,
    })

    print(
        json.dumps(
            {
                "ok": True,
                "apk_size_mb": size_mb,
                "sha256": sha256_hex,
                "version": f"{ver_name} ({ver_code})",
                "cloud_version": cloud_version,
                "download_url": dl_url,
                "sql_path": str(sql_path),
                "kv_bytes": sizes,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
