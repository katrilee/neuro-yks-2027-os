#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Real-Time PDF & Samsung Notes (.sdocx) Auto-Tracker (PDF Radar)
Detects:
  1) Book identity & YKS subject (Orbital, 345, 3D, Orijinal, Biyotik, Hız ve Renk, etc.)
  2) Exact last-drawn / annotated page (Layer 1: PDF Ink/Markup Annots + timestamps;
     Layer 2: Per-page content/drawing diff vs baseline for flattened/Samsung Notes PDFs;
     Layer 3: Native Samsung Notes .sdocx ZIP + embedded PDF + stroke blob inspection)
  3) TOC (İçindekiler) + Active Page Header -> Subject / Topic / Test Name + Curriculum Match
  4) Crisp PNG preview of the exact last-drawn page for Web OS & AI Coach multimodal review
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT_DIR / "books_sync"
VAULT_DIR = ROOT_DIR / "vault"
PREVIEWS_DIR = VAULT_DIR / "radar_previews"
RADAR_JSON = VAULT_DIR / "books_radar.json"
BASELINES_JSON = VAULT_DIR / "books_baselines.json"
TOC_MAP_JSON = VAULT_DIR / "books_toc_map.json"
CURRICULUM_JSON = VAULT_DIR / "curriculum.json"

SCAN_LOCK = threading.RLock()

# Meaningful handwriting / study annotation types in PDF (excludes links=1, widgets=19)
INK_AND_MARKUP_TYPES = {
    0,   # Text / Sticky Note
    2,   # FreeText
    3,   # Line
    4,   # Square
    5,   # Circle
    6,   # Polygon
    7,   # PolyLine
    8,   # Highlight
    9,   # Underline
    10,  # Squiggly
    11,  # StrikeOut
    15,  # Ink (S-Pen / Freehand handwriting!)
}

TURKISH_MAP = str.maketrans({
    "İ": "i", "I": "i", "ı": "i",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u",
    "Ş": "s", "ş": "s",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
})

KNOWN_BOOK_RULES = [
    (["orbital", "ayt", "kimya"], "2025 Orbital AYT Kimya", "AYT Kimya"),
    (["orbital", "tyt", "kimya"], "Orbital TYT Kimya", "TYT Kimya"),
    (["345", "ayt", "biyoloji"], "345 AYT Biyoloji", "AYT Biyoloji"),
    (["345", "ayt", "fizik"], "345 AYT Fizik", "AYT Fizik"),
    (["3d", "ayt", "fizik"], "3D AYT Fizik", "AYT Fizik"),
    (["orijinal", "ayt", "mat"], "Orijinal AYT Matematik", "AYT Matematik"),
    (["biyotik", "tyt", "biyo"], "Biyotik TYT Biyoloji", "TYT Biyoloji"),
    (["hiz", "renk", "dil"], "Hız ve Renk TYT Dil Bilgisi", "TYT Dil Bilgisi"),
    (["dil", "bilgi"], "TYT Dil Bilgisi Soru Bankası", "TYT Dil Bilgisi"),
]

TEST_PATTERNS = [
    re.compile(r"(?:KAZANIM\s+TEST[İI]|ÖSYM\s+TADINDA|ÜNİTE\s+TEST[İI]|KARMA\s+TEST|ORİJİNAL\s+SORULAR|TARAMA\s+TEST[İI]|TEST)\s*[-–:.]?\s*0*(\d+)", re.IGNORECASE),
    re.compile(r"(\d+)\s*\.\s*TEST\b", re.IGNORECASE),
]

TOC_LINE_PATTERN = re.compile(
    r"^([A-Za-zÇĞİÖŞÜçğıöşü0-9\s\-–:/(),.&']+?)\s*(?:\.{2,}|\s{3,})\s*(\d{1,3})\s*$"
)


def norm_tr(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").translate(TURKISH_MAP).lower()).strip()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def file_book_id(path: Path) -> str:
    return hashlib.sha1(path.name.encode("utf-8")).hexdigest()[:10]


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _parse_pdf_date(raw: str | None) -> str | None:
    if not raw:
        return None
    m = re.search(r"D:(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", raw)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}:{m.group(5)}:{m.group(6)}"
    return None


def classify_book(filename: str, cover_text: str) -> tuple[str, str]:
    blob = norm_tr(f"{filename} {cover_text[:1200]}")
    for keywords, book_label, subject in KNOWN_BOOK_RULES:
        if all(k in blob for k in keywords):
            return book_label, subject

    # Fallback subject detection
    is_tyt = "tyt" in blob
    is_ayt = "ayt" in blob or not is_tyt
    if "kimya" in blob or "organik" in blob or "hidrokarbon" in blob:
        subj = "TYT Kimya" if is_tyt and not ("ayt" in blob) else "AYT Kimya"
    elif "biyo" in blob or "sinir sistemi" in blob or "fotosentez" in blob:
        subj = "TYT Biyoloji" if is_tyt and not ("ayt" in blob) else "AYT Biyoloji"
    elif "fizik" in blob or "harmonik" in blob or "cembersel" in blob:
        subj = "TYT Fizik" if is_tyt and not ("ayt" in blob) else "AYT Fizik"
    elif "dil bilgi" in blob or "yazim" in blob or "noktalama" in blob:
        subj = "TYT Dil Bilgisi"
    elif "mat" in blob or "trigonometri" in blob or "turev" in blob or "integral" in blob:
        subj = "TYT Matematik" if is_tyt and not ("ayt" in blob) else "AYT Matematik"
    elif "turkce" in blob or "paragraf" in blob:
        subj = "TYT Türkçe"
    else:
        subj = "AYT Kimya" if is_ayt else "TYT Genel"

    clean_title = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return clean_title, subj


