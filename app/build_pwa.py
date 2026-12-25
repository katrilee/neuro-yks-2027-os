#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Static Read-Only PWA Builder (for Cloudflare Pages / Netlify)

Exports a self-contained static bundle into dist_pwa/ WITHOUT touching vault/*.json
or the live local server (http://127.0.0.1:8727).
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
WEB_DIR = APP_DIR / "web"
DIST_DIR = ROOT_DIR / "dist_pwa"

sys.path.insert(0, str(APP_DIR))

import auto_pipeline  # noqa: E402
import engine  # noqa: E402
import mastery_engine  # noqa: E402
import pdf_radar  # noqa: E402
import tablet_bridge  # noqa: E402
import test_analysis_core  # noqa: E402


def generate_pwa_icons(icons_dir: Path) -> None:
    """Creates crisp minimalist hex-logo PWA icons (192x192 and 512x512)."""
    icons_dir.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        out = icons_dir / f"icon-{size}.png"
        if out.exists():
            continue
        img = Image.new("RGBA", (size, size), (20, 22, 27, 255))
        draw = ImageDraw.Draw(img)
        cx, cy = size / 2, size / 2
        r_outer = size * 0.34
        r_inner = size * 0.19
        import math

        def hex_pts(r: float):
            return [
                (cx + r * math.sin(math.radians(a)), cy - r * math.cos(math.radians(a)))
                for a in (0, 60, 120, 180, 240, 300)
            ]

        bg_pad = int(size * 0.12)
        draw.rounded_rectangle(
            [bg_pad, bg_pad, size - bg_pad, size - bg_pad],
            radius=int(size * 0.18),
            fill=(30, 33, 41, 255),
            outline=(212, 166, 74, 140),
            width=max(2, size // 64),
        )
        draw.polygon(hex_pts(r_outer), outline=(212, 166, 74, 255), width=max(4, size // 28))
        draw.polygon(hex_pts(r_inner), fill=(212, 166, 74, 90), outline=(212, 166, 74, 255), width=max(3, size // 42))
        img.save(str(out))


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def copy_png_dir(src: Path, dst: Path) -> int:
    if not src.exists():
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".pdf"):
            shutil.copy2(f, dst / f.name)
            count += 1
    return count


def build_pwa(include_quiz_pdfs: bool = True) -> dict:
    # 1. Ensure icons exist in source app/web/icons so live server also has them
    generate_pwa_icons(WEB_DIR / "icons")

    # 2. Clean dist_pwa/
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # 3. Copy static web assets
    shutil.copytree(WEB_DIR, DIST_DIR, dirs_exist_ok=True)

    # 4. Inject static PWA flag + pwa-shim.js before app.js + build timestamp
    built_at = datetime.now().strftime("%d.%m %H:%M")
    idx_path = DIST_DIR / "index.html"
    html = idx_path.read_text(encoding="utf-8")
    shim_tag = (
        f'  <script>window.__NEURO_STATIC_PWA__ = true; window.__NEURO_BUILT_AT__ = "{built_at}";</script>\n'
        '  <script src="/pwa-shim.js"></script>\n'
        '  <script src="/icons.js"></script>'
    )
    html = html.replace('  <script src="/icons.js"></script>', shim_tag, 1)
    html = html.replace(
        '<span class="pwa-readonly-pill" id="pwa-readonly-pill" title="Bilgisayar kapalıyken salt-okunur mobil görünüm">Salt-okunur</span>',
        f'<span class="pwa-readonly-pill" id="pwa-readonly-pill" title="Son PC senkronu">Salt-okunur · {built_at}</span>',
        1,
    )
    idx_path.write_text(html, encoding="utf-8")

    # 5. Dump read-only JSON snapshots from live vault
    data_dir = DIST_DIR / "data"
    state = engine.get_full_state()
    radar = {"radar": pdf_radar.get_radar_state(), "bridge": tablet_bridge.get_bridge_status()}
    mastery = {"ok": True, "mastery": mastery_engine.get_mastery_state()}
    decks = test_analysis_core.list_quiz_decks()
    books_toc = {"ok": True, "books": test_analysis_core.get_books_toc_with_decks()}
    auto_status = {**auto_pipeline.get_status(), "bridge": tablet_bridge.get_bridge_status()}

    write_json(data_dir / "state.json", state)
    write_json(data_dir / "version.json", {"version": f"pwa-{built_at}"})
    write_json(data_dir / "radar.json", radar)
    write_json(data_dir / "mastery.json", mastery)
    write_json(data_dir / "decks.json", {"ok": True, "decks": decks})
    write_json(data_dir / "books_toc.json", books_toc)
    write_json(data_dir / "flow_active.json", {"ok": True, "active_session": {"active_flow": None, "paused_park": [], "break_timer": None}})
    write_json(data_dir / "auto_status.json", auto_status)

    deck_count = 0
    for dk in decks:
        did = dk.get("id")
        if not did:
            continue
        full_dk = test_analysis_core.get_quiz_deck(did)
        if full_dk:
            write_json(data_dir / "deck" / f"{did}.json", {"ok": True, "deck": full_dk})
            deck_count += 1

    # 6. Copy visual assets (never books_sync/ PDFs!)
    crops_n = copy_png_dir(test_analysis_core.QUIZ_CROPS_DIR, DIST_DIR / "quiz-crops")
    previews_n = copy_png_dir(pdf_radar.PREVIEWS_DIR, DIST_DIR / "radar-previews")
    snaps_n = copy_png_dir(mastery_engine.SNAPSHOTS_DIR, DIST_DIR / "test-snapshots")
    qpdfs_n = copy_png_dir(mastery_engine.QUIZ_PDFS_DIR, DIST_DIR / "quiz-pdfs") if include_quiz_pdfs else 0

    # 7. Cloudflare Pages _headers + _redirects for SPA safety
    (DIST_DIR / "_headers").write_text(
        "/data/*\n  Cache-Control: no-cache\n"
        "/sw.js\n  Cache-Control: no-cache\n"
        "/index.html\n  Cache-Control: no-cache\n"
        "/quiz-crops/*\n  Cache-Control: public, max-age=86400\n"
        "/test-snapshots/*\n  Cache-Control: public, max-age=86400\n"
        "/radar-previews/*\n  Cache-Control: public, max-age=86400\n",
        encoding="utf-8",
    )
    (DIST_DIR / "_redirects").write_text("/* /index.html 200\n", encoding="utf-8")

    # 8. Stamp unique cache version into dist_pwa/sw.js so mobile updates cleanly
    sw_path = DIST_DIR / "sw.js"
    sw_txt = sw_path.read_text(encoding="utf-8")
    sw_txt = sw_txt.replace("neuro-yks-pwa-v1", f"neuro-yks-pwa-{datetime.now().strftime('%Y%m%d%H%M')}")
    sw_path.write_text(sw_txt, encoding="utf-8")

    total_mb = round(sum(p.stat().st_size for p in DIST_DIR.rglob("*") if p.is_file()) / (1024 * 1024), 2)
    return {
        "ok": True,
        "dist_dir": str(DIST_DIR),
        "built_at": built_at,
        "decks": deck_count,
        "crops": crops_n,
        "previews": previews_n,
        "snapshots": snaps_n,
        "quiz_pdfs": qpdfs_n,
        "total_mb": total_mb,
    }


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = build_pwa()
    print(json.dumps(res, ensure_ascii=False, indent=2))
