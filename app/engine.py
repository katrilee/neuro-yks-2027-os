#!/usr/bin/env python3
"""
NEURO-YKS 2027 OS — Core Vault, Gamification, Burnout Shield & Analytics Engine
Single source of truth shared between app/server.py (Web OS) and the AI Coach CLI.
Zero external dependencies (Python 3.10+ standard library only).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
VAULT_DIR = ROOT_DIR / "vault"
BACKUP_DIR = VAULT_DIR / "backups"

VAULT_FILES = [
    "profile.json",
    "sprint.json",
    "curriculum.json",
    "economy.json",
    "sessions.json",
    "mistakes.json",
    "exams.json",
    "checkins.json",
    "books_radar.json",
    "mastery.json",
    "master_plan.json",
    "daily_schedule.json",
    "video_playlists.json",
    "physical_books_toc.json",
    "books_toc_map.json",
    "answer_keys.json",
    "auto_events.json",
]

LOCK = threading.RLock()

RANK_TABLE = [
    (20, "YKS 2027 Efsanesi"),
    (15, "Net Mimarı"),
    (11, "Boss Katili"),
    (8, "Rush Komutanı"),
    (5, "Dopamin Mühendisi"),
    (3, "Kıvılcım Avcısı"),
    (1, "Çaylak Stratejist"),
]

SPACED_REP_DAYS = [1, 3, 7]


def today_str() -> str:
    return date.today().isoformat()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def rank_for_level(level: int) -> str:
    for min_lv, title in RANK_TABLE:
        if level >= min_lv:
            return title
    return "Çaylak Stratejist"


def xp_needed_for_level(level: int) -> int:
    return 250 + (max(1, level) - 1) * 75


def _ensure_daily_backup() -> None:
    day_dir = BACKUP_DIR / today_str()
    if day_dir.exists():
        return
    day_dir.mkdir(parents=True, exist_ok=True)
    for fname in VAULT_FILES:
        src = VAULT_DIR / fname
        if src.exists():
            shutil.copy2(src, day_dir / fname)


def read_vault(name: str) -> dict[str, Any]:
    path = VAULT_DIR / f"{name}.json"
    with LOCK:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)


def write_vault(name: str, data: dict[str, Any]) -> None:
    path = VAULT_DIR / f"{name}.json"
    tmp_path = VAULT_DIR / f"{name}.json.tmp"
    with LOCK:
        _ensure_daily_backup()
        payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, path)


def get_vault_version() -> str:
    h = hashlib.sha1()
    with LOCK:
        h.update(f"day:{today_str()};".encode("utf-8"))
        for fname in VAULT_FILES:
            p = VAULT_DIR / fname
            if p.exists():
                st = p.stat()
                h.update(f"{fname}:{st.st_mtime_ns}:{st.st_size};".encode("utf-8"))
        decks_dir = VAULT_DIR / "quiz_decks"
        if decks_dir.exists():
            for dp in sorted(decks_dir.glob("deck_*.json")):
                st = dp.stat()
                h.update(f"deck:{dp.name}:{st.st_mtime_ns}:{st.st_size};".encode("utf-8"))
    return h.hexdigest()[:12]


# ---------------------------------------------------------------------------
# Disk-Persistent Active / Paused Stopwatch & Break State (Survives PC Reboot!)
# ---------------------------------------------------------------------------
ACTIVE_SESSION_PATH = VAULT_DIR / "active_session.json"


def _default_active_session() -> dict[str, Any]:
    return {
        "active_flow": None,
        "paused_park": [],
        "break_timer": None,
        "updated_at": now_iso(),
    }


def _write_active_session_raw(data: dict[str, Any]) -> None:
    ACTIVE_SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = now_iso()
    tmp = ACTIVE_SESSION_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, ACTIVE_SESSION_PATH)


def read_active_session() -> dict[str, Any]:
    """
    Reads persisted active/paused stopwatch & parked paused sessions from disk.
    PC-shutdown protection: If `active_flow` was saved while `running` and its last heartbeat
    is older than 20s (PC shut down / browser closed / power lost), automatically freezes it
    as `paused` at the exact last recorded second — NEVER inflates elapsed time with dead hours!
    """
    with LOCK:
        if not ACTIVE_SESSION_PATH.exists():
            return _default_active_session()
        try:
            data = json.loads(ACTIVE_SESSION_PATH.read_text(encoding="utf-8"))
        except Exception:
            return _default_active_session()

        if not isinstance(data, dict):
            return _default_active_session()
        data.setdefault("active_flow", None)
        data.setdefault("paused_park", [])
        data.setdefault("break_timer", None)

        dirty = False
        af = data.get("active_flow")
        if isinstance(af, dict) and af.get("status") == "running":
            hb_str = af.get("last_heartbeat_iso") or data.get("updated_at")
            stale_sec = 0.0
            if hb_str:
                try:
                    stale_sec = (datetime.now() - datetime.fromisoformat(hb_str)).total_seconds()
                except Exception:
                    stale_sec = 999.0
            if stale_sec > 20:
                af["status"] = "paused"
                af["running"] = False
                af["paused_at_iso"] = hb_str or now_iso()
                af["auto_paused"] = True
                dirty = True

        # Expire finished break_timer cleanly if PC was off past end time
        bt = data.get("break_timer")
        if isinstance(bt, dict) and bt.get("remaining_sec", 0) <= 0:
            data["break_timer"] = None
            dirty = True

        if dirty:
            _write_active_session_raw(data)
        return data


def save_active_session(payload: dict[str, Any]) -> dict[str, Any]:
    """Atomically persists active/paused stopwatch, parked sessions, and/or break timer to disk."""
    with LOCK:
        cur = read_active_session()
        if "active_flow" in payload:
            af = payload["active_flow"]
            if af is None:
                cur["active_flow"] = None
            elif isinstance(af, dict):
                af_clean = dict(af)
                af_clean["last_heartbeat_iso"] = now_iso()
                af_clean["accumulated_sec"] = max(0, int(af_clean.get("accumulated_sec") or 0))
                af_clean["paused_total_sec"] = max(0, int(af_clean.get("paused_total_sec") or 0))
                if af_clean.get("status") == "paused":
                    af_clean["running"] = False
                    if not af_clean.get("paused_at_iso"):
                        af_clean["paused_at_iso"] = now_iso()
                elif af_clean.get("status") == "running":
                    af_clean["running"] = True
                    af_clean["auto_paused"] = False
                cur["active_flow"] = af_clean
        if "paused_park" in payload and isinstance(payload["paused_park"], list):
            cur["paused_park"] = payload["paused_park"][:12]
        if "break_timer" in payload:
            bt = payload["break_timer"]
            cur["break_timer"] = bt if (isinstance(bt, dict) and int(bt.get("remaining_sec") or 0) > 0) else None

        _write_active_session_raw(cur)
        return {"ok": True, "active_session": cur}


def clear_active_flow(keep_park: bool = True) -> dict[str, Any]:
    """Clears the active stopwatch after finishing/resetting while optionally preserving parked paused sessions."""
    with LOCK:
        cur = read_active_session()
        cur["active_flow"] = None
        if not keep_park:
            cur["paused_park"] = []
        _write_active_session_raw(cur)
        return {"ok": True, "active_session": cur}


def _ensure_today_rollover(profile: dict[str, Any]) -> list[str]:
    """Handles daily load reset and automatic streak freeze protection."""
    notices: list[str] = []
    g = profile["gamification"]
    dl = g["daily_load"]
    today = today_str()

    if dl.get("date") != today:
        dl["date"] = today
        dl["points"] = 0
        dl["smart_brake_used"] = False
        dl["spark_completed_today"] = False
        dl["day_saved"] = False

    last_active = g.get("last_active_date")
    if last_active and g.get("streak_days", 0) > 0:
        last_d = date.fromisoformat(last_active)
        cur_d = date.fromisoformat(today)
        gap = (cur_d - last_d).days
        if gap == 2:
            if g.get("streak_freeze_tokens", 0) > 0:
                g["streak_freeze_tokens"] -= 1
                g["last_active_date"] = (cur_d - timedelta(days=1)).isoformat()
                notices.append("🛡️ Seri Dondurucu Kalkan otomatik devreye girdi — serin korundu!")
            else:
                g["streak_days"] = 0
                notices.append("Seri sıfırlandı — sorun değil, bugünkü ilk görevle yeni seri hemen başlar.")
        elif gap > 2:
            g["streak_days"] = 0

    return notices


def _unlock_badge(profile: dict[str, Any], badge_id: str) -> dict[str, Any] | None:
    for b in profile["gamification"]["badges"]:
        if b["id"] == badge_id and not b["unlocked"]:
            b["unlocked"] = True
            b["unlocked_at"] = today_str()
            return b
    return None


def _grant_rewards(
    profile: dict[str, Any],
    economy: dict[str, Any],
    base_xp: int,
    base_gold: int,
    apply_phone_buff: bool = True,
    load_points: int = 0,
    counts_for_day: bool = False,
) -> dict[str, Any]:
    """Applies XP, Nöro-Kredi, Phone Lock 1.25x Buff, Level Ups, Streak, and Badges."""
    g = profile["gamification"]
    mult = 1.25 if (apply_phone_buff and g.get("phone_lock_active")) else 1.0
    xp_gain = int(round(base_xp * mult))
    gold_gain = int(round(base_gold * mult))

    g["xp"] += xp_gain
    g["total_xp"] += xp_gain
    leveled_up = False
    while g["xp"] >= g["xp_to_next_level"]:
        g["xp"] -= g["xp_to_next_level"]
        g["level"] += 1
        g["xp_to_next_level"] = xp_needed_for_level(g["level"])
        g["rank_title"] = rank_for_level(g["level"])
        leveled_up = True

    economy["balance"] = max(0, economy["balance"] + gold_gain)
    if gold_gain > 0:
        economy["total_earned"] += gold_gain

    if load_points > 0:
        g["daily_load"]["points"] += load_points

    unlocked_badges: list[dict[str, Any]] = []
    streak_incremented = False

    if counts_for_day:
        today = today_str()
        g["daily_load"]["day_saved"] = True
        if g.get("last_active_date") != today:
            last_active = g.get("last_active_date")
            if last_active:
                gap = (date.fromisoformat(today) - date.fromisoformat(last_active)).days
                g["streak_days"] = g["streak_days"] + 1 if gap == 1 else 1
            else:
                g["streak_days"] = 1
            g["last_active_date"] = today
            g["longest_streak"] = max(g["longest_streak"], g["streak_days"])
            streak_incremented = True

            if g["streak_days"] % 7 == 0:
                g["streak_freeze_tokens"] += 1

        b = _unlock_badge(profile, "day_one_saved")
        if b:
            unlocked_badges.append(b)
        if g.get("phone_lock_active"):
            b = _unlock_badge(profile, "phone_monk")
            if b:
                unlocked_badges.append(b)
        if g["streak_days"] >= 3:
            b = _unlock_badge(profile, "streak_3")
            if b:
                unlocked_badges.append(b)
        if g["streak_days"] >= 7:
            b = _unlock_badge(profile, "streak_7")
            if b:
                unlocked_badges.append(b)

    return {
        "xp_gain": xp_gain,
        "gold_gain": gold_gain,
        "multiplier": mult,
        "leveled_up": leveled_up,
        "new_level": g["level"],
        "streak_incremented": streak_incremented,
        "unlocked_badges": unlocked_badges,
    }


def _damage_boss(
    curriculum: dict[str, Any],
    profile: dict[str, Any],
    economy: dict[str, Any],
    boss_id: str | None,
    damage: int,
) -> dict[str, Any] | None:
    if not boss_id or damage <= 0:
        return None
    for boss in curriculum["boss_fights"]:
        if boss["id"] == boss_id and boss["status"] != "defeated":
            boss["hp_current"] = max(0, boss["hp_current"] - damage)
            if boss["status"] == "queued":
                boss["status"] = "active"
            defeated = False
            if boss["hp_current"] == 0:
                boss["status"] = "defeated"
                defeated = True
                _grant_rewards(
                    profile,
                    economy,
                    boss["reward_xp"],
                    boss["reward_gold"],
                    apply_phone_buff=False,
                )
                if boss["id"] == "boss_organic":
                    _unlock_badge(profile, "boss_organic_slain")
            return {
                "boss_id": boss["id"],
                "boss_name": boss["name"],
                "damage": damage,
                "hp_current": boss["hp_current"],
                "defeated": defeated,
            }
    return None


def compute_analytics(
    profile: dict[str, Any],
    sprint: dict[str, Any],
    curriculum: dict[str, Any],
    sessions_data: dict[str, Any],
    mistakes_data: dict[str, Any],
    exams_data: dict[str, Any],
    checkins_data: dict[str, Any],
) -> dict[str, Any]:
    today = date.today()
    exam_d = date.fromisoformat(profile["student"]["exam_date"])
    days_to_exam = max(0, (exam_d - today).days)

    # Subject progress & ROI radar
    subject_summaries = []
    roi_candidates = []
    for subj in curriculum["subjects"]:
        topics = subj["topics"]
        avg_prog = round(sum(t["progress"] for t in topics) / max(1, len(topics)), 1)
        mastered_count = sum(1 for t in topics if t["progress"] >= 85)
        subject_summaries.append({
            "id": subj["id"],
            "name": subj["name"],
            "exam_type": subj["exam_type"],
            "question_count": subj["question_count"],
            "priority": subj["priority"],
            "rush_tag": subj["rush_tag"],
            "progress": avg_prog,
            "mastered_count": mastered_count,
            "total_topics": len(topics),
        })
        priority_boost = 1.35 if subj["priority"] == "critical" else (1.15 if subj["priority"] == "high" else 0.9)
        for t in topics:
            if t["progress"] < 85:
                score = round(t["roi"] * (100 - t["progress"]) * priority_boost / 100, 2)
                roi_candidates.append({
                    "subject": subj["name"],
                    "topic": t["name"],
                    "source": subj["source"],
                    "progress": t["progress"],
                    "roi": t["roi"],
                    "score": score,
                    "rush_tag": subj["rush_tag"],
                })

    roi_candidates.sort(key=lambda x: x["score"], reverse=True)

    # 35-day heatmap
    day_activity: dict[str, dict[str, Any]] = {}
    for s in sessions_data["sessions"]:
        d = s["date"]
        entry = day_activity.setdefault(d, {"questions": 0, "xp": 0})
        entry["questions"] += s.get("total_questions", 0)
        entry["xp"] += s.get("xp_earned", 0)

    for m in sprint["missions"]:
        if m.get("done") and m.get("completed_at"):
            d = m["completed_at"][:10]
            entry = day_activity.setdefault(d, {"questions": 0, "xp": 0})
            entry["xp"] += m.get("xp", 0)

    if profile["gamification"]["daily_load"].get("day_saved"):
        d = profile["gamification"]["daily_load"]["date"]
        entry = day_activity.setdefault(d, {"questions": 0, "xp": 0})
        entry["xp"] = max(entry["xp"], 25)

    heatmap = []
    for offset in range(34, -1, -1):
        d = (today - timedelta(days=offset)).isoformat()
        info = day_activity.get(d)
        level = 0
        if info:
            xp = info["xp"]
            if xp >= 160:
                level = 3
            elif xp >= 75:
                level = 2
            elif xp > 0:
                level = 1
        heatmap.append({
            "date": d,
            "level": level,
            "xp": info["xp"] if info else 0,
            "questions": info["questions"] if info else 0,
        })

    # Mistakes due today
    today_iso = today.isoformat()
    pending_mistakes = [m for m in mistakes_data["mistakes"] if m["status"] != "defeated"]
    due_mistakes = [m for m in pending_mistakes if (m.get("next_review_date") or today_iso) <= today_iso]
    reason_counts: dict[str, int] = {}
    for m in mistakes_data["mistakes"]:
        r = m.get("reason", "bilgi_eksigi")
        reason_counts[r] = reason_counts.get(r, 0) + 1

    # Latest nets vs targets
    tyt_exams = exams_data.get("tyt", [])
    ayt_exams = exams_data.get("ayt", [])
    latest_tyt = tyt_exams[-1]["total_net"] if tyt_exams else profile["student"]["baseline_tyt_est"]
    latest_ayt = ayt_exams[-1]["total_net"] if ayt_exams else profile["student"]["baseline_ayt_est"]

    # Accuracy across sessions & total focus minutes
    stats = profile["gamification"]["stats"]
    total_q = stats.get("total_questions", 0)
    accuracy = round((stats.get("total_correct", 0) / total_q) * 100, 1) if total_q > 0 else None
    total_focus_minutes = stats.get("total_focus_minutes", 0)
    if total_focus_minutes == 0 and sessions_data["sessions"]:
        total_focus_minutes = sum(int(s.get("minutes", 0)) for s in sessions_data["sessions"])

    feeling_counts = {"flow": 0, "grind": 0, "fog": 0}
    daily_mins_map: dict[str, dict[str, int]] = {}
    subject_mins_map: dict[str, dict[str, int]] = {}
    hour_mins_map: dict[int, int] = {}
    session_durations: list[int] = []

    for s in sessions_data["sessions"]:
        f = s.get("feeling")
        if f in feeling_counts:
            feeling_counts[f] += 1
        m = int(s.get("minutes", 0))
        d = s.get("date", today_iso)
        dm = daily_mins_map.setdefault(d, {"minutes": 0, "sessions": 0})
        dm["minutes"] += m
        dm["sessions"] += 1

        subj = s.get("subject", "Genel")
        sm = subject_mins_map.setdefault(subj, {"minutes": 0, "sessions": 0})
        sm["minutes"] += m
        sm["sessions"] += 1

        if m > 0:
            session_durations.append(m)
        hr = s.get("hour_of_day")
        if hr is not None:
            hour_mins_map[int(hr)] = hour_mins_map.get(int(hr), 0) + m

    daily_14d = []
    week_cutoff = (today - timedelta(days=6)).isoformat()
    week_minutes = 0
    for offset in range(13, -1, -1):
        d = (today - timedelta(days=offset)).isoformat()
        info = daily_mins_map.get(d, {"minutes": 0, "sessions": 0})
        daily_14d.append({"date": d, "minutes": info["minutes"], "sessions": info["sessions"]})
        if d >= week_cutoff:
            week_minutes += info["minutes"]

    today_minutes = daily_mins_map.get(today_iso, {"minutes": 0})["minutes"]
    total_subject_mins = max(1, sum(v["minutes"] for v in subject_mins_map.values()))
    by_subject = sorted(
        [
            {
                "subject": k,
                "minutes": v["minutes"],
                "sessions": v["sessions"],
                "pct": round((v["minutes"] / total_subject_mins) * 100, 1),
            }
            for k, v in subject_mins_map.items()
        ],
        key=lambda x: x["minutes"],
        reverse=True,
    )
    peak_hour = max(hour_mins_map.items(), key=lambda x: x[1])[0] if hour_mins_map else None
    focus_metrics = {
        "today_minutes": today_minutes,
        "week_minutes": week_minutes,
        "total_minutes": total_focus_minutes,
        "avg_session_minutes": round(sum(session_durations) / len(session_durations), 1) if session_durations else 0,
        "longest_session_minutes": max(session_durations) if session_durations else 0,
        "peak_hour": peak_hour,
        "daily_14d": daily_14d,
        "by_subject": by_subject,
    }

    # Burnout shield status
    dl = profile["gamification"]["daily_load"]
    load_pct = round((dl["points"] / max(1, dl["cap"])) * 100)
    if load_pct >= 105:
        burnout_state = "overheat"
        burnout_label = "🔥 Aşırı Isınma! Yarının enerjisini korumak için Akıllı Freni çek."
    elif load_pct >= 75:
        burnout_state = "peak"
        burnout_label = "⚡ Zirve Akış — İstediğin an Akıllı Fren (+30 XP, +25 NC) çekebilirsin."
    elif load_pct >= 35:
        burnout_state = "optimal"
        burnout_label = "🟢 Dengeli Ritim — Dopamin akışı sağlıklı."
    else:
        burnout_state = "warmup"
        burnout_label = "🧊 Isınma — Akış Kronometresini başlatıp kendi hızında ilerle."

    return {
        "today": today_iso,
        "days_to_exam": days_to_exam,
        "subject_summaries": subject_summaries,
        "roi_radar": roi_candidates[:5],
        "heatmap_35d": heatmap,
        "mistakes_pending": len(pending_mistakes),
        "mistakes_due_today": len(due_mistakes),
        "mistake_reasons": reason_counts,
        "latest_tyt_net": latest_tyt,
        "latest_ayt_net": latest_ayt,
        "tyt_gap": round(profile["student"]["target_tyt_net"] - latest_tyt, 2),
        "ayt_gap": round(profile["student"]["target_ayt_net"] - latest_ayt, 2),
        "overall_accuracy": accuracy,
        "total_focus_minutes": total_focus_minutes,
        "feeling_counts": feeling_counts,
        "focus_metrics": focus_metrics,
        "burnout": {
            "points": dl["points"],
            "cap": dl["cap"],
            "percent": load_pct,
            "state": burnout_state,
            "label": burnout_label,
            "can_pull_brake": (dl["points"] >= 75 and not dl.get("smart_brake_used", False)),
            "brake_used": dl.get("smart_brake_used", False),
        },
        "last_checkin": checkins_data["checkins"][-1] if checkins_data["checkins"] else None,
    }


def _read_master_plan_synced(curriculum: dict[str, Any]) -> dict[str, Any]:
    path = VAULT_DIR / "master_plan.json"
    if not path.exists():
        return {"zones": [], "saga_stones": [], "monthly_milestones": []}
    try:
        mp = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"zones": [], "saga_stones": [], "monthly_milestones": []}

    topic_map: dict[str, dict[str, Any]] = {}
    for subj in curriculum.get("subjects", []):
        for t in subj.get("topics", []):
            topic_map[t["id"]] = t

    for stone in mp.get("saga_stones", []):
        linked = stone.get("linked_topic_ids") or []
        if linked:
            progs = []
            defeated_all = True
            for tid in linked:
                t = topic_map.get(tid)
                if t:
                    p = int(t.get("progress", 0))
                    is_def = bool(t.get("boss", {}).get("defeated")) or p >= 100
                    progs.append(100 if is_def else p)
                    if not is_def:
                        defeated_all = False
            avg_prog = round(sum(progs) / len(progs)) if progs else 0
            stone["live_progress"] = 100 if stone.get("done") else avg_prog
            if progs and defeated_all:
                stone["done"] = True
        else:
            stone["live_progress"] = 100 if stone.get("done") else 0

    return mp


TR_WEEKDAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
TR_MONTHS_SHORT = [
    "", "Oca", "Şub", "Mar", "Nis", "May", "Haz",
    "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara",
]


def _mission_track(m: dict[str, Any]) -> str:
    """Groups sequential missions by course/topic track so redistribution never inverts prerequisite order."""
    tid = (m.get("topic_id") or "").strip()
    subj = (m.get("subject") or "").strip()
    if subj in ("TYT Genel Deneme", "AYT Genel Deneme"):
        return "fixed_exam"
    if tid in ("am_trigo", "am_polinom_parabol", "tm_geometri_vdk"):
        return tid
    if subj == "TYT Matematik":
        return "tyt_mat"
    if subj == "TYT Kimya":
        return "tyt_kimya"
    if subj == "TYT Dil Bilgisi":
        return "tyt_dilb"
    if subj == "AYT Kimya":
        return "ayt_kimya"
    if subj == "AYT Fizik":
        return "ayt_fizik"
    if subj == "AYT Biyoloji":
        return "ayt_biyo"
    return tid or subj or "general"


def _day_capacity(day: dict[str, Any]) -> int:
    """Weekday max 5 missions; protected exam days max 4; Sunday block max 7 (6–7 sa budget)."""
    tag = day.get("tag", "normal")
    if tag in ("weekend_rush", "weekend_block"):
        return 7
    if tag in ("weekend_exam", "castle"):
        return 4
    return 5


def _mission_sort_key(m: dict[str, Any], is_today: bool = False) -> tuple[int, int]:
    if is_today and int(m.get("in_progress_sec") or 0) > 0 and not m.get("done"):
        return (0, 0)
    if _mission_track(m) == "fixed_exam":
        return (1, 1 if "Analiz" in (m.get("title") or "") else 0)
    if m.get("category") != "micro":
        subj = m.get("subject") or ""
        return (2, 0 if subj.startswith("AYT") else 1)
    subj = m.get("subject") or ""
    return (3, 0 if "Geometri" in subj else 1)


def _trim_words(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ·—–-&+,:")
    return cut or text[:limit].strip()


def _short_mission_tag(m: dict[str, Any]) -> str:
    title = (m.get("title") or "").strip()
    clean = title.split("(")[0].strip()
    clean = clean.replace("Trigonometrik Denklemler", "Trigo").replace("Basit Harmonik Hareket", "BHH")
    if "—" in clean:
        left, right = [x.strip() for x in clean.split("—", 1)]
        if any(k in left for k in ("Geometri VDK", "Dil Bilgisi", "TYT Mat Problemler", "Orijinal Fasikül", "TYT Kimya Mikro Doz")):
            return _trim_words(right, 34)
        return _trim_words(f"{left} {right}", 36)
    return _trim_words(clean, 34)


def _refresh_day_theme(day: dict[str, Any]) -> None:
    """Keeps day theme_title aligned with its actual missions while preserving fixed exam/castle headings."""
    tag = day.get("tag", "normal")
    if tag in ("weekend_exam", "castle"):
        return
    ms = day.get("missions") or []
    if not ms:
        return
    main_tags = [_short_mission_tag(m) for m in ms if m.get("category") != "micro"][:2]
    micro_tags = [_short_mission_tag(m) for m in ms if m.get("category") == "micro"][:1]
    parts = main_tags + micro_tags
    if not parts:
        parts = [_short_mission_tag(m) for m in ms[:3]]
    joined = " + ".join(parts)
    if tag in ("weekend_rush", "weekend_block"):
        day["theme_title"] = f"HAFTA SONU AYT BLOK · {joined}"
    else:
        day["theme_title"] = joined


def _make_overflow_day(last_day: dict[str, Any], next_day_num: int) -> dict[str, Any]:
    next_d = date.fromisoformat(last_day["date"]) + timedelta(days=1)
    wd = TR_WEEKDAYS[next_d.weekday()]
    lbl = f"{next_d.day:02d} {TR_MONTHS_SHORT[next_d.month]}"
    tag = "weekend_block" if next_d.weekday() == 6 else "normal"
    return {
        "date": next_d.isoformat(),
        "day_num": next_day_num,
        "weekday_short": wd,
        "label": lbl,
        "tag": tag,
        "theme_title": "Devam & Telafi Günü",
        "note": "Önceki günlerden devreden görevler denge bozulmadan buraya yerleştirildi.",
        "missions": [],
        "est_minutes": 0,
    }


def _cascade_insert_mission(
    ds: dict[str, Any],
    future_days: list[dict[str, Any]],
    mission: dict[str, Any],
    force_today: bool = False,
) -> set[str]:
    """
    Track-preserving balanced redistribution:
      - Keeps sequential chapters/tests in strict chronological order
      - Pins in-progress paused missions to today (#1)
      - Never exceeds weekday cap (5) or overloads fixed exam days
      - Uses Sunday weekend blocks (6–7 sa budget) as natural shock absorbers
      - Appends clean continuation day(s) if the entire phase reaches capacity
    """
    touched: set[str] = set()
    cur_item = mission
    cur_track = _mission_track(cur_item)

    if force_today:
        idx = 0
    else:
        idx = next(
            (
                i
                for i, d in enumerate(future_days)
                if any(_mission_track(x) == cur_track and not x.get("done") for x in d.get("missions", []))
            ),
            None,
        )
        if idx is None:
            is_micro = cur_item.get("category") == "micro"
            idx = next(
                (
                    i
                    for i, d in enumerate(future_days)
                    if len(d.get("missions", [])) < _day_capacity(d)
                    and (is_micro or d.get("tag") not in ("weekend_exam", "castle"))
                ),
                0,
            )

    guard = 0
    max_steps = len(future_days) + 32
    while guard < max_steps:
        guard += 1
        if idx >= len(future_days):
            new_day = _make_overflow_day(ds["days"][-1], len(ds["days"]) + 1)
            ds["days"].append(new_day)
            future_days.append(new_day)

        day = future_days[idx]
        ms = day.setdefault("missions", [])

        if force_today and idx == 0:
            insert_pos = 0
        else:
            same_pos = next(
                (i for i, x in enumerate(ms) if _mission_track(x) == cur_track and not x.get("done")),
                None,
            )
            if same_pos is not None:
                insert_pos = same_pos
            elif cur_item.get("category") != "micro":
                first_micro = next((i for i, x in enumerate(ms) if x.get("category") == "micro"), len(ms))
                insert_pos = first_micro
            else:
                insert_pos = len(ms)

        ms.insert(insert_pos, cur_item)
        touched.add(day["date"])

        cap = _day_capacity(day)
        if len(ms) <= cap:
            break

        # Pick the mission to cascade forward (preferring the LAST mission of the same track!)
        bumped_idx = None
        for i in range(len(ms) - 1, -1, -1):
            cand = ms[i]
            if (
                cand.get("id") != cur_item.get("id")
                and not cand.get("done")
                and int(cand.get("in_progress_sec") or 0) <= 0
                and _mission_track(cand) == cur_track
                and _mission_track(cand) != "fixed_exam"
            ):
                bumped_idx = i
                break

        if bumped_idx is None:
            for prefer_same_cat in (True, False):
                for i in range(len(ms) - 1, -1, -1):
                    cand = ms[i]
                    if (
                        cand.get("id") != cur_item.get("id")
                        and not cand.get("done")
                        and int(cand.get("in_progress_sec") or 0) <= 0
                        and _mission_track(cand) != "fixed_exam"
                        and (not prefer_same_cat or cand.get("category") == cur_item.get("category"))
                    ):
                        bumped_idx = i
                        break
                if bumped_idx is not None:
                    break

        if bumped_idx is None:
            break

        bumped = ms.pop(bumped_idx)
        b_track = _mission_track(bumped)
        b_is_micro = bumped.get("category") == "micro"

        same_track_next = next(
            (
                j
                for j in range(idx + 1, len(future_days))
                if any(_mission_track(x) == b_track and not x.get("done") for x in future_days[j].get("missions", []))
            ),
            None,
        )

        # Check if an intermediate Sunday weekend block has open capacity before same_track_next
        upper_bound = same_track_next if same_track_next is not None else len(future_days)
        absorb_weekend = next(
            (
                k
                for k in range(idx + 1, upper_bound)
                if future_days[k].get("tag") in ("weekend_rush", "weekend_block")
                and len(future_days[k].get("missions", [])) < _day_capacity(future_days[k])
            ),
            None,
        )

        if absorb_weekend is not None:
            next_idx = absorb_weekend
        elif same_track_next is not None:
            next_idx = same_track_next
        else:
            open_slot = next(
                (
                    k
                    for k in range(idx + 1, len(future_days))
                    if len(future_days[k].get("missions", [])) < _day_capacity(future_days[k])
                    and (b_is_micro or future_days[k].get("tag") not in ("weekend_exam", "castle"))
                ),
                None,
            )
            next_idx = open_slot if open_slot is not None else len(future_days)

        cur_item = bumped
        cur_track = b_track
        idx = next_idx
        force_today = False

    return touched


def _sync_sprint_to_daily_day(sprint: dict[str, Any], ds: dict[str, Any], target_day: dict[str, Any]) -> None:
    days = ds.get("days", [])
    est = sum(int(x.get("est_minutes", 30)) for x in target_day.get("missions", []))
    target_day["est_minutes"] = est
    hrs = est // 60
    mins = est % 60
    est_lbl = f"{hrs} sa {mins} dk" if hrs > 0 else f"{mins} dk"

    ds["active_date"] = target_day["date"]
    sprint["mode"] = "daily"
    sprint["active_daily_date"] = target_day["date"]
    sprint["title"] = f"📅 {target_day['label']} {target_day['weekday_short']} (Gün {target_day['day_num']}/{len(days)}) — {target_day['theme_title']}"
    sprint["subtitle"] = target_day.get("note", "")
    sprint["day_label"] = f"Faz 0 · Gün {target_day['day_num']}/{len(days)} · ~{est_lbl}"
    sprint["missions"] = target_day.get("missions", [])


def _fmt_paused_mmss(sec: int) -> str:
    m, s = divmod(max(0, int(sec)), 60)
    return f"{m:02d}:{s:02d}"


def _reconcile_daily_schedule_for_today(force: bool = False) -> str | None:
    """
    Runs automatically once per calendar day (when last_reconciled_date != today):
      1) Inspects system date and past days (< today) in vault/daily_schedule.json.
      2) Detects incomplete & in-progress (vault/active_session.json) missions from past days.
      3) Redistributes missed missions smoothly into today..end without exceeding weekday caps
         (max 5 missions), preserving subject sequence & fixed exam dates.
      4) Pins any paused/in-progress mission to #1 on today's schedule.
      5) Advances active_date + vault/sprint.json automatically to today.
    """
    ds_path = VAULT_DIR / "daily_schedule.json"
    if not ds_path.exists():
        return None
    with LOCK:
        try:
            ds = json.loads(ds_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        days = ds.get("days") or []
        if not days:
            return None

        today = today_str()
        if not force and ds.get("last_reconciled_date") == today:
            return None

        sprint = read_vault("sprint")
        # Ensure any edits on the previously active daily date in sprint.json are preserved first
        if sprint.get("mode") == "daily" and sprint.get("active_daily_date"):
            adate = sprint["active_daily_date"]
            for d in days:
                if d.get("date") == adate and sprint.get("missions"):
                    d["missions"] = sprint["missions"]
                    d["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in d["missions"])
                    break

        # Strip legacy tier fields & "RUSH" mode wording across schedule
        for d in days:
            if isinstance(d.get("theme_title"), str) and "AYT RUSH" in d["theme_title"]:
                d["theme_title"] = d["theme_title"].replace("AYT RUSH", "AYT BLOK")
            for m in d.get("missions", []):
                m.pop("tier", None)

        # Read active/paused stopwatch from disk so in-progress missions get #1 priority
        active_sess = read_active_session()
        paused_map: dict[str, int] = {}
        af = active_sess.get("active_flow")
        if isinstance(af, dict) and af.get("mission_id") and int(af.get("accumulated_sec") or 0) > 0:
            paused_map[str(af["mission_id"])] = int(af["accumulated_sec"])
        for pk in active_sess.get("paused_park") or []:
            if isinstance(pk, dict) and pk.get("mission_id") and int(pk.get("accumulated_sec") or 0) > 0:
                paused_map.setdefault(str(pk["mission_id"]), int(pk["accumulated_sec"]))

        past_days = [d for d in days if d.get("date", "") < today]
        future_days = [d for d in days if d.get("date", "") >= today]
        if not future_days:
            ds["last_reconciled_date"] = today
            write_vault("daily_schedule", ds)
            return None

        # Collect missed / incomplete missions from all past days
        missed: list[dict[str, Any]] = []
        from_labels: list[str] = []
        for d in past_days:
            open_ms = [m for m in d.get("missions", []) if not m.get("done")]
            if open_ms:
                done_ms = [m for m in d.get("missions", []) if m.get("done")]
                d["missions"] = done_ms
                d["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in done_ms)
                d["rolled_out_count"] = int(d.get("rolled_out_count", 0)) + len(open_ms)
                lbl = d.get("label") or d["date"]
                if lbl not in from_labels:
                    from_labels.append(lbl)
                for m in open_ms:
                    item = dict(m)
                    item.pop("tier", None)
                    if not item.get("carried_from"):
                        item["carried_from"] = lbl
                    if item.get("id") in paused_map:
                        item["in_progress_sec"] = paused_map[item["id"]]
                    missed.append(item)

        # Annotate any mission already on today if it has paused progress
        for m in future_days[0].get("missions", []):
            if m.get("id") in paused_map and not m.get("done"):
                m["in_progress_sec"] = paused_map[m["id"]]

        # Deduplicate against already scheduled future missions
        existing_future_ids = {
            m.get("id") for d in future_days for m in d.get("missions", []) if m.get("id")
        }
        missed_unique = [m for m in missed if m.get("id") not in existing_future_ids]

        # Prioritize in-progress paused missions first, preserving chronological order otherwise
        missed_unique.sort(key=lambda m: (0 if int(m.get("in_progress_sec") or 0) > 0 else 1))

        touched_dates: set[str] = set()
        paused_promoted_label: str | None = None
        for m in missed_unique:
            is_paused = int(m.get("in_progress_sec") or 0) > 0
            if is_paused and not paused_promoted_label:
                paused_promoted_label = f"{_short_mission_tag(m)} [{_fmt_paused_mmss(int(m['in_progress_sec']))}]"
            touched = _cascade_insert_mission(ds, future_days, m, force_today=is_paused)
            touched_dates.update(touched)

        # Normalize ordering, step numbers, durations, and refreshed theme titles on touched days
        today_date = future_days[0]["date"]
        for d in future_days:
            is_td = d["date"] == today_date
            if d["date"] in touched_dates or is_td:
                d["missions"].sort(key=lambda x: _mission_sort_key(x, is_today=is_td))
            for step_i, item in enumerate(d.get("missions", []), start=1):
                item["order_step"] = step_i
            d["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in d.get("missions", []))
            if d["date"] in touched_dates:
                _refresh_day_theme(d)

        today_day = future_days[0]
        if missed_unique:
            src_str = ", ".join(from_labels)
            end_lbl = future_days[-1].get("label", future_days[-1]["date"])
            if paused_promoted_label:
                summary = (
                    f"{today_day['label']} senkronize · {src_str}'dan kalan {len(missed_unique)} görev "
                    f"({paused_promoted_label} #1) denge bozulmadan {today_day['label']}–{end_lbl} arasına dağıtıldı."
                )
            else:
                summary = (
                    f"{today_day['label']} senkronize · {src_str}'dan kalan {len(missed_unique)} görev "
                    f"denge bozulmadan {today_day['label']}–{end_lbl} arasına dağıtıldı."
                )
            today_day["note"] = (
                f"{src_str}'dan kalan yarım görev #1 sıraya alındı; 1'den {len(today_day['missions'])}'e sırayla ilerle."
                if paused_promoted_label
                else f"{src_str}'dan kalan eksikler plana dengeli dağıtıldı; sırayla ilerle."
            )
            ds["rollover_summary"] = summary
        else:
            summary = ""
            ds["rollover_summary"] = ""

        ds["last_reconciled_date"] = today
        _sync_sprint_to_daily_day(sprint, ds, today_day)

        # Strip legacy tier keys in sprint deferred_missions & weeks_data without losing any item
        for dm in sprint.get("deferred_missions") or []:
            dm.pop("tier", None)
        for wd in (sprint.get("weeks_data") or {}).values():
            for wm in wd.get("missions") or []:
                wm.pop("tier", None)

        write_vault("daily_schedule", ds)
        write_vault("sprint", sprint)
        return summary or None


def _read_daily_schedule() -> dict[str, Any]:
    path = VAULT_DIR / "daily_schedule.json"
    if not path.exists():
        return {"phase_id": "", "phase_title": "", "active_date": today_str(), "today_date": today_str(), "days": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["today_date"] = today_str()
        return data
    except Exception:
        return {"phase_id": "", "phase_title": "", "active_date": today_str(), "today_date": today_str(), "days": []}


def _read_video_playlists() -> dict[str, Any]:
    path = VAULT_DIR / "video_playlists.json"
    if not path.exists():
        return {"playlists": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"playlists": {}}


def _read_physical_books_toc() -> dict[str, Any]:
    path = VAULT_DIR / "physical_books_toc.json"
    if not path.exists():
        return {"books": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"books": {}}


def _parse_page_bounds(page_range: str | None) -> tuple[int | None, int | None]:
    if not page_range:
        return None, None
    m = re.search(r"s\.\s*(\d+)(?:\s*[–\-—]\s*(\d+))?", page_range, re.I)
    if not m:
        m = re.search(r"sayfa\s*(\d+)(?:\s*[–\-—]\s*(\d+))?", page_range, re.I)
    if not m:
        return None, None
    p0 = int(m.group(1))
    p1 = int(m.group(2)) if m.group(2) else p0
    return p0, max(p0, p1)


def resolve_geo_videos_for_pages(page_range: str | None = None) -> list[dict[str, Any]]:
    vp = _read_video_playlists()
    pl = (vp.get("playlists") or {}).get("kenan_kara_50_gun_geometri") or {}
    vids = pl.get("videos") or []
    if not vids:
        return []
    p0, p1 = _parse_page_bounds(page_range)
    if p0 is None:
        toc = _read_physical_books_toc()
        kk = (toc.get("books") or {}).get("kenan_kara_geometri_vdk") or {}
        p0 = int(kk.get("next_page") or 9)
        p1 = p0
    matches = [
        {
            "index": v["index"],
            "video_id": v["video_id"],
            "short_title": v["short_title"],
            "title": v["title"],
            "duration": v["duration"],
            "camp_day": v["camp_day"],
            "page_start": v["page_start"],
            "page_end": v["page_end"],
            "page_range_label": v["page_range_label"],
            "url": v["url"],
        }
        for v in vids
        if v.get("page_start") is not None
        and v.get("page_end") is not None
        and v["page_start"] <= p1
        and v["page_end"] >= p0
    ]
    return matches


def _advance_geo_checkpoint_if_needed(mission: dict[str, Any] | None) -> None:
    if not mission or mission.get("topic_id") != "tm_geometri_vdk":
        return
    _, p1 = _parse_page_bounds(mission.get("page_range"))
    if not p1:
        return
    toc_path = VAULT_DIR / "physical_books_toc.json"
    if not toc_path.exists():
        return
    try:
        toc = json.loads(toc_path.read_text(encoding="utf-8"))
        kk = (toc.get("books") or {}).get("kenan_kara_geometri_vdk")
        if kk and p1 > int(kk.get("last_completed_page") or 0):
            kk["last_completed_page"] = p1
            kk["next_page"] = min(282, p1 + 1)
            kk["checkpoint_updated_at"] = today_str()
            write_vault("physical_books_toc", toc)
    except Exception:
        pass


def _collect_unread_notes(sessions: dict[str, Any]) -> list[dict[str, Any]]:
    """Returns session notes explicitly flagged as note_processed=False for coach/UI inbox."""
    out: list[dict[str, Any]] = []
    for s in reversed(sessions.get("sessions", [])):
        txt = (s.get("note") or "").strip()
        if txt and s.get("note_processed") is False:
            out.append({
                "id": s.get("id"),
                "date": s.get("date"),
                "subject": s.get("subject"),
                "topic": s.get("topic"),
                "page_range": s.get("page_range"),
                "outcome": s.get("mission_outcome", "done"),
                "note": txt,
            })
    return out


def resolve_session_notes(session_ids: list[str] | None = None) -> dict[str, Any]:
    """Marks unread session notes as processed so the inbox badge clears cleanly."""
    with LOCK:
        sessions_data = read_vault("sessions")
        id_set = set(session_ids) if session_ids else None
        count = 0
        for s in sessions_data.get("sessions", []):
            if s.get("note_processed") is False and (id_set is None or s.get("id") in id_set):
                s["note_processed"] = True
                s["note_processed_at"] = now_iso()
                count += 1
        if count:
            write_vault("sessions", sessions_data)
        return {"ok": True, "resolved_count": count, "state": get_full_state()}


def get_full_state() -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        notices = _ensure_today_rollover(profile)
        if notices:
            write_vault("profile", profile)
        rollover_notice = _reconcile_daily_schedule_for_today(force=False)
        if rollover_notice:
            notices.append(rollover_notice)
        sprint = read_vault("sprint")
        curriculum = read_vault("curriculum")
        economy = read_vault("economy")
        sessions = read_vault("sessions")
        mistakes = read_vault("mistakes")
        exams = read_vault("exams")
        checkins = read_vault("checkins")
        master_plan = _read_master_plan_synced(curriculum)
        daily_schedule = _read_daily_schedule()
        video_playlists = _read_video_playlists()
        physical_books_toc = _read_physical_books_toc()

        analytics = compute_analytics(profile, sprint, curriculum, sessions, mistakes, exams, checkins)
        mastery_state = None
        try:
            import mastery_engine  # local sibling module
            mastery_state = mastery_engine.get_mastery_state()
        except Exception:
            mastery_state = {"test_reviews": [], "weak_patterns": [], "quizzes": [], "analytics": {}}
        auto_status = None
        try:
            import auto_pipeline  # local sibling module
            auto_status = auto_pipeline.get_status()
        except Exception:
            auto_status = {"ok": True, "enabled": True, "pending_queue": [], "events": []}

        return {
            "version": get_vault_version(),
            "notices": notices,
            "unread_notes": _collect_unread_notes(sessions),
            "auto_status": auto_status,
            "profile": profile,
            "sprint": sprint,
            "curriculum": curriculum,
            "economy": economy,
            "sessions": sessions,
            "mistakes": mistakes,
            "exams": exams,
            "checkins": checkins,
            "mastery": mastery_state,
            "master_plan": master_plan,
            "daily_schedule": daily_schedule,
            "video_playlists": video_playlists,
            "physical_books_toc": physical_books_toc,
            "analytics": analytics,
        }


# ---------------------------------------------------------------------------
# Mutating Actions (Used identically by REST API and AI Coach CLI)
# ---------------------------------------------------------------------------


def toggle_phone_lock(active: bool | None = None) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        _ensure_today_rollover(profile)
        cur = bool(profile["gamification"].get("phone_lock_active", False))
        new_val = (not cur) if active is None else bool(active)
        profile["gamification"]["phone_lock_active"] = new_val
        write_vault("profile", profile)
        return {"ok": True, "phone_lock_active": new_val, "state": get_full_state()}


def complete_spark() -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        _ensure_today_rollover(profile)

        profile["gamification"]["stats"]["total_sparks"] += 1
        profile["gamification"]["daily_load"]["spark_completed_today"] = True
        reward = _grant_rewards(
            profile,
            economy,
            base_xp=25,
            base_gold=15,
            apply_phone_buff=True,
            load_points=10,
            counts_for_day=True,
        )
        b = _unlock_badge(profile, "first_spark")
        if b:
            reward["unlocked_badges"].append(b)

        write_vault("profile", profile)
        write_vault("economy", economy)
        return {"ok": True, "reward": reward, "state": get_full_state()}


def toggle_mission(mission_id: str) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        sprint = read_vault("sprint")
        curriculum = read_vault("curriculum")
        economy = read_vault("economy")
        _ensure_today_rollover(profile)

        target = next((m for m in sprint["missions"] if m["id"] == mission_id), None)
        if not target:
            raise ValueError(f"Mission not found: {mission_id}")

        reward = None
        boss_event = None
        if not target["done"]:
            target["done"] = True
            target["completed_at"] = now_iso()
            target.pop("in_progress_sec", None)
            _advance_geo_checkpoint_if_needed(target)
            reward = _grant_rewards(
                profile,
                economy,
                base_xp=target["xp"],
                base_gold=target["gold"],
                apply_phone_buff=True,
                load_points=target.get("load_points", 20),
                counts_for_day=True,
            )
            boss_event = _damage_boss(
                curriculum, profile, economy, target.get("boss_id"), target.get("boss_damage", 0)
            )
        else:
            # Allow unchecking cleanly (reverts daily load & mission state without crashing)
            target["done"] = False
            target["completed_at"] = None
            dl = profile["gamification"]["daily_load"]
            dl["points"] = max(0, dl["points"] - target.get("load_points", 20))

        write_vault("profile", profile)
        _sync_active_week_missions(sprint)
        write_vault("sprint", sprint)
        write_vault("curriculum", curriculum)
        write_vault("economy", economy)
        return {
            "ok": True,
            "mission": target,
            "reward": reward,
            "boss_event": boss_event,
            "state": get_full_state(),
        }


def _sync_active_week_missions(sprint: dict[str, Any]) -> None:
    """Keeps either daily_schedule[active_date] OR weeks_data[active_week] synchronized with sprint['missions'] so progress never drops."""
    if sprint.get("mode") == "daily" and sprint.get("active_daily_date"):
        ds_path = VAULT_DIR / "daily_schedule.json"
        if ds_path.exists():
            try:
                ds = json.loads(ds_path.read_text(encoding="utf-8"))
                adate = sprint.get("active_daily_date")
                for d in ds.get("days", []):
                    if d.get("date") == adate:
                        d["missions"] = sprint.get("missions", [])
                        d["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in d["missions"])
                        break
                write_vault("daily_schedule", ds)
            except Exception:
                pass
        return

    wkey = str(sprint.get("sprint_number", 1))
    wdata = sprint.get("weeks_data")
    if isinstance(wdata, dict) and wkey in wdata:
        wdata[wkey]["missions"] = sprint.get("missions", [])
        wdata[wkey]["title"] = sprint.get("title", wdata[wkey].get("title", ""))
        wdata[wkey]["subtitle"] = sprint.get("subtitle", wdata[wkey].get("subtitle", ""))
        wdata[wkey]["day_label"] = sprint.get("day_label", wdata[wkey].get("day_label", ""))


def select_daily_date(date_str: str) -> dict[str, Any]:
    """Switches the live Command Center mission board to a specific day in daily_schedule.json without losing any progress."""
    with LOCK:
        sprint = read_vault("sprint")
        _sync_active_week_missions(sprint)

        ds_path = VAULT_DIR / "daily_schedule.json"
        if not ds_path.exists():
            raise ValueError("daily_schedule.json bulunamadı.")
        ds = json.loads(ds_path.read_text(encoding="utf-8"))
        days = ds.get("days", [])
        target_day = next((d for d in days if d.get("date") == date_str), None)
        if not target_day:
            raise ValueError(f"Tarih bulunamadı: {date_str}")

        ds["active_date"] = date_str
        est = sum(int(x.get("est_minutes", 30)) for x in target_day.get("missions", []))
        target_day["est_minutes"] = est
        hrs = est // 60
        mins = est % 60
        est_lbl = f"{hrs} sa {mins} dk" if hrs > 0 else f"{mins} dk"

        sprint["mode"] = "daily"
        sprint["active_daily_date"] = date_str
        sprint["title"] = f"📅 {target_day['label']} {target_day['weekday_short']} (Gün {target_day['day_num']}/{len(days)}) — {target_day['theme_title']}"
        sprint["subtitle"] = target_day.get("note", "")
        sprint["day_label"] = f"Faz 0 · Gün {target_day['day_num']}/{len(days)} · ~{est_lbl}"
        sprint["missions"] = target_day.get("missions", [])

        write_vault("daily_schedule", ds)
        write_vault("sprint", sprint)
        return {
            "ok": True,
            "date": date_str,
            "day": target_day,
            "state": get_full_state(),
        }


def carry_over_day(from_date: str) -> dict[str, Any]:
    """Redistributes incomplete missions from from_date cleanly into upcoming days without overloading tomorrow."""
    with LOCK:
        sprint = read_vault("sprint")
        _sync_active_week_missions(sprint)

        ds_path = VAULT_DIR / "daily_schedule.json"
        if not ds_path.exists():
            raise ValueError("daily_schedule.json bulunamadı.")
        ds = json.loads(ds_path.read_text(encoding="utf-8"))
        days = ds.get("days", [])
        idx = next((i for i, d in enumerate(days) if d.get("date") == from_date), None)
        if idx is None:
            raise ValueError(f"Tarih bulunamadı: {from_date}")
        if idx >= len(days) - 1:
            return {"ok": False, "error": "Son gün — aktarılacak sonraki gün yok.", "state": get_full_state()}

        src_day = days[idx]
        remaining = [m for m in src_day.get("missions", []) if not m.get("done")]
        if not remaining:
            return {"ok": False, "error": "Bu günde sarkıtılacak açık görev yok — hepsi bitmiş!", "state": get_full_state()}

        kept = [m for m in src_day.get("missions", []) if m.get("done")]
        src_day["missions"] = kept
        src_day["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in kept)
        src_day["rolled_out_count"] = int(src_day.get("rolled_out_count", 0)) + len(remaining)

        future_days = days[idx + 1:]
        existing_ids = {m.get("id") for d in future_days for m in d.get("missions", []) if m.get("id")}
        touched_dates: set[str] = set()
        for item in remaining:
            if item.get("id") not in existing_ids:
                moved = dict(item)
                moved.pop("tier", None)
                if not moved.get("carried_from"):
                    moved["carried_from"] = src_day.get("label", from_date)
                touched = _cascade_insert_mission(ds, future_days, moved, force_today=False)
                touched_dates.update(touched)
                existing_ids.add(moved.get("id"))

        dst_day = future_days[0]
        for d in future_days:
            if d["date"] in touched_dates:
                d["missions"].sort(key=lambda x: _mission_sort_key(x, is_today=False))
                _refresh_day_theme(d)
            for step_i, item in enumerate(d.get("missions", []), start=1):
                item["order_step"] = step_i
            d["est_minutes"] = sum(int(x.get("est_minutes", 30)) for x in d.get("missions", []))

        ds["rollover_summary"] = (
            f"{src_day.get('label', from_date)} gününden kalan {len(remaining)} görev "
            f"denge bozulmadan {dst_day['label']}–{future_days[-1]['label']} arasına dağıtıldı."
        )
        _sync_sprint_to_daily_day(sprint, ds, dst_day)

        write_vault("daily_schedule", ds)
        write_vault("sprint", sprint)
        return {
            "ok": True,
            "moved_count": len(remaining),
            "to_date": dst_day["date"],
            "to_label": dst_day["label"],
            "state": get_full_state(),
        }


def switch_sprint_week(week_num: int) -> dict[str, Any]:
    """
    Switches the active week in the 4-week campaign rotation WITHOUT deleting any progress
    or missions — saves current week state back into weeks_data and loads the chosen week!
    """
    w = int(week_num)
    if w not in (1, 2, 3, 4):
        raise ValueError("Hafta 1 ile 4 arasında olmalı.")
    with LOCK:
        sprint = read_vault("sprint")
        curriculum = read_vault("curriculum")

        # Save current active missions (daily OR weekly) before switching
        _sync_active_week_missions(sprint)

        wdata = sprint.get("weeks_data") or {}
        target = wdata.get(str(w))
        if not target:
            raise ValueError(f"Hafta {w} görev paketi bulunamadı.")

        sprint["mode"] = "weekly"
        sprint["sprint_number"] = w
        sprint["active_sprint_id"] = target.get("sprint_id", f"sprint_{w}")
        sprint["title"] = target.get("title", f"Hafta {w}")
        sprint["subtitle"] = target.get("subtitle", "")
        sprint["day_label"] = target.get("day_label", f"Hafta {w}")
        sprint["missions"] = target.get("missions", [])

        for r in sprint.get("rush_rotation", []):
            if int(r.get("week", 0)) == w:
                r["status"] = "active"
            elif r.get("status") == "active":
                r["status"] = "queued"

        target_boss = target.get("boss_id")
        if target_boss:
            for bf in curriculum.get("boss_fights", []):
                if bf["id"] == target_boss:
                    bf["status"] = "active"
                elif bf.get("status") == "active":
                    bf["status"] = "queued"

        write_vault("sprint", sprint)
        write_vault("curriculum", curriculum)
        return {
            "ok": True,
            "week": w,
            "title": sprint["title"],
            "state": get_full_state(),
        }


def log_session(
    subject: str,
    source: str,
    topic: str,
    correct: int,
    wrong: int,
    blank: int = 0,
    minutes: int = 20,
    mode: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        curriculum = read_vault("curriculum")
        economy = read_vault("economy")
        sessions_data = read_vault("sessions")
        _ensure_today_rollover(profile)

        total_q = max(0, correct) + max(0, wrong) + max(0, blank)
        net = round(correct - (wrong * 0.25), 2)
        used_mode = mode or "standard"
        accuracy = round((correct / total_q) * 100, 1) if total_q > 0 else 0.0

        # Fair, dopamine-friendly XP formula (effort + volume, not punishing mistakes!)
        base_xp = max(25, min(180, total_q * 3 + minutes))
        base_gold = max(15, min(110, int(round(base_xp * 0.65))))
        load_pts = max(10, min(40, int(round(minutes * 0.85))))

        reward = _grant_rewards(
            profile,
            economy,
            base_xp=base_xp,
            base_gold=base_gold,
            apply_phone_buff=True,
            load_points=load_pts,
            counts_for_day=True,
        )

        # Auto-damage relevant boss if studying AYT Kimya / Biyoloji / Fizik / Mat
        boss_map = {
            "AYT Kimya": "boss_organic",
            "AYT Biyoloji": "boss_bio_systems",
            "AYT Fizik": "boss_bhh",
            "AYT Matematik": "boss_turev_integral",
        }
        boss_event = None
        if subject in boss_map and total_q >= 5:
            dmg = min(20, max(5, total_q // 2))
            boss_event = _damage_boss(curriculum, profile, economy, boss_map[subject], dmg)

        stats = profile["gamification"]["stats"]
        stats["total_questions"] += total_q
        stats["total_correct"] += max(0, correct)
        stats["total_wrong"] += max(0, wrong)
        stats["total_sessions"] += 1

        entry = {
            "id": f"ses_{uuid.uuid4().hex[:8]}",
            "date": today_str(),
            "timestamp": now_iso(),
            "subject": subject,
            "source": source,
            "topic": topic,
            "correct": correct,
            "wrong": wrong,
            "blank": blank,
            "total_questions": total_q,
            "net": net,
            "accuracy": accuracy,
            "minutes": minutes,
            "mode": used_mode,
            "phone_lock": profile["gamification"]["phone_lock_active"],
            "xp_earned": reward["xp_gain"],
            "gold_earned": reward["gold_gain"],
            "note": note,
        }
        sessions_data["sessions"].append(entry)

        write_vault("profile", profile)
        write_vault("curriculum", curriculum)
        write_vault("economy", economy)
        write_vault("sessions", sessions_data)
    return {
        "ok": True,
        "session": entry,
        "reward": reward,
        "boss_event": boss_event,
        "state": get_full_state(),
    }


def _find_topic_for_combat(
    curriculum: dict[str, Any],
    topic_id: str | None,
    subject: str,
    topic_text: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Resolves the exact curriculum topic & its personal Boss for combat damage."""
    if topic_id:
        for subj in curriculum["subjects"]:
            for t in subj["topics"]:
                if t["id"] == topic_id:
                    return subj, t

    # Fuzzy match by subject + topic text
    t_low = (topic_text or "").lower()
    s_low = (subject or "").lower()
    best_pair = (None, None)
    best_score = 0
    for subj in curriculum["subjects"]:
        subj_match = s_low in subj["name"].lower() or subj["name"].lower() in s_low or (
            "tyt" in s_low and subj["id"] == "tyt_mikro"
        )
        for t in subj["topics"]:
            words = [w for w in t["name"].lower().replace("(", " ").replace(")", " ").replace("-", " ").split() if len(w) >= 4]
            hits = sum(1 for w in words if w in t_low)
            score = hits * 3 + (2 if subj_match else 0)
            if hits > 0 and score > best_score:
                best_score = score
                best_pair = (subj, t)
    if best_pair[1] is not None:
        return best_pair

    # Fallback: first undefeated topic in matching subject
    for subj in curriculum["subjects"]:
        if s_low in subj["name"].lower() or ("tyt" in s_low and subj["id"] == "tyt_mikro"):
            undefeated = next((t for t in subj["topics"] if t.get("boss", {}).get("hp_current", 100) > 0), None)
            if undefeated:
                return subj, undefeated
    return None, None


