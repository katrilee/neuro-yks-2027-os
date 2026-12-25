#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Tablet Wireless/USB Bridge & 1-Click APK Auto-Installer
Manages:
  - ADB USB & Wireless Debugging connection (adb.exe)
  - 1-Click Syncthing-Fork APK auto-installation onto Galaxy Tab
  - Portable Windows Syncthing launcher pre-configured for books_sync/
  - Direct ADB pull of PDFs / .sdocx files from /sdcard/YKS_KITAPLAR & /sdcard/Download
  - Portable scrcpy launcher for instant tablet screen mirror on PC
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
BRIDGE_DIR = ROOT_DIR / "tablet_bridge"
BIN_DIR = BRIDGE_DIR / "bin"
APK_PATH = BRIDGE_DIR / "apks" / "syncthing-fork.apk"
SYNCTHING_EXE = BIN_DIR / "syncthing.exe"
SYNCTHING_CFG_DIR = BRIDGE_DIR / "syncthing_config"
SCRCPY_EXE = BIN_DIR / "scrcpy" / "scrcpy.exe"
BOOKS_DIR = ROOT_DIR / "books_sync"
VAULT_DIR = ROOT_DIR / "vault"
TABLET_CFG_JSON = VAULT_DIR / "tablet_config.json"

SYNCTHING_GUI_URL = "http://127.0.0.1:8384"
TABLET_SYNC_FOLDER = "/sdcard/YKS_KITAPLAR"


def find_adb() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    scrcpy_adb = BIN_DIR / "scrcpy" / "adb.exe"
    if scrcpy_adb.exists():
        return str(scrcpy_adb)
    return None


def _run(cmd: list[str], timeout: int = 25) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _load_tablet_cfg() -> dict[str, Any]:
    if TABLET_CFG_JSON.exists():
        try:
            return json.loads(TABLET_CFG_JSON.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"wifi_ip": None, "wifi_port": 5555, "last_device_model": None}


def _save_tablet_cfg(cfg: dict[str, Any]) -> None:
    TABLET_CFG_JSON.parent.mkdir(parents=True, exist_ok=True)
    TABLET_CFG_JSON.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_adb_devices() -> list[dict[str, Any]]:
    adb = find_adb()
    if not adb:
        return []
    rc, out, _ = _run([adb, "devices", "-l"], timeout=10)
    if rc != 0:
        return []
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "offline" in line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serial = parts[0]
            model_m = re.search(r"model:(\S+)", line)
            model = model_m.group(1).replace("_", " ") if model_m else "Android Tablet"
            conn_type = "wifi" if ":" in serial else "usb"
            devices.append({"serial": serial, "model": model, "connection": conn_type})
    return devices


def get_tablet_wifi_ip(serial: str) -> str | None:
    adb = find_adb()
    if not adb:
        return None
    rc, out, _ = _run([adb, "-s", serial, "shell", "ip", "route"], timeout=8)
    if rc == 0:
        m = re.search(r"src\s+(\d+\.\d+\.\d+\.\d+)", out)
        if m:
            return m.group(1)
    return None


def is_syncthing_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8384), timeout=0.6):
            return True
    except OSError:
        return False


def get_syncthing_device_id() -> str | None:
    cfg_xml = SYNCTHING_CFG_DIR / "config.xml"
    if not cfg_xml.exists():
        return None
    try:
        tree = ET.parse(cfg_xml)
        root = tree.getroot()
        for dev in root.findall("device"):
            did = dev.attrib.get("id")
            if did:
                return did
    except Exception:
        pass
    return None


