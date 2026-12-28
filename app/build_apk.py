#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Signed Android APK Builder (Offline-First + Bidirectional PC Sync)

Bundles:
  - Live app/web/ UI (with mobile-bridge.js & mobile-apk.css activated ONLY in APK)
  - Read-only fresh snapshot of vault/ JSONs into assets/seed/ (never mutates vault/)
  - Bundled quiz-crops/ into assets/media/quiz-crops/ (optional --all-media for radar/snapshots)
  - PC LAN IP + pairing token into assets/seed/mobile_defaults.json
  - Persistent release signing keystore (mobile_apk/keystore/) for seamless upgrades

Outputs:
  - NEURO-YKS-27.apk (workspace root)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
WEB_DIR = APP_DIR / "web"
APK_PROJ_DIR = ROOT_DIR / "mobile_apk"
ASSETS_DIR = APK_PROJ_DIR / "app" / "src" / "main" / "assets"
RES_DIR = APK_PROJ_DIR / "app" / "src" / "main" / "res"
KEYSTORE_DIR = APK_PROJ_DIR / "keystore"
KEYSTORE_FILE = KEYSTORE_DIR / "neuro-release.jks"
SIGNING_PROPS = KEYSTORE_DIR / "signing.properties"
OUTPUT_APK = ROOT_DIR / "NEURO-YKS-27.apk"
ZULU_21 = Path(r"C:\Program Files\Zulu\zulu-21")

sys.path.insert(0, str(APP_DIR))

import auto_pipeline  # noqa: E402
import cloud_sync  # noqa: E402
import engine  # noqa: E402
import mastery_engine  # noqa: E402
import mobile_sync  # noqa: E402
import pdf_radar  # noqa: E402
import tablet_bridge  # noqa: E402
import test_analysis_core  # noqa: E402


def read_version_props() -> dict[str, str]:
    p = APK_PROJ_DIR / "app" / "version.properties"
    out = {"VERSION_CODE": "1", "VERSION_NAME": "1.2.0", "GITHUB_RELEASE_REPO": ""}
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def copy_media_dir(src: Path, dst: Path) -> tuple[int, float]:
    if not src.exists():
        return 0, 0.0
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    total_bytes = 0
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".pdf"):
            shutil.copy2(f, dst / f.name)
            count += 1
            total_bytes += f.stat().st_size
    return count, round(total_bytes / (1024 * 1024), 2)