def extract_toc(doc: fitz.Document) -> tuple[list[dict[str, Any]], int]:
    """
    Returns (toc_entries, page_offset).
    1) Uses embedded PDF outline if available.
    2) Otherwise scans pages 1..18 for Turkish 'İÇİNDEKİLER' patterns.
    """
    raw_toc = doc.get_toc(simple=True) or []
    if raw_toc:
        entries = [
            {"title": str(title).strip(), "page": int(page), "level": int(lvl)}
            for lvl, title, page in raw_toc
            if title and int(page) >= 1
        ]
        if entries:
            return entries, 0

    # Fallback: Scan first 18 pages for TOC text
    entries: list[dict[str, Any]] = []
    scan_limit = min(18, len(doc))
    toc_started = False
    for idx in range(scan_limit):
        txt = doc[idx].get_text("text") or ""
        ntxt = norm_tr(txt)
        if "icindekiler" in ntxt or "bolumler" in ntxt or "uniteler" in ntxt:
            toc_started = True
        if not toc_started and idx > 6:
            continue
        for line in txt.splitlines():
            clean = re.sub(r"\s+", " ", line).strip()
            if len(clean) < 5 or len(clean) > 110:
                continue
            m = TOC_LINE_PATTERN.match(clean)
            if m:
                title = m.group(1).strip(" .:-–")
                pg = int(m.group(2))
                if len(title) >= 3 and 1 <= pg <= len(doc) + 20:
                    entries.append({"title": title, "page": pg, "level": 1})

    # Estimate printed-page vs PDF-page offset by inspecting bottom numbers on sample pages
    offset = 0
    if entries:
        samples = []
        for pdf_idx in range(min(6, len(doc)), min(32, len(doc))):
            page = doc[pdf_idx]
            h = page.rect.height
            # Look at bottom 12% and top 10% for standalone integer printed page number
            for bx0, by0, bx1, by1, btxt, *_ in page.get_text("blocks"):
                if by0 > h * 0.85 or by1 < h * 0.12:
                    s = btxt.strip()
                    if re.fullmatch(r"\d{1,3}", s):
                        printed = int(s)
                        diff = (pdf_idx + 1) - printed
                        if -5 <= diff <= 25:
                            samples.append(diff)
                            break
        if samples:
            offset = max(set(samples), key=samples.count)

    return entries, offset


def extract_page_header_and_test(doc: fitz.Document, page_1based: int) -> dict[str, Any]:
    """Extracts top/bottom headings, test number, and text richness from the active page."""
    idx = max(0, min(len(doc) - 1, page_1based - 1))
    page = doc[idx]
    h = page.rect.height
    full_text = page.get_text("text") or ""
    is_scanned = len(full_text.strip()) < 25

    header_lines: list[str] = []
    for bx0, by0, bx1, by1, btxt, *_ in page.get_text("blocks"):
        if by0 < h * 0.24 or by0 > h * 0.88:
            for ln in btxt.splitlines():
                c = re.sub(r"\s+", " ", ln).strip()
                if 2 <= len(c) <= 95:
                    header_lines.append(c)

    header_blob = " | ".join(header_lines[:8])
    test_label = None
    for pat in TEST_PATTERNS:
        m = pat.search(header_blob) or pat.search(full_text[:700])
        if m:
            test_label = m.group(0).strip()
            break

    # If active page didn't show test header (e.g. second page of a 2-page test), peek previous page
    if not test_label and idx > 0:
        prev_txt = doc[idx - 1].get_text("text") or ""
        for pat in TEST_PATTERNS:
            m = pat.search(prev_txt[:700])
            if m:
                test_label = m.group(0).strip()
                break

    return {
        "header_lines": header_lines[:6],
        "header_text": header_blob,
        "test_label": test_label,
        "scanned_pdf": is_scanned,
        "text_snippet": re.sub(r"\s+", " ", full_text[:280]).strip(),
    }


def match_toc_entry(toc: list[dict[str, Any]], offset: int, pdf_page_1based: int) -> str | None:
    if not toc:
        return None
    printed_est = pdf_page_1based - offset
    best = None
    for item in toc:
        if item["page"] <= printed_est:
            best = item["title"]
        else:
            break
    return best


def match_curriculum_topic(
    subject: str,
    toc_title: str | None,
    header_text: str,
    text_snippet: str,
) -> dict[str, Any] | None:
    cur = _load_json(CURRICULUM_JSON, {"subjects": []})
    search_blob = norm_tr(f"{toc_title or ''} {header_text} {text_snippet}")
    if not search_blob:
        return None

    best_match = None
    best_score = 0.0
    for subj in cur.get("subjects", []):
        subj_boost = 1.5 if norm_tr(subj["name"]) == norm_tr(subject) or norm_tr(subject) in norm_tr(subj["name"]) else 0.7
        for topic in subj.get("topics", []):
            t_norm = norm_tr(topic["name"])
            tokens = [w for w in re.split(r"[^a-z0-9]+", t_norm) if len(w) >= 4]
            if not tokens:
                continue
            hits = sum(1 for w in tokens if w in search_blob)
            if hits == 0:
                continue
            score = (hits / len(tokens)) * subj_boost + (0.25 if hits >= 2 else 0)
            if score > best_score:
                best_score = score
                best_match = {
                    "subject": subj["name"],
                    "topic_id": topic["id"],
                    "topic_name": topic["name"],
                    "confidence": round(min(1.0, score), 2),
                }
    return best_match if best_score >= 0.35 else None


def _page_signature(page: fitz.Page) -> dict[str, Any]:
    drawings = len(page.get_drawings())
    images = len(page.get_images(full=False))
    raw_xrefs = ",".join(str(x) for x in page.get_contents())
    content_bytes = b""
    try:
        content_bytes = page.read_contents()
    except Exception:
        pass
    h = hashlib.sha1(content_bytes).hexdigest()[:10]
    return {"d": drawings, "i": images, "x": raw_xrefs, "h": h}


def render_page_preview(doc: fitz.Document, page_1based: int, out_name: str) -> str | None:
    try:
        PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
        idx = max(0, min(len(doc) - 1, page_1based - 1))
        pix = doc[idx].get_pixmap(dpi=130)
        out_path = PREVIEWS_DIR / out_name
        pix.save(str(out_path))
        return out_name
    except Exception:
        return None


