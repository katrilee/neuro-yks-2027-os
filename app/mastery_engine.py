#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Eksik Tamamlama & Ustalık Motoru (Mastery & Gap-Closure Engine)

Closed-loop mastery pipeline:
  1) Automatic Post-Test Capture (zero background AI tokens):
     - Reads live XNotes ZipTail over Wi-Fi ADB (or local books_sync/ PDF)
     - Resolves the exact test's full page range from vault/books_toc_map.json
     - Renders crisp 165 DPI snapshots (vault/test_snapshots/) with real S-Pen strokes
     - Runs deterministic RGB-layer + 6-zone Ink & Tick detection to flag blank / unverified zones
  2) Structured Long-Term Memory (vault/mastery.json):
     - Tracks weak learning objectives (kazanim), question archetypes (soru turu),
       root causes (kok sebep), mastery scores (0-100), and concrete PDF question examples
  3) End-of-Topic Remedial Quiz Engine:
     - Stores targeted YKS-style quizzes linked to weak_pattern IDs
     - Grades submissions in Web OS, updates mastery_score, promotes closed gaps to "mastered",
       and awards XP / Neuro-Credits via app/engine.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
VAULT_DIR = ROOT_DIR / "vault"
BOOKS_DIR = ROOT_DIR / "books_sync"
SNAPSHOTS_DIR = VAULT_DIR / "test_snapshots"
QUIZ_PDFS_DIR = VAULT_DIR / "quiz_pdfs"
MASTERY_JSON = VAULT_DIR / "mastery.json"
TOC_MAP_JSON = VAULT_DIR / "books_toc_map.json"
RADAR_JSON = VAULT_DIR / "books_radar.json"
CURRICULUM_JSON = VAULT_DIR / "curriculum.json"

MASTERY_LOCK = threading.RLock()

ROOT_CAUSE_LABELS = {
    "bilgi_eksigi": "Bilgi Eksiği",
    "kavram_yanilgisi": "Kavram Yanılgısı",
    "yorum_tuzagi": "ÖSYM Yorum / Tuzak",
    "islem_hatasi": "İşlem / Dikkat",
    "bos_cozemedi": "Boş / Başlayamadı",
    "dikkat": "Dikkat Hatası",
}

QUESTION_TYPE_DEFAULTS = [
    "İstisna / Sınıflandırma Tuzağı",
    "Öncüllü Kesinlik (I-II-III)",
    "Grafik / Tablo Yorumu",
    "Formül / Hesaplama",
    "Tepkime / Mekanizma",
    "Kavram / Tanım Karışıklığı",
    "Yeni Nesil / Bağlam Sorusu",
]


def today_str() -> str:
    return date.today().isoformat()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _norm(text: str) -> str:
    tr = str.maketrans({"İ": "i", "I": "i", "ı": "i", "Ğ": "g", "ğ": "g", "Ü": "u", "ü": "u", "Ş": "s", "ş": "s", "Ö": "o", "ö": "o", "Ç": "c", "ç": "c"})
    return re.sub(r"\s+", " ", (text or "").translate(tr).lower()).strip()


def _default_mastery() -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "settings": {
            "auto_capture_on_finish": True,
            "quiz_trigger_min_gaps": 1,
        },
        "test_reviews": [],
        "weak_patterns": [],
        "quizzes": [],
    }


def read_mastery() -> dict[str, Any]:
    with MASTERY_LOCK:
        if not MASTERY_JSON.exists():
            data = _default_mastery()
            write_mastery(data)
            return data
        try:
            data = json.loads(MASTERY_JSON.read_text(encoding="utf-8"))
        except Exception:
            data = _default_mastery()
        for k, v in _default_mastery().items():
            if k not in data:
                data[k] = v
        return data


def write_mastery(data: dict[str, Any]) -> None:
    with MASTERY_LOCK:
        MASTERY_JSON.parent.mkdir(parents=True, exist_ok=True)
        tmp = MASTERY_JSON.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, MASTERY_JSON)


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# ---------------------------------------------------------------------------
# Color & 6-Zone Ink / Tick Detector (Deterministic, Zero AI Tokens)
# ---------------------------------------------------------------------------

def _classify_rgb(rgb: tuple[int, int, int]) -> str:
    """Buckets an S-Pen RGB stroke color into semantic ink families."""
    r, g, b = rgb
    mx, mn = max(r, g, b), min(r, g, b)
    sat = (mx - mn) / max(1, mx)
    if mx < 75 or sat < 0.18:
        return "koyu/siyah"
    if r > 180 and g > 130 and b < 110:
        return "sarı/altın"
    if g > r + 25 and g > b + 15:
        return "yeşil"
    if r > 170 and b > 100 and g < 130:
        return "pembe/mor"
    if r > 175 and g < 100 and b < 100:
        return "kırmızı"
    if b > r + 25:
        return "mavi"
    return "diğer"


def _is_check_like_color(family: str) -> bool:
    """Colors commonly used as second-pass answer-key checkmarks/ticks."""
    return family in ("sarı/altın", "yeşil")