def ensure_release_keystore() -> None:
    if KEYSTORE_FILE.exists() and SIGNING_PROPS.exists():
        return
    KEYSTORE_DIR.mkdir(parents=True, exist_ok=True)
    keytool = ZULU_21 / "bin" / "keytool.exe"
    if not keytool.exists():
        found = shutil.which("keytool")
        if not found:
            raise RuntimeError("keytool not found (expected Zulu 21 JDK).")
        keytool = Path(found)
    password = secrets.token_hex(16)
    cmd = [
        str(keytool),
        "-genkeypair",
        "-v",
        "-keystore", str(KEYSTORE_FILE),
        "-storetype", "PKCS12",
        "-alias", "neuroyks",
        "-keyalg", "RSA",
        "-keysize", "2048",
        "-validity", "10000",
        "-storepass", password,
        "-keypass", password,
        "-dname", "CN=NEURO-YKS 27, OU=Personal, O=Student, C=TR",
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    SIGNING_PROPS.write_text(
        f"storeFile=keystore/neuro-release.jks\n"
        f"storePassword={password}\n"
        f"keyAlias=neuroyks\n"
        f"keyPassword={password}\n",
        encoding="utf-8",
    )


def prepare_assets(include_all_media: bool = False, custom_lan_url: str | None = None) -> dict:
    # 1. Clean assets dir
    if ASSETS_DIR.exists():
        shutil.rmtree(ASSETS_DIR)
    web_out = ASSETS_DIR / "web"
    seed_out = ASSETS_DIR / "seed"
    media_out = ASSETS_DIR / "media"
    web_out.mkdir(parents=True, exist_ok=True)
    seed_out.mkdir(parents=True, exist_ok=True)

    # 2. Copy web UI assets (exclude desktop-only static PWA shim & service worker)
    shutil.copytree(WEB_DIR, web_out, dirs_exist_ok=True)
    for skip_file in ("pwa-shim.js", "sw.js"):
        p = web_out / skip_file
        if p.exists():
            p.unlink()

    # 3. Copy legacy mipmap PNG icon fallback for API 24-25
    icon_src = WEB_DIR / "icons" / "icon-192.png"
    if icon_src.exists():
        mm = RES_DIR / "mipmap-xxxhdpi"
        mm.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon_src, mm / "ic_launcher.png")

    # 4. Patch APK assets/web/index.html (never touches source app/web/index.html!)
    built_at = datetime.now().strftime("%d.%m %H:%M")
    idx_path = web_out / "index.html"
    html = idx_path.read_text(encoding="utf-8")

    # Inject mobile-apk.css
    html = html.replace(
        '<link rel="stylesheet" href="/styles.css" />',
        '<link rel="stylesheet" href="/styles.css" />\n  <link rel="stylesheet" href="/css/mobile-apk.css" />',
        1,
    )
    # Inject mobile-bridge.js BEFORE icons.js and app.js
    ver_props = read_version_props()
    ver_name = ver_props["VERSION_NAME"]
    bridge_tags = (
        f'  <script>window.__NEURO_MOBILE_APK__ = true; window.__NEURO_APP_VERSION__ = "{ver_name}"; window.__NEURO_BUILT_AT__ = "{built_at}";</script>\n'
        '  <script src="/mobile-bridge.js"></script>\n'
        '  <script src="/icons.js"></script>'
    )
    html = html.replace('  <script src="/icons.js"></script>', bridge_tags, 1)
    # Disable service worker registration inside APK (assets served directly by WebViewClient)
    html = html.replace(
        'if ("serviceWorker" in navigator && (location.protocol === "https:" || window.__NEURO_STATIC_PWA__)) {',
        'if (false && "serviceWorker" in navigator) {',
        1,
    )
    idx_path.write_text(html, encoding="utf-8")

    # 5. Export fresh offline seed JSONs from live vault (read-only!)
    state = engine.get_full_state()
    radar = {"radar": pdf_radar.get_radar_state(), "bridge": tablet_bridge.get_bridge_status()}
    mastery = {"ok": True, "mastery": mastery_engine.get_mastery_state()}
    decks = test_analysis_core.list_quiz_decks()
    books_toc = {"ok": True, "books": test_analysis_core.get_books_toc_with_decks()}
    auto_status = {**auto_pipeline.get_status(), "bridge": tablet_bridge.get_bridge_status()}
    flow_active = {"ok": True, "active_session": engine.read_active_session()}

    write_json(seed_out / "state.json", state)
    write_json(seed_out / "radar.json", radar)
    write_json(seed_out / "mastery.json", mastery)
    write_json(seed_out / "decks.json", {"ok": True, "decks": decks})
    write_json(seed_out / "books_toc.json", books_toc)
    write_json(seed_out / "auto_status.json", auto_status)
    write_json(seed_out / "flow_active.json", flow_active)

    deck_count = 0
    for dk in decks:
        did = dk.get("id")
        if not did:
            continue
        full_dk = test_analysis_core.get_quiz_deck(did)
        if full_dk:
            write_json(seed_out / "deck" / f"{did}.json", {"ok": True, "deck": full_dk})
            deck_count += 1

    # 6. Zero-IP Cloud-first defaults (phone-scoped student_key ONLY — NEVER admin_key!)
    #    Leave primary_lan_url empty unless --lan-url is explicitly passed so DHCP IP drift never stalls sync.
    sync_cfg = mobile_sync.load_sync_cfg()
    lan_info = mobile_sync.get_lan_urls(mobile_sync.DEFAULT_PORT)
    cc = cloud_sync.load_sync_cfg() or {}
    student_key = cloud_sync.get_student_key(cc)
    defaults = {
        "cloud_url": str(cc.get("sync_url") or "").rstrip("/"),
        "student_key": student_key,
        "primary_lan_url": (custom_lan_url or "").rstrip("/"),
        "lan_urls": [],
        "remote_url": lan_info["remote_url"],
        "token": sync_cfg["token"],
        "built_at": built_at,
        "version_name": ver_name,
        "version_code": int(ver_props["VERSION_CODE"]),
        "github_release_repo": ver_props["GITHUB_RELEASE_REPO"],
    }
    write_json(seed_out / "mobile_defaults.json", defaults)

    # 7. Bundle visual media (quiz-crops by default so Teacher/Analysis slides work offline Day 1)
    media_stats = {}
    media_stats["quiz-crops"] = copy_media_dir(test_analysis_core.QUIZ_CROPS_DIR, media_out / "quiz-crops")
    if include_all_media:
        media_stats["test-snapshots"] = copy_media_dir(mastery_engine.SNAPSHOTS_DIR, media_out / "test-snapshots")
        media_stats["radar-previews"] = copy_media_dir(pdf_radar.PREVIEWS_DIR, media_out / "radar-previews")
        media_stats["quiz-pdfs"] = copy_media_dir(mastery_engine.QUIZ_PDFS_DIR, media_out / "quiz-pdfs")

    return {
        "built_at": built_at,
        "version": f"{ver_name} ({ver_props['VERSION_CODE']})",
        "decks": deck_count,
        "defaults": {
            "cloud_url": defaults["cloud_url"],
            "has_student_key": bool(defaults["student_key"]),
            "primary_lan_url": defaults["primary_lan_url"],
            "has_lan_token": bool(defaults["token"]),
            "github_release_repo": defaults["github_release_repo"],
        },
        "media": media_stats,
    }