def ensure_syncthing_configured() -> dict[str, Any]:
    """Generates portable Syncthing config if missing and injects YKS_KITAPLAR -> books_sync/ folder."""
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    SYNCTHING_CFG_DIR.mkdir(parents=True, exist_ok=True)
    cfg_xml = SYNCTHING_CFG_DIR / "config.xml"

    if not SYNCTHING_EXE.exists():
        return {"ok": False, "error": f"syncthing.exe bulunamadı: {SYNCTHING_EXE}"}

    if not cfg_xml.exists():
        rc, out, err = _run([str(SYNCTHING_EXE), "generate", f"--home={SYNCTHING_CFG_DIR}"], timeout=20)
        if rc != 0:
            return {"ok": False, "error": f"Syncthing config oluşturulamadı: {err or out}"}

    # Patch config.xml to include our YKS_KITAPLAR -> books_sync/ folder automatically
    try:
        tree = ET.parse(cfg_xml)
        root = tree.getroot()
        my_id = None
        for dev in root.findall("device"):
            my_id = dev.attrib.get("id")
            break

        has_yks_folder = any(f.attrib.get("id") == "yks-kitaplar" for f in root.findall("folder"))
        if not has_yks_folder and my_id:
            folder_el = ET.SubElement(
                root,
                "folder",
                {
                    "id": "yks-kitaplar",
                    "label": "YKS_KITAPLAR",
                    "path": str(BOOKS_DIR),
                    "type": "sendreceive",
                    "rescanIntervalS": "60",
                    "fsWatcherEnabled": "true",
                    "fsWatcherDelayS": "3",
                },
            )
            ET.SubElement(folder_el, "device", {"id": my_id})
            tree.write(cfg_xml, encoding="utf-8", xml_declaration=True)
    except Exception as exc:
        return {"ok": False, "error": f"config.xml güncellenemedi: {exc}"}

    return {"ok": True, "device_id": get_syncthing_device_id(), "config": str(cfg_xml)}


def start_syncthing(open_browser: bool = False) -> dict[str, Any]:
    prep = ensure_syncthing_configured()
    if not prep.get("ok"):
        return prep
    if is_syncthing_running():
        return {"ok": True, "already_running": True, "gui_url": SYNCTHING_GUI_URL, "device_id": prep.get("device_id")}

    cmd = [
        str(SYNCTHING_EXE),
        f"--home={SYNCTHING_CFG_DIR}",
        "--no-upgrade",
    ]
    if not open_browser:
        cmd.append("--no-browser")

    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
    )

    for _ in range(15):
        if is_syncthing_running():
            break
        time.sleep(0.4)

    return {
        "ok": is_syncthing_running(),
        "gui_url": SYNCTHING_GUI_URL,
        "device_id": get_syncthing_device_id(),
    }


def connect_wireless(address: str | None = None) -> dict[str, Any]:
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "adb.exe bulunamadı."}

    cfg = _load_tablet_cfg()
    target = address
    if not target:
        # Try USB device -> enable tcpip 5555 automatically!
        devs = list_adb_devices()
        usb_dev = next((d for d in devs if d["connection"] == "usb"), None)
        if usb_dev:
            ip = get_tablet_wifi_ip(usb_dev["serial"])
            if ip:
                _run([adb, "-s", usb_dev["serial"], "tcpip", "5555"], timeout=10)
                time.sleep(1.5)
                target = f"{ip}:5555"
                cfg["wifi_ip"] = ip
                cfg["wifi_port"] = 5555
                cfg["last_device_model"] = usb_dev["model"]
                _save_tablet_cfg(cfg)
        elif cfg.get("wifi_ip"):
            target = f"{cfg['wifi_ip']}:{cfg.get('wifi_port', 5555)}"

    if not target:
        return {
            "ok": False,
            "error": "Bağlı USB tablet veya kayıtlı Wi-Fi IP bulunamadı. Tableti 1 kez USB ile bağla veya Wi-Fi IP:Port gir.",
        }

    rc, out, err = _run([adb, "connect", target], timeout=12)
    ok = rc == 0 and ("connected to" in out.lower() or "already connected" in out.lower())
    if ok and ":" in target:
        ip_part, port_part = target.split(":", 1)
        cfg["wifi_ip"] = ip_part
        cfg["wifi_port"] = int(port_part) if port_part.isdigit() else 5555
        _save_tablet_cfg(cfg)
    return {"ok": ok, "target": target, "message": out or err, "devices": list_adb_devices()}