def _strike_topic_boss(
    curriculum: dict[str, Any],
    profile: dict[str, Any],
    economy: dict[str, Any],
    topic_id: str | None,
    subject: str,
    topic_text: str,
    base_damage: int,
    feeling: str = "flow",
    kill_boss: bool = False,
) -> dict[str, Any] | None:
    subj, topic = _find_topic_for_combat(curriculum, topic_id, subject, topic_text)
    if not topic or "boss" not in topic:
        return None

    boss = topic["boss"]
    hp_before = int(boss.get("hp_current", 100))
    hp_max = int(boss.get("hp_max", 100))

    # Combat multiplier based on feeling + phone lock buff
    is_crit = False
    hit_label = "TEMİZ DARBE"
    mult = 1.15
    if feeling == "grind":
        mult = 1.4
        is_crit = True
        hit_label = "KRİTİK VURUŞ!"
    elif feeling == "fog":
        mult = 0.85
        hit_label = "ZIRH KIRMA"

    if profile["gamification"].get("phone_lock_active"):
        mult *= 1.2

    if kill_boss and hp_before > 0:
        dmg = hp_before
        hp_after = 0
        is_crit = True
        hit_label = "SON DARBE!"
    else:
        dmg = max(10, min(65, int(round(base_damage * mult))))
        hp_after = max(0, hp_before - dmg)
    boss["hp_current"] = hp_after

    # Sync topic mastery progress directly to Boss HP drained!
    new_prog = min(100, max(int(topic.get("progress", 0)), round(((hp_max - hp_after) / max(1, hp_max)) * 100)))
    topic["progress"] = new_prog
    topic["status"] = "mastered" if new_prog >= 85 else ("in_progress" if new_prog > 0 else "not_started")

    just_defeated = False
    bounty_xp = 0
    bounty_gold = 0
    if hp_after == 0 and not boss.get("defeated"):
        boss["defeated"] = True
        just_defeated = True
        bounty_xp = int(boss.get("reward_xp", 200))
        bounty_gold = int(boss.get("reward_gold", 100))
        _grant_rewards(profile, economy, bounty_xp, bounty_gold, apply_phone_buff=False)

    return {
        "topic_id": topic["id"],
        "topic_name": topic["name"],
        "subject": subj["name"] if subj else subject,
        "realm_name": subj.get("realm_name", "") if subj else "",
        "boss_name": boss["name"],
        "boss_tier": boss.get("tier", "Boss"),
        "boss_emblem": boss.get("emblem", "dragon"),
        "hp_before": hp_before,
        "hp_after": hp_after,
        "hp_max": hp_max,
        "damage": dmg,
        "is_crit": is_crit,
        "hit_label": hit_label,
        "defeated": just_defeated,
        "bounty_xp": bounty_xp,
        "bounty_gold": bounty_gold,
    }


