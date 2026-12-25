#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Universal Test Analysis Core (Book Tests + Remedial Quizzes)

Single unified presentation & visual-learning engine for ANY solved YKS test:
  - Regular Soru Bankası tests (Orbital AYT/TYT Kimya, 345 Biyoloji/Fizik, Orijinal Mat)
  - End-of-topic S-Pen Remedial Quiz PDFs

Core Capabilities:
  1) Universal Question Cropper:
     - crop_quiz_questions(quiz_id) — millimeter-exact crops from generated Quiz PDFs
     - crop_book_page_zones(snapshot_png, zones) — fast 2-column or custom-box cropping
       from ANY real YKS book snapshot (Orbital / 345 / Orijinal)
     - auto_segment_2col_snapshot(snapshot_png) — whitespace-projection 2-column question splitter
  2) Domain VisualKit (6 Animated SVG Primitives for Kimya, Fizik, Biyoloji, Matematik):
     - svg_compare_bars      (bond energies, boiling points, rates, forces)
     - svg_versus_split      (side-by-side molecule / concept / rule contrast)
     - svg_concept_flow      (mechanisms, biological pathways, logic chains)
     - svg_formula_breakdown (annotated formula anatomy: PV=nRT, T=2π√(m/k), etc.)
     - svg_sign_table        (math derivative sign tables, pH/hybridization matrices)
     - svg_mini_graph        (clean labeled XY curve: PE-TK, v-t, f(x)/f'(x))
  3) Unified Deck Storage & Auto-Linking (vault/quiz_decks/ + vault/mastery.json):
     - Links decks to BOTH book test_reviews (source_kind="book_test") AND remedial quizzes
       (source_kind="remedial_quiz") so every test instantly launches as a Fullscreen
       Cinematic Editorial Presentation inside Web OS!
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
VAULT_DIR = ROOT_DIR / "vault"
BOOKS_DIR = ROOT_DIR / "books_sync"
CLEAN_BACKUP_DIR = ROOT_DIR / "books_clean_backup"
SNAPSHOTS_DIR = VAULT_DIR / "test_snapshots"
QUIZ_PDFS_DIR = VAULT_DIR / "quiz_pdfs"
QUIZ_DECKS_DIR = VAULT_DIR / "quiz_decks"
QUIZ_CROPS_DIR = VAULT_DIR / "quiz_crops"
TOC_MAP_JSON = VAULT_DIR / "books_toc_map.json"
ANSWER_KEYS_JSON = VAULT_DIR / "answer_keys.json"

DECK_LOCK = threading.RLock()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _esc(text: Any) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _safe_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# 1. Universal Question Croppers (Both Real YKS Books & Remedial Quiz PDFs)
# ---------------------------------------------------------------------------

STANDARD_2COL_BANDS = {
    ("left", "top"): (0.02, 0.07, 0.495, 0.38),
    ("left", "mid"): (0.02, 0.37, 0.495, 0.69),
    ("left", "bot"): (0.02, 0.67, 0.495, 0.96),
    ("right", "top"): (0.505, 0.07, 0.98, 0.38),
    ("right", "mid"): (0.505, 0.37, 0.98, 0.69),
    ("right", "bot"): (0.505, 0.67, 0.98, 0.96),
}


def crop_book_question(
    snapshot_path: str | Path,
    out_filename: str,
    col: str = "left",
    band: str = "top",
    box_norm: tuple[float, float, float, float] | None = None,
) -> str:
    """
    Crops a single question with the user's real S-Pen handwriting from ANY YKS book
    snapshot PNG (Orbital, 345, Orijinal) and saves it into vault/quiz_crops/<out_filename>.
    Either pass (col='left'|'right', band='top'|'mid'|'bot') or exact normalized
    box_norm=(x0, y0, x1, y1) in 0..1 coordinates.
    """
    src = Path(snapshot_path)
    if not src.is_absolute():
        src = SNAPSHOTS_DIR / src
    QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)
    im = Image.open(src)
    W, H = im.size
    x0, y0, x1, y1 = box_norm or STANDARD_2COL_BANDS.get((col, band), (0.02, 0.07, 0.495, 0.38))
    crop_box = (
        max(0, int(W * x0)),
        max(0, int(H * y0)),
        min(W, int(W * x1)),
        min(H, int(H * y1)),
    )
    out_p = QUIZ_CROPS_DIR / Path(out_filename).name
    im.crop(crop_box).save(str(out_p), format="PNG")
    return out_p.name


def auto_segment_2col_snapshot(snapshot_path: str | Path, prefix: str) -> list[dict[str, Any]]:
    """
    Automatically segments a 2-column scanned YKS book page (e.g. Orbital, 345, Orijinal)
    into clean individual question crops using horizontal whitespace-band detection!
    Returns list of {"slot": "L1", "col": "left", "crop_file": "...", "box_norm": [...]}.
    """
    src = Path(snapshot_path)
    if not src.is_absolute():
        src = SNAPSHOTS_DIR / src
    QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)

    im = Image.open(src).convert("RGB")
    W, H = im.size
    gray = im.convert("L")
    px = gray.load()

    results = []
    cols = [("left", "L", int(W * 0.03), int(W * 0.485)), ("right", "R", int(W * 0.515), int(W * 0.97))]
    y_start = int(H * 0.085)
    y_end = int(H * 0.935)

    for col_name, tag, cx0, cx1 in cols:
        # Compute per-row dark-pixel ratio in column
        row_dark = []
        col_w = max(1, cx1 - cx0)
        for y in range(y_start, y_end):
            dark = 0
            for x in range(cx0, cx1, 3):
                if px[x, y] < 225:
                    dark += 1
            row_dark.append(dark / (col_w / 3.0))

        # Find long blank bands (>= 3.5% of page height) to separate questions cleanly
        min_gap = max(18, int(H * 0.032))
        blank_runs = []
        in_blank = False
        b_start = 0
        for i, ratio in enumerate(row_dark):
            if ratio < 0.008:
                if not in_blank:
                    in_blank = True
                    b_start = i
            else:
                if in_blank:
                    if i - b_start >= min_gap:
                        blank_runs.append((y_start + b_start, y_start + i))
                    in_blank = False

        # Filter out leading/trailing margins, keep internal split points (max 3 splits -> up to 4 Qs/col)
        cuts = [y_start]
        for bs, be in blank_runs:
            mid = (bs + be) // 2
            if mid - cuts[-1] > int(H * 0.14) and y_end - mid > int(H * 0.12):
                cuts.append(mid)
        cuts.append(y_end)

        # Fallback to 3 equal bands if whitespace detection found < 2 segments
        if len(cuts) < 3:
            step = (y_end - y_start) // 3
            cuts = [y_start, y_start + step, y_start + 2 * step, y_end]

        for idx in range(len(cuts) - 1):
            ya, yb = cuts[idx], cuts[idx + 1]
            fname = f"{prefix}_{tag}{idx + 1}.png"
            im.crop((cx0, max(0, ya - 6), cx1, min(H, yb + 6))).save(str(QUIZ_CROPS_DIR / fname), format="PNG")
            results.append({
                "slot": f"{tag}{idx + 1}",
                "col": col_name,
                "crop_file": fname,
                "crop_abs": str(QUIZ_CROPS_DIR / fname),
                "box_norm": [round(cx0 / W, 3), round(ya / H, 3), round(cx1 / W, 3), round(yb / H, 3)],
            })
    return results