def install_tablet_apk(serial: str | None = None) -> dict[str, Any]:
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "adb.exe bulunamadı."}
    if not APK_PATH.exists():
        return {"ok": False, "error": f"APK bulunamadı: {APK_PATH}"}

    devs = list_adb_devices()
    if not devs:
        return {"ok": False, "error": "Bağlı tablet bulunamadı. USB Hata Ayıklama açık olarak tableti tak."}

    target_serial = serial or devs[0]["serial"]
    # 1. Install Syncthing-Fork APK
    rc, out, err = _run([adb, "-s", target_serial, "install", "-r", str(APK_PATH)], timeout=90)
    if rc != 0:
        return {"ok": False, "error": f"APK kurulumu başarısız: {err or out}"}

    # 2. Create /sdcard/YKS_KITAPLAR folder on tablet
    _run([adb, "-s", target_serial, "shell", "mkdir", "-p", TABLET_SYNC_FOLDER], timeout=10)

    # 3. Launch Syncthing-Fork on tablet automatically
    _run(
        [adb, "-s", target_serial, "shell", "monkey", "-p", "com.github.catfriend1.syncthingfork", "-c", "android.intent.category.LAUNCHER", "1"],
        timeout=10,
    )

    # 4. Also enable wireless ADB if connected over USB
    wifi_res = None
    if ":" not in target_serial:
        wifi_res = connect_wireless()

    return {
        "ok": True,
        "serial": target_serial,
        "installed_apk": APK_PATH.name,
        "tablet_folder": TABLET_SYNC_FOLDER,
        "wifi_bridge": wifi_res,
    }


def discover_tablet_ip_from_syncthing() -> str | None:
    """
    Recovers the Galaxy Tab's live LAN IP from Syncthing log (or REST API fallback)
    so dynamic DHCP changes (.33 -> .60 -> .77) never break Wi-Fi ADB tail reading.
    """
    log_path = SYNCTHING_CFG_DIR / "syncthing.log"
    if log_path.exists():
        try:
            tail = log_path.read_text(encoding="utf-8", errors="ignore")[-40000:]
            matches = re.findall(
                r"(?:connection\.remote|address)=[\"']?(\d{1,3}(?:\.\d{1,3}){3}):22000",
                tail,
            )
            for ip in reversed(matches):
                if not ip.startswith(("127.", "0.")):
                    return ip
        except Exception:
            pass
    # Fallback: parse Syncthing config API key and ask /rest/system/connections
    cfg_xml = SYNCTHING_CFG_DIR / "config.xml"
    if cfg_xml.exists() and is_syncthing_running():
        try:
            tree = ET.parse(str(cfg_xml))
            api_key = tree.getroot().findtext("./gui/apikey")
            if api_key:
                req = urllib.request.Request(
                    f"{SYNCTHING_GUI_URL}/rest/system/connections",
                    headers={"X-API-Key": api_key},
                )
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for info in (data.get("connections") or {}).values():
                    addr = str(info.get("address") or "")
                    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}):\d+", addr)
                    if m and not m.group(1).startswith(("127.", "0.")):
                        return m.group(1)
        except Exception:
            pass
    return None