def analyze_pdf_doc(
    doc: fitz.Document,
    file_path: Path,
    baselines: dict[str, Any],
    source_format: str = "pdf",
    sdocx_drawn_pages: list[int] | None = None,
) -> dict[str, Any]:
    bid = file_book_id(file_path)
    total_pages = len(doc)

    # Cover text for book identification
    cover_chunks = []
    for i in range(min(4, total_pages)):
        cover_chunks.append(doc[i].get_text("text") or "")
    book_name, subject = classify_book(file_path.name, "\n".join(cover_chunks))

    # Extract TOC once
    toc_entries, page_offset = extract_toc(doc)

    # Layer 1: Native PDF Ink & Markup Annotations + Samsung Notes FXX XObjects
    annotated_pages: list[dict[str, Any]] = []
    samsung_fxx_pages: list[int] = []
    # Layer 2: Flattened content diff against baseline
    book_base = baselines.get(bid)
    is_first_index = book_base is None
    new_sigs: dict[str, Any] = {}
    diff_pages: list[int] = []

    for idx in range(total_pages):
        page = doc[idx]
        pnum = idx + 1

        try:
            if any(str(x[1]).startswith("FXX") for x in page.get_xobjects()):
                samsung_fxx_pages.append(pnum)
        except Exception:
            pass

        ink_count = 0
        other_annot_count = 0
        latest_ts = None
        for annot in page.annots() or []:
            atype = annot.type[0] if annot.type else -1
            if atype in INK_AND_MARKUP_TYPES:
                if atype == 15:
                    ink_count += 1
                else:
                    other_annot_count += 1
                info = annot.info or {}
                ts = _parse_pdf_date(info.get("modDate")) or _parse_pdf_date(info.get("creationDate"))
                if ts and (latest_ts is None or ts > latest_ts):
                    latest_ts = ts

        if ink_count > 0 or other_annot_count > 0:
            annotated_pages.append({
                "page": pnum,
                "ink_count": ink_count,
                "markup_count": other_annot_count,
                "latest_ts": latest_ts,
            })

    # Fast-path optimization: Only run heavy per-page content_diff when capturing initial baseline
    # OR when no native PDF Ink annotations exist (e.g. flattened Samsung Notes PDFs).
    if is_first_index or not annotated_pages:
        for idx in range(total_pages):
            pnum = idx + 1
            sig = _page_signature(doc[idx])
            new_sigs[str(pnum)] = sig
            if not is_first_index:
                old_sig = book_base.get("pages", {}).get(str(pnum))
                if old_sig and (sig["h"] != old_sig["h"] or sig["d"] != old_sig["d"] or sig["i"] != old_sig["i"]):
                    diff_pages.append(pnum)

    if is_first_index:
        baselines[bid] = {
            "filename": file_path.name,
            "captured_at": now_iso(),
            "pages": new_sigs,
        }

    # Combine detection signals to pinpoint EXACT last-drawn page!
    detection_method = "none"
    last_drawn_page: int | None = None
    drawn_page_numbers: list[int] = []

    if annotated_pages:
        drawn_page_numbers = [p["page"] for p in annotated_pages]
        # Prefer the page with the newest annotation timestamp; fallback to highest page
        timestamped = [p for p in annotated_pages if p["latest_ts"]]
        if timestamped:
            best = max(timestamped, key=lambda x: (x["latest_ts"], x["page"]))
            last_drawn_page = best["page"]
            detection_method = "pdf_ink_timestamp"
        else:
            last_drawn_page = max(drawn_page_numbers)
            detection_method = "pdf_ink_highest"

    if samsung_fxx_pages:
        drawn_page_numbers = sorted(set(drawn_page_numbers) | set(samsung_fxx_pages))
        if last_drawn_page is None:
            last_drawn_page = max(samsung_fxx_pages)
            detection_method = "samsung_notes_fxx"

    if diff_pages:
        drawn_page_numbers = sorted(set(drawn_page_numbers) | set(diff_pages))
        if last_drawn_page is None:
            last_drawn_page = max(diff_pages)
            detection_method = "content_diff"

    if sdocx_drawn_pages:
        drawn_page_numbers = sorted(set(drawn_page_numbers) | set(sdocx_drawn_pages))
        if last_drawn_page is None:
            last_drawn_page = max(sdocx_drawn_pages)
            detection_method = "sdocx_strokes"

    # Active page inspection (or page 1 preview if untouched)
    inspect_page = last_drawn_page or 1
    page_info = extract_page_header_and_test(doc, inspect_page)

    # Priority 0: Exact pre-mapped TOC from vault/books_toc_map.json (matches filename OR classified book_name for .sdocx exports!)
    toc_map_all = _load_json(TOC_MAP_JSON, {})
    mapped_book = toc_map_all.get(file_path.name)
    if not mapped_book:
        for _k, _v in toc_map_all.items():
            if norm_tr(_v.get("book_name", "")) == norm_tr(book_name):
                mapped_book = _v
                break
    mapped_entry = None
    if mapped_book:
        book_name = mapped_book.get("book_name", book_name)
        subject = mapped_book.get("subject", subject)
        entries_m = mapped_book.get("entries", [])
        if entries_m:
            toc_entries = [{"title": f"{e['unit']} — {e['test']}", "page": e["page"], "level": 1} for e in entries_m]
            page_offset = int(mapped_book.get("page_offset", 0))
            if last_drawn_page:
                printed_est = last_drawn_page - page_offset
                for e in entries_m:
                    if e["page"] <= printed_est:
                        mapped_entry = e
                    else:
                        break

    toc_title = (mapped_entry["unit"] if mapped_entry else None) or match_toc_entry(toc_entries, page_offset, inspect_page)
    cur_match = None
    if mapped_entry and mapped_entry.get("topic_id"):
        cur = _load_json(CURRICULUM_JSON, {"subjects": []})
        for subj_obj in cur.get("subjects", []):
            for t_obj in subj_obj.get("topics", []):
                if t_obj["id"] == mapped_entry["topic_id"]:
                    cur_match = {
                        "subject": subj_obj["name"],
                        "topic_id": t_obj["id"],
                        "topic_name": t_obj["name"],
                        "confidence": 1.0,
                    }
                    break
            if cur_match:
                break
    if not cur_match:
        cur_match = match_curriculum_topic(
            subject,
            toc_title,
            page_info["header_text"],
            page_info["text_snippet"],
        )

    # Render PNG preview of last drawn page
    preview_file = render_page_preview(doc, inspect_page, f"{bid}_last.png")

    # Compose clean detected topic & test display
    if not last_drawn_page:
        detected_topic = "Henüz çizim yok — ilk sayfayı çözünce otomatik eşleşir"
        detected_test = f"İçindekiler Hazır ({len(toc_entries)} bölüm/test)" if toc_entries else "Hazır"
    else:
        detected_topic = (
            (mapped_entry["unit"] if mapped_entry else None)
            or (cur_match["topic_name"] if cur_match else None)
            or toc_title
            or (page_info["header_lines"][0] if page_info["header_lines"] else "Konu başlığı bekleniyor")
        )
        detected_test = (
            (f"{mapped_entry['test']} ({mapped_entry['page_range']})" if mapped_entry and mapped_entry.get("page_range") else (mapped_entry["test"] if mapped_entry else None))
            or page_info["test_label"]
            or f"Sayfa {inspect_page}"
        )

    stat = file_path.stat()
    completion_pct = round((len(drawn_page_numbers) / max(1, total_pages)) * 100, 1)

    return {
        "book_id": bid,
        "filename": file_path.name,
        "format": source_format,
        "file_size_mb": round(stat.st_size / (1024 * 1024), 2),
        "file_mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "book_name": book_name,
        "subject": cur_match["subject"] if cur_match else subject,
        "total_pages": total_pages,
        "drawn_pages_count": len(drawn_page_numbers),
        "drawn_pages_sample": drawn_page_numbers[-12:],
        "last_drawn_page": last_drawn_page,
        "completion_pct": completion_pct,
        "detection_method": detection_method,
        "toc_count": len(toc_entries),
        "toc_match": toc_title,
        "detected_topic": detected_topic,
        "detected_test": detected_test,
        "curriculum_match": cur_match,
        "page_header_lines": page_info["header_lines"],
        "scanned_pdf": page_info["scanned_pdf"],
        "preview_image": preview_file,
        "scanned_at": now_iso(),
    }