def _resolve_clean_book_pdf(book_file: str) -> Path:
    """Prefers pristine unannotated backup PDF when available (so Guided Lessons stay ink-free!)."""
    fname = Path(book_file).name
    bk = CLEAN_BACKUP_DIR / fname
    if bk.exists():
        return bk
    return BOOKS_DIR / fname


def crop_clean_book_question(
    book_file: str,
    page_1based: int,
    out_filename: str,
    box_norm: tuple[float, float, float, float],
    dpi: int = 175,
) -> str:
    """
    Renders a single clean (default, unannotated) question directly from books_clean_backup/ or books_sync/
    without ANY S-Pen ink overlay and saves it to vault/quiz_crops/<out_filename>.
    Used for 'Öğretmenle Çöz' (guided_lesson) mode!
    """
    pdf_path = _resolve_clean_book_pdf(book_file)
    if not pdf_path.exists():
        raise FileNotFoundError(f"Kitap PDF bulunamadı: {pdf_path}")
    QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)
    with fitz.open(str(pdf_path)) as doc:
        pidx = max(0, min(len(doc) - 1, int(page_1based) - 1))
        page = doc[pidx]
        rect = page.rect
        x0, y0, x1, y1 = box_norm
        clip = fitz.Rect(
            max(0.0, rect.width * x0),
            max(0.0, rect.height * y0),
            min(rect.width, rect.width * x1),
            min(rect.height, rect.height * y1),
        )
        pix = page.get_pixmap(dpi=dpi, clip=clip)
        out_p = QUIZ_CROPS_DIR / Path(out_filename).name
        pix.save(str(out_p))
        return out_p.name


def prepare_clean_book_test(
    book_file: str,
    start_page: int,
    end_page: int,
    prefix: str,
    dpi: int = 170,
    auto_segment: bool = True,
) -> dict[str, Any]:
    """
    Prepares clean (default, no-ink) high-res page PNGs + automatic 2-column question crops
    + raw PDF text for ANY test inside books_sync/ so the AI Coach can author a full
    'Öğretmenle Çöz' (guided_lesson) interactive walkthrough presentation!
    """
    pdf_path = _resolve_clean_book_pdf(book_file)
    if not pdf_path.exists():
        return {"ok": False, "error": f"Kitap PDF bulunamadı: {book_file}"}

    QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)
    clean_pages: list[dict[str, Any]] = []
    all_segments: list[dict[str, Any]] = []

    with fitz.open(str(pdf_path)) as doc:
        p_from = max(1, int(start_page))
        p_to = min(len(doc), int(end_page))
        for pnum in range(p_from, p_to + 1):
            page = doc[pnum - 1]
            pix = page.get_pixmap(dpi=dpi)
            full_name = f"{prefix}_clean_p{pnum}.png"
            full_path = QUIZ_CROPS_DIR / full_name
            pix.save(str(full_path))
            txt = (page.get_text("text") or "").strip()
            segs = auto_segment_2col_snapshot(full_path, f"{prefix}_p{pnum}") if auto_segment else []
            for s in segs:
                s["page"] = pnum
            all_segments.extend(segs)
            clean_pages.append({
                "page": pnum,
                "image_file": full_name,
                "image_abs": str(full_path),
                "text_len": len(txt),
                "text_preview": txt[:1800],
                "segments_count": len(segs),
            })

    return {
        "ok": True,
        "book_file": Path(book_file).name,
        "start_page": start_page,
        "end_page": end_page,
        "prefix": prefix,
        "pages": clean_pages,
        "segments": all_segments,
    }


def _locate_quiz_question_rects(pdf_path: Path, num_questions: int) -> dict[int, tuple[int, fitz.Rect]]:
    """Exact question bounding box locator for NEURO-YKS generated 2-column A4 quiz PDFs."""
    rects: dict[int, tuple[int, fitz.Rect]] = {}
    with fitz.open(str(pdf_path)) as doc:
        for pidx, page in enumerate(doc):
            pnum = pidx + 1
            W, H = page.rect.width, page.rect.height
            col_starts: dict[int, list[tuple[int, float]]] = {0: [], 1: []}
            for b in page.get_text("dict").get("blocks", []):
                for ln in b.get("lines", []):
                    for sp in ln.get("spans", []):
                        txt = (sp.get("text") or "").strip()
                        if not re.fullmatch(r"\d{1,2}", txt):
                            continue
                        qnum = int(txt)
                        if not (1 <= qnum <= max(12, num_questions)):
                            continue
                        bx0, by0, bx1, by1 = sp["bbox"]
                        min_y = 95 if pnum == 1 else 52
                        if by0 < min_y or by0 > 790:
                            continue
                        if 30 <= bx0 <= 62:
                            col_starts[0].append((qnum, by0 - 6))
                        elif 306 <= bx0 <= 338:
                            col_starts[1].append((qnum, by0 - 6))

            for col_idx, qlist in col_starts.items():
                qlist.sort(key=lambda t: t[1])
                x0 = 26.0 if col_idx == 0 else 302.0
                x1 = 294.0 if col_idx == 0 else (W - 24.0)
                for i, (qnum, y_top) in enumerate(qlist):
                    y_bot = (qlist[i + 1][1] - 4.0) if (i + 1 < len(qlist)) else min(792.0, y_top + 370.0)
                    y_top_c = max(48.0, y_top)
                    y_bot_c = max(y_top_c + 120.0, min(794.0, y_bot))
                    rects[qnum] = (pnum, fitz.Rect(x0, y_top_c, x1, y_bot_c))
    return rects