def run_gradle_build(build_type: str = "release") -> Path:
    import tempfile

    task = "assembleRelease" if build_type == "release" else "assembleDebug"
    # Stage into a pure-ASCII directory outside OneDrive so AGP/aapt2 never choke on Turkish chars ('İ','ü')
    # and OneDrive never tries to sync Gradle build intermediates.
    ascii_root = Path(tempfile.gettempdir()) / "neuro_yks_apk_build"
    if not str(ascii_root).isascii():
        ascii_root = Path.home() / ".neuro_yks_apk_build"
    ascii_root.mkdir(parents=True, exist_ok=True)

    # Mirror source files cleanly while preserving Gradle's incremental build/ cache
    for sub in ("app", "gradle", "keystore"):
        src_sub = APK_PROJ_DIR / sub
        dst_sub = ascii_root / sub
        if not src_sub.exists():
            continue
        if sub == "app":
            # Replace app/src cleanly, keep app/build for speed
            dst_src = dst_sub / "src"
            if dst_src.exists():
                shutil.rmtree(dst_src)
            shutil.copytree(src_sub / "src", dst_src)
            for fname in ("build.gradle.kts", "proguard-rules.pro", "version.properties"):
                if (src_sub / fname).exists():
                    shutil.copy2(src_sub / fname, dst_sub / fname)
        else:
            shutil.copytree(src_sub, dst_sub, dirs_exist_ok=True)
    for fname in ("build.gradle.kts", "settings.gradle.kts", "gradle.properties", "local.properties", "gradlew", "gradlew.bat"):
        if (APK_PROJ_DIR / fname).exists():
            shutil.copy2(APK_PROJ_DIR / fname, ascii_root / fname)

    gradlew = ascii_root / "gradlew.bat"
    env = os.environ.copy()
    if ZULU_21.exists():
        env["JAVA_HOME"] = str(ZULU_21)
        env["PATH"] = str(ZULU_21 / "bin") + os.pathsep + env.get("PATH", "")

    cmd = ["cmd", "/c", str(gradlew), task, "--no-daemon", "--stacktrace"]
    proc = subprocess.run(cmd, cwd=str(ascii_root), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"Gradle build failed with exit code {proc.returncode}")

    apk_path = ascii_root / "app" / "build" / "outputs" / "apk" / build_type / f"app-{build_type}.apk"
    if not apk_path.exists():
        raise RuntimeError(f"Expected APK not found at {apk_path}")
    shutil.copy2(apk_path, OUTPUT_APK)
    return OUTPUT_APK


def verify_apk_badging(apk_path: Path, expected_code: int, expected_name: str) -> dict[str, object]:
    """Hard gate: verifies compiled binary versionCode & versionName match version.properties."""
    import re
    sdk_bt = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "build-tools"
    aapt2_list = sorted(sdk_bt.rglob("aapt2.exe"), reverse=True) if sdk_bt.exists() else []
    if not aapt2_list:
        return {"verified": False, "reason": "aapt2_not_found"}
    proc = subprocess.run([str(aapt2_list[0]), "dump", "badging", str(apk_path)], capture_output=True, text=True)
    m = re.search(r"package:\s+name='([^']+)'\s+versionCode='(\d+)'\s+versionName='([^']+)'", proc.stdout or "")
    if not m:
        raise RuntimeError("aapt2 dump badging parse failed!")
    pkg, actual_code, actual_name = m.group(1), int(m.group(2)), m.group(3)
    if actual_code != int(expected_code) or actual_name != str(expected_name):
        raise RuntimeError(
            f"APK VERSION MISMATCH! Expected {expected_name} ({expected_code}), got {actual_name} ({actual_code})"
        )
    return {"verified": True, "package": pkg, "version_code": actual_code, "version_name": actual_name}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Build signed NEURO-YKS-27.apk")
    parser.add_argument("--all-media", action="store_true", help="Bundle radar previews & test snapshots inside APK")
    parser.add_argument("--debug", action="store_true", help="Build debug APK instead of signed release")
    parser.add_argument("--lan-url", default=None, help="Override default PC LAN URL baked into seed")
    parser.add_argument("--assets-only", action="store_true", help="Only prepare assets without running Gradle")
    args = parser.parse_args()

    if not args.debug:
        ensure_release_keystore()
    ver_props = read_version_props()
    asset_info = prepare_assets(include_all_media=args.all_media, custom_lan_url=args.lan_url)
    print(json.dumps({"step": "assets_ready", **asset_info}, ensure_ascii=False, indent=2))
    if args.assets_only:
        return

    out = run_gradle_build("debug" if args.debug else "release")
    badging = verify_apk_badging(out, int(ver_props["VERSION_CODE"]), str(ver_props["VERSION_NAME"]))
    sha256 = hashlib.sha256(out.read_bytes()).hexdigest()
    size_mb = round(out.stat().st_size / (1024 * 1024), 2)
    print(json.dumps({
        "ok": True,
        "apk": str(out),
        "size_mb": size_mb,
        "sha256": sha256,
        "build_type": "debug" if args.debug else "release",
        "badging": badging,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