def _parse_xnote_rgba(rgba_val: Any) -> tuple[int, int, int]:
    """Converts XNotes rgba field (list [r,g,b,a], dict, or hex/int) into an RGB tuple."""
    if isinstance(rgba_val, list) and len(rgba_val) >= 3:
        vals = [int(round(v * 255)) if isinstance(v, float) and v <= 1.0 else int(v) for v in rgba_val[:3]]
        return (max(0, min(255, vals[0])), max(0, min(255, vals[1])), max(0, min(255, vals[2])))
    if isinstance(rgba_val, dict):
        r = rgba_val.get("r", 30)
        g = rgba_val.get("g", 90)
        b = rgba_val.get("b", 220)
        vals = [int(round(v * 255)) if isinstance(v, float) and v <= 1.0 else int(v) for v in (r, g, b)]
        return (max(0, min(255, vals[0])), max(0, min(255, vals[1])), max(0, min(255, vals[2])))
    if isinstance(rgba_val, str) and rgba_val.startswith("#") and len(rgba_val) >= 7:
        try:
            return (int(rgba_val[1:3], 16), int(rgba_val[3:5], 16), int(rgba_val[5:7], 16))
        except Exception:
            pass
    return (30, 90, 220)


def _render_xnote_page_preview(
    pdf_bytes: bytes | None,
    page_obj: dict[str, Any],
    out_name: str,
) -> str | None:
    """Renders the PDF page (or blank canvas) and overlays XNotes vector strokes onto a crisp PNG."""
    try:
        PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
        pdf_page_0 = page_obj.get("pdf_page")
        if pdf_bytes and pdf_page_0 is not None:
            with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
                idx = max(0, min(len(doc) - 1, int(pdf_page_0)))
                pix = doc[idx].get_pixmap(dpi=130)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        else:
            img = Image.new("RGB", (760, 1020), (255, 255, 255))

        pw = float(page_obj.get("width") or img.width)
        ph = float(page_obj.get("height") or img.height)
        sx = img.width / max(1.0, pw)
        sy = img.height / max(1.0, ph)

        draw = ImageDraw.Draw(img)
        for item in page_obj.get("items") or []:
            if item.get("kind") != "stroke":
                continue
            samples = item.get("samples") or []
            if len(samples) < 2:
                continue
            cfg = item.get("config") or {}
            rgb = _parse_xnote_rgba(cfg.get("rgba"))
            base_w = float(cfg.get("base_width") or 2.5)
            width_px = max(1, min(10, int(round(base_w * sx))))
            pts = []
            for sm in samples:
                if isinstance(sm, (list, tuple)) and len(sm) >= 2:
                    pts.append((float(sm[0]) * sx, float(sm[1]) * sy))
                elif isinstance(sm, dict) and "x" in sm and "y" in sm:
                    pts.append((float(sm["x"]) * sx, float(sm["y"]) * sy))
            if len(pts) >= 2:
                draw.line(pts, fill=rgb, width=width_px, joint="curve")

        out_path = PREVIEWS_DIR / out_name
        img.save(str(out_path), format="PNG")
        return out_name
    except Exception:
        return None


def extract_xnote_manifest_from_tail(tail_bytes: bytes) -> dict[str, Any] | None:
    """
    Extracts XNotes' manifest.json directly from the last ~512KB-2MB ZipTail bytes
    of an .xnote or hybrid XNotes .pdf file — works even with ZIP data descriptors (comp_sz=0)!
    """
    marker = b"PK\x03\x04"
    pos = 0
    last_manifest = None
    while True:
        idx = tail_bytes.find(marker, pos)
        if idx == -1:
            break
        if idx + 30 <= len(tail_bytes):
            method = int.from_bytes(tail_bytes[idx + 8 : idx + 10], "little")
            comp_sz = int.from_bytes(tail_bytes[idx + 18 : idx + 22], "little")
            nlen = int.from_bytes(tail_bytes[idx + 26 : idx + 28], "little")
            elen = int.from_bytes(tail_bytes[idx + 28 : idx + 30], "little")
            name = tail_bytes[idx + 30 : idx + 30 + nlen].decode("utf-8", errors="replace")
            if name == "manifest.json":
                dstart = idx + 30 + nlen + elen
                raw_chunk = tail_bytes[dstart : dstart + comp_sz] if comp_sz > 0 else tail_bytes[dstart:]
                try:
                    dec = raw_chunk if method == 0 else zlib.decompress(raw_chunk, -15)
                    last_manifest = json.loads(dec.decode("utf-8"))
                except Exception:
                    pass
        pos = idx + 4
    return last_manifest