def crop_quiz_questions(quiz_id: str, dpi: int = 165) -> dict[str, Any]:
    """Pulls live XNotes strokes for a generated Quiz PDF and crops every question individually."""
    import mastery_engine as me
    import pdf_radar as pr
    import tablet_bridge as tb

    data = me.read_mastery()
    quiz = next((q for q in data.get("quizzes", []) if q["id"] == quiz_id), None)
    if not quiz:
        return {"ok": False, "error": f"Quiz bulunamadı: {quiz_id}"}

    fname = quiz.get("pdf_filename")
    if not fname:
        return {"ok": False, "error": "Bu quiz için henüz PDF oluşturulmamış."}

    local_pdf = QUIZ_PDFS_DIR / fname
    if not local_pdf.exists():
        local_pdf = BOOKS_DIR / fname
    if not local_pdf.exists():
        return {"ok": False, "error": f"Quiz PDF bulunamadı: {fname}"}

    adb = tb.find_adb()
    if adb and not tb.list_adb_devices():
        try:
            tb.connect_wireless()
        except Exception:
            pass

    manifest, manifest_src = me._fetch_live_manifest(fname)
    page_objs: dict[int, dict[str, Any]] = {}
    total_strokes = 0
    if manifest:
        for idx, pg in enumerate(manifest.get("pages") or []):
            pnum = (int(pg["pdf_page"]) + 1) if pg.get("pdf_page") is not None else (idx + 1)
            page_objs[pnum] = pg
            total_strokes += len(pg.get("items") or [])

    QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)
    num_q = len(quiz.get("questions") or [])
    q_rects = _locate_quiz_question_rects(local_pdf, num_q)

    full_page_imgs: dict[int, tuple[Image.Image, float, float]] = {}
    full_page_files: list[str] = []
    with fitz.open(str(local_pdf)) as doc:
        for pidx in range(len(doc)):
            pnum = pidx + 1
            pg_obj = page_objs.get(pnum) or {"pdf_page": pidx, "items": []}
            pix = doc[pidx].get_pixmap(dpi=dpi)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if pg_obj.get("items"):
                pw = float(pg_obj.get("width") or img.width)
                ph = float(pg_obj.get("height") or img.height)
                sx, sy = img.width / max(1.0, pw), img.height / max(1.0, ph)
                draw = ImageDraw.Draw(img)
                for item in pg_obj.get("items") or []:
                    if item.get("kind") != "stroke":
                        continue
                    samples = item.get("samples") or []
                    if len(samples) < 2:
                        continue
                    cfg = item.get("config") or {}
                    rgb = pr._parse_xnote_rgba(cfg.get("rgba"))
                    wpx = max(2, min(12, int(round(float(cfg.get("base_width") or 2.5) * sx))))
                    pts = [
                        (float(sm[0]) * sx, float(sm[1]) * sy)
                        for sm in samples
                        if isinstance(sm, (list, tuple)) and len(sm) >= 2
                    ]
                    if len(pts) >= 2:
                        draw.line(pts, fill=rgb, width=wpx, joint="curve")

            full_name = f"{quiz_id}_full_p{pnum}.png"
            img.save(str(QUIZ_CROPS_DIR / full_name), format="PNG")
            full_page_files.append(full_name)
            full_page_imgs[pnum] = (img, doc[pidx].rect.width, doc[pidx].rect.height)

    crops_out: dict[str, dict[str, Any]] = {}
    for qnum, (pnum, rect) in sorted(q_rects.items()):
        if pnum not in full_page_imgs:
            continue
        img, pdf_w, pdf_h = full_page_imgs[pnum]
        sx, sy = img.width / max(1.0, pdf_w), img.height / max(1.0, pdf_h)
        box = (
            max(0, int(rect.x0 * sx)),
            max(0, int(rect.y0 * sy)),
            min(img.width, int(rect.x1 * sx)),
            min(img.height, int(rect.y1 * sy)),
        )
        cname = f"{quiz_id}_q{qnum}.png"
        img.crop(box).save(str(QUIZ_CROPS_DIR / cname), format="PNG")

        pg_obj = page_objs.get(pnum) or {}
        pw = float(pg_obj.get("width") or pdf_w)
        ph = float(pg_obj.get("height") or pdf_h)
        q_strokes = 0
        for item in pg_obj.get("items") or []:
            if item.get("kind") != "stroke":
                continue
            samples = item.get("samples") or []
            if len(samples) < 2:
                continue
            xs = [float(s[0]) * (pdf_w / max(1.0, pw)) for s in samples if isinstance(s, (list, tuple)) and len(s) >= 2]
            ys = [float(s[1]) * (pdf_h / max(1.0, ph)) for s in samples if isinstance(s, (list, tuple)) and len(s) >= 2]
            if not xs:
                continue
            cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
            if rect.x0 <= cx <= rect.x1 and rect.y0 <= cy <= rect.y1:
                q_strokes += 1

        crops_out[f"q{qnum}"] = {
            "question_no": qnum,
            "page": pnum,
            "crop_file": cname,
            "crop_abs": str(QUIZ_CROPS_DIR / cname),
            "stroke_count": q_strokes,
        }

    return {
        "ok": True,
        "quiz_id": quiz_id,
        "pdf_filename": fname,
        "manifest_source": manifest_src,
        "total_strokes": total_strokes,
        "full_pages": full_page_files,
        "full_pages_abs": [str(QUIZ_CROPS_DIR / f) for f in full_page_files],
        "crops": crops_out,
    }


# ---------------------------------------------------------------------------
# 2. Domain VisualKit — 6 Fast Animated SVG Primitives (Kimya/Fizik/Biyo/Mat)
# ---------------------------------------------------------------------------

PALETTE = {"gold": "#d4a64a", "sage": "#4c9f70", "crimson": "#d64545", "amber": "#d4883a", "muted": "#7a766e"}


def svg_compare_bars(title: str, items: list[dict[str, Any]], unit: str = "") -> str:
    H = 54 + len(items) * 52
    rows = []
    for idx, it in enumerate(items):
        y = 46 + idx * 52
        val = float(it.get("value", 0))
        mx = max(1.0, float(it.get("max", max(val, 100))))
        w = max(16.0, min(420.0, (val / mx) * 420.0))
        col = PALETTE.get(it.get("accent", "gold"), "#d4a64a")
        lbl = _esc(it.get("label", ""))
        note = _esc(it.get("note", ""))
        val_txt = _esc(f"{it.get('value')}{(' ' + unit) if unit else ''}")
        rows.append(
            f'<text x="20" y="{y}" fill="#ece8e1" font-size="12.5" font-weight="600">{lbl}</text>'
            f'<text x="440" y="{y}" text-anchor="end" fill="{col}" font-size="12" font-weight="700">{val_txt}</text>'
            f'<rect x="20" y="{y + 8}" width="420" height="12" rx="6" fill="rgba(255,255,255,0.07)"/>'
            f'<rect class="svg-bar-grow" x="20" y="{y + 8}" width="{w:.1f}" height="12" rx="6" fill="{col}"/>'
            f'<text x="20" y="{y + 33}" fill="#938f88" font-size="10.5">{note}</text>'
        )
    return (
        f'<svg class="deck-svg" viewBox="0 0 460 {H}" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="458" height="{H - 2}" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        + "".join(rows)
        + "</svg>"
    )