def analyze_page_ink_zones(page_obj: dict[str, Any], page_num: int) -> dict[str, Any]:
    """
    Analyzes XNotes vector strokes on a single PDF page:
      - Extracts color families & stroke geometry
      - Divides the content area (y: 10%..93%) into 6 standard YKS 2-column question zones
      - Flags zones as 'ticked' (verified), 'no_tick' (solved ink only, unverified), or 'blank'
    """
    import pdf_radar as pr

    pw = float(page_obj.get("width") or 595.0)
    ph = float(page_obj.get("height") or 842.0)
    items = [it for it in (page_obj.get("items") or []) if it.get("kind") == "stroke" and len(it.get("samples") or []) >= 2]

    if not items:
        return {
            "page": page_num,
            "stroke_count": 0,
            "colors": [],
            "has_check_layer": False,
            "zones": [],
            "flagged_zones": [{"page": page_num, "zone": "Tüm sayfa", "status": "blank", "reason": "Hiç çizim yok (boş sayfa)"}],
        }

    # Parse every stroke's bbox, color family, and span
    parsed_strokes = []
    color_counts: dict[str, int] = {}
    for it in items:
        cfg = it.get("config") or {}
        rgb = pr._parse_xnote_rgba(cfg.get("rgba"))
        fam = _classify_rgb(rgb)
        color_counts[fam] = color_counts.get(fam, 0) + 1
        pts = []
        for sm in it.get("samples") or []:
            if isinstance(sm, (list, tuple)) and len(sm) >= 2:
                pts.append((float(sm[0]) / max(1.0, pw), float(sm[1]) / max(1.0, ph)))
            elif isinstance(sm, dict) and "x" in sm and "y" in sm:
                pts.append((float(sm["x"]) / max(1.0, pw), float(sm["y"]) / max(1.0, ph)))
        if not pts:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
        diag = ((max_x - min_x) ** 2 + (max_y - min_y) ** 2) ** 0.5
        base_w = float(cfg.get("base_width") or 2.5)
        parsed_strokes.append({
            "fam": fam,
            "rgb": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}",
            "cx": cx,
            "cy": cy,
            "min_x": min_x,
            "max_x": max_x,
            "min_y": min_y,
            "max_y": max_y,
            "diag": diag,
            "width": base_w,
        })

    # Determine whether page has a check/tick color layer
    distinct_fams = list(color_counts.keys())
    check_fams = [f for f in distinct_fams if _is_check_like_color(f)]
    if not check_fams and len(distinct_fams) >= 2:
        # Secondary color with large checkmark-like strokes (avg diag > 0.14)
        for f in distinct_fams:
            f_strokes = [s for s in parsed_strokes if s["fam"] == f]
            avg_d = sum(s["diag"] for s in f_strokes) / max(1, len(f_strokes))
            if avg_d > 0.14 and len(f_strokes) <= 10:
                check_fams.append(f)
    has_check_layer = len(check_fams) > 0

    # Standard 6-zone YKS 2-column question grid (skip top 10% header, bottom 7% footer/answer key)
    zone_defs = [
        ("Sol Üst (Soru ~1)", 0.0, 0.50, 0.10, 0.38),
        ("Sol Orta (Soru ~2)", 0.0, 0.50, 0.38, 0.66),
        ("Sol Alt (Soru ~3)", 0.0, 0.50, 0.66, 0.93),
        ("Sağ Üst (Soru ~4)", 0.50, 1.0, 0.10, 0.38),
        ("Sağ Orta (Soru ~5)", 0.50, 1.0, 0.38, 0.66),
        ("Sağ Alt (Soru ~6)", 0.50, 1.0, 0.66, 0.93),
    ]

    zones_out = []
    flagged = []
    for label, x0, x1, y0, y1 in zone_defs:
        # Match strokes whose CENTER lands inside the question zone so giant ticks from a lower question
        # never falsely mask a blank question directly above it!
        in_zone = [
            s for s in parsed_strokes
            if (x0 <= s["cx"] <= x1 and y0 <= s["cy"] <= y1)
        ]
        solve_strokes = [
            s for s in in_zone
            if (s["fam"] not in check_fams) or (s["diag"] < 0.14)
        ]
        tick_strokes = [
            s for s in in_zone
            if (s["fam"] in check_fams) and (s["diag"] >= 0.14)
        ]
        total_z = len(in_zone)
        if total_z == 0:
            status = "blank"
            reason = "Bölgede çizim yok (boş bırakılmış olabilir)"
        elif has_check_layer and len(tick_strokes) == 0 and len(solve_strokes) > 0:
            status = "no_tick"
            reason = "Çözüm var ama kontrol tiki yok (yanlış / emin olunmayan aday)"
        elif not has_check_layer and len(solve_strokes) > 0:
            status = "solved_unverified"
            reason = "Çözülmüş, henüz kontrol tiki atılmamış"
        else:
            status = "ticked"
            reason = "Çözüm + kontrol tiki algılandı"

        z_entry = {
            "zone": label,
            "status": status,
            "solve_strokes": len(solve_strokes),
            "tick_strokes": len(tick_strokes),
        }
        zones_out.append(z_entry)
        if status in ("blank", "no_tick"):
            flagged.append({"page": page_num, "zone": label, "status": status, "reason": reason})

    return {
        "page": page_num,
        "stroke_count": len(parsed_strokes),
        "colors": [{"family": k, "count": v} for k, v in sorted(color_counts.items(), key=lambda x: -x[1])],
        "has_check_layer": has_check_layer,
        "check_colors": check_fams,
        "zones": zones_out,
        "flagged_zones": flagged,
    }


def _render_xnote_page_hires(
    local_pdf: Path,
    page_obj: dict[str, Any] | None,
    page_1based: int,
    out_path: Path,
    dpi: int = 165,
) -> bool:
    import pdf_radar as pr

    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with fitz.open(str(local_pdf)) as doc:
            pidx = max(0, min(len(doc) - 1, page_1based - 1))
            pix = doc[pidx].get_pixmap(dpi=dpi)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        if page_obj and page_obj.get("items"):
            pw = float(page_obj.get("width") or img.width)
            ph = float(page_obj.get("height") or img.height)
            sx, sy = img.width / max(1.0, pw), img.height / max(1.0, ph)
            draw = ImageDraw.Draw(img)
            for item in page_obj.get("items") or []:
                if item.get("kind") != "stroke":
                    continue
                samples = item.get("samples") or []
                if len(samples) < 2:
                    continue
                cfg = item.get("config") or {}
                rgb = pr._parse_xnote_rgba(cfg.get("rgba"))
                wpx = max(2, min(12, int(round(float(cfg.get("base_width") or 2.5) * sx))))
                pts = []
                for sm in samples:
                    if isinstance(sm, (list, tuple)) and len(sm) >= 2:
                        pts.append((float(sm[0]) * sx, float(sm[1]) * sy))
                    elif isinstance(sm, dict) and "x" in sm and "y" in sm:
                        pts.append((float(sm["x"]) * sx, float(sm["y"]) * sy))
                if len(pts) >= 2:
                    draw.line(pts, fill=rgb, width=wpx, joint="curve")

        img.save(str(out_path), format="PNG")
        return True
    except Exception:
        return False


def _fetch_live_manifest(book_filename: str) -> tuple[dict[str, Any] | None, str]:
    """Fetches XNotes manifest.json from tablet Wi-Fi ADB ZipTail (0.2s) or local PDF fallback."""
    import pdf_radar as pr
    import tablet_bridge as tb

    # 1. Try tablet Wi-Fi ADB ZipTail first (always freshest S-Pen ink!)
    adb = tb.find_adb()
    if adb and tb.list_adb_devices():
        remote = f"/sdcard/YKS_KITAPLAR/{book_filename}"
        try:
            res = subprocess.run(
                [adb, "exec-out", f'tail -c 2097152 "{remote}"'],
                capture_output=True,
                timeout=12,
            )
            if res.returncode == 0 and res.stdout:
                m = pr.extract_xnote_manifest_from_tail(res.stdout)
                if m:
                    return m, "tablet_xnotes_live"
        except Exception:
            pass

    # 2. Fallback: local books_sync PDF tail
    local_pdf = BOOKS_DIR / book_filename
    if local_pdf.exists():
        try:
            fsize = local_pdf.stat().st_size
            with local_pdf.open("rb") as rf:
                rf.seek(max(0, fsize - 2 * 1024 * 1024))
                m = pr.extract_xnote_manifest_from_tail(rf.read())
                if m:
                    return m, "local_xnotes_tail"
        except Exception:
            pass
    return None, "no_xnotes_tail"