def analyze_xnote_manifest(
    manifest: dict[str, Any],
    file_path: Path,
    baselines: dict[str, Any],
    pdf_bytes: bytes | None = None,
    pdf_file_path: Path | None = None,
    source_format: str = "xnote-live",
    override_mtime: str | None = None,
    override_size_mb: float | None = None,
) -> dict[str, Any]:
    """Analyzes an XNotes manifest.json against local PC source PDF + TOC map + stroke overlay."""
    bid = file_book_id(file_path)
    pages = manifest.get("pages") or []
    total_pages = len(pages)

    cover_text = ""
    toc_entries: list[dict[str, Any]] = []
    page_offset = 0
    pdf_total_pages = total_pages

    def _open_pdf() -> fitz.Document | None:
        if pdf_bytes:
            return fitz.open(stream=pdf_bytes, filetype="pdf")
        if pdf_file_path and pdf_file_path.exists():
            return fitz.open(str(pdf_file_path))
        return None

    doc = _open_pdf()
    if doc is not None:
        try:
            pdf_total_pages = len(doc)
            cover_text = "\n".join((doc[i].get_text("text") or "") for i in range(min(4, len(doc))))
            toc_entries, page_offset = extract_toc(doc)
        finally:
            doc.close()

    book_name, subject = classify_book(file_path.name, cover_text)

    book_base = baselines.get(bid) or {}
    prev_counts: dict[str, int] = book_base.get("xnote_item_counts", {})
    cur_counts: dict[str, int] = {}
    drawn_pages_1based: list[int] = []
    newly_changed_pages: list[int] = []
    page_by_1based: dict[int, dict[str, Any]] = {}

    for idx, pg in enumerate(pages):
        items = pg.get("items") or []
        cnt = len(items)
        pnum = (int(pg["pdf_page"]) + 1) if pg.get("pdf_page") is not None else (idx + 1)
        page_by_1based[pnum] = pg
        cur_counts[str(pnum)] = cnt
        if cnt > 0:
            drawn_pages_1based.append(pnum)
        if prev_counts and cnt > int(prev_counts.get(str(pnum), 0)):
            newly_changed_pages.append(pnum)

    drawn_pages_1based = sorted(set(drawn_pages_1based))

    last_drawn_page: int | None = None
    detection_method = "xnote_ziptail"
    if newly_changed_pages:
        last_drawn_page = max(newly_changed_pages)
        detection_method = "xnote_live_delta"
    elif drawn_pages_1based:
        prev_last = book_base.get("last_drawn_page")
        last_drawn_page = prev_last if (prev_last in drawn_pages_1based) else max(drawn_pages_1based)

    baselines[bid] = {
        "filename": file_path.name,
        "captured_at": now_iso(),
        "xnote_item_counts": cur_counts,
        "last_drawn_page": last_drawn_page,
    }

    inspect_page = last_drawn_page or 1
    page_info = {"header_lines": [], "header_text": "", "test_label": None, "scanned_pdf": False, "text_snippet": ""}
    doc = _open_pdf()
    if doc is not None:
        try:
            page_info = extract_page_header_and_test(doc, inspect_page)
        finally:
            doc.close()

    toc_map_all = _load_json(TOC_MAP_JSON, {})
    mapped_book = toc_map_all.get(file_path.name)
    if not mapped_book:
        for _k, _v in toc_map_all.items():
            if norm_tr(_v.get("book_name", "")) == norm_tr(book_name):
                mapped_book = _v
                break

    mapped_entry = None
    if mapped_book:
        book_name = mapped_book.get("book_name", book_name)
        subject = mapped_book.get("subject", subject)
        entries_m = mapped_book.get("entries", [])
        if entries_m:
            toc_entries = [{"title": f"{e['unit']} — {e['test']}", "page": e["page"], "level": 1} for e in entries_m]
            page_offset = int(mapped_book.get("page_offset", 0))
            if last_drawn_page:
                printed_est = last_drawn_page - page_offset
                for e in entries_m:
                    if e["page"] <= printed_est:
                        mapped_entry = e
                    else:
                        break

    toc_title = (mapped_entry["unit"] if mapped_entry else None) or match_toc_entry(toc_entries, page_offset, inspect_page)
    cur_match = None
    if mapped_entry and mapped_entry.get("topic_id"):
        cur = _load_json(CURRICULUM_JSON, {"subjects": []})
        for subj_obj in cur.get("subjects", []):
            for t_obj in subj_obj.get("topics", []):
                if t_obj["id"] == mapped_entry["topic_id"]:
                    cur_match = {
                        "subject": subj_obj["name"],
                        "topic_id": t_obj["id"],
                        "topic_name": t_obj["name"],
                        "confidence": 1.0,
                    }
                    break
            if cur_match:
                break
    if not cur_match:
        cur_match = match_curriculum_topic(subject, toc_title, page_info["header_text"], page_info["text_snippet"])

    # Render PNG with user's REAL XNotes strokes overlaid directly onto local PDF page!
    active_pg_obj = page_by_1based.get(inspect_page) or (pages[0] if pages else {})
    preview_pdf_bytes = pdf_bytes
    if preview_pdf_bytes is None and pdf_file_path and pdf_file_path.exists():
        # Render single page from disk directly without reading 300MB into RAM!
        try:
            PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
            with fitz.open(str(pdf_file_path)) as pdoc:
                pidx = max(0, min(len(pdoc) - 1, int(active_pg_obj.get("pdf_page", inspect_page - 1))))
                pix = pdoc[pidx].get_pixmap(dpi=130)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            pw = float(active_pg_obj.get("width") or img.width)
            ph = float(active_pg_obj.get("height") or img.height)
            sx, sy = img.width / max(1.0, pw), img.height / max(1.0, ph)
            draw = ImageDraw.Draw(img)
            for item in active_pg_obj.get("items") or []:
                if item.get("kind") != "stroke":
                    continue
                samples = item.get("samples") or []
                if len(samples) < 2:
                    continue
                cfg = item.get("config") or {}
                rgb = _parse_xnote_rgba(cfg.get("rgba"))
                wpx = max(2, min(10, int(round(float(cfg.get("base_width") or 2.5) * sx))))
                pts = [
                    (float(sm[0]) * sx, float(sm[1]) * sy)
                    for sm in samples
                    if isinstance(sm, (list, tuple)) and len(sm) >= 2
                ]
                if len(pts) >= 2:
                    draw.line(pts, fill=rgb, width=wpx, joint="curve")
            out_name = f"{bid}_last.png"
            img.save(str(PREVIEWS_DIR / out_name), format="PNG")
            preview_file = out_name
        except Exception:
            preview_file = None
    else:
        preview_file = _render_xnote_page_preview(preview_pdf_bytes, active_pg_obj, f"{bid}_last.png")

    if not last_drawn_page:
        detected_topic = "Henüz çizim yok — XNotes'ta ilk sayfayı çözünce otomatik eşleşir"
        detected_test = f"İçindekiler Hazır ({len(toc_entries)} bölüm/test)" if toc_entries else "XNotes Hazır"
    else:
        detected_topic = (
            (mapped_entry["unit"] if mapped_entry else None)
            or (cur_match["topic_name"] if cur_match else None)
            or toc_title
            or (page_info["header_lines"][0] if page_info["header_lines"] else book_name)
        )
        detected_test = (
            (f"{mapped_entry['test']} ({mapped_entry['page_range']})" if mapped_entry and mapped_entry.get("page_range") else (mapped_entry["test"] if mapped_entry else None))
            or page_info["test_label"]
            or f"Sayfa {inspect_page}"
        )

    size_mb = override_size_mb if override_size_mb is not None else (round(file_path.stat().st_size / (1024 * 1024), 2) if file_path.exists() else 0.0)
    mtime_iso = override_mtime or (datetime.fromtimestamp(file_path.stat().st_mtime).isoformat(timespec="seconds") if file_path.exists() else now_iso())

    return {
        "book_id": bid,
        "filename": file_path.name,
        "format": source_format,
        "file_size_mb": size_mb,
        "file_mtime": mtime_iso,
        "book_name": book_name,
        "subject": cur_match["subject"] if cur_match else subject,
        "total_pages": pdf_total_pages,
        "drawn_pages_count": len(drawn_pages_1based),
        "drawn_pages_sample": drawn_pages_1based[-12:],
        "last_drawn_page": last_drawn_page,
        "completion_pct": round((len(drawn_pages_1based) / max(1, pdf_total_pages)) * 100, 1),
        "detection_method": detection_method,
        "toc_count": len(toc_entries),
        "toc_match": toc_title,
        "detected_topic": detected_topic,
        "detected_test": detected_test,
        "curriculum_match": cur_match,
        "page_header_lines": page_info["header_lines"],
        "scanned_pdf": page_info["scanned_pdf"],
        "preview_image": preview_file,
        "scanned_at": now_iso(),
    }