def sync_xnote_tails_from_tablet(serial: str | None = None, force: bool = False) -> dict[str, Any]:
    """
    Ultra-fast 0.2s Wi-Fi live reader!
    Reads ONLY the last 512KB-2MB ZipTail of changed XNotes PDFs/.xnote files on the tablet
    over Wi-Fi ADB (NEVER copying 600MB!), extracts manifest.json, and renders the user's
    real handwriting strokes directly onto the clean local PDF page!
    """
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "adb.exe bulunamadı."}

    devs = list_adb_devices()
    if not devs:
        cfg = _load_tablet_cfg()
        discovered_ip = discover_tablet_ip_from_syncthing()
        candidate_ips = []
        if discovered_ip:
            candidate_ips.append(discovered_ip)
        if cfg.get("wifi_ip") and cfg["wifi_ip"] not in candidate_ips:
            candidate_ips.append(cfg["wifi_ip"])
        for ip in candidate_ips:
            port = cfg.get("wifi_port", 5555)
            connect_wireless(f"{ip}:{port}")
            devs = list_adb_devices()
            if devs:
                if cfg.get("wifi_ip") != ip:
                    cfg["wifi_ip"] = ip
                    _save_tablet_cfg(cfg)
                break
    if not devs:
        return {"ok": False, "error": "Tablet bağlı değil (USB veya Kablosuz ADB)."}

    target_serial = serial or devs[0]["serial"]
    rc, out, _ = _run(
        [
            adb, "-s", target_serial, "shell",
            f"for f in {TABLET_SYNC_FOLDER}/*.pdf {TABLET_SYNC_FOLDER}/*.xnote; do [ -f \"$f\" ] && stat -c '%Y|%s|%n' \"$f\"; done",
        ],
        timeout=10,
    )
    if not out:
        return {"ok": True, "device": target_serial, "updated": [], "checked": 0, "pulled_files": []}

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pdf_radar  # noqa: E402
    from datetime import datetime as _dt

    existing_radar = pdf_radar.get_radar_state()
    prev_by_name = {b.get("filename"): b for b in existing_radar.get("books", [])}

    updated = []
    checked = 0
    for line in out.splitlines():
        parts = line.strip().split("|", 2)
        if len(parts) != 3:
            continue
        mtime_epoch, size_str, remote_path = parts
        if not mtime_epoch.isdigit() or not size_str.isdigit():
            continue
        checked += 1
        fname = os.path.basename(remote_path)
        rmtime = _dt.fromtimestamp(int(mtime_epoch)).isoformat(timespec="seconds")
        rsize = int(size_str)

        prev = prev_by_name.get(fname)
        if not force and prev and prev.get("file_mtime") == rmtime and prev.get("format") == "xnotes-live":
            continue

        # Read ONLY the last 1 MB tail (fast ~0.2s over Wi-Fi!)
        tail_proc = subprocess.run(
            [adb, "-s", target_serial, "exec-out", f"tail -c 1048576 '{remote_path}'"],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if tail_proc.returncode != 0 or not tail_proc.stdout:
            continue

        manifest = pdf_radar.extract_xnote_manifest_from_tail(tail_proc.stdout)
        if manifest:
            entry = pdf_radar.update_radar_from_live_manifest(fname, manifest, rmtime, rsize)
            page_strokes = {}
            try:
                import auto_pipeline
                page_strokes = auto_pipeline.extract_page_strokes_from_manifest(manifest)
            except Exception:
                page_strokes = {}
            updated.append({
                "filename": fname,
                "book_name": entry.get("book_name"),
                "last_drawn_page": entry.get("last_drawn_page"),
                "detected_topic": entry.get("detected_topic"),
                "detected_test": entry.get("detected_test"),
                "page_strokes": page_strokes,
            })

    return {
        "ok": True,
        "device": target_serial,
        "checked": checked,
        "updated": updated,
        "pulled_files": [u["filename"] for u in updated],
        "radar": pdf_radar.get_radar_state(),
    }


def pull_pdfs_from_tablet(serial: str | None = None) -> dict[str, Any]:
    """Directly pulls .pdf and .sdocx files from tablet /sdcard/YKS_KITAPLAR via ADB."""
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "adb.exe bulunamadı."}

    devs = list_adb_devices()
    if not devs:
        # Try auto-reconnecting saved Wi-Fi IP once
        cfg = _load_tablet_cfg()
        if cfg.get("wifi_ip"):
            connect_wireless(f"{cfg['wifi_ip']}:{cfg.get('wifi_port', 5555)}")
            devs = list_adb_devices()

    if not devs:
        return {"ok": False, "error": "Tablet bağlı değil (USB veya Kablosuz ADB)."}

    target_serial = serial or devs[0]["serial"]
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)

    # List PDFs, XNotes (.xnote) & sdocx in /sdcard/YKS_KITAPLAR
    rc, out, _ = _run(
        [adb, "-s", target_serial, "shell", f"find {TABLET_SYNC_FOLDER} -maxdepth 3 -type f \\( -iname '*.pdf' -o -iname '*.xnote' -o -iname '*.sdocx' \\) 2>/dev/null"],
        timeout=20,
    )
    remote_files = [ln.strip() for ln in out.splitlines() if ln.strip()]
    pulled = []
    for rf in remote_files:
        fname = os.path.basename(rf)
        local_dest = BOOKS_DIR / fname
        local_tmp = BOOKS_DIR / f".{fname}.pulltmp"
        prc, _, _ = _run([adb, "-s", target_serial, "pull", rf, str(local_tmp)], timeout=90)
        if prc == 0 and local_tmp.exists():
            os.replace(local_tmp, local_dest)
            pulled.append(fname)
        elif local_tmp.exists():
            local_tmp.unlink(missing_ok=True)

    # Trigger immediate PDF radar scan
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pdf_radar  # noqa: E402
    radar = pdf_radar.scan_books_dir(force=False)

    return {
        "ok": True,
        "device": target_serial,
        "remote_found": len(remote_files),
        "pulled_files": pulled,
        "radar": radar,
    }