def svg_concept_flow(title: str, nodes: list[dict[str, str]]) -> str:
    n = max(1, len(nodes))
    W, H = 460, 148
    box_w = min(132, (W - 40 - (n - 1) * 28) / n)
    start_x = (W - (n * box_w + (n - 1) * 28)) / 2
    parts = []
    for i, nd in enumerate(nodes):
        x = start_x + i * (box_w + 28)
        col = PALETTE.get(nd.get("accent", "gold"), "#d4a64a")
        parts.append(
            f'<g class="svg-node-pop" style="animation-delay:{i * 0.14:.2f}s">'
            f'<rect x="{x:.1f}" y="44" width="{box_w:.1f}" height="78" rx="9" fill="#1e1e23" stroke="{col}" stroke-width="1.4"/>'
            f'<text x="{x + box_w/2:.1f}" y="76" text-anchor="middle" fill="#f4f0e8" font-size="12.5" font-weight="700">{_esc(nd.get("title", ""))}</text>'
            f'<text x="{x + box_w/2:.1f}" y="98" text-anchor="middle" fill="#9d9990" font-size="10">{_esc(nd.get("sub", ""))}</text>'
            f'</g>'
        )
        if i + 1 < n:
            ax1, ax2 = x + box_w + 4, x + box_w + 24
            parts.append(
                f'<line class="svg-draw-line" x1="{ax1:.1f}" y1="83" x2="{ax2:.1f}" y2="83" stroke="#d4a64a" stroke-width="1.8"/>'
                f'<polygon points="{ax2:.1f},83 {ax2 - 6:.1f},79 {ax2 - 6:.1f},87" fill="#d4a64a"/>'
            )
    return (
        f'<svg class="deck-svg" viewBox="0 0 {W} {H}" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        + "".join(parts)
        + "</svg>"
    )


def svg_versus_split(title: str, left_box: dict[str, Any], right_box: dict[str, Any]) -> str:
    def _col(x: float, box: dict[str, Any], stroke: str, bg: str, fg: str) -> str:
        lines = box.get("points") or []
        pts = "".join(
            f'<text x="{x + 12}" y="{98 + i * 21}" fill="#dedad1" font-size="10.4">• {_esc(ln)}</text>'
            for i, ln in enumerate(lines[:4])
        )
        return (
            f'<rect x="{x}" y="40" width="218" height="152" rx="9" fill="#1c1c21" stroke="{stroke}" stroke-width="1.3"/>'
            f'<rect x="{x + 10}" y="50" width="198" height="22" rx="5" fill="{bg}"/>'
            f'<text x="{x + 109}" y="65" text-anchor="middle" fill="{fg}" font-size="11" font-weight="700">{_esc(box.get("heading", ""))}</text>'
            + pts
        )

    return (
        f'<svg class="deck-svg" viewBox="0 0 500 206" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="498" height="204" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        + _col(16, left_box, "rgba(214,69,69,0.55)", "rgba(214,69,69,0.16)", "#f3a3a3")
        + '<text x="250" y="120" text-anchor="middle" fill="#d4a64a" font-size="11.5" font-weight="700">VS</text>'
        + _col(266, right_box, "rgba(76,159,112,0.6)", "rgba(76,159,112,0.16)", "#9be0b7")
        + "</svg>"
    )