def update_radar_from_live_manifest(
    filename: str,
    manifest: dict[str, Any],
    remote_mtime: str,
    remote_size_bytes: int,
) -> dict[str, Any]:
    """Updates vault/books_radar.json in-place from a 512KB Wi-Fi ZipTail without moving 600MB!"""
    with SCAN_LOCK:
        local_pdf = BOOKS_DIR / filename
        baselines = _load_json(BASELINES_JSON, {})
        entry = analyze_xnote_manifest(
            manifest=manifest,
            file_path=local_pdf,
            baselines=baselines,
            pdf_file_path=local_pdf if local_pdf.exists() else None,
            source_format="xnotes-live",
            override_mtime=remote_mtime,
            override_size_mb=round(remote_size_bytes / (1024 * 1024), 2),
        )
        radar = _load_json(RADAR_JSON, {"books_dir": str(BOOKS_DIR), "total_books": 0, "books": [], "last_scan": None})
        books = [b for b in radar.get("books", []) if b.get("filename") != filename]
        books.insert(0, entry)
        radar["books"] = books
        radar["total_books"] = len(books)
        radar["changed_in_last_scan"] = 1
        radar["last_scan"] = now_iso()
        _save_json_atomic(RADAR_JSON, radar)
        _save_json_atomic(BASELINES_JSON, baselines)
        try:
            import auto_pipeline
            auto_pipeline.enqueue_pdf_change(
                filename,
                page_strokes=auto_pipeline.extract_page_strokes_from_manifest(manifest),
            )
        except Exception:
            pass
        return entry