def launch_scrcpy() -> dict[str, Any]:
    if not SCRCPY_EXE.exists():
        return {"ok": False, "error": "scrcpy.exe bulunamadı."}
    devs = list_adb_devices()
    if not devs:
        cfg = _load_tablet_cfg()
        if cfg.get("wifi_ip"):
            connect_wireless(f"{cfg['wifi_ip']}:{cfg.get('wifi_port', 5555)}")
            devs = list_adb_devices()
    if not devs:
        return {"ok": False, "error": "scrcpy için bağlı tablet bulunamadı (USB veya Wi-Fi ADB)."}

    subprocess.Popen(
        [str(SCRCPY_EXE), "--window-title", "NEURO-YKS Tablet Ekrani"],
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
    )
    return {"ok": True, "device": devs[0]["serial"]}


def open_play_store_annotator(app_key: str = "xodo") -> dict[str, Any]:
    pkg_map = {
        "xodo": "com.xodo.pdf.reader",
        "pdfgear": "com.pdfgear.pdfeditor",
    }
    pkg = pkg_map.get(app_key, "com.xodo.pdf.reader")
    adb = find_adb()
    devs = list_adb_devices()
    if not adb or not devs:
        return {"ok": False, "error": "Bağlı tablet yok."}
    rc, out, err = _run(
        [adb, "-s", devs[0]["serial"], "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", f"market://details?id={pkg}"],
        timeout=10,
    )
    return {"ok": rc == 0, "package": pkg, "message": out or err}


def get_bridge_status() -> dict[str, Any]:
    cfg = _load_tablet_cfg()
    devices = list_adb_devices()
    return {
        "adb_available": find_adb() is not None,
        "apk_ready": APK_PATH.exists(),
        "apk_path": str(APK_PATH),
        "syncthing_installed": SYNCTHING_EXE.exists(),
        "syncthing_running": is_syncthing_running(),
        "syncthing_gui_url": SYNCTHING_GUI_URL,
        "syncthing_device_id": get_syncthing_device_id(),
        "scrcpy_ready": SCRCPY_EXE.exists(),
        "books_dir": str(BOOKS_DIR),
        "tablet_folder": TABLET_SYNC_FOLDER,
        "saved_wifi_ip": cfg.get("wifi_ip"),
        "connected_devices": devices,
    }


def get_pc_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def serve_apk_on_lan(port: int = 8728) -> None:
    """Starts a clean temporary LAN download page so the tablet can install syncthing-fork.apk without a USB cable."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    lan_ip = get_pc_lan_ip()
    page_url = f"http://{lan_ip}:{port}/"
    apk_bytes = APK_PATH.read_bytes() if APK_PATH.exists() else b""
    device_id = get_syncthing_device_id() or "(Syncthing ilk baslatildiginda olusur)"

    html = f"""<!DOCTYPE html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NEURO-YKS Tablet Kurulum</title>