def _resolve_book_and_entry(
    book_file: str | None = None,
    source: str | None = None,
    topic_id: str | None = None,
    topic_text: str | None = None,
    hint_page: int | None = None,
) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Resolves (book_filename, toc_book_obj, toc_entry_obj) from hints or latest radar book."""
    toc_map = _load_json(TOC_MAP_JSON, {})
    radar = _load_json(RADAR_JSON, {"books": []})

    chosen_file = book_file if (book_file and book_file in toc_map) else None
    if not chosen_file and source:
        sn = _norm(source)
        for fn, info in toc_map.items():
            bn = _norm(info.get("book_name", ""))
            if sn and (sn in bn or bn in sn):
                chosen_file = fn
                break
    if not chosen_file and topic_id:
        for fn, info in toc_map.items():
            if any(e.get("topic_id") == topic_id for e in info.get("entries", [])):
                chosen_file = fn
                break
    if not chosen_file:
        # Pick most recently drawn book from radar
        for b in radar.get("books", []):
            if b.get("last_drawn_page") and b.get("filename") in toc_map:
                chosen_file = b["filename"]
                if hint_page is None:
                    hint_page = int(b["last_drawn_page"])
                break

    if not chosen_file:
        return None, None, None

    book_obj = toc_map[chosen_file]
    entries = book_obj.get("entries", [])

    # Try matching exact entry via hint_page first, else radar last_drawn_page, else topic_text/topic_id
    if hint_page is None:
        rb = next((b for b in radar.get("books", []) if b.get("filename") == chosen_file), None)
        if rb and rb.get("last_drawn_page"):
            hint_page = int(rb["last_drawn_page"])

    matched_entry = None
    if hint_page is not None:
        containing = [e for e in entries if int(e["page"]) <= hint_page <= int(e.get("end_page", 99999))]
        if containing:
            # Prefer the narrowest (most specific test) span over wide chapter wrappers (e.g., s.10–11 over s.8–23)
            matched_entry = min(containing, key=lambda e: int(e.get("end_page", e["page"])) - int(e["page"]))
        if not matched_entry:
            for e in entries:
                if int(e["page"]) <= hint_page:
                    matched_entry = e
                else:
                    break

    if not matched_entry and topic_text:
        tn = _norm(topic_text)
        # Try matching test number e.g. "test 2"
        m_num = re.search(r"test\s*(\d+)", tn)
        for e in entries:
            if topic_id and e.get("topic_id") != topic_id:
                continue
            if m_num and re.search(rf"test\s*{m_num.group(1)}\b", _norm(e.get("test", ""))):
                matched_entry = e
                break
    if not matched_entry and topic_id:
        matched_entry = next((e for e in entries if e.get("topic_id") == topic_id), None)

    return chosen_file, book_obj, matched_entry


def _parse_page_range(page_range: str | None) -> tuple[int | None, int | None]:
    """Extracts PDF (start, end) page numbers from strings like 'PDF s. 289–292 (Basılı s. 282–285)' or 'Sayfa 10–11'."""
    if not page_range:
        return None, None
    s = str(page_range)
    # Prefer explicit PDF range if present
    m = re.search(r"PDF\s*(?:Sayfa|s\.?)\s*(\d+)(?:\s*[–\-]\s*(\d+))?", s, re.IGNORECASE)
    if not m:
        m = re.search(r"(?:Sayfa|s\.?)\s*(\d+)(?:\s*[–\-]\s*(\d+))?", s, re.IGNORECASE)
    if not m:
        return None, None
    p1 = int(m.group(1))
    p2 = int(m.group(2)) if m.group(2) else p1
    return (p1, p2) if p1 <= p2 else (p2, p1)


def _log_capture_error(context: str, err: Exception) -> None:
    """Appends capture failures to vault/capture_errors.log instead of silently swallowing them."""
    import traceback
    try:
        log_path = VAULT_DIR / "capture_errors.log"
        stamp = now_iso()
        tb_txt = traceback.format_exc().strip().replace("\n", " | ")
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {context}: {type(err).__name__}: {err} :: {tb_txt}\n")
    except Exception:
        pass


def capture_test_review(
    session_id: str | None = None,
    book_file: str | None = None,
    source: str | None = None,
    topic_id: str | None = None,
    topic_text: str | None = None,
    hint_page: int | None = None,
    page_range: str | None = None,
    trigger: str = "manual",
) -> dict[str, Any]:
    """
    Captures high-res annotated snapshots of ALL pages of the just-finished test,
    runs deterministic Ink & Tick Zone analysis, links answer keys (JSON or cropped strip),
    and queues a TestReview packet in vault/mastery.json for deep AI question-reading.
    """
    import tablet_bridge as tb

    pr_start, pr_end = _parse_page_range(page_range)
    explicit_page = hint_page if hint_page is not None else pr_start
    has_explicit_range = pr_start is not None or hint_page is not None

    # Refresh radar ZipTails first if tablet is reachable (0.2s)
    try:
        if tb.list_adb_devices():
            tb.sync_xnote_tails_from_tablet(force=True)
    except Exception as exc:
        _log_capture_error("adb_sync_tails", exc)

    chosen_file, book_obj, entry = _resolve_book_and_entry(
        book_file=book_file,
        source=source,
        topic_id=topic_id,
        topic_text=topic_text,
        hint_page=explicit_page,
    )
    if not chosen_file or not book_obj:
        return {"ok": False, "error": "Eşleşen PDF kitabı bulunamadı."}

    local_pdf = BOOKS_DIR / chosen_file
    if not local_pdf.exists():
        return {"ok": False, "error": f"Yerel PDF bulunamadı: {chosen_file}"}

    manifest, manifest_src = _fetch_live_manifest(chosen_file)

    # Index drawn pages from manifest
    page_objs_by_1based: dict[int, dict[str, Any]] = {}
    drawn_pages: list[int] = []
    if manifest:
        for idx, pg in enumerate(manifest.get("pages") or []):
            pnum = (int(pg["pdf_page"]) + 1) if pg.get("pdf_page") is not None else (idx + 1)
            page_objs_by_1based[pnum] = pg
            if pg.get("items"):
                drawn_pages.append(pnum)
        drawn_pages = sorted(set(drawn_pages))

    # ONLY guess from drawn_pages[-1] when caller did NOT pass an explicit mission page_range / hint_page!
    if drawn_pages and not has_explicit_range:
        fresh_p = drawn_pages[-1]
        containing = [e for e in book_obj.get("entries", []) if int(e["page"]) <= fresh_p <= int(e.get("end_page", 99999))]
        if containing:
            entry = min(containing, key=lambda e: int(e.get("end_page", e["page"])) - int(e["page"]))

    if pr_start is not None:
        start_p = pr_start
        end_p = pr_end if pr_end is not None else pr_start
        if end_p - start_p + 1 <= 4:
            target_pages = list(range(start_p, end_p + 1))
        else:
            in_range_drawn = [p for p in drawn_pages if start_p <= p <= end_p]
            target_pages = in_range_drawn[-4:] if in_range_drawn else [start_p, min(end_p, start_p + 1)]
        unit_name = (entry or {}).get("unit") or (topic_text or book_obj.get("book_name", chosen_file))
        test_name = (entry or {}).get("test") or (topic_text or f"Sayfa {start_p}–{end_p}")
        resolved_tid = (entry or {}).get("topic_id") or topic_id
        page_range_str = f"s. {start_p}–{end_p}" if start_p != end_p else f"s. {start_p}"
    elif entry:
        start_p = int(entry["page"])
        end_p = int(entry.get("end_page", start_p))
        if end_p - start_p + 1 <= 4:
            target_pages = list(range(start_p, end_p + 1))
        else:
            in_range_drawn = [p for p in drawn_pages if start_p <= p <= end_p]
            target_pages = in_range_drawn[-4:] if in_range_drawn else [start_p, min(end_p, start_p + 1)]
        unit_name = entry.get("unit", "")
        test_name = entry.get("test", "")
        resolved_tid = entry.get("topic_id") or topic_id
        page_range_str = entry.get("page_range") or f"s. {start_p}–{end_p}"
    else:
        target_pages = drawn_pages[-2:] if drawn_pages else [1]
        unit_name = topic_text or book_obj.get("book_name", chosen_file)
        test_name = f"Sayfa {target_pages[0]}–{target_pages[-1]}" if len(target_pages) > 1 else f"Sayfa {target_pages[0]}"
        resolved_tid = topic_id
        page_range_str = f"s. {target_pages[0]}–{target_pages[-1]}" if len(target_pages) > 1 else f"s. {target_pages[0]}"

    # Compute ink fingerprint so duplicate clicks on the exact same unchanged test don't spam queue
    sig_parts = [chosen_file, ",".join(str(p) for p in target_pages)]
    for p in target_pages:
        pg = page_objs_by_1based.get(p) or {}
        sig_parts.append(f"{p}:{len(pg.get('items') or [])}")
    ink_sig = hashlib.sha1("|".join(sig_parts).encode("utf-8")).hexdigest()[:12]

    # Analyze ink zones & render crisp 165 DPI snapshots
    rev_id = f"rev_{uuid.uuid4().hex[:8]}"
    with MASTERY_LOCK:
        data = read_mastery()
        # Check if same signature already exists
        existing = next((r for r in data["test_reviews"] if r.get("ink_signature") == ink_sig), None)
        if existing:
            rev_id = existing["id"]

    page_analyses = []
    flagged_all = []
    snapshot_files = []
    total_strokes = 0
    for p in target_pages:
        pg_obj = page_objs_by_1based.get(p) or {"pdf_page": p - 1, "items": []}
        z_info = analyze_page_ink_zones(pg_obj, p)
        page_analyses.append(z_info)
        flagged_all.extend(z_info["flagged_zones"])
        total_strokes += z_info["stroke_count"]

        snap_name = f"{rev_id}_p{p}.png"
        if _render_xnote_page_hires(local_pdf, pg_obj, p, SNAPSHOTS_DIR / snap_name, dpi=165):
            snapshot_files.append(snap_name)

    # Resolve curriculum topic name cleanly
    topic_name = unit_name
    subject_name = book_obj.get("subject", "Genel")
    if resolved_tid:
        cur = _load_json(CURRICULUM_JSON, {"subjects": []})
        for s in cur.get("subjects", []):
            for t in s.get("topics", []):
                if t["id"] == resolved_tid:
                    topic_name = t["name"]
                    subject_name = s["name"]
                    break

    # Auto-link answer key (JSON for text-layer books OR cropped 3x strip PNG for scanned PDFs)
    ak_info: dict[str, Any] | None = None
    try:
        import test_analysis_core as tac
        ak_res = tac.get_answer_key(chosen_file, pdf_page=target_pages[0])
        if ak_res.get("found"):
            ak_info = {"mode": ak_res.get("mode")}
            if ak_res.get("mode") == "json":
                ak_info["question_count"] = ak_res.get("question_count")
                ak_info["test_label"] = ak_res.get("test_label")
                ak_info["answers"] = ak_res.get("answers", {})
            elif ak_res.get("mode") == "page_strip" and target_pages:
                strip_name = f"{rev_id}_ak_p{target_pages[-1]}.png"
                strip_out = SNAPSHOTS_DIR / strip_name
                tac.crop_answer_key_strip(chosen_file, target_pages[-1], out_path=strip_out, bottom_ratio=0.11)
                ak_info["strip_image"] = strip_name
                ak_info["strip_page"] = target_pages[-1]
    except Exception as exc:
        _log_capture_error("answer_key_link", exc)

    review_obj = {
        "id": rev_id,
        "created_at": now_iso(),
        "date": today_str(),
        "session_id": session_id,
        "book_file": chosen_file,
        "book_name": book_obj.get("book_name", chosen_file),
        "subject": subject_name,
        "topic_id": resolved_tid,
        "topic_name": topic_name,
        "unit_name": unit_name,
        "test_name": test_name,
        "page_range": page_range_str,
        "pages": target_pages,
        "snapshot_images": snapshot_files,
        "answer_key": ak_info,
        "trigger": trigger,
        "manifest_source": manifest_src,
        "ink_signature": ink_sig,
        "ink_telemetry": {
            "total_strokes": total_strokes,
            "pages_analyzed": page_analyses,
            "flagged_count": len(flagged_all),
            "flagged_zones": flagged_all,
        },
        "status": "pending_review",
        "summary": (
            f"{len(target_pages)} sayfa yakalandı ({total_strokes} kalem darbesi) · "
            f"{len(flagged_all)} tik'siz/boş aday bölge tespit edildi — AI koç incelemesine hazır."
            if total_strokes > 0
            else f"{len(target_pages)} sayfa yakalandı — XNotes çizimi henüz yok (Samsung Notes kullanıldıysa XNotes'a geç)."
        ),
        "gap_ids": [],
    }

    with MASTERY_LOCK:
        data = read_mastery()
        idx_ex = next((i for i, r in enumerate(data["test_reviews"]) if r["id"] == rev_id), None)
        if idx_ex is not None:
            # Preserve analyzed status & existing gaps if unchanged
            prev = data["test_reviews"][idx_ex]
            if prev.get("status") == "analyzed":
                review_obj["status"] = "analyzed"
                review_obj["summary"] = prev.get("summary", review_obj["summary"])
                review_obj["gap_ids"] = prev.get("gap_ids", [])
            data["test_reviews"][idx_ex] = review_obj
        else:
            data["test_reviews"].insert(0, review_obj)
        write_mastery(data)

    return {
        "ok": True,
        "review": review_obj,
        "mastery": get_mastery_state(),
    }


# ---------------------------------------------------------------------------
# Structured Gap & Question-Type Memory
# ---------------------------------------------------------------------------

def record_gap(
    subject: str,
    topic_id: str | None,
    topic_name: str,
    kazanim: str,
    question_type: str,
    root_cause: str,
    golden_rule: str,
    source: str = "",
    page: int | None = None,
    question_no: int | None = None,
    user_answer: str | None = None,
    correct_answer: str | None = None,
    outcome: str = "wrong",  # wrong | blank | no_tick | guessed
    review_id: str | None = None,
    sync_to_loot: bool = True,
) -> dict[str, Any]:
    """
    Records or merges a missed/unsolved learning objective into vault/mastery.json
    and optionally logs it into Hata=Loot (vault/mistakes.json) for XP & spaced review.
    """
    if root_cause not in ROOT_CAUSE_LABELS:
        root_cause = "bilgi_eksigi"
    if not question_type:
        question_type = "Kavram / Tanım Karışıklığı"

    example = {
        "source": source,
        "page": page,
        "question_no": question_no,
        "user_answer": user_answer,
        "correct_answer": correct_answer,
        "outcome": outcome,
        "review_id": review_id,
        "date": today_str(),
    }

    with MASTERY_LOCK:
        data = read_mastery()
        key_norm = _norm(kazanim)
        existing = next(
            (
                g for g in data["weak_patterns"]
                if (g.get("topic_id") == topic_id and _norm(g.get("kazanim", "")) == key_norm)
            ),
            None,
        )

        if existing:
            # Avoid duplicating exact same (source, page, question_no)
            dup = any(
                ex.get("source") == source and ex.get("page") == page and ex.get("question_no") == question_no
                for ex in existing.get("examples", [])
            )
            if not dup:
                existing["examples"].append(example)
                existing["occurrences"] = int(existing.get("occurrences", 1)) + 1
                existing["mastery_score"] = max(10, int(existing.get("mastery_score", 25)) - 15)
                existing["status"] = "active"
                existing["last_seen"] = today_str()
                existing["next_quiz_date"] = (date.today() + timedelta(days=1)).isoformat()
            if golden_rule:
                existing["golden_rule"] = golden_rule
            gap_obj = existing
        else:
            gap_obj = {
                "id": f"gap_{uuid.uuid4().hex[:8]}",
                "subject": subject,
                "topic_id": topic_id,
                "topic_name": topic_name,
                "kazanim": kazanim,
                "question_type": question_type,
                "root_cause": root_cause,
                "status": "active",
                "occurrences": 1,
                "mastery_score": 25,
                "quiz_attempts": 0,
                "quiz_correct": 0,
                "golden_rule": golden_rule,
                "examples": [example],
                "first_seen": today_str(),
                "last_seen": today_str(),
                "next_quiz_date": (date.today() + timedelta(days=1)).isoformat(),
            }
            data["weak_patterns"].insert(0, gap_obj)

        if review_id:
            rev = next((r for r in data["test_reviews"] if r["id"] == review_id), None)
            if rev and gap_obj["id"] not in rev.get("gap_ids", []):
                rev.setdefault("gap_ids", []).append(gap_obj["id"])

        write_mastery(data)

    loot_res = None
    if sync_to_loot:
        try:
            import engine

            loot_reason = root_cause if root_cause in ("bilgi_eksigi", "dikkat", "yorum", "islem") else (
                "yorum" if root_cause == "yorum_tuzagi" else "bilgi_eksigi"
            )
            src_str = f"{source}{f' s.{page}' if page else ''}{f' Soru {question_no}' if question_no else ''}".strip()
            loot_res = engine.add_mistake(
                subject=subject,
                topic=f"{topic_name} — {kazanim}",
                source=src_str or topic_name,
                reason=loot_reason,
                note=golden_rule,
            )
        except Exception:
            loot_res = None

    return {
        "ok": True,
        "gap": gap_obj,
        "loot_reward": loot_res.get("reward") if isinstance(loot_res, dict) else None,
        "mastery": get_mastery_state(),
    }


def mark_review_analyzed(review_id: str, summary: str, gap_ids: list[str] | None = None) -> dict[str, Any]:
    with MASTERY_LOCK:
        data = read_mastery()
        rev = next((r for r in data["test_reviews"] if r["id"] == review_id), None)
        if not rev:
            return {"ok": False, "error": f"İnceleme bulunamadı: {review_id}"}
        rev["status"] = "analyzed"
        rev["analyzed_at"] = now_iso()
        rev["summary"] = summary
        if gap_ids is not None:
            rev["gap_ids"] = list(dict.fromkeys((rev.get("gap_ids") or []) + gap_ids))
        write_mastery(data)
        return {"ok": True, "review": rev, "mastery": get_mastery_state()}


def dismiss_review(review_id: str, reason: str = "Kapatıldı") -> dict[str, Any]:
    """Marks a stale/accidental pending_review packet as skipped so it clears from the active queue."""
    with MASTERY_LOCK:
        data = read_mastery()
        rev = next((r for r in data["test_reviews"] if r["id"] == review_id), None)
        if not rev:
            return {"ok": False, "error": f"İnceleme bulunamadı: {review_id}"}
        rev["status"] = "skipped"
        rev["dismissed_at"] = now_iso()
        rev["note"] = reason
        write_mastery(data)
        return {"ok": True, "review": rev, "mastery": get_mastery_state()}


# ---------------------------------------------------------------------------
# End-of-Topic Remedial Quiz Engine
# ---------------------------------------------------------------------------

def _slugify_ascii(text: str, max_len: int = 44) -> str:
    tr = str.maketrans({
        "İ": "I", "I": "I", "ı": "i", "Ğ": "G", "ğ": "g",
        "Ü": "U", "ü": "u", "Ş": "S", "ş": "s", "Ö": "O", "ö": "o", "Ç": "C", "ç": "c",
    })
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").translate(tr)).strip("_")
    return (cleaned[:max_len].strip("_")) or "Quiz"


def _find_quiz_fonts() -> tuple[str | None, str | None]:
    """Finds Windows/Linux TTF fonts with full Turkish + chemical subscript glyph coverage."""
    reg_candidates = [
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\DejaVuSans.ttf",
    ]
    bold_candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\calibrib.ttf",
        r"C:\Windows\Fonts\DejaVuSans-Bold.ttf",
    ]
    reg = next((p for p in reg_candidates if Path(p).exists()), None)
    bold = next((p for p in bold_candidates if Path(p).exists()), reg)
    return reg, bold


def _wrap_lines(font: fitz.Font, text: str, fontsize: float, max_width: float) -> list[str]:
    """Wraps text preserving explicit newlines (e.g. I. / II. / III. ÖSYM statements)."""
    out: list[str] = []
    for raw_para in (text or "").splitlines():
        para = raw_para.strip()
        if not para:
            out.append("")
            continue
        words = para.split(" ")
        cur = ""
        for w in words:
            trial = f"{cur} {w}".strip() if cur else w
            if font.text_length(trial, fontsize=fontsize) <= max_width:
                cur = trial
            else:
                if cur:
                    out.append(cur)
                cur = w
        if cur:
            out.append(cur)
    return out


def render_quiz_to_pdf(quiz: dict[str, Any], out_path: Path) -> int:
    """
    Renders a clean, publication-grade 2-column A4 Turkish YKS test PDF optimized for
    S-Pen solving inside XNotes (generous solving space below every question + compact
    Orbital/345-style answer key box in bottom-right of last page).
    Returns total page count.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path, bold_path = _find_quiz_fonts()
    f_reg = fitz.Font(fontfile=reg_path) if reg_path else fitz.Font("helv")
    f_bold = fitz.Font(fontfile=bold_path) if bold_path else fitz.Font("hebo")

    W, H = 595.0, 842.0  # A4 portrait
    COL_X = [34.0, 310.0]
    COL_W = 251.0
    DIVIDER_X = 297.5
    TOP_Y_P1 = 108.0
    TOP_Y_CONT = 68.0
    BOTTOM_LIMIT = 782.0

    C_DARK = (0.11, 0.10, 0.12)
    C_GOLD = (0.81, 0.61, 0.24)
    C_TEXT = (0.12, 0.12, 0.14)
    C_MUTED = (0.42, 0.42, 0.45)
    C_LINE = (0.84, 0.83, 0.80)
    C_SOFT_BG = (0.97, 0.96, 0.94)

    doc = fitz.open()

    def _new_page(page_num: int) -> fitz.Page:
        pg = doc.new_page(width=W, height=H)
        if reg_path:
            pg.insert_font(fontname="FReg", fontfile=reg_path)
        if bold_path:
            pg.insert_font(fontname="FBold", fontfile=bold_path)
        fn_r = "FReg" if reg_path else "helv"
        fn_b = "FBold" if bold_path else "hebo"

        if page_num == 1:
            # Editorial obsidian & antique-gold top banner
            pg.draw_rect(fitz.Rect(24, 22, W - 24, 92), color=C_DARK, fill=C_DARK, radius=0.06)
            pg.draw_rect(fitz.Rect(24, 89, W - 24, 92), color=C_GOLD, fill=C_GOLD)
            pg.insert_text((38, 41), "NEURO-YKS 2027  ·  KİŞİSEL EKSİK TAMAMLAMA & TELAFİ QUİZİ", fontname=fn_b, fontsize=8.0, color=C_GOLD)
            # Title (truncate cleanly if huge)
            title_lines = _wrap_lines(f_bold, quiz.get("title", "Telafi Quizi"), 12.8, W - 165)
            pg.insert_text((38, 60), title_lines[0] if title_lines else "Telafi Quizi", fontname=fn_b, fontsize=12.8, color=(0.97, 0.96, 0.93))
            sub_txt = f"{quiz.get('subject', '')} · {quiz.get('topic_name', '')} · {len(quiz.get('questions', []))} Soru"
            pg.insert_text((38, 78), sub_txt[:88], fontname=fn_r, fontsize=8.6, color=(0.76, 0.75, 0.72))
            # Right metadata badge
            meta_r = f"{quiz.get('date', today_str())} · {quiz.get('id', '')}"
            mw = f_reg.text_length(meta_r, fontsize=8.0)
            pg.insert_text((W - 38 - mw, 41), meta_r, fontname=fn_r, fontsize=8.0, color=(0.72, 0.71, 0.68))
        else:
            pg.draw_line((28, 48), (W - 28, 48), color=C_GOLD, width=1.2)
            pg.insert_text((34, 40), f"NEURO-YKS 2027 · {quiz.get('title', '')[:64]}", fontname=fn_b, fontsize=9.0, color=C_DARK)
            pg.insert_text((W - 88, 40), f"Sayfa {page_num}", fontname=fn_r, fontsize=8.5, color=C_MUTED)

        # Center vertical divider between the two solving columns
        start_y = TOP_Y_P1 if page_num == 1 else TOP_Y_CONT
        pg.draw_line((DIVIDER_X, start_y), (DIVIDER_X, BOTTOM_LIMIT - 8), color=C_LINE, width=0.7)

        # Subtle bottom footer
        pg.draw_line((28, 804), (W - 28, 804), color=C_LINE, width=0.6)
        pg.insert_text((34, 820), "XNotes S-Pen ile çöz · Bitirince koçuna yaz.", fontname=fn_r, fontsize=7.6, color=C_MUTED)
        p_lbl = str(page_num)
        pw_txt = f_bold.text_length(p_lbl, fontsize=9.0)
        pg.insert_text((W / 2 - pw_txt / 2, 821), p_lbl, fontname=fn_b, fontsize=9.0, color=C_DARK)
        return pg

    fn_r = "FReg" if reg_path else "helv"
    fn_b = "FBold" if bold_path else "hebo"

    page_num = 1
    page = _new_page(page_num)
    col = 0
    y = TOP_Y_P1

    questions = quiz.get("questions") or []
    for idx, q in enumerate(questions, 1):
        # Wrap stem using bold font width so bold final question sentences never touch the center divider
        stem_lines = _wrap_lines(f_bold, q.get("stem", ""), 9.6, COL_W - 14)
        opts = list((q.get("options") or {}).items())
        opt_wrapped = [(k, _wrap_lines(f_reg, f"{k})  {v}", 9.4, COL_W - 14)) for k, v in opts]

        # Estimate total block height including generous S-Pen solving workspace!
        stem_h = max(1, len(stem_lines)) * 13.8
        opts_h = sum(max(1, len(lines)) * 13.4 + 4.0 for _, lines in opt_wrapped)
        workspace_h = 84.0 if len(questions) <= 4 else 58.0
        block_h = 28.0 + stem_h + 8.0 + opts_h + workspace_h

        # Flow to right column or next page if needed
        if y + block_h > BOTTOM_LIMIT:
            if col == 0:
                col = 1
                y = TOP_Y_P1 if page_num == 1 else TOP_Y_CONT
            else:
                page_num += 1
                page = _new_page(page_num)
                col = 0
                y = TOP_Y_CONT

        x0 = COL_X[col]

        # Question header badge + question archetype pill
        page.draw_rect(fitz.Rect(x0, y, x0 + 21, y + 16), color=C_DARK, fill=C_DARK, radius=0.18)
        num_s = str(idx)
        nw = f_bold.text_length(num_s, fontsize=9.2)
        page.insert_text((x0 + (21 - nw) / 2, y + 11.8), num_s, fontname=fn_b, fontsize=9.2, color=(0.98, 0.95, 0.85))

        qtype = (q.get("question_type") or "").strip()
        if qtype:
            page.insert_text((x0 + 27, y + 11.4), qtype[:36], fontname=fn_b, fontsize=7.6, color=(0.56, 0.42, 0.14))
        y += 29.0

        # Question stem
        for line in stem_lines:
            if line:
                # Highlight the final question sentence in bold (classic Turkish YKS exam typography!)
                is_final_q = line.endswith("?") or "hangileri" in line.lower() or "hangisidir" in line.lower() or "değildir" in line.lower()
                page.insert_text((x0 + 2, y), line, fontname=fn_b if is_final_q else fn_r, fontsize=9.6, color=C_TEXT)
            y += 13.6
        y += 6.0

        # Options A-E with clean spacing for S-Pen circling
        for k, lines in opt_wrapped:
            for li, line in enumerate(lines):
                if li == 0 and line.startswith(f"{k})"):
                    page.insert_text((x0 + 4, y), f"{k})", fontname=fn_b, fontsize=9.4, color=C_DARK)
                    rest = line[len(f"{k})"):].lstrip()
                    page.insert_text((x0 + 21, y), rest, fontname=fn_r, fontsize=9.4, color=C_TEXT)
                else:
                    page.insert_text((x0 + 21, y), line, fontname=fn_r, fontsize=9.4, color=C_TEXT)
                y += 13.2
            y += 4.0

        # Leave clean S-Pen solving workspace + subtle divider under each question
        y += workspace_h - 14.0
        page.draw_line((x0, y), (x0 + COL_W, y), color=C_LINE, width=0.5, dashes="[2 3] 0")
        y += 14.0

    # Compact Orbital/345-style Answer Key box in bottom-right of the last page!
    if questions:
        ak_pairs = "   ".join(f"{i}-{q.get('correct', '?')}" for i, q in enumerate(questions, 1))
        ak_label = f"CEVAP ANAHTARI:   {ak_pairs}"
        ak_w = min(255.0, f_bold.text_length(ak_label, fontsize=7.6) + 18.0)
        box_rect = fitz.Rect(W - 28 - ak_w, 808, W - 28, 826)
        page.draw_rect(box_rect, color=C_LINE, fill=C_SOFT_BG, radius=0.14)
        page.insert_text((box_rect.x0 + 9, 820), ak_label, fontname=fn_b, fontsize=7.6, color=C_MUTED)

    total_pages = len(doc)
    doc.save(str(out_path))
    doc.close()
    return total_pages