def analyze_xnote_bundle(
    zf: zipfile.ZipFile,
    file_path: Path,
    baselines: dict[str, Any],
    source_format: str = "xnote",
) -> dict[str, Any]:
    """Parses native XNotes (.xnote) ZIP bundles via manifest.json + assets/source.pdf."""
    bid = file_book_id(file_path)
    stat = file_path.stat()
    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    pages = manifest.get("pages") or []
    total_pages = len(pages)

    # Read embedded source.pdf if present (only cover + active page metadata — super fast!)
    pdf_bytes = zf.read("assets/source.pdf") if "assets/source.pdf" in zf.namelist() else None
    cover_text = ""
    toc_entries: list[dict[str, Any]] = []
    page_offset = 0
    pdf_total_pages = total_pages
    if pdf_bytes:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            pdf_total_pages = len(doc)
            cover_text = "\n".join((doc[i].get_text("text") or "") for i in range(min(4, len(doc))))
            toc_entries, page_offset = extract_toc(doc)

    book_name, subject = classify_book(file_path.name, cover_text)

    # Count items/strokes per page & compare with previous scan to pinpoint exact LAST-DRAWN page!
    book_base = baselines.get(bid) or {}
    prev_counts: dict[str, int] = book_base.get("xnote_item_counts", {})
    cur_counts: dict[str, int] = {}
    drawn_pages_1based: list[int] = []
    newly_changed_pages: list[int] = []
    page_by_1based: dict[int, dict[str, Any]] = {}

    for idx, pg in enumerate(pages):
        items = pg.get("items") or []
        cnt = len(items)
        # Prefer original PDF 1-based page number if attached to PDF, else notebook page idx+1
        pnum = (int(pg["pdf_page"]) + 1) if pg.get("pdf_page") is not None else (idx + 1)
        page_by_1based[pnum] = pg
        cur_counts[str(pnum)] = cnt
        if cnt > 0:
            drawn_pages_1based.append(pnum)
        if prev_counts and cnt > int(prev_counts.get(str(pnum), 0)):
            newly_changed_pages.append(pnum)

    drawn_pages_1based = sorted(set(drawn_pages_1based))

    last_drawn_page: int | None = None
    detection_method = "xnote_manifest"
    if newly_changed_pages:
        last_drawn_page = max(newly_changed_pages)
        detection_method = "xnote_live_delta"
    elif drawn_pages_1based:
        # Keep previous last_drawn_page if nothing changed, else highest drawn page
        prev_last = book_base.get("last_drawn_page")
        last_drawn_page = prev_last if (prev_last in drawn_pages_1based) else max(drawn_pages_1based)

    baselines[bid] = {
        "filename": file_path.name,
        "captured_at": now_iso(),
        "xnote_item_counts": cur_counts,
        "last_drawn_page": last_drawn_page,
    }

    inspect_page = last_drawn_page or 1
    page_info = {"header_lines": [], "header_text": "", "test_label": None, "scanned_pdf": False, "text_snippet": ""}
    if pdf_bytes:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            page_info = extract_page_header_and_test(doc, inspect_page)

    # Match vault/books_toc_map.json (filename OR classified book_name)
    toc_map_all = _load_json(TOC_MAP_JSON, {})
    mapped_book = toc_map_all.get(file_path.name)
    if not mapped_book:
        for _k, _v in toc_map_all.items():
            if norm_tr(_v.get("book_name", "")) == norm_tr(book_name):
                mapped_book = _v
                break

    mapped_entry = None
    if mapped_book:
        book_name = mapped_book.get("book_name", book_name)
        subject = mapped_book.get("subject", subject)
        entries_m = mapped_book.get("entries", [])
        if entries_m:
            toc_entries = [{"title": f"{e['unit']} — {e['test']}", "page": e["page"], "level": 1} for e in entries_m]
            page_offset = int(mapped_book.get("page_offset", 0))
            if last_drawn_page:
                printed_est = last_drawn_page - page_offset
                for e in entries_m:
                    if e["page"] <= printed_est:
                        mapped_entry = e
                    else:
                        break

    toc_title = (mapped_entry["unit"] if mapped_entry else None) or match_toc_entry(toc_entries, page_offset, inspect_page)
    cur_match = None
    if mapped_entry and mapped_entry.get("topic_id"):
        cur = _load_json(CURRICULUM_JSON, {"subjects": []})
        for subj_obj in cur.get("subjects", []):
            for t_obj in subj_obj.get("topics", []):
                if t_obj["id"] == mapped_entry["topic_id"]:
                    cur_match = {
                        "subject": subj_obj["name"],
                        "topic_id": t_obj["id"],
                        "topic_name": t_obj["name"],
                        "confidence": 1.0,
                    }
                    break
            if cur_match:
                break
    if not cur_match:
        cur_match = match_curriculum_topic(subject, toc_title, page_info["header_text"], page_info["text_snippet"])

    active_pg_obj = page_by_1based.get(inspect_page) or (pages[0] if pages else {})
    preview_file = _render_xnote_page_preview(pdf_bytes, active_pg_obj, f"{bid}_last.png")

    if not last_drawn_page:
        detected_topic = "Henüz çizim yok — XNotes'ta ilk sayfayı çözünce otomatik eşleşir"
        detected_test = f"İçindekiler Hazır ({len(toc_entries)} bölüm/test)" if toc_entries else "XNotes Hazır"
    else:
        detected_topic = (
            (mapped_entry["unit"] if mapped_entry else None)
            or (cur_match["topic_name"] if cur_match else None)
            or toc_title
            or (page_info["header_lines"][0] if page_info["header_lines"] else book_name)
        )
        detected_test = (
            (f"{mapped_entry['test']} ({mapped_entry['page_range']})" if mapped_entry and mapped_entry.get("page_range") else (mapped_entry["test"] if mapped_entry else None))
            or page_info["test_label"]
            or f"Sayfa {inspect_page}"
        )

    denom = max(1, pdf_total_pages)
    return {
        "book_id": bid,
        "filename": file_path.name,
        "format": source_format,
        "file_size_mb": round(stat.st_size / (1024 * 1024), 2),
        "file_mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "book_name": book_name,
        "subject": cur_match["subject"] if cur_match else subject,
        "total_pages": pdf_total_pages,
        "drawn_pages_count": len(drawn_pages_1based),
        "drawn_pages_sample": drawn_pages_1based[-12:],
        "last_drawn_page": last_drawn_page,
        "completion_pct": round((len(drawn_pages_1based) / denom) * 100, 1),
        "detection_method": detection_method,
        "toc_count": len(toc_entries),
        "toc_match": toc_title,
        "detected_topic": detected_topic,
        "detected_test": detected_test,
        "curriculum_match": cur_match,
        "page_header_lines": page_info["header_lines"],
        "scanned_pdf": page_info["scanned_pdf"],
        "preview_image": preview_file,
        "scanned_at": now_iso(),
    }


def analyze_xnote_file(file_path: Path, baselines: dict[str, Any]) -> dict[str, Any]:
    bid = file_book_id(file_path)
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            return analyze_xnote_bundle(zf, file_path, baselines, source_format="xnote")
    except Exception as exc:
        return {
            "book_id": bid,
            "filename": file_path.name,
            "format": "xnote",
            "book_name": file_path.stem,
            "subject": "Bilinmiyor",
            "error": str(exc),
            "scanned_at": now_iso(),
        }