def svg_formula_breakdown(title: str, formula: str, parts: list[dict[str, str]]) -> str:
    """
    Annotated formula anatomy card (e.g., T = 2π√(m/k), n = m/MA, PV = nRT, ΔH = ΣÜrün - ΣGiren).
    parts: [{"symbol": "m", "meaning": "Kütle artarsa periyot artar (√m)", "accent": "gold"|"sage"|"crimson"}]
    """
    n = max(1, len(parts))
    W = 460
    H = 122 + ((n + 1) // 2) * 50
    cards = []
    for idx, p in enumerate(parts):
        col_i = idx % 2
        row_i = idx // 2
        x = 20 + col_i * 214
        y = 112 + row_i * 48
        accent = PALETTE.get(p.get("accent", "gold"), "#d4a64a")
        cards.append(
            f'<g class="svg-node-pop" style="animation-delay:{idx * 0.12:.2f}s">'
            f'<rect x="{x}" y="{y}" width="206" height="40" rx="7" fill="#1d1d22" stroke="{accent}" stroke-opacity="0.55"/>'
            f'<text x="{x + 12}" y="{y + 24}" fill="{accent}" font-size="13" font-weight="700">{_esc(p.get("symbol", ""))}</text>'
            f'<text x="{x + 48}" y="{y + 24}" fill="#dedad1" font-size="10.5">{_esc(p.get("meaning", "")[:32])}</text>'
            f'</g>'
        )
    return (
        f'<svg class="deck-svg" viewBox="0 0 {W} {H}" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        f'<rect x="20" y="38" width="420" height="58" rx="9" fill="#1e1c1a" stroke="rgba(212,166,74,0.45)"/>'
        f'<text x="230" y="74" text-anchor="middle" fill="#f7e6bf" font-size="22" font-weight="700" font-family="Georgia, serif">{_esc(formula)}</text>'
        + "".join(cards)
        + "</svg>"
    )


def svg_sign_table(title: str, headers: list[str], rows: list[list[str]]) -> str:
    """Clean tabular/sign-chart SVG (e.g., hybridization table sp/sp2/sp3, derivative sign table, functional groups)."""
    W = 460
    ncols = max(1, len(headers))
    col_w = 420.0 / ncols
    H = 68 + len(rows) * 32
    hdr_svg = "".join(
        f'<text x="{20 + i * col_w + col_w / 2:.1f}" y="52" text-anchor="middle" fill="#d4a64a" font-size="11" font-weight="700">{_esc(h)}</text>'
        for i, h in enumerate(headers)
    )
    rows_svg = []
    for ri, r in enumerate(rows):
        y = 66 + ri * 32
        bg = "rgba(255,255,255,0.03)" if ri % 2 == 0 else "transparent"
        cells = "".join(
            f'<text x="{20 + ci * col_w + col_w / 2:.1f}" y="{y + 20}" text-anchor="middle" fill="#e5e1d8" font-size="11">{_esc(val)}</text>'
            for ci, val in enumerate(r[:ncols])
        )
        rows_svg.append(
            f'<rect x="20" y="{y}" width="420" height="30" rx="5" fill="{bg}"/>'
            + cells
        )
    return (
        f'<svg class="deck-svg" viewBox="0 0 {W} {H}" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        f'<line x1="20" y1="60" x2="440" y2="60" stroke="rgba(212,166,74,0.35)" stroke-width="1"/>'
        + hdr_svg
        + "".join(rows_svg)
        + "</svg>"
    )


def svg_mini_graph(
    title: str,
    x_label: str,
    y_label: str,
    points: list[tuple[float, float]],
    annotations: list[dict[str, Any]] | None = None,
    accent: str = "gold",
) -> str:
    """Clean animated XY curve plot (points in normalized 0..100 coordinates) for Physics/Chemistry/Math."""
    col = PALETTE.get(accent, "#d4a64a")
    W, H = 460, 210
    px0, py0, pw, ph = 52.0, 174.0, 380.0, 124.0

    def _map(pt: tuple[float, float]) -> tuple[float, float]:
        return (px0 + (pt[0] / 100.0) * pw, py0 - (pt[1] / 100.0) * ph)

    mapped = [_map(p) for p in points]
    d_path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(mapped))
    ann_svg = ""
    for a in annotations or []:
        ax, ay = _map((float(a.get("x", 50)), float(a.get("y", 50))))
        ac = PALETTE.get(a.get("accent", "sage"), "#4c9f70")
        ann_svg += (
            f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="4.5" fill="{ac}"/>'
            f'<text x="{ax + 8:.1f}" y="{ay - 6:.1f}" fill="#f1ece2" font-size="10.5" font-weight="600">{_esc(a.get("label", ""))}</text>'
        )

    return (
        f'<svg class="deck-svg" viewBox="0 0 {W} {H}" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="10" fill="#151518" stroke="rgba(244,240,232,0.1)"/>'
        f'<text x="20" y="25" fill="#d4a64a" font-size="11" font-weight="700" letter-spacing="1.2">{_esc(title.upper())}</text>'
        f'<line x1="{px0}" y1="{py0}" x2="{px0 + pw}" y2="{py0}" stroke="rgba(244,240,232,0.28)" stroke-width="1.2"/>'
        f'<line x1="{px0}" y1="{py0}" x2="{px0}" y2="{py0 - ph}" stroke="rgba(244,240,232,0.28)" stroke-width="1.2"/>'
        f'<text x="{px0 + pw}" y="{py0 + 18}" text-anchor="end" fill="#938f88" font-size="10">{_esc(x_label)}</text>'
        f'<text x="{px0 - 8}" y="{py0 - ph + 4}" text-anchor="end" fill="#938f88" font-size="10">{_esc(y_label)}</text>'
        f'<path class="svg-draw-line" d="{d_path}" stroke="{col}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" fill="none" style="stroke-dasharray:800;stroke-dashoffset:800;"/>'
        + ann_svg
        + "</svg>"
    )


# ---------------------------------------------------------------------------
# 2B. MathBoard — Step-by-Step Visual Calculation & Diagram DSL
#     Every node inside math_flow_step(...) reveals ONE CLICK AT A TIME with
#     animated downward arrows, real horizontal fraction bars, scaling pills,
#     equation ladders, split trees, and zero prose fatigue!
# ---------------------------------------------------------------------------

def mb_op(
    tag: str,
    expr: str,
    result: str,
    note: str = "",
    accent: str = "gold",
    op_badge: str = "",
) -> dict[str, Any]:
    """Single-line visual arithmetic / formula calculation block (expr = result)."""
    return {
        "kind": "op",
        "tag": tag,
        "expr": expr,
        "result": result,
        "note": note,
        "accent": accent,
        "op_badge": op_badge,
    }


def mb_fracs(
    tag: str,
    items: list[dict[str, str]],
    note: str = "",
) -> dict[str, Any]:
    """
    Side-by-side real horizontal fraction cards (num / den = eq).
    items: [{"label": "Karbon (C)", "num": "7,2", "den": "12", "eq": "0,6 mol", "accent": "gold"|"sage"|"amber"|"blue"}]
    """
    return {
        "kind": "fracs",
        "tag": tag,
        "items": items,
        "note": note,
    }


def mb_scale(
    tag: str,
    factor: str,
    pairs: list[dict[str, str]],
    note: str = "",
    accent: str = "gold",
) -> dict[str, Any]:
    """
    Uniform scaling / simplification flow (e.g., ×5, ×1000, ÷0,6, ×4).
    pairs: [{"label": "CO₂", "from": "0,8 mol", "to": "4 mol"}]
    """
    return {
        "kind": "scale",
        "tag": tag,
        "factor": factor,
        "pairs": pairs,
        "note": note,
        "accent": accent,
    }


def mb_solve(
    tag: str,
    lines: list[Any],
    result: str,
    note: str = "",
    accent: str = "sage",
) -> dict[str, Any]:
    """
    Equation-solving ladder. Each line is either a string or {"eq": "3n + 1 = 10", "hint": "−1"}.
    """
    norm_lines = [
        (ln if isinstance(ln, dict) else {"eq": str(ln), "hint": ""})
        for ln in lines
    ]
    return {
        "kind": "solve",
        "tag": tag,
        "lines": norm_lines,
        "result": result,
        "note": note,
        "accent": accent,
    }


def mb_split(
    tag: str,
    root_label: str,
    root_val: str,
    branches: list[dict[str, str]],
    note: str = "",
) -> dict[str, Any]:
    """
    Whole-to-parts split tree (e.g., 120 g -> %40 C + remaining 72 g -> H & O).
    branches: [{"tag": "%40 Karbon", "calc": "120 × 0,4 = 48 g", "result": "48 ÷ 12 = 4 mol C", "accent": "gold"}]
    """
    return {
        "kind": "split",
        "tag": tag,
        "root_label": root_label,
        "root_val": root_val,
        "branches": branches,
        "note": note,
    }


def mb_checklist(
    tag: str,
    items: list[dict[str, Any]],
    note: str = "",
) -> dict[str, Any]:
    """
    Visual option/statement elimination cards (zero wall-of-text!).
    items: [{"code": "I", "text": "Elementlerin türü", "ok": True, "why": "CH₂O → C, H, O görülür"}]
    """
    return {
        "kind": "checklist",
        "tag": tag,
        "items": items,
        "note": note,
    }