def _register_quiz_in_toc_map(filename: str, quiz: dict[str, Any], total_pages: int) -> None:
    """Registers generated quiz PDF in vault/books_toc_map.json so PDF Radar & Auto-Capture track it automatically."""
    toc_map = _load_json(TOC_MAP_JSON, {})
    toc_map[filename] = {
        "book_name": f"Telafi Quizi — {quiz.get('topic_name', quiz.get('subject', ''))}",
        "subject": quiz.get("subject", "Genel"),
        "total_pages": total_pages,
        "page_offset": 0,
        "offset_note": "NEURO-YKS 2027 tarafından oluşturulan S-Pen Telafi Quizi PDF'i",
        "is_remedial_quiz": True,
        "quiz_id": quiz.get("id"),
        "entries": [
            {
                "page": 1,
                "end_page": total_pages,
                "page_range": f"s. 1–{total_pages}" if total_pages > 1 else "s. 1",
                "unit": f"Telafi Quizi — {quiz.get('topic_name', '')}",
                "test": quiz.get("title", "Telafi Quizi"),
                "topic_id": quiz.get("topic_id"),
            }
        ],
    }
    tmp = TOC_MAP_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(toc_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, TOC_MAP_JSON)


def export_quiz_pdf(quiz_id: str, send_to_tablet: bool = True) -> dict[str, Any]:
    """
    Generates an A4 S-Pen PDF for the given quiz, copies it into books_sync/ (for Syncthing),
    registers it in books_toc_map.json, and pushes it straight to /sdcard/YKS_KITAPLAR/ via ADB!
    """
    import tablet_bridge as tb

    with MASTERY_LOCK:
        data = read_mastery()
        quiz = next((q for q in data["quizzes"] if q["id"] == quiz_id), None)
        if not quiz:
            return {"ok": False, "error": f"Quiz bulunamadı: {quiz_id}"}
        quiz_copy = dict(quiz)

    subj_slug = _slugify_ascii(quiz_copy.get("subject", "YKS"), 18)
    topic_slug = _slugify_ascii(quiz_copy.get("topic_name", "Telafi"), 28)
    short_id = (quiz_copy.get("id") or "qz")[-4:]
    filename = quiz_copy.get("pdf_filename") or f"Telafi_Quiz_{subj_slug}_{topic_slug}_{short_id}.pdf"

    vault_pdf = QUIZ_PDFS_DIR / filename
    sync_pdf = BOOKS_DIR / filename
    total_pages = render_quiz_to_pdf(quiz_copy, vault_pdf)

    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(vault_pdf, sync_pdf)
    _register_quiz_in_toc_map(filename, quiz_copy, total_pages)

    tablet_pushed = False
    tablet_method = "syncthing_queued"
    tablet_path = f"/sdcard/YKS_KITAPLAR/{filename}"
    push_detail = "books_sync/ klasörüne kaydedildi (Syncthing tablete otomatik aktaracak)."

    if send_to_tablet:
        adb = tb.find_adb()
        devs = tb.list_adb_devices() if adb else []
        if adb and not devs:
            try:
                tb.connect_wireless()
                devs = tb.list_adb_devices()
            except Exception:
                devs = []
        if adb and devs:
            try:
                p_res = subprocess.run(
                    [adb, "push", str(vault_pdf), tablet_path],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if p_res.returncode == 0:
                    tablet_pushed = True
                    tablet_method = "adb_instant_push"
                    push_detail = f"Tablete anında gönderildi: {tablet_path}"
                    # Notify Android MediaStore so XNotes/Dosyalar lists the PDF immediately
                    subprocess.run(
                        [
                            adb,
                            "shell",
                            "am",
                            "broadcast",
                            "-a",
                            "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                            "-d",
                            f"file://{tablet_path}",
                        ],
                        capture_output=True,
                        timeout=6,
                    )
                else:
                    push_detail = f"ADB push uyarısı ({p_res.stderr.strip()[:80]}) — Syncthing üzerinden aktarılacak."
            except Exception as exc:
                push_detail = f"ADB aktarım uyarısı ({exc}) — Syncthing üzerinden aktarılacak."

    with MASTERY_LOCK:
        data = read_mastery()
        q_ref = next((q for q in data["quizzes"] if q["id"] == quiz_id), None)
        if q_ref:
            q_ref["pdf_filename"] = filename
            q_ref["pdf_pages"] = total_pages
            q_ref["tablet_path"] = tablet_path
            q_ref["tablet_pushed"] = tablet_pushed
            q_ref["tablet_method"] = tablet_method
            q_ref["tablet_sent_at"] = now_iso()
            write_mastery(data)
            quiz_copy = dict(q_ref)

    return {
        "ok": True,
        "quiz": quiz_copy,
        "pdf_filename": filename,
        "pdf_pages": total_pages,
        "vault_pdf": str(vault_pdf),
        "sync_pdf": str(sync_pdf),
        "tablet_path": tablet_path,
        "tablet_pushed": tablet_pushed,
        "tablet_method": tablet_method,
        "detail": push_detail,
        "mastery": get_mastery_state(),
    }


def create_quiz(
    title: str,
    subject: str,
    topic_id: str | None,
    topic_name: str,
    questions: list[dict[str, Any]],
    target_gap_ids: list[str] | None = None,
    description: str = "",
    auto_pdf: bool = True,
    send_to_tablet: bool = True,
) -> dict[str, Any]:
    """Saves a targeted remedial quiz (MCQ A-E) into vault/mastery.json and auto-exports A4 PDF to tablet."""
    norm_qs = []
    for idx, q in enumerate(questions, 1):
        norm_qs.append({
            "id": q.get("id") or f"q{idx}",
            "gap_id": q.get("gap_id"),
            "kazanim": q.get("kazanim", topic_name),
            "question_type": q.get("question_type", "Öncüllü Kesinlik (I-II-III)"),
            "stem": q["stem"],
            "options": q["options"],  # {"A": "...", "B": "...", ...}
            "correct": str(q["correct"]).strip().upper(),
            "explanation": q.get("explanation", ""),
            "user_choice": None,
            "is_correct": None,
        })

    quiz = {
        "id": f"qz_{uuid.uuid4().hex[:8]}",
        "title": title,
        "description": description or "Çözemediğin veya yanlış yaptığın kazanımlara özel hazırlanmış telafi testi.",
        "subject": subject,
        "topic_id": topic_id,
        "topic_name": topic_name,
        "target_gap_ids": target_gap_ids or list(dict.fromkeys([q["gap_id"] for q in norm_qs if q.get("gap_id")])),
        "created_at": now_iso(),
        "date": today_str(),
        "status": "ready",
        "score_correct": None,
        "score_total": len(norm_qs),
        "completed_at": None,
        "pdf_filename": None,
        "tablet_pushed": False,
        "questions": norm_qs,
    }

    with MASTERY_LOCK:
        data = read_mastery()
        data["quizzes"].insert(0, quiz)
        write_mastery(data)

    pdf_res = None
    if auto_pdf:
        pdf_res = export_quiz_pdf(quiz["id"], send_to_tablet=send_to_tablet)
        if pdf_res.get("ok"):
            quiz = pdf_res["quiz"]

    return {"ok": True, "quiz": quiz, "pdf": pdf_res, "mastery": get_mastery_state()}


def submit_quiz(quiz_id: str, answers: dict[str, str]) -> dict[str, Any]:
    """
    Grades a completed remedial quiz, updates each linked weak_pattern's mastery_score,
    promotes mastered gaps, and grants XP + Neuro-Credits via app/engine.py!
    """
    import engine

    with MASTERY_LOCK:
        data = read_mastery()
        quiz = next((q for q in data["quizzes"] if q["id"] == quiz_id), None)
        if not quiz:
            return {"ok": False, "error": f"Quiz bulunamadı: {quiz_id}"}

        correct_count = 0
        closed_gaps: list[str] = []
        gap_map = {g["id"]: g for g in data["weak_patterns"]}

        for q in quiz["questions"]:
            choice = str(answers.get(q["id"], "")).strip().upper()
            q["user_choice"] = choice or None
            is_ok = (choice == q["correct"])
            q["is_correct"] = is_ok
            if is_ok:
                correct_count += 1

            gid = q.get("gap_id")
            if gid and gid in gap_map:
                g = gap_map[gid]
                g["quiz_attempts"] = int(g.get("quiz_attempts", 0)) + 1
                if is_ok:
                    g["quiz_correct"] = int(g.get("quiz_correct", 0)) + 1
                    g["mastery_score"] = min(100, int(g.get("mastery_score", 25)) + 35)
                    if g["mastery_score"] >= 90 or (g["quiz_correct"] >= 2 and g["mastery_score"] >= 80):
                        if g.get("status") != "mastered":
                            g["status"] = "mastered"
                            g["mastered_at"] = today_str()
                            closed_gaps.append(g["kazanim"])
                    else:
                        g["status"] = "reinforcing"
                        g["next_quiz_date"] = (date.today() + timedelta(days=3)).isoformat()
                else:
                    g["mastery_score"] = max(10, int(g.get("mastery_score", 25)) - 15)
                    g["status"] = "active"
                    g["next_quiz_date"] = (date.today() + timedelta(days=1)).isoformat()

        quiz["status"] = "completed"
        quiz["score_correct"] = correct_count
        quiz["score_total"] = len(quiz["questions"])
        quiz["completed_at"] = now_iso()
        write_mastery(data)

    # Grant gamification rewards cleanly via engine
    base_xp = max(15, correct_count * 15 + len(closed_gaps) * 35)
    base_gold = max(10, correct_count * 10 + len(closed_gaps) * 20)
    with engine.LOCK:
        profile = engine.read_vault("profile")
        economy = engine.read_vault("economy")
        engine._ensure_today_rollover(profile)
        reward = engine._grant_rewards(
            profile,
            economy,
            base_xp=base_xp,
            base_gold=base_gold,
            apply_phone_buff=True,
            load_points=10,
            counts_for_day=True,
        )
        engine.write_vault("profile", profile)
        engine.write_vault("economy", economy)

    return {
        "ok": True,
        "quiz": quiz,
        "score_correct": correct_count,
        "score_total": len(quiz["questions"]),
        "closed_gaps": closed_gaps,
        "reward": reward,
        "mastery": get_mastery_state(),
        "state": engine.get_full_state(),
    }


def reset_quiz(quiz_id: str) -> dict[str, Any]:
    """Allows retaking a quiz cleanly for extra spaced repetition."""
    with MASTERY_LOCK:
        data = read_mastery()
        quiz = next((q for q in data["quizzes"] if q["id"] == quiz_id), None)
        if not quiz:
            return {"ok": False, "error": f"Quiz bulunamadı: {quiz_id}"}
        quiz["status"] = "ready"
        quiz["score_correct"] = None
        quiz["completed_at"] = None
        for q in quiz["questions"]:
            q["user_choice"] = None
            q["is_correct"] = None
        write_mastery(data)
        return {"ok": True, "quiz": quiz, "mastery": get_mastery_state()}


# ---------------------------------------------------------------------------
# Analytics & Full State Payload
# ---------------------------------------------------------------------------

def compute_mastery_analytics(data: dict[str, Any]) -> dict[str, Any]:
    gaps = data.get("weak_patterns", [])
    reviews = data.get("test_reviews", [])
    quizzes = data.get("quizzes", [])

    active_gaps = [g for g in gaps if g.get("status") != "mastered"]
    mastered_gaps = [g for g in gaps if g.get("status") == "mastered"]
    pending_reviews = [r for r in reviews if r.get("status") == "pending_review"]
    ready_quizzes = [q for q in quizzes if q.get("status") == "ready"]
    completed_quizzes = [q for q in quizzes if q.get("status") == "completed"]

    qtype_counts: dict[str, int] = {}
    cause_counts: dict[str, int] = {}
    topic_map: dict[str, dict[str, Any]] = {}

    for g in gaps:
        occ = int(g.get("occurrences", 1))
        qt = g.get("question_type") or "Diğer"
        qtype_counts[qt] = qtype_counts.get(qt, 0) + occ
        rc = g.get("root_cause") or "bilgi_eksigi"
        cause_counts[rc] = cause_counts.get(rc, 0) + occ

        tk = g.get("topic_id") or g.get("topic_name") or "genel"
        if tk not in topic_map:
            topic_map[tk] = {
                "topic_id": g.get("topic_id"),
                "topic_name": g.get("topic_name", tk),
                "subject": g.get("subject", ""),
                "active_gaps": 0,
                "mastered_gaps": 0,
                "avg_mastery": 0,
                "_scores": [],
            }
        if g.get("status") == "mastered":
            topic_map[tk]["mastered_gaps"] += 1
        else:
            topic_map[tk]["active_gaps"] += 1
        topic_map[tk]["_scores"].append(int(g.get("mastery_score", 0)))

    total_occ = max(1, sum(qtype_counts.values()))
    by_question_type = sorted(
        [
            {"type": k, "count": v, "pct": round((v / total_occ) * 100, 1)}
            for k, v in qtype_counts.items()
        ],
        key=lambda x: x["count"],
        reverse=True,
    )
    by_root_cause = sorted(
        [
            {"code": k, "label": ROOT_CAUSE_LABELS.get(k, k), "count": v, "pct": round((v / total_occ) * 100, 1)}
            for k, v in cause_counts.items()
        ],
        key=lambda x: x["count"],
        reverse=True,
    )

    by_topic = []
    for v in topic_map.values():
        sc = v.pop("_scores")
        v["avg_mastery"] = round(sum(sc) / max(1, len(sc)))
        v["quiz_recommended"] = v["active_gaps"] >= 1
        by_topic.append(v)
    by_topic.sort(key=lambda x: (-x["active_gaps"], x["avg_mastery"]))

    closure_rate = round((len(mastered_gaps) / len(gaps)) * 100, 1) if gaps else 0.0

    return {
        "total_gaps": len(gaps),
        "active_gaps": len(active_gaps),
        "mastered_gaps": len(mastered_gaps),
        "closure_rate": closure_rate,
        "pending_reviews_count": len(pending_reviews),
        "total_reviews_count": len(reviews),
        "ready_quizzes_count": len(ready_quizzes),
        "completed_quizzes_count": len(completed_quizzes),
        "top_question_type": by_question_type[0]["type"] if by_question_type else "—",
        "by_question_type": by_question_type,
        "by_root_cause": by_root_cause,
        "by_topic": by_topic,
    }


def get_mastery_state() -> dict[str, Any]:
    data = read_mastery()
    decks = []
    try:
        import test_analysis_core
        decks = test_analysis_core.list_quiz_decks()
    except Exception:
        decks = []
    auto_events = []
    try:
        import auto_pipeline
        auto_events = auto_pipeline.get_status().get("events", [])
    except Exception:
        auto_events = []
    return {
        "settings": data.get("settings", {}),
        "test_reviews": data.get("test_reviews", []),
        "weak_patterns": data.get("weak_patterns", []),
        "quizzes": data.get("quizzes", []),
        "decks": decks,
        "auto_events": auto_events,
        "analytics": compute_mastery_analytics(data),
    }


def mastery_brief() -> str:
    st = get_mastery_state()
    a = st["analytics"]
    lines = [
        f"=== EKSİK TAMAMLAMA & USTALIK MOTORU ===",
        f"Aktif Eksik Kazanım: {a['active_gaps']} | Kapatılan (Mastered): {a['mastered_gaps']} (Kapatma Oranı: %{a['closure_rate']})",
        f"Bekleyen Test İncelemesi: {a['pending_reviews_count']} | Hazır Telafi Quizi: {a['ready_quizzes_count']} (Tamamlanan: {a['completed_quizzes_count']})",
        f"En Sık Takılan Soru Türü: {a['top_question_type']}",
    ]
    pending = [r for r in st["test_reviews"] if r.get("status") == "pending_review"]
    if pending:
        lines.append("--- İnceleme Bekleyen Test Snapshot'ları ---")
        for r in pending[:5]:
            snaps = ", ".join(str(SNAPSHOTS_DIR / f) for f in r.get("snapshot_images", []))
            lines.append(
                f"  [{r['id']}] {r['book_name']} | {r['test_name']} ({r['page_range']}) | "
                f"Aday Bölge: {r['ink_telemetry']['flagged_count']} | PNG: {snaps}"
            )
    active = [g for g in st["weak_patterns"] if g.get("status") != "mastered"]
    if active:
        lines.append("--- Açık Eksik Kazanımlar ---")
        for g in active[:8]:
            lines.append(
                f"  [{g['id']}] {g['subject']} · {g['kazanim']} | Tür: {g['question_type']} | "
                f"Ustalık: %{g['mastery_score']} | Tekrar: {g['occurrences']}x"
            )
    return "\n".join(lines)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="NEURO-YKS Mastery & Gap-Closure Engine")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("brief")
    cap = sub.add_parser("capture")
    cap.add_argument("--book", default=None)
    cap.add_argument("--topic-id", default=None)
    cap.add_argument("--page", type=int, default=None)
    sub.add_parser("pending")
    args = parser.parse_args()

    if args.cmd == "capture":
        res = capture_test_review(book_file=args.book, topic_id=args.topic_id, hint_page=args.page)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "pending":
        st = get_mastery_state()
        pend = [r for r in st["test_reviews"] if r.get("status") == "pending_review"]
        print(json.dumps(pend, ensure_ascii=False, indent=2))
    else:
        print(mastery_brief())


if __name__ == "__main__":
    main()