def log_flow_session(
    subject: str,
    source: str,
    topic: str,
    duration_seconds: int,
    feeling: str = "flow",
    note: str = "",
    mission_id: str | None = None,
    complete_mission: bool = True,
    topic_id: str | None = None,
    started_at: str | None = None,
    ended_at: str | None = None,
    paused_seconds: int = 0,
    kill_boss: bool = False,
    mission_outcome: str = "done",
    stopped_page: str | None = None,
    page_range: str | None = None,
    client_date: str | None = None,
) -> dict[str, Any]:
    """Zero-pressure Count-UP Flow Stopwatch session logger with done/partial/skip outcomes."""
    if feeling not in ("flow", "grind", "fog"):
        feeling = "flow"
    outcome = (mission_outcome or ("done" if complete_mission else "partial")).strip().lower()
    if outcome not in ("done", "partial", "skip"):
        outcome = "done" if complete_mission else "partial"
    if outcome != "done":
        complete_mission = False
        kill_boss = False
    with LOCK:
        profile = read_vault("profile")
        sprint = read_vault("sprint")
        curriculum = read_vault("curriculum")
        economy = read_vault("economy")
        sessions_data = read_vault("sessions")
        mistakes_data = read_vault("mistakes")
        _ensure_today_rollover(profile)

        sec = max(5 if outcome == "skip" else 10, int(duration_seconds))
        mins = 0 if outcome == "skip" else max(1, int(round(sec / 60)))
        used_mode = "standard"

        spark_unlocked = False
        if outcome == "skip":
            reward = {
                "xp_gain": 0,
                "gold_gain": 0,
                "phone_multiplier": 1.0,
                "leveled_up": False,
                "new_level": profile["gamification"]["level"],
                "unlocked_badges": [],
            }
        else:
            # Fair time + deep-effort XP (never punishes taking 15 mins to truly understand a question!)
            base_xp = max(20, min(180, int(round(mins * 3.0))))
            base_gold = max(12, min(115, int(round(base_xp * 0.65))))

            if sec >= 180 and not profile["gamification"]["daily_load"].get("spark_completed_today"):
                profile["gamification"]["daily_load"]["spark_completed_today"] = True
                profile["gamification"]["stats"]["total_sparks"] += 1
                base_xp += 25
                base_gold += 15
                spark_unlocked = True

            # Peak neural plasticity bonus when user struggled & resolved it
            if feeling == "grind":
                base_xp += 15
                base_gold += 10
            elif feeling == "fog":
                base_xp += 10
                base_gold += 8

            load_pts = max(8, min(45, int(round(mins * 0.9))))

            reward = _grant_rewards(
                profile,
                economy,
                base_xp=base_xp,
                base_gold=base_gold,
                apply_phone_buff=True,
                load_points=load_pts,
                counts_for_day=True,
            )
            if spark_unlocked:
                b = _unlock_badge(profile, "first_spark")
                if b:
                    reward["unlocked_badges"].append(b)

        # Linked mission update (done / partial / skip)
        mission_completed = False
        mission_boss_dmg = 0
        resolved_topic_id = topic_id
        resolved_page_range = (page_range or "").strip() or None
        clean_stopped_page = (stopped_page or "").strip() or None
        if mission_id:
            target_m = next((m for m in sprint["missions"] if m["id"] == mission_id), None)
            if target_m:
                if not resolved_topic_id:
                    resolved_topic_id = target_m.get("topic_id")
                if not resolved_page_range:
                    resolved_page_range = target_m.get("page_range")
                if outcome == "done" and not target_m["done"]:
                    target_m["done"] = True
                    target_m["completed_at"] = now_iso()
                    target_m.pop("in_progress_sec", None)
                    target_m.pop("stopped_page", None)
                    _advance_geo_checkpoint_if_needed(target_m)
                    mission_completed = True
                    mission_boss_dmg = int(target_m.get("boss_damage", 0))
                elif outcome == "partial" and not target_m["done"]:
                    target_m["in_progress_sec"] = int(target_m.get("in_progress_sec", 0)) + sec
                    if clean_stopped_page:
                        target_m["stopped_page"] = clean_stopped_page
                    if note.strip():
                        target_m["last_note"] = note.strip()
                elif outcome == "skip" and not target_m["done"]:
                    target_m["done"] = True
                    target_m["skipped"] = True
                    target_m["completed_at"] = now_iso()
                    target_m.pop("in_progress_sec", None)
                    if note.strip():
                        target_m["last_note"] = note.strip()
                    mission_completed = True

        # Strike the exact Topic Boss with MMORPG combat calculation (skip deals 0 damage)
        boss_event = None
        combat_event = None
        if outcome != "skip":
            base_dmg = max(14, min(42, int(round(mins * 1.45))))
            combat_event = _strike_topic_boss(
                curriculum, profile, economy, resolved_topic_id, subject, topic, base_dmg, feeling, kill_boss=kill_boss
            )

            # Also chip regional Raid Boss HP in sync
            boss_map = {
                "AYT Kimya": "boss_organic",
                "AYT Biyoloji": "boss_bio_systems",
                "AYT Fizik": "boss_bhh",
                "AYT Matematik": "boss_turev_integral",
            }
            if subject in boss_map:
                dmg = max(mission_boss_dmg, min(20, max(6, mins // 2)))
                boss_event = _damage_boss(curriculum, profile, economy, boss_map[subject], dmg)

        # If feeling == 'fog' (Tekrar Lazım), auto-queue a 2-day revisit card in Loot Vault
        revisit_created = False
        if feeling == "fog" and outcome != "skip":
            revisit_date = (date.today() + timedelta(days=2)).isoformat()
            mistakes_data["mistakes"].append({
                "id": f"err_{uuid.uuid4().hex[:8]}",
                "created_at": today_str(),
                "subject": subject,
                "topic": topic or subject,
                "source": source or "Akış Oturumu",
                "reason": "tekrar_lazim",
                "note": note.strip() or f"Akış oturumunda ({mins} dk) kafa yaktı — 2 gün sonra sakin kafayla tekrar bak.",
                "stage": 0,
                "status": "pending",
                "next_review_date": revisit_date,
                "history": [],
            })
            revisit_created = True

        stats = profile["gamification"]["stats"]
        stats["total_focus_minutes"] = stats.get("total_focus_minutes", 0) + mins
        stats["total_sessions"] += 1

        end_ts = ended_at or now_iso()
        start_ts = started_at or (datetime.now() - timedelta(seconds=sec)).isoformat(timespec="seconds")
        try:
            hour_of_day = datetime.fromisoformat(start_ts).hour
        except Exception:
            hour_of_day = datetime.now().hour

        session_date = today_str()
        if client_date and len(str(client_date)) >= 10:
            try:
                parsed_cd = date.fromisoformat(str(client_date)[:10])
                if abs((date.today() - parsed_cd).days) <= 90:
                    session_date = parsed_cd.isoformat()
            except ValueError:
                pass

        entry = {
            "id": f"flw_{uuid.uuid4().hex[:8]}",
            "kind": "flow",
            "date": session_date,
            "timestamp": end_ts,
            "started_at": start_ts,
            "ended_at": end_ts,
            "hour_of_day": hour_of_day,
            "subject": subject,
            "source": source,
            "topic": topic,
            "topic_id": combat_event["topic_id"] if combat_event else resolved_topic_id,
            "boss_name": combat_event["boss_name"] if combat_event else None,
            "damage_dealt": combat_event["damage"] if combat_event else 0,
            "boss_slain": bool(combat_event and combat_event.get("defeated")),
            "duration_seconds": sec,
            "paused_seconds": max(0, int(paused_seconds)),
            "minutes": mins,
            "feeling": feeling,
            "mode": used_mode,
            "phone_lock": profile["gamification"]["phone_lock_active"],
            "xp_earned": reward["xp_gain"],
            "gold_earned": reward["gold_gain"],
            "mission_completed": mission_completed,
            "mission_outcome": outcome,
            "page_range": resolved_page_range,
            "stopped_page": clean_stopped_page,
            "note": note.strip(),
            "note_processed": False if note.strip() else None,
        }
        sessions_data["sessions"].append(entry)

        write_vault("profile", profile)
        _sync_active_week_missions(sprint)
        write_vault("sprint", sprint)
        write_vault("curriculum", curriculum)
        write_vault("economy", economy)
        write_vault("sessions", sessions_data)
        if revisit_created:
            write_vault("mistakes", mistakes_data)
        clear_active_flow(keep_park=True)

        return {
            "ok": True,
            "session": entry,
            "reward": reward,
            "boss_event": boss_event,
            "combat_event": combat_event,
            "spark_unlocked": spark_unlocked,
            "revisit_created": revisit_created,
            "mission_outcome": outcome,
            "state": get_full_state(),
        }


def add_mistake(
    subject: str,
    topic: str,
    source: str,
    reason: str,
    note: str,
) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        mistakes_data = read_vault("mistakes")
        _ensure_today_rollover(profile)

        tomorrow = (date.today() + timedelta(days=SPACED_REP_DAYS[0])).isoformat()
        item = {
            "id": f"err_{uuid.uuid4().hex[:8]}",
            "created_at": today_str(),
            "subject": subject,
            "topic": topic,
            "source": source,
            "reason": reason,
            "note": note,
            "stage": 0,
            "status": "pending",
            "next_review_date": tomorrow,
            "history": [],
        }
        mistakes_data["mistakes"].append(item)

        profile["gamification"]["stats"]["total_mistakes_looted"] += 1
        reward = _grant_rewards(
            profile,
            economy,
            base_xp=15,
            base_gold=10,
            apply_phone_buff=True,
            load_points=4,
            counts_for_day=False,
        )
        if profile["gamification"]["stats"]["total_mistakes_looted"] >= 10:
            b = _unlock_badge(profile, "loot_hunter_10")
            if b:
                reward["unlocked_badges"].append(b)

        write_vault("profile", profile)
        write_vault("economy", economy)
        write_vault("mistakes", mistakes_data)
        return {"ok": True, "mistake": item, "reward": reward, "state": get_full_state()}


def review_mistake(mistake_id: str, success: bool) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        mistakes_data = read_vault("mistakes")
        _ensure_today_rollover(profile)

        item = next((m for m in mistakes_data["mistakes"] if m["id"] == mistake_id), None)
        if not item:
            raise ValueError(f"Mistake not found: {mistake_id}")

        item["history"].append({"date": today_str(), "success": success})
        if success:
            next_stage = item["stage"] + 1
            if next_stage >= len(SPACED_REP_DAYS):
                item["stage"] = next_stage
                item["status"] = "defeated"
                item["next_review_date"] = None
                profile["gamification"]["stats"]["total_mistakes_defeated"] += 1
                reward = _grant_rewards(profile, economy, base_xp=30, base_gold=20, load_points=5)
            else:
                item["stage"] = next_stage
                item["status"] = "reviewing"
                days = SPACED_REP_DAYS[next_stage]
                item["next_review_date"] = (date.today() + timedelta(days=days)).isoformat()
                reward = _grant_rewards(profile, economy, base_xp=20, base_gold=12, load_points=4)
        else:
            item["stage"] = 0
            item["status"] = "pending"
            item["next_review_date"] = (date.today() + timedelta(days=1)).isoformat()
            reward = _grant_rewards(profile, economy, base_xp=5, base_gold=5, load_points=3)

        write_vault("profile", profile)
        write_vault("economy", economy)
        write_vault("mistakes", mistakes_data)
        return {"ok": True, "mistake": item, "reward": reward, "state": get_full_state()}


def add_exam(
    exam_type: str,
    name: str,
    breakdown: dict[str, dict[str, int]],
    exam_date: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    exam_type = exam_type.lower()
    if exam_type not in ("tyt", "ayt"):
        raise ValueError("exam_type must be tyt or ayt")
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        exams_data = read_vault("exams")
        _ensure_today_rollover(profile)

        cleaned = {}
        total_net = 0.0
        for subj, counts in breakdown.items():
            d = max(0, int(counts.get("correct", 0)))
            y = max(0, int(counts.get("wrong", 0)))
            net = round(d - y * 0.25, 2)
            cleaned[subj] = {"correct": d, "wrong": y, "net": net}
            total_net += net
        total_net = round(total_net, 2)

        entry = {
            "id": f"exm_{uuid.uuid4().hex[:8]}",
            "date": exam_date or today_str(),
            "name": name,
            "total_net": total_net,
            "breakdown": cleaned,
            "note": note,
        }
        exams_data[exam_type].append(entry)

        reward = _grant_rewards(
            profile,
            economy,
            base_xp=120,
            base_gold=80,
            apply_phone_buff=False,
            load_points=35,
            counts_for_day=True,
        )
        b = _unlock_badge(profile, "first_exam_logged")
        if b:
            reward["unlocked_badges"].append(b)

        write_vault("profile", profile)
        write_vault("economy", economy)
        write_vault("exams", exams_data)
        return {"ok": True, "exam": entry, "reward": reward, "state": get_full_state()}


def update_topic(topic_id: str, progress: int | None = None, cycle: bool = False) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        curriculum = read_vault("curriculum")
        economy = read_vault("economy")
        _ensure_today_rollover(profile)

        found_topic = None
        found_subject = None
        for subj in curriculum["subjects"]:
            for t in subj["topics"]:
                if t["id"] == topic_id:
                    found_topic = t
                    found_subject = subj
                    break
            if found_topic:
                break

        if not found_topic:
            raise ValueError(f"Topic not found: {topic_id}")

        old_prog = found_topic["progress"]
        if cycle:
            steps = [0, 30, 65, 100]
            nxt = next((s for s in steps if s > old_prog), 0)
            new_prog = nxt
        else:
            new_prog = max(0, min(100, int(progress if progress is not None else old_prog)))

        found_topic["progress"] = new_prog
        if new_prog == 0:
            found_topic["status"] = "not_started"
        elif new_prog < 85:
            found_topic["status"] = "in_progress"
        else:
            found_topic["status"] = "mastered"

        if "boss" in found_topic:
            found_topic["boss"]["hp_current"] = max(0, 100 - new_prog)
            found_topic["boss"]["defeated"] = found_topic["boss"]["hp_current"] == 0

        reward = None
        if new_prog > old_prog:
            delta = new_prog - old_prog
            reward = _grant_rewards(
                profile,
                economy,
                base_xp=max(10, delta // 2),
                base_gold=max(5, delta // 3),
                apply_phone_buff=False,
                load_points=0,
            )

        write_vault("profile", profile)
        write_vault("curriculum", curriculum)
        write_vault("economy", economy)
        return {
            "ok": True,
            "subject": found_subject["name"] if found_subject else "",
            "topic": found_topic,
            "reward": reward,
            "state": get_full_state(),
        }


def toggle_saga_stone(stone_id: str, done: bool | None = None) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        curriculum = read_vault("curriculum")
        _ensure_today_rollover(profile)

        mp_path = VAULT_DIR / "master_plan.json"
        if not mp_path.exists():
            raise ValueError("master_plan.json not found")
        mp = json.loads(mp_path.read_text(encoding="utf-8"))

        target = next((s for s in mp.get("saga_stones", []) if s.get("id") == stone_id), None)
        if not target:
            raise ValueError(f"Saga stone not found: {stone_id}")

        new_done = (not bool(target.get("done"))) if done is None else bool(done)
        target["done"] = new_done
        target["completed_at"] = now_iso() if new_done else None

        reward = None
        if new_done and not target.get("rewarded"):
            target["rewarded"] = True
            is_big = target.get("kind") in ("milestone", "summit")
            reward = _grant_rewards(
                profile,
                economy,
                base_xp=100 if is_big else 50,
                base_gold=65 if is_big else 35,
                apply_phone_buff=False,
                load_points=0,
            )

        # If un-checking a stone whose linked topics were 100%, leave curriculum intact;
        # if completing a single-topic stone that's not yet 100%, leave curriculum progress for Arena or bump if user wants.
        write_vault("profile", profile)
        write_vault("economy", economy)
        write_vault("master_plan", mp)
        return {
            "ok": True,
            "stone": target,
            "reward": reward,
            "state": get_full_state(),
        }


def buy_reward(item_id: str) -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        _ensure_today_rollover(profile)

        item = next((i for i in economy["shop_items"] if i["id"] == item_id), None)
        if not item:
            raise ValueError(f"Shop item not found: {item_id}")

        if economy["balance"] < item["cost"]:
            return {
                "ok": False,
                "error": f"Yetersiz Nöro-Kredi! Gerekli: {item['cost']} NC, Mevcut: {economy['balance']} NC.",
            }

        economy["balance"] -= item["cost"]
        economy["total_spent"] += item["cost"]
        if item["id"] == "rew_streak_freeze":
            profile["gamification"]["streak_freeze_tokens"] += 1

        purchase = {
            "id": f"pur_{uuid.uuid4().hex[:8]}",
            "item_id": item["id"],
            "name": item["name"],
            "cost": item["cost"],
            "timer_minutes": item.get("timer_minutes", 0),
            "timestamp": now_iso(),
        }
        economy["purchase_history"].append(purchase)

        write_vault("profile", profile)
        write_vault("economy", economy)
        return {"ok": True, "purchase": purchase, "state": get_full_state()}


def add_shop_item(name: str, cost: int, timer_minutes: int = 20, icon: str = "🎁") -> dict[str, Any]:
    with LOCK:
        economy = read_vault("economy")
        item = {
            "id": f"rew_{uuid.uuid4().hex[:6]}",
            "name": name.strip(),
            "icon": icon or "🎁",
            "cost": max(5, int(cost)),
            "timer_minutes": max(0, int(timer_minutes)),
            "category": "custom",
            "description": "Özel suçluluksuz dopamin ödülün.",
        }
        economy["shop_items"].append(item)
        write_vault("economy", economy)
        return {"ok": True, "item": item, "state": get_full_state()}


def pull_smart_brake() -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        _ensure_today_rollover(profile)

        dl = profile["gamification"]["daily_load"]
        if dl.get("smart_brake_used"):
            return {"ok": False, "error": "Akıllı Fren bugün zaten çekildi! Yarının enerjisi güvende."}
        if dl["points"] < 75:
            return {"ok": False, "error": "Akıllı Fren günlük yük %75'e ulaştığında aktif olur."}

        dl["smart_brake_used"] = True
        profile["gamification"]["stats"]["smart_brakes_pulled"] += 1
        reward = _grant_rewards(
            profile,
            economy,
            base_xp=30,
            base_gold=25,
            apply_phone_buff=False,
            load_points=0,
            counts_for_day=True,
        )
        b = _unlock_badge(profile, "smart_brake")
        if b:
            reward["unlocked_badges"].append(b)

        write_vault("profile", profile)
        write_vault("economy", economy)
        return {"ok": True, "reward": reward, "state": get_full_state()}


def log_checkin(energy: int, friction: str, note: str, mode: str = "standard") -> dict[str, Any]:
    with LOCK:
        profile = read_vault("profile")
        economy = read_vault("economy")
        checkins = read_vault("checkins")
        _ensure_today_rollover(profile)

        entry = {
            "id": f"chk_{uuid.uuid4().hex[:8]}",
            "date": today_str(),
            "timestamp": now_iso(),
            "energy": max(1, min(10, int(energy))),
            "mode": "standard",
            "friction": friction.strip(),
            "note": note.strip(),
        }
        checkins["checkins"].append(entry)
        reward = _grant_rewards(profile, economy, base_xp=10, base_gold=5, apply_phone_buff=False)

        write_vault("profile", profile)
        write_vault("economy", economy)
        write_vault("checkins", checkins)
        return {"ok": True, "checkin": entry, "reward": reward, "state": get_full_state()}


def coach_brief() -> str:
    s = get_full_state()
    p = s["profile"]
    g = p["gamification"]
    a = s["analytics"]
    sp = s["sprint"]
    eco = s["economy"]
    ds = s.get("daily_schedule") or {}

    done_missions = sum(1 for m in sp["missions"] if m["done"])
    total_missions = len(sp["missions"])
    active_boss = next((b for b in s["curriculum"]["boss_fights"] if b["status"] == "active"), None)

    lines = [
        f"=== NEURO-YKS 2027 OS :: CANLI TELEMETRİ ({a['today']}) ===",
        f"Hedef: {p['student']['target_rank_band']} | Sınava Kalan: {a['days_to_exam']} gün",
        f"Seviye: Lv {g['level']} ({g['rank_title']}) | XP: {g['xp']}/{g['xp_to_next_level']} | Kredi: {eco['balance']} NC",
        f"Seri: {g['streak_days']} gün (En uzun: {g['longest_streak']}) | Kalkan: {g['streak_freeze_tokens']} Freeze",
        f"Günlük Yük (Burnout): %{a['burnout']['percent']} ({a['burnout']['state']}) | Gün Kurtarıldı: {'EVET' if g['daily_load']['day_saved'] else 'HAYIR'}",
        f"Toplam Odak Süresi: Bugün {a['focus_metrics']['today_minutes']} dk | Bu Hafta {a['focus_metrics']['week_minutes']} dk | Toplam {a['total_focus_minutes']} dk ({g['stats']['total_sessions']} oturum)",
        f"Aktif Gün/Program: {sp['title']} ({sp['day_label']}) | Görevler: {done_missions}/{total_missions}",
        f"Net Durumu: TYT {a['latest_tyt_net']} (Hedef {p['student']['target_tyt_net']}, Fark -{a['tyt_gap']}) | AYT {a['latest_ayt_net']} (Hedef {p['student']['target_ayt_net']}, Fark -{a['ayt_gap']})",
        f"Hata=Loot Kasası: {a['mistakes_pending']} aktif yanlış ({a['mistakes_due_today']} bugün tekrar bekliyor)",
    ]
    if ds.get("rollover_summary"):
        lines.append(f"Gün Senkronu: {ds['rollover_summary']}")
    if active_boss:
        lines.append(f"Aktif Boss: {active_boss['icon']} {active_boss['name']} — HP: {active_boss['hp_current']}/{active_boss['hp_max']}")
    if a["roi_radar"]:
        top = ", ".join(f"{r['subject']}: {r['topic']}" for r in a["roi_radar"][:3])
        lines.append(f"En Kârlı Net Fırsatları (ROI): {top}")
    if a["last_checkin"]:
        lc = a["last_checkin"]
        lines.append(f"Son Check-in ({lc['date']}): Enerji {lc['energy']}/10 | Sürtünme: {lc['friction']} | Not: {lc['note']}")

    radar_path = VAULT_DIR / "books_radar.json"
    if radar_path.exists():
        try:
            rdata = json.loads(radar_path.read_text(encoding="utf-8"))
            rbooks = rdata.get("books", [])
            if rbooks:
                b0 = rbooks[0]
                lines.append(
                    f"Tablet PDF Radarı ({len(rbooks)} kitap): Son aktif -> {b0.get('book_name')} "
                    f"[{b0.get('subject')}] | Son Çizilen Sayfa: {b0.get('last_drawn_page')}/{b0.get('total_pages')} "
                    f"| Konu: {b0.get('detected_topic')} | Test: {b0.get('detected_test')}"
                )
        except Exception:
            pass

    ms = s.get("mastery") or {}
    ma = ms.get("analytics") or {}
    if ma:
        lines.append(
            f"Eksik Tamamlama & Ustalık: {ma.get('active_gaps', 0)} aktif eksik · "
            f"{ma.get('mastered_gaps', 0)} kapatılan (%{ma.get('closure_rate', 0)}) | "
            f"Bekleyen Test İncelemesi: {ma.get('pending_reviews_count', 0)} | "
            f"Hazır Telafi Quizi: {ma.get('ready_quizzes_count', 0)} | "
            f"En Sık Soru Türü: {ma.get('top_question_type', '—')}"
        )
    pending_guided = [r for r in (ms.get("guided_requests") or []) if r.get("status") == "pending"]
    if pending_guided:
        g_list = ", ".join(f"{r.get('book_name')} {r.get('test_name')} ({r.get('page_range')})" for r in pending_guided[:3])
        lines.append(f"Bekleyen Öğretmenle Çöz Talepleri ({len(pending_guided)}): {g_list}")
    unread_notes = s.get("unread_notes") or []
    if unread_notes:
        lines.append(f"Okunmamış Öğrenci Notları ({len(unread_notes)}):")
        for un in unread_notes[:5]:
            pr = f" [{un['page_range']}]" if un.get("page_range") else ""
            lines.append(f"  • ({un.get('date')}) {un.get('subject')} — {un.get('topic')}{pr} ({un.get('outcome')}): {un.get('note')}")
    return "\n".join(lines)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="NEURO-YKS 2027 OS Engine CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("brief", help="Print live executive brief for the AI coach")
    sub.add_parser("spark", help="Complete a 2-minute Spark ignition")
    sub.add_parser("brake", help="Pull Smart Brake (Burnout Shield)")

    p_rec = sub.add_parser("reconcile", help="Reconcile daily schedule for today and redistribute missed missions")
    p_rec.add_argument("--force", action="store_true")
    sub.add_parser("resolve-notes", help="Mark all unread session notes as processed")

    p_flow = sub.add_parser("log-flow", help="Log a zero-pressure Flow Stopwatch session")
    p_flow.add_argument("--subject", required=True)
    p_flow.add_argument("--source", default="")
    p_flow.add_argument("--topic", required=True)
    p_flow.add_argument("--minutes", type=int, required=True)
    p_flow.add_argument("--feeling", choices=["flow", "grind", "fog"], default="flow")
    p_flow.add_argument("--note", default="")
    p_flow.add_argument("--mission-id", default=None)

    p_ses = sub.add_parser("log-session", help="Log a study session")
    p_ses.add_argument("--subject", required=True)
    p_ses.add_argument("--source", required=True)
    p_ses.add_argument("--topic", required=True)
    p_ses.add_argument("--correct", type=int, required=True)
    p_ses.add_argument("--wrong", type=int, required=True)
    p_ses.add_argument("--blank", type=int, default=0)
    p_ses.add_argument("--minutes", type=int, default=20)
    p_ses.add_argument("--mode", default=None)
    p_ses.add_argument("--note", default="")

    p_err = sub.add_parser("log-mistake", help="Add a mistake to the Error=Loot vault")
    p_err.add_argument("--subject", required=True)
    p_err.add_argument("--topic", required=True)
    p_err.add_argument("--source", required=True)
    p_err.add_argument("--reason", default="bilgi_eksigi")
    p_err.add_argument("--note", required=True)

    p_chk = sub.add_parser("checkin", help="Log a daily check-in")
    p_chk.add_argument("--energy", type=int, required=True)
    p_chk.add_argument("--friction", default="")
    p_chk.add_argument("--note", default="")

    args = parser.parse_args()
    if args.cmd == "brief":
        print(coach_brief())
    elif args.cmd == "reconcile":
        summary = _reconcile_daily_schedule_for_today(force=bool(args.force))
        print(summary or f"Program güncel ({today_str()}).")
    elif args.cmd == "resolve-notes":
        res = resolve_session_notes()
        print(json.dumps({"ok": res["ok"], "resolved_count": res["resolved_count"]}, ensure_ascii=False))
    elif args.cmd == "spark":
        res = complete_spark()
        print(json.dumps(res["reward"], ensure_ascii=False, indent=2))
    elif args.cmd == "brake":
        res = pull_smart_brake()
        print(json.dumps(res.get("reward", res), ensure_ascii=False, indent=2))
    elif args.cmd == "log-flow":
        res = log_flow_session(
            args.subject, args.source, args.topic,
            args.minutes * 60, args.feeling, args.note, args.mission_id,
        )
        print(json.dumps({"session": res["session"], "reward": res["reward"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "log-session":
        res = log_session(
            args.subject, args.source, args.topic,
            args.correct, args.wrong, args.blank,
            args.minutes, args.mode, args.note,
        )
        print(json.dumps({"session": res["session"], "reward": res["reward"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "log-mistake":
        res = add_mistake(args.subject, args.topic, args.source, args.reason, args.note)
        print(json.dumps({"mistake": res["mistake"], "reward": res["reward"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "checkin":
        res = log_checkin(args.energy, args.friction, args.note)
        print(json.dumps(res["checkin"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