def mb_result(
    formula: str,
    answer: str,
    detail: str = "",
) -> dict[str, Any]:
    """Final emerald answer & formula seal at the end of a MathBoard chain."""
    return {
        "kind": "result",
        "formula": formula,
        "answer": answer,
        "detail": detail,
    }


def math_flow_step(
    title: str,
    nodes: list[dict[str, Any]],
    eyebrow: str = "🧮 ADIM ADIM İŞLEM TAHTASI",
) -> dict[str, Any]:
    """
    Wraps a sequence of MathBoard nodes into a single click-by-click growing diagram card.
    Each node reveals on its own click / Right-Arrow press with animated downward connectors!
    """
    return {
        "kind": "math_flow",
        "eyebrow": eyebrow,
        "title": title,
        "nodes": nodes,
    }


# ---------------------------------------------------------------------------
# 3. Unified Deck Persistence (Book Tests + Remedial Quizzes + Guided Lessons)
# ---------------------------------------------------------------------------

def save_analysis_deck(
    title: str,
    subject: str,
    topic_name: str,
    score_correct: int,
    score_total: int,
    slides: list[dict[str, Any]],
    source_kind: str = "book_test",  # "book_test" | "remedial_quiz" | "guided_lesson"
    quiz_id: str | None = None,
    review_id: str | None = None,
    book_file: str = "",
    book_name: str = "",
    test_name: str = "",
    page_range: str = "",
    start_page: int | None = None,
    end_page: int | None = None,
    topic_id: str | None = None,
    question_outcomes: list[dict[str, Any]] | None = None,
    summary_verdict: str = "",
    deck_id_override: str | None = None,
) -> dict[str, Any]:
    """
    Universal presentation deck saver for Book Tests, Remedial Quizzes, AND Guided Lessons ('Öğretmenle Çöz')!
    Links the saved deck onto the matching test_review, quiz, OR guided_request inside vault/mastery.json
    so Web OS surfaces '🎬 Sunumu Aç' / '🎓 Öğretmenle Çöz' everywhere automatically.
    """
    import mastery_engine as me

    deck_id = deck_id_override or f"deck_{uuid.uuid4().hex[:8]}"

    submit_res = None
    if source_kind == "remedial_quiz" and quiz_id and question_outcomes:
        answers_map = {
            o["question_id"]: (o.get("user_answer") or "")
            for o in question_outcomes
            if o.get("question_id")
        }
        if answers_map:
            submit_res = me.submit_quiz(quiz_id, answers_map)

    deck_payload = {
        "id": deck_id,
        "source_kind": source_kind,
        "quiz_id": quiz_id,
        "review_id": review_id,
        "book_file": book_file,
        "book_name": book_name,
        "test_name": test_name,
        "page_range": page_range,
        "start_page": start_page,
        "end_page": end_page,
        "topic_id": topic_id,
        "title": title,
        "subject": subject,
        "topic_name": topic_name,
        "created_at": now_iso(),
        "score_correct": score_correct,
        "score_total": score_total,
        "summary_verdict": summary_verdict,
        "slides": slides,
        "question_outcomes": question_outcomes or [],
        "reward": submit_res.get("reward") if isinstance(submit_res, dict) else None,
        "closed_gaps": submit_res.get("closed_gaps", []) if isinstance(submit_res, dict) else [],
    }

    with DECK_LOCK:
        _safe_write_json(QUIZ_DECKS_DIR / f"{deck_id}.json", deck_payload)

    # Link deck_id back onto quiz, book test_review, OR guided_requests inside vault/mastery.json!
    with me.MASTERY_LOCK:
        mdata = me.read_mastery()
        dirty = False
        if quiz_id:
            q_ref = next((q for q in mdata.get("quizzes", []) if q["id"] == quiz_id), None)
            if q_ref:
                q_ref["deck_id"] = deck_id
                q_ref["deck_created_at"] = deck_payload["created_at"]
                q_ref["deck_slide_count"] = len(slides)
                q_ref["summary_verdict"] = summary_verdict
                dirty = True
        if review_id:
            r_ref = next((r for r in mdata.get("test_reviews", []) if r["id"] == review_id), None)
            if r_ref:
                r_ref["deck_id"] = deck_id
                r_ref["deck_slide_count"] = len(slides)
                r_ref["score_correct"] = score_correct
                r_ref["score_total"] = score_total
                r_ref["status"] = "analyzed"
                if summary_verdict:
                    r_ref["summary"] = summary_verdict
                dirty = True
        if source_kind == "guided_lesson":
            for req in mdata.get("guided_requests", []):
                same_book = (book_file and req.get("book_file") == book_file) or (
                    book_name and req.get("book_name") == book_name
                )
                same_range = (
                    (page_range and req.get("page_range") == page_range)
                    or (start_page and req.get("start_page") == start_page)
                    or (test_name and req.get("test_name") == test_name)
                )
                if same_book and same_range and req.get("status") != "ready":
                    req["status"] = "ready"
                    req["deck_id"] = deck_id
                    req["fulfilled_at"] = deck_payload["created_at"]
                    dirty = True
        if dirty:
            me.write_mastery(mdata)

    return {
        "ok": True,
        "deck_id": deck_id,
        "deck": deck_payload,
        "submit_result": submit_res,
    }


def save_guided_lesson_deck(
    title: str,
    subject: str,
    topic_name: str,
    book_file: str,
    book_name: str,
    test_name: str,
    page_range: str,
    slides: list[dict[str, Any]],
    question_count: int = 0,
    start_page: int | None = None,
    end_page: int | None = None,
    topic_id: str | None = None,
    summary_verdict: str = "",
    deck_id_override: str | None = None,
) -> dict[str, Any]:
    """Saves an interactive 'Öğretmenle Çöz' (guided_lesson) fullscreen teaching presentation."""
    q_total = question_count or sum(1 for s in slides if s.get("type") == "guided_question")
    return save_analysis_deck(
        title=title,
        subject=subject,
        topic_name=topic_name,
        score_correct=q_total,
        score_total=q_total,
        slides=slides,
        source_kind="guided_lesson",
        book_file=book_file,
        book_name=book_name,
        test_name=test_name,
        page_range=page_range,
        start_page=start_page,
        end_page=end_page,
        topic_id=topic_id,
        summary_verdict=summary_verdict,
        deck_id_override=deck_id_override,
    )