def analyze_sdocx_file(file_path: Path, baselines: dict[str, Any]) -> dict[str, Any]:
    """Parses Samsung Notes .sdocx ZIP archives (extracts embedded PDF + detects stroke pages)."""
    bid = file_book_id(file_path)
    stat = file_path.stat()
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = zf.namelist()
            pdf_members = [n for n in names if n.lower().endswith(".pdf")]
            # Detect stroke/page blobs inside sdocx container
            stroke_pages: list[int] = []
            for n in names:
                m = re.search(r"page[_-]?(\d+)", n, re.IGNORECASE)
                if m:
                    info = zf.getinfo(n)
                    if info.file_size > 256:
                        stroke_pages.append(int(m.group(1)) + (1 if int(m.group(1)) == 0 else 0))

            if pdf_members:
                # Extract largest embedded PDF and run full PyMuPDF analysis
                largest_pdf = max(pdf_members, key=lambda n: zf.getinfo(n).file_size)
                pdf_bytes = zf.read(largest_pdf)
                with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
                    return analyze_pdf_doc(
                        doc, file_path, baselines, source_format="sdocx", sdocx_drawn_pages=sorted(set(stroke_pages))
                    )

            # Pure handwritten Samsung Note without embedded PDF
            book_name, subject = classify_book(file_path.name, "")
            page_count = max(1, len(set(stroke_pages)))
            return {
                "book_id": bid,
                "filename": file_path.name,
                "format": "sdocx",
                "file_size_mb": round(stat.st_size / (1024 * 1024), 2),
                "file_mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                "book_name": book_name,
                "subject": subject,
                "total_pages": page_count,
                "drawn_pages_count": len(set(stroke_pages)),
                "drawn_pages_sample": sorted(set(stroke_pages))[-12:],
                "last_drawn_page": max(stroke_pages) if stroke_pages else 1,
                "completion_pct": 100.0 if stroke_pages else 0.0,
                "detection_method": "sdocx_container",
                "toc_count": 0,
                "toc_match": None,
                "detected_topic": book_name,
                "detected_test": f"Samsung Notes ({page_count} sayfa)",
                "curriculum_match": None,
                "page_header_lines": [],
                "scanned_pdf": False,
                "preview_image": None,
                "scanned_at": now_iso(),
            }
    except Exception as exc:
        return {
            "book_id": bid,
            "filename": file_path.name,
            "format": "sdocx",
            "book_name": file_path.stem,
            "subject": "Bilinmiyor",
            "error": str(exc),
            "scanned_at": now_iso(),
        }


def scan_books_dir(force: bool = False) -> dict[str, Any]:
    """Scans books_sync/ incrementally (only re-analyzes changed files unless force=True)."""
    with SCAN_LOCK:
        BOOKS_DIR.mkdir(parents=True, exist_ok=True)
        PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

        existing = _load_json(RADAR_JSON, {"books": [], "last_scan": None})
        prev_by_file = {b["filename"]: b for b in existing.get("books", []) if "filename" in b}
        baselines = _load_json(BASELINES_JSON, {})
        baselines_dirty = False

        results: list[dict[str, Any]] = []
        changed_count = 0

        files = sorted(
            [
                p for p in BOOKS_DIR.rglob("*")
                if p.is_file()
                and p.suffix.lower() in (".pdf", ".xnote", ".sdocx")
                and not p.name.startswith(".")
                and ".stversions" not in p.parts
            ],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        for fpath in files:
            mtime_iso = datetime.fromtimestamp(fpath.stat().st_mtime).isoformat(timespec="seconds")
            cached = prev_by_file.get(fpath.name)
            # Never overwrite a newer live tablet ZipTail snapshot with an older local clean PDF!
            if (
                cached
                and cached.get("format") == "xnotes-live"
                and (cached.get("file_mtime") or "") > mtime_iso
                and "error" not in cached
            ):
                results.append(cached)
                continue
            if not force and cached and cached.get("file_mtime") == mtime_iso and "error" not in cached:
                results.append(cached)
                continue

            changed_count += 1
            bid = file_book_id(fpath)
            had_base = bid in baselines
            suf = fpath.suffix.lower()
            if suf == ".xnote":
                entry = analyze_xnote_file(fpath, baselines)
                baselines_dirty = True
            elif suf == ".pdf":
                try:
                    # Ultra-fast check: does this local PDF end with an XNotes ZipTail?
                    fsize = fpath.stat().st_size
                    tail_manifest = None
                    if fsize > 1024:
                        with fpath.open("rb") as rf:
                            rf.seek(max(0, fsize - 2 * 1024 * 1024))
                            tail_manifest = extract_xnote_manifest_from_tail(rf.read())
                    if tail_manifest:
                        entry = analyze_xnote_manifest(
                            manifest=tail_manifest,
                            file_path=fpath,
                            baselines=baselines,
                            pdf_file_path=fpath,
                            source_format="xnotes-pdf",
                        )
                        baselines_dirty = True
                        try:
                            import auto_pipeline
                            auto_pipeline.enqueue_pdf_change(
                                fpath.name,
                                page_strokes=auto_pipeline.extract_page_strokes_from_manifest(tail_manifest),
                            )
                        except Exception:
                            pass
                    else:
                        with fitz.open(str(fpath)) as doc:
                            entry = analyze_pdf_doc(doc, fpath, baselines, source_format="pdf")
                except Exception as exc:
                    entry = {
                        "book_id": bid,
                        "filename": fpath.name,
                        "format": "pdf",
                        "book_name": fpath.stem,
                        "subject": "Bilinmiyor",
                        "error": str(exc),
                        "scanned_at": now_iso(),
                    }
            else:
                entry = analyze_sdocx_file(fpath, baselines)

            if not had_base and bid in baselines:
                baselines_dirty = True
            results.append(entry)

        # Sort newest modified / most recently drawn book first!
        results.sort(key=lambda b: (1 if b.get("last_drawn_page") else 0, b.get("file_mtime") or ""), reverse=True)

        payload = {
            "books_dir": str(BOOKS_DIR),
            "total_books": len(results),
            "changed_in_last_scan": changed_count,
            "last_scan": now_iso(),
            "books": results,
        }

        if changed_count > 0 or len(results) != len(existing.get("books", [])) or not RADAR_JSON.exists():
            _save_json_atomic(RADAR_JSON, payload)
        if baselines_dirty:
            _save_json_atomic(BASELINES_JSON, baselines)

        return payload


def get_radar_state() -> dict[str, Any]:
    if not RADAR_JSON.exists():
        return scan_books_dir(force=False)
    return _load_json(RADAR_JSON, {"books_dir": str(BOOKS_DIR), "total_books": 0, "books": [], "last_scan": None})


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="NEURO-YKS PDF & Samsung Notes Radar")
    parser.add_argument("--force", action="store_true", help="Re-scan all files even if unchanged")
    args = parser.parse_args()
    data = scan_books_dir(force=args.force)
    print(f"[PDF-RADAR] Klasör: {data['books_dir']} | Kitap: {data['total_books']} | Güncellenen: {data['changed_in_last_scan']}")
    for b in data["books"]:
        print(
            f"  - {b.get('book_name')} [{b.get('subject')}] | "
            f"Son Çizilen Sayfa: {b.get('last_drawn_page')}/{b.get('total_pages')} | "
            f"Konu: {b.get('detected_topic')} | Test: {b.get('detected_test')}"
        )


if __name__ == "__main__":
    main()