<style>
body{{font-family:system-ui,sans-serif;background:#080b14;color:#eef2ff;padding:24px;max-width:520px;margin:0 auto;line-height:1.5}}
.card{{background:#131b2e;border:1px solid rgba(34,211,238,.35);border-radius:18px;padding:22px;margin-top:16px}}
.btn{{display:block;text-align:center;background:linear-gradient(135deg,#22d3ee,#a855f7);color:#060911;font-weight:800;
padding:16px;border-radius:12px;text-decoration:none;font-size:1.08rem;margin:16px 0}}
code{{background:#0b1020;padding:4px 8px;border-radius:6px;word-break:break-all;display:block;margin-top:8px;color:#22d3ee}}
</style></head><body>
<h1>⚡ NEURO-YKS 2027 — Tablet Kurulumu</h1>
<div class="card">
  <h2>1. Tek APK'yi İndir ve Kur</h2>
  <p>Resmi açık kaynak <strong>Syncthing-Fork v2.2.0.0</strong> (Wi-Fi gerçek zamanlı PDF senkronizasyonu):</p>
  <a class="btn" href="/syncthing-fork.apk">📲 Syncthing-Fork APK İndir (19 MB)</a>
  <p style="font-size:.88rem;color:#94a3b8">İndikten sonra üstüne tıkla → "Bu kaynaktan izin ver" → Kur. Ardından PC'deki Syncthing QR kodunu okutman yeterli!</p>
  <p style="font-size:.85rem;margin-top:12px">PC Syncthing Cihaz ID:<code>{device_id}</code></p>
</div>
<div class="card">
  <h2>2. S-Pen PDF Uygulaması (Önerilen)</h2>
  <p style="font-size:.9rem;color:#94a3b8">Çizimleri doğrudan PDF dosyasına kaydedip sıfır tıkla PC'ye aktarmak için <strong>Xodo</strong> veya <strong>PDFgear</strong> (Play Store'da ücretsiz) ile <code>/YKS_KITAPLAR</code> klasöründen açabilirsin. Samsung Notes kullanıyorsan bitince PDF veya .sdocx olarak <code>/YKS_KITAPLAR</code>'a kaydetmen yeter.</p>
</div>
</body></html>""".encode("utf-8")

    class ApkHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/syncthing-fork.apk":
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", 'attachment; filename="syncthing-fork.apk"')
                self.send_header("Content-Length", str(len(apk_bytes)))
                self.end_headers()
                self.wfile.write(apk_bytes)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

    print("=" * 62)
    print("  KABLOSUZ TABLET APK INDIRME SUNUCUSU AKTIF!")
    print(f"  Tabletin tarayicisindan (Chrome/Samsung Internet) bu adresi ac:")
    print(f"    -->  {page_url}")
    print("  (Tablet ve PC ayni Wi-Fi aginda olmali. Kapatmak icin Ctrl+C)")
    print("=" * 62)
    srv = HTTPServer(("0.0.0.0", port), ApkHandler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="NEURO-YKS Tablet Bridge CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("install-apk")
    sub.add_parser("start-syncthing")
    sub.add_parser("pull")
    sub.add_parser("scrcpy")
    sub.add_parser("serve-apk")
    p_wifi = sub.add_parser("wifi")
    p_wifi.add_argument("--addr", default=None)

    args = parser.parse_args()
    if args.cmd == "status":
        print(json.dumps(get_bridge_status(), ensure_ascii=False, indent=2))
    elif args.cmd == "install-apk":
        print(json.dumps(install_tablet_apk(), ensure_ascii=False, indent=2))
    elif args.cmd == "start-syncthing":
        print(json.dumps(start_syncthing(open_browser=True), ensure_ascii=False, indent=2))
    elif args.cmd == "pull":
        print(json.dumps(pull_pdfs_from_tablet(), ensure_ascii=False, indent=2))
    elif args.cmd == "scrcpy":
        print(json.dumps(launch_scrcpy(), ensure_ascii=False, indent=2))
    elif args.cmd == "serve-apk":
        serve_apk_on_lan()
    elif args.cmd == "wifi":
        print(json.dumps(connect_wireless(args.addr), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