# Backward-compatible alias
def save_quiz_deck(
    quiz_id: str,
    title: str,
    subject: str,
    topic_name: str,
    score_correct: int,
    score_total: int,
    slides: list[dict[str, Any]],
    question_outcomes: list[dict[str, Any]] | None = None,
    summary_verdict: str = "",
) -> dict[str, Any]:
    return save_analysis_deck(
        title=title,
        subject=subject,
        topic_name=topic_name,
        score_correct=score_correct,
        score_total=score_total,
        slides=slides,
        source_kind="remedial_quiz",
        quiz_id=quiz_id,
        question_outcomes=question_outcomes,
        summary_verdict=summary_verdict,
    )


def get_quiz_deck(deck_id: str) -> dict[str, Any] | None:
    safe_name = Path(deck_id).name
    if not safe_name.endswith(".json"):
        safe_name = f"{safe_name}.json"
    p = (QUIZ_DECKS_DIR / safe_name).resolve()
    if not str(p).startswith(str(QUIZ_DECKS_DIR.resolve())) or not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_quiz_decks() -> list[dict[str, Any]]:
    if not QUIZ_DECKS_DIR.exists():
        return []
    out = []
    for p in sorted(QUIZ_DECKS_DIR.glob("deck_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "id": d["id"],
                "source_kind": d.get("source_kind", "book_test" if not d.get("quiz_id") or str(d.get("quiz_id", "")).startswith("orbital_") else "remedial_quiz"),
                "quiz_id": d.get("quiz_id"),
                "review_id": d.get("review_id"),
                "book_file": d.get("book_file", ""),
                "book_name": d.get("book_name", ""),
                "test_name": d.get("test_name", ""),
                "page_range": d.get("page_range", ""),
                "start_page": d.get("start_page"),
                "end_page": d.get("end_page"),
                "topic_id": d.get("topic_id"),
                "title": d.get("title"),
                "subject": d.get("subject"),
                "topic_name": d.get("topic_name"),
                "created_at": d.get("created_at"),
                "score_correct": d.get("score_correct"),
                "score_total": d.get("score_total"),
                "slide_count": len(d.get("slides") or []),
                "summary_verdict": d.get("summary_verdict", ""),
            })
        except Exception:
            continue
    return out


def request_guided_lesson(
    book_file: str,
    book_name: str,
    test_name: str,
    page_range: str = "",
    start_page: int | None = None,
    end_page: int | None = None,
    topic_id: str | None = None,
    subject: str = "",
    unit: str = "",
) -> dict[str, Any]:
    """Records a user request from Web OS for a '🎓 Öğretmenle Çöz' interactive lesson deck."""
    import mastery_engine as me

    with me.MASTERY_LOCK:
        data = me.read_mastery()
        reqs = data.setdefault("guided_requests", [])
        existing = next(
            (
                r for r in reqs
                if r.get("book_file") == book_file
                and (r.get("page_range") == page_range or r.get("test_name") == test_name)
                and r.get("status") == "pending"
            ),
            None,
        )
        if existing:
            req_obj = existing
            already = True
        else:
            req_obj = {
                "id": f"greq_{uuid.uuid4().hex[:6]}",
                "book_file": book_file,
                "book_name": book_name,
                "subject": subject,
                "unit": unit,
                "test_name": test_name,
                "page_range": page_range,
                "start_page": start_page,
                "end_page": end_page,
                "topic_id": topic_id,
                "requested_at": now_iso(),
                "status": "pending",
            }
            reqs.insert(0, req_obj)
            me.write_mastery(data)
            already = False

    return {
        "ok": True,
        "already_requested": already,
        "request": req_obj,
        "message": (
            f"'{test_name}' zaten Öğretmenle Çöz sırasında — koçuna söylemen yeterli!"
            if already
            else f"'{test_name}' ({page_range}) için Öğretmenle Çöz talebi kaydedildi! Koçuna '{test_name} öğretici slayt ekle' demen yeterli."
        ),
    }


def _norm_key(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower()).replace("–", "-").replace("—", "-")


def get_books_toc_with_decks() -> list[dict[str, Any]]:
    """
    Returns all indexed YKS soru bankası books & tests from vault/books_toc_map.json
    enriched with live `guided_deck_id`, `analysis_deck_id`, and `guided_requested` flags!
    """
    import mastery_engine as me

    if not TOC_MAP_JSON.exists():
        return []
    try:
        toc_raw = json.loads(TOC_MAP_JSON.read_text(encoding="utf-8"))
    except Exception:
        return []

    decks = list_quiz_decks()
    mdata = me.read_mastery()
    g_reqs = mdata.get("guided_requests", [])

    books_out: list[dict[str, Any]] = []
    for book_file, info in toc_raw.items():
        # Skip generated remedial quiz PDFs from the main book test catalog
        if book_file.startswith("QUIZ_") or book_file.startswith("Telafi_Quiz_") or info.get("is_remedial_quiz"):
            continue
        book_name = info.get("book_name", book_file)
        bn_norm = _norm_key(book_name)
        entries_out = []
        guided_count = 0
        for e in info.get("entries", []):
            pr_norm = _norm_key(e.get("page_range", ""))
            tn_norm = _norm_key(e.get("test", ""))
            sp = e.get("page")

            guided_deck_id = None
            analysis_deck_id = None
            for d in decks:
                d_match_book = (
                    (d.get("book_file") and d["book_file"] == book_file)
                    or (_norm_key(d.get("book_name", "")) and (_norm_key(d["book_name"]) in bn_norm or bn_norm in _norm_key(d["book_name"])))
                )
                if not d_match_book:
                    continue
                d_match_test = (
                    (pr_norm and _norm_key(d.get("page_range", "")) == pr_norm)
                    or (sp is not None and d.get("start_page") == sp)
                    or (tn_norm and d.get("test_name") and _norm_key(d["test_name"]) == tn_norm)
                )
                if not d_match_test:
                    continue
                if d.get("source_kind") == "guided_lesson" and not guided_deck_id:
                    guided_deck_id = d["id"]
                elif d.get("source_kind") == "book_test" and not analysis_deck_id:
                    analysis_deck_id = d["id"]

            if guided_deck_id:
                guided_count += 1

            is_requested = any(
                r.get("status") == "pending"
                and r.get("book_file") == book_file
                and (_norm_key(r.get("page_range", "")) == pr_norm or _norm_key(r.get("test_name", "")) == tn_norm)
                for r in g_reqs
            )

            entries_out.append({
                "page": e.get("page"),
                "end_page": e.get("end_page"),
                "page_range": e.get("page_range", ""),
                "unit": e.get("unit", ""),
                "test": e.get("test", ""),
                "topic_id": e.get("topic_id"),
                "guided_deck_id": guided_deck_id,
                "analysis_deck_id": analysis_deck_id,
                "guided_requested": is_requested,
            })

        books_out.append({
            "book_file": book_file,
            "book_name": book_name,
            "subject": info.get("subject", "Genel"),
            "total_pages": info.get("total_pages", 0),
            "entry_count": len(entries_out),
            "guided_count": guided_count,
            "entries": entries_out,
        })

    return books_out


def request_second_round(quiz_id: str | None = None, topic_id: str | None = None) -> dict[str, Any]:
    """Marks that the student clicked 'Kalan Eksiklerden Quiz PDF İste' on a deck closing slide."""
    import mastery_engine as me

    with me.MASTERY_LOCK:
        data = me.read_mastery()
        data.setdefault("quiz_requests", []).insert(0, {
            "id": f"req_{uuid.uuid4().hex[:6]}",
            "quiz_id": quiz_id,
            "topic_id": topic_id,
            "requested_at": now_iso(),
            "status": "pending",
        })
        if quiz_id:
            q = next((x for x in data.get("quizzes", []) if x["id"] == quiz_id), None)
            if q:
                q["second_round_requested"] = True
                q["second_round_requested_at"] = now_iso()
        me.write_mastery(data)

    return {
        "ok": True,
        "quiz_id": quiz_id,
        "topic_id": topic_id,
        "message": "Telafi quiz talebin kaydedildi — koçuna 'quiz yolla' dediğinde kalan eksiklerinden PDF üretip tablete atacak!",
    }


def get_answer_key(
    book_file: str,
    pdf_page: int | None = None,
    unit_num: int | None = None,
    test_num: int | None = None,
    kind: str = "TEST",
) -> dict[str, Any]:
    """Return structured answer key from vault/answer_keys.json or scanned page-strip metadata."""
    if not ANSWER_KEYS_JSON.exists():
        return {"found": False, "error": "vault/answer_keys.json missing"}
    data = json.loads(ANSWER_KEYS_JSON.read_text(encoding="utf-8"))
    books = data.get("books", {})
    book = books.get(book_file)
    if book:
        if pdf_page is not None:
            by_page = book.get("by_pdf_page", {})
            hit = by_page.get(str(pdf_page))
            if hit:
                return {"found": True, "mode": "json", "book_file": book_file, **hit}
            for entry in by_page.values():
                sp = int(entry.get("pdf_page") or 0)
                ep = int(entry.get("pdf_end_page") or sp)
                if sp and sp <= pdf_page <= ep:
                    return {"found": True, "mode": "json", "book_file": book_file, **entry}
        if unit_num is not None and test_num is not None:
            k_up = (kind or "TEST").upper()
            for t in book.get("tests", []):
                if int(t.get("unit_num") or -1) == int(unit_num) and int(t.get("test_num") or -1) == int(test_num):
                    if str(t.get("kind", "TEST")).upper() == k_up:
                        return {"found": True, "mode": "json", "book_file": book_file, **t}
        return {
            "found": False,
            "mode": "json",
            "book_file": book_file,
            "total_tests": book.get("total_tests"),
            "error": "No matching test for given page/unit/test_num",
        }

    strip_meta = data.get("page_strip_books", {}).get(book_file)
    if strip_meta:
        return {
            "found": True,
            "mode": "page_strip",
            "book_file": book_file,
            "pdf_page": pdf_page,
            **strip_meta,
        }
    return {"found": False, "book_file": book_file, "error": "Book not registered in answer_keys.json"}


def crop_answer_key_strip(
    book_file: str,
    pdf_page: int,
    out_path: str | Path | None = None,
    bottom_ratio: float = 0.12,
) -> str:
    """Render a high-res crop of the bottom answer-key strip from a clean PDF page."""
    pdf_path = CLEAN_BACKUP_DIR / book_file
    if not pdf_path.exists():
        pdf_path = BOOKS_DIR / book_file
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {book_file}")
    doc = fitz.open(pdf_path)
    try:
        page = doc[max(0, min(pdf_page - 1, len(doc) - 1))]
        rect = page.rect
        clip = fitz.Rect(rect.x0, rect.y1 * (1.0 - bottom_ratio), rect.x1, rect.y1)
        pix = page.get_pixmap(matrix=fitz.Matrix(3.0, 3.0), clip=clip)
        if out_path is None:
            QUIZ_CROPS_DIR.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(book_file).stem)[:40]
            out_path = QUIZ_CROPS_DIR / f"ak_{stem}_p{pdf_page}.png"
        else:
            out_path = Path(out_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_path))
        return str(out_path)
    finally:
        doc.close()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import argparse

    parser = argparse.ArgumentParser(description="NEURO-YKS Universal Test Analysis & Guided Lesson Core")
    sub = parser.add_subparsers(dest="cmd")
    c = sub.add_parser("crop-quiz")
    c.add_argument("quiz_id")
    s = sub.add_parser("segment-book")
    s.add_argument("snapshot_png")
    s.add_argument("--prefix", default="seg")
    p = sub.add_parser("prepare-lesson")
    p.add_argument("book_file")
    p.add_argument("start_page", type=int)
    p.add_argument("end_page", type=int)
    p.add_argument("--prefix", default="gl")
    ak_p = sub.add_parser("answer-key")
    ak_p.add_argument("book_file")
    ak_p.add_argument("--page", type=int, default=None)
    ak_p.add_argument("--unit", type=int, default=None)
    ak_p.add_argument("--test", type=int, default=None)
    ak_p.add_argument("--kind", default="TEST")
    sub.add_parser("toc")
    sub.add_parser("list")
    args = parser.parse_args()

    if args.cmd == "crop-quiz":
        print(json.dumps(crop_quiz_questions(args.quiz_id), ensure_ascii=False, indent=2))
    elif args.cmd == "segment-book":
        print(json.dumps(auto_segment_2col_snapshot(args.snapshot_png, args.prefix), ensure_ascii=False, indent=2))
    elif args.cmd == "prepare-lesson":
        print(json.dumps(prepare_clean_book_test(args.book_file, args.start_page, args.end_page, args.prefix), ensure_ascii=False, indent=2))
    elif args.cmd == "answer-key":
        print(json.dumps(get_answer_key(args.book_file, args.page, args.unit, args.test, args.kind), ensure_ascii=False, indent=2))
    elif args.cmd == "toc":
        print(json.dumps(get_books_toc_with_decks(), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(list_quiz_decks(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
