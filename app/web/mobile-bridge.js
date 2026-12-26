/* NEURO-YKS 2027 — Offline-First Android APK Bridge & Outbox Sync Engine
 * Activated ONLY inside the native Android APK (window.__NEURO_MOBILE_APK__ === true).
 * Never runs on the desktop server (http://127.0.0.1:8727) or static PWA (dist_pwa/).
 */
(function () {
  if (!window.__NEURO_MOBILE_APK__) return;
  document.documentElement.setAttribute("data-apk", "true");

  const AB = window.AndroidBridge || null;
  const origFetch = window.fetch.bind(window);
  const origOpen = window.open ? window.open.bind(window) : null;

  const MEMORY_CACHE = {};
  let syncStatus = {
    state: "offline", // online | syncing | pending | offline | error
    pendingCount: 0,
    lastSyncAt: null,
    activeEndpoint: "",
    syncMode: "", // cloud | lan | ""
    lastError: "",
  };
  let otaState = {
    type: "idle",
    hasUpdate: false,
    progress: 0,
    message: "",
    release: null,
    currentVersionName: window.__NEURO_APP_VERSION__ || "1.1.0",
    currentVersionCode: 2,
  };
  let sheetOpen = false;
  let lastNotifiedTimerKey = "";
  let lastAckedNativeRev = 0;
  let applyingNativeSync = false;

  // ---------------- HELPERS ----------------
  function jsonRes(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  function safeParse(raw, fallback = null) {
    if (!raw || typeof raw !== "string") return fallback;
    try { return JSON.parse(raw); } catch (_) { return fallback; }
  }

  function genOpId() {
    try {
      if (crypto && crypto.randomUUID) return "op_" + crypto.randomUUID();
    } catch (_) {}
    return "op_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
  }

  function localIsoNow() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function localDateToday() {
    return localIsoNow().slice(0, 10);
  }

  function fmtShortTime(iso) {
    if (!iso) return "—";
    try {
      const s = String(iso);
      if (s.length >= 16) return s.slice(8, 10) + "." + s.slice(5, 7) + " " + s.slice(11, 16);
      return s;
    } catch (_) {
      return String(iso);
    }
  }

  function bridgeGetCache(key) {
    if (MEMORY_CACHE[key] !== undefined) return MEMORY_CACHE[key];
    if (AB && typeof AB.getCache === "function") {
      const val = safeParse(AB.getCache(key), null);
      if (val !== null) {
        MEMORY_CACHE[key] = val;
        return val;
      }
    }
    try {
      const ls = safeParse(localStorage.getItem("neuro_apk_cache_" + key), null);
      if (ls !== null) {
        MEMORY_CACHE[key] = ls;
        return ls;
      }
    } catch (_) {}
    return null;
  }

  function bridgePutCache(key, obj) {
    MEMORY_CACHE[key] = obj;
    const raw = JSON.stringify(obj);
    if (AB && typeof AB.putCache === "function") {
      try { AB.putCache(key, raw); return; } catch (_) {}
    }
    try { localStorage.setItem("neuro_apk_cache_" + key, raw); } catch (_) {}
  }

  function bridgeEnqueueOp(path, body) {
    const opId = genOpId();
    const createdAt = localIsoNow();
    if (AB && typeof AB.enqueueOp === "function") {
      try {
        AB.enqueueOp(opId, path, JSON.stringify(body || {}), createdAt);
      } catch (_) {}
    }
    refreshNativeSyncStatus();
    return opId;
  }

  function getCachedState() {
    return bridgeGetCache("state");
  }

  function saveCachedState(st) {
    if (!st || typeof st !== "object") return;
    st.version = "local-" + Date.now();
    bridgePutCache("state", st);
  }

  function cloneJson(x) {
    return JSON.parse(JSON.stringify(x));
  }

  // ---------------- OPTIMISTIC OFFLINE MUTATION ENGINE ----------------
  function xpNeededForLevel(lvl) {
    return Math.round(250 + (Math.max(1, Number(lvl || 1)) - 1) * 75);
  }

  function rankForLevel(lvl) {
    const l = Number(lvl || 1);
    if (l >= 12) return "Sınav Mimarı";
    if (l >= 9) return "Odak Ustası";
    if (l >= 6) return "Akış Pilotu";
    if (l >= 4) return "Dopamin Mühendisi";
    if (l >= 2) return "Kıvılcım Avcısı";
    return "Çaylak";
  }

  function grantRewardsLocal(st, baseXp, baseGold, applyPhoneBuff, loadPoints) {
    const g = st.profile && st.profile.gamification;
    if (!g) return { xp_gain: 0, gold_gain: 0, phone_multiplier: 1.0, leveled_up: false, new_level: 1, unlocked_badges: [] };
    const mult = applyPhoneBuff && g.phone_lock_active ? 1.25 : 1.0;
    const xpGain = Math.round(Number(baseXp || 0) * mult);
    const goldGain = Math.round(Number(baseGold || 0) * mult);

    g.xp = Number(g.xp || 0) + xpGain;
    g.total_xp = Number(g.total_xp || 0) + xpGain;
    let leveledUp = false;
    while (g.xp >= Number(g.xp_to_next_level || xpNeededForLevel(g.level))) {
      g.xp -= Number(g.xp_to_next_level || xpNeededForLevel(g.level));
      g.level = Number(g.level || 1) + 1;
      g.xp_to_next_level = xpNeededForLevel(g.level);
      g.rank_title = rankForLevel(g.level);
      leveledUp = true;
    }

    if (st.economy && typeof st.economy.balance === "number") {
      st.economy.balance += goldGain;
      st.economy.total_earned = Number(st.economy.total_earned || 0) + goldGain;
    }

    const today = localDateToday();
    if (!g.daily_load || g.daily_load.date !== today) {
      g.daily_load = { date: today, points: 0, cap: 100, smart_brake_used: false, spark_completed_today: false, day_saved: false };
    }
    g.daily_load.points = Number(g.daily_load.points || 0) + Number(loadPoints || 0);
    g.daily_load.day_saved = true;

    let streakInc = false;
    if (g.last_active_date !== today) {
      g.streak_days = Number(g.streak_days || 0) + 1;
      g.longest_streak = Math.max(Number(g.longest_streak || 0), g.streak_days);
      g.last_active_date = today;
      streakInc = true;
    }

    if (st.analytics && st.analytics.burnout) {
      const pts = g.daily_load.points;
      const cap = Number(g.daily_load.cap || 100);
      const pct = Math.min(100, Math.round((pts / cap) * 100));
      st.analytics.burnout.points = pts;
      st.analytics.burnout.percent = pct;
      st.analytics.burnout.can_pull_brake = pct >= 75 && !g.daily_load.smart_brake_used;
      st.analytics.burnout.label = pct >= 75
        ? "⚡ Yüksek tempo — kısa mola önerilir."
        : pct >= 30
          ? "🟢 Ritim oturdu — aynı odakla devam et."
          : "🧊 Isınma — Akış Kronometresini başlatıp kendi hızında ilerle.";
    }

    return {
      xp_gain: xpGain,
      gold_gain: goldGain,
      phone_multiplier: mult,
      leveled_up: leveledUp,
      new_level: g.level,
      streak_incremented: streakInc,
      unlocked_badges: [],
    };
  }

  function updateMissionInState(st, missionId, updater) {
    let found = null;
    if (st.sprint && Array.isArray(st.sprint.missions)) {
      const m = st.sprint.missions.find((x) => x.id === missionId);
      if (m) { updater(m); found = m; }
    }
    if (st.daily_schedule && Array.isArray(st.daily_schedule.days)) {
      for (const d of st.daily_schedule.days) {
        if (!Array.isArray(d.missions)) continue;
        const dm = d.missions.find((x) => x.id === missionId);
        if (dm) {
          updater(dm);
          if (!found) found = dm;
        }
      }
    }
    return found;
  }

  function bumpFocusAnalytics(st, subject, mins, feeling, dateStr) {
    const fm = st.analytics && st.analytics.focus_metrics;
    if (!fm) return;
    const today = localDateToday();
    if (dateStr === today) fm.today_minutes = Number(fm.today_minutes || 0) + mins;
    fm.week_minutes = Number(fm.week_minutes || 0) + mins;
    fm.total_minutes = Number(fm.total_minutes || 0) + mins;
    st.analytics.total_focus_minutes = fm.total_minutes;

    if (Array.isArray(fm.daily_14d)) {
      const slot = fm.daily_14d.find((d) => d.date === dateStr);
      if (slot) {
        slot.minutes = Number(slot.minutes || 0) + mins;
        slot.sessions = Number(slot.sessions || 0) + 1;
      }
    }
    if (Array.isArray(fm.by_subject)) {
      let row = fm.by_subject.find((x) => x.subject === subject);
      if (!row) {
        row = { subject, minutes: 0, sessions: 0, pct: 0 };
        fm.by_subject.push(row);
      }
      row.minutes = Number(row.minutes || 0) + mins;
      row.sessions = Number(row.sessions || 0) + 1;
      const tot = fm.by_subject.reduce((a, b) => a + Number(b.minutes || 0), 0) || 1;
      fm.by_subject.forEach((r) => { r.pct = Math.round((r.minutes / tot) * 1000) / 10; });
      fm.by_subject.sort((a, b) => b.minutes - a.minutes);
    }
    if (st.analytics.feeling_counts && feeling) {
      st.analytics.feeling_counts[feeling] = Number(st.analytics.feeling_counts[feeling] || 0) + 1;
    }
    if (Array.isArray(st.analytics.heatmap_35d)) {
      const hm = st.analytics.heatmap_35d.find((h) => h.date === dateStr);
      if (hm) {
        hm.minutes = Number(hm.minutes || 0) + mins;
        hm.sessions = Number(hm.sessions || 0) + 1;
        hm.level = hm.minutes >= 120 ? 3 : hm.minutes >= 45 ? 2 : hm.minutes > 0 ? 1 : 0;
      }
    }
  }

  function applyLocalMutation(path, body) {
    const st = getCachedState();
    if (!st) return { ok: false, error: "Yerel veri henüz yüklenmedi." };
    const nowIso = localIsoNow();
    const today = nowIso.slice(0, 10);

    // Local-only navigation (doesn't need to pollute PC outbox)
    if (path === "/api/daily/select") {
      if (body.date && st.daily_schedule && Array.isArray(st.daily_schedule.days)) {
        const dayObj = st.daily_schedule.days.find((d) => d.date === body.date);
        if (dayObj) {
          st.daily_schedule.active_date = dayObj.date;
          st.sprint.mode = "daily";
          st.sprint.active_daily_date = dayObj.date;
          st.sprint.title = dayObj.title || `${dayObj.date} Programı`;
          st.sprint.subtitle = dayObj.theme || st.sprint.subtitle;
          st.sprint.current_day = dayObj.day_num || st.sprint.current_day;
          st.sprint.day_label = dayObj.day_label || dayObj.date;
          st.sprint.missions = cloneJson(dayObj.missions || []);
          saveCachedState(st);
          return { ok: true, state: st, _localOnly: true };
        }
      }
      return { ok: false, error: "Gün bulunamadı.", _localOnly: true };
    }

    if (path === "/api/flow/save") {
      const cur = bridgeGetCache("flow_active") || { ok: true, active_session: {} };
      cur.ok = true;
      cur.active_session = {
        active_flow: body.active_flow || null,
        paused_park: Array.isArray(body.paused_park) ? body.paused_park : [],
        break_timer: body.break_timer || null,
        updated_at: nowIso,
      };
      bridgePutCache("flow_active", cur);
      syncNativeTimerFromPayload(body.active_flow || null);
      return { ok: true, active_session: cur.active_session, _localOnly: true };
    }

    if (path === "/api/flow/clear") {
      const cur = bridgeGetCache("flow_active") || { ok: true, active_session: {} };
      cur.active_session = {
        active_flow: null,
        paused_park: body.keep_park === false ? [] : (cur.active_session && cur.active_session.paused_park) || [],
        break_timer: null,
        updated_at: nowIso,
      };
      bridgePutCache("flow_active", cur);
      syncNativeTimerFromPayload(null);
      return { ok: true, active_session: cur.active_session, _localOnly: true };
    }

    // ---- Mutations that queue cleanly into SQLite Outbox for PC sync ----
    if (path === "/api/phone-lock") {
      const g = st.profile.gamification;
      g.phone_lock_active = body.active === undefined || body.active === null ? !g.phone_lock_active : Boolean(body.active);
      saveCachedState(st);
      bridgeEnqueueOp(path, { active: g.phone_lock_active });
      triggerSyncSoon();
      return { ok: true, phone_lock_active: g.phone_lock_active, state: st };
    }

    if (path === "/api/spark") {
      const g = st.profile.gamification;
      g.stats.total_sparks = Number(g.stats.total_sparks || 0) + 1;
      if (g.daily_load) g.daily_load.spark_completed_today = true;
      const reward = grantRewardsLocal(st, 25, 15, true, 10);
      saveCachedState(st);
      bridgeEnqueueOp(path, {});
      triggerSyncSoon();
      return { ok: true, reward, state: st };
    }

    if (path === "/api/mission/toggle") {
      const mid = body.mission_id;
      let newDone = false;
      let reward = null;
      const m = updateMissionInState(st, mid, (target) => {
        if (!target.done) {
          target.done = true;
          target.completed_at = nowIso;
          delete target.in_progress_sec;
          newDone = true;
        } else {
          target.done = false;
          target.completed_at = null;
          newDone = false;
        }
      });
      if (!m) return { ok: false, error: "Görev bulunamadı." };
      if (newDone) {
        reward = grantRewardsLocal(st, m.xp || 40, m.gold || 25, true, m.load_points || 20);
      }
      saveCachedState(st);
      bridgeEnqueueOp(path, { mission_id: mid, done: newDone });
      triggerSyncSoon();
      return { ok: true, mission: m, reward, state: st };
    }

    if (path === "/api/flow/log") {
      const outcome = String(body.mission_outcome || (body.complete_mission === false ? "partial" : "done")).toLowerCase();
      const sec = Math.max(outcome === "skip" ? 5 : 10, Number(body.duration_seconds || 60));
      const mins = outcome === "skip" ? 0 : Math.max(1, Math.round(sec / 60));
      const feeling = ["flow", "grind", "fog"].includes(body.feeling) ? body.feeling : "flow";
      const note = String(body.note || "").trim();
      const stoppedPage = String(body.stopped_page || "").trim() || null;

      let reward = { xp_gain: 0, gold_gain: 0, phone_multiplier: 1.0, leveled_up: false, new_level: st.profile.gamification.level, unlocked_badges: [] };
      let sparkUnlocked = false;
      if (outcome !== "skip") {
        let baseXp = Math.max(20, Math.min(180, Math.round(mins * 3.0)));
        let baseGold = Math.max(12, Math.min(115, Math.round(baseXp * 0.65)));
        const dl = st.profile.gamification.daily_load || {};
        if (sec >= 180 && !dl.spark_completed_today) {
          dl.spark_completed_today = true;
          st.profile.gamification.stats.total_sparks = Number(st.profile.gamification.stats.total_sparks || 0) + 1;
          baseXp += 25;
          baseGold += 15;
          sparkUnlocked = true;
        }
        if (feeling === "grind") { baseXp += 15; baseGold += 10; }
        else if (feeling === "fog") { baseXp += 10; baseGold += 8; }
        const loadPts = Math.max(8, Math.min(45, Math.round(mins * 0.9)));
        reward = grantRewardsLocal(st, baseXp, baseGold, true, loadPts);
      }

      if (body.mission_id) {
        updateMissionInState(st, body.mission_id, (m) => {
          if (outcome === "done" && !m.done) {
            m.done = true;
            m.completed_at = nowIso;
            delete m.in_progress_sec;
            delete m.stopped_page;
          } else if (outcome === "partial" && !m.done) {
            m.in_progress_sec = Number(m.in_progress_sec || 0) + sec;
            if (stoppedPage) m.stopped_page = stoppedPage;
            if (note) m.last_note = note;
          } else if (outcome === "skip" && !m.done) {
            m.done = true;
            m.skipped = true;
            m.completed_at = nowIso;
            delete m.in_progress_sec;
            if (note) m.last_note = note;
          }
        });
      }

      // Optimistically bump boss HP visually
      let combatEvent = null;
      if (outcome !== "skip" && st.curriculum && Array.isArray(st.curriculum.subjects)) {
        const dmg = Math.max(14, Math.min(42, Math.round(mins * 1.45)));
        for (const s of st.curriculum.subjects) {
          const t = s.topics.find((x) => (body.topic_id && x.id === body.topic_id) || (!body.topic_id && s.name === body.subject && !x.boss?.defeated));
          if (t && t.boss) {
            const prevHp = Number(t.boss.hp || 0);
            const newHp = body.kill_boss ? 0 : Math.max(0, prevHp - dmg);
            t.boss.hp = newHp;
            t.boss.defeated = newHp === 0;
            combatEvent = {
              topic_id: t.id,
              boss_name: t.boss.name || t.name,
              damage: Math.max(0, prevHp - newHp),
              hp_after: newHp,
              hp_max: Number(t.boss.max_hp || 100),
              defeated: newHp === 0 && prevHp > 0,
              bounty_xp: 0,
              bounty_gold: 0,
            };
            break;
          }
        }
      }

      const entry = {
        id: "loc_" + Date.now().toString(36),
        kind: "flow",
        date: today,
        timestamp: nowIso,
        started_at: body.started_at || nowIso,
        ended_at: nowIso,
        hour_of_day: new Date().getHours(),
        subject: body.subject || "Genel",
        source: body.source || "",
        topic: body.topic || body.subject || "",
        topic_id: body.topic_id || null,
        duration_seconds: sec,
        paused_seconds: Number(body.paused_seconds || 0),
        minutes: mins,
        feeling,
        mode: "standard",
        phone_lock: Boolean(st.profile.gamification.phone_lock_active),
        xp_earned: reward.xp_gain,
        gold_earned: reward.gold_gain,
        mission_completed: outcome === "done" || outcome === "skip",
        mission_outcome: outcome,
        page_range: body.page_range || null,
        stopped_page: stoppedPage,
        note,
        note_processed: note ? false : null,
      };
      if (st.sessions && Array.isArray(st.sessions.sessions)) {
        st.sessions.sessions.push(entry);
      }
      st.profile.gamification.stats.total_focus_minutes = Number(st.profile.gamification.stats.total_focus_minutes || 0) + mins;
      st.profile.gamification.stats.total_sessions = Number(st.profile.gamification.stats.total_sessions || 0) + 1;
      if (outcome !== "skip") bumpFocusAnalytics(st, entry.subject, mins, feeling, today);

      if (feeling === "fog" && outcome !== "skip" && st.mistakes && Array.isArray(st.mistakes.mistakes)) {
        const rev = new Date();
        rev.setDate(rev.getDate() + 2);
        st.mistakes.mistakes.push({
          id: "loc_err_" + Date.now().toString(36),
          created_at: today,
          subject: entry.subject,
          topic: entry.topic,
          source: entry.source || "Mobil Akış",
          reason: "tekrar_lazim",
          note: note || `Akış oturumunda (${mins} dk) zorladı.`,
          stage: 0,
          status: "pending",
          next_review_date: rev.toISOString().slice(0, 10),
          history: [],
        });
      }

      // Clear local active flow + stop foreground timer notification
      bridgePutCache("flow_active", { ok: true, active_session: { active_flow: null, paused_park: (bridgeGetCache("flow_active")?.active_session?.paused_park) || [], break_timer: null } });
      syncNativeTimerFromPayload(null);

      saveCachedState(st);
      const syncPayload = {
        ...body,
        ended_at: nowIso,
        client_date: today,
        duration_seconds: sec,
      };
      bridgeEnqueueOp(path, syncPayload);
      triggerSyncSoon();
      return {
        ok: true,
        session: entry,
        reward,
        combat_event: combatEvent,
        spark_unlocked: sparkUnlocked,
        revisit_created: feeling === "fog" && outcome !== "skip",
        mission_outcome: outcome,
        queued_offline: true,
        state: st,
      };
    }

    if (path === "/api/saga/toggle") {
      let updatedStone = null;
      if (st.master_plan && Array.isArray(st.master_plan.saga_stones)) {
        const stone = st.master_plan.saga_stones.find((x) => x.id === body.stone_id);
        if (stone) {
          stone.done = body.done === undefined ? !stone.done : Boolean(body.done);
          stone.completed_at = stone.done ? nowIso : null;
          updatedStone = stone;
        }
      }
      saveCachedState(st);
      bridgeEnqueueOp(path, { stone_id: body.stone_id, done: updatedStone ? updatedStone.done : body.done });
      triggerSyncSoon();
      return { ok: true, stone: updatedStone, state: st };
    }

    if (path === "/api/topic/update") {
      if (st.curriculum && Array.isArray(st.curriculum.subjects)) {
        for (const s of st.curriculum.subjects) {
          const t = s.topics.find((x) => x.id === body.topic_id);
          if (t) {
            const levels = [0, 35, 70, 100];
            if (body.cycle) {
              const idx = levels.findIndex((v) => Number(t.progress || 0) < v);
              t.progress = idx === -1 ? 0 : levels[idx];
            } else if (body.progress !== undefined) {
              t.progress = Number(body.progress);
            }
            if (t.boss) {
              const pct = Math.max(0, Math.min(100, Number(t.progress || 0)));
              const maxHp = Number(t.boss.max_hp || 100);
              t.boss.hp = Math.round(maxHp * (1 - pct / 100));
              t.boss.defeated = pct >= 100;
            }
            break;
          }
        }
      }
      saveCachedState(st);
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, state: st };
    }

    if (path === "/api/checkin") {
      const entry = {
        date: today,
        timestamp: nowIso,
        energy: Number(body.energy || 6),
        friction: String(body.friction || ""),
        note: String(body.note || ""),
      };
      if (st.checkins && Array.isArray(st.checkins.checkins)) st.checkins.checkins.push(entry);
      if (st.analytics) st.analytics.last_checkin = entry;
      saveCachedState(st);
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, checkin: entry, state: st };
    }

    if (path === "/api/exam/add") {
      let totalNet = 0;
      const bd = cloneJson(body.breakdown || {});
      Object.values(bd).forEach((v) => {
        if (!v || typeof v !== "object") return;
        const d = Number(v.correct || 0);
        const y = Number(v.wrong || 0);
        const net = Math.round((d - y * 0.25) * 100) / 100;
        v.net = net;
        totalNet += net;
      });
      totalNet = Math.round(totalNet * 100) / 100;
      const etype = body.exam_type === "ayt" ? "ayt" : "tyt";
      const ex = {
        id: "loc_ex_" + Date.now().toString(36),
        date: body.date || today,
        name: body.name || "Deneme",
        breakdown: bd,
        total_net: totalNet,
        note: body.note || "",
      };
      if (st.exams) {
        st.exams[etype] = Array.isArray(st.exams[etype]) ? st.exams[etype] : [];
        st.exams[etype].push(ex);
      }
      if (st.analytics) {
        if (etype === "tyt") st.analytics.latest_tyt_net = totalNet;
        else st.analytics.latest_ayt_net = totalNet;
      }
      const reward = grantRewardsLocal(st, 120, 60, true, 15);
      saveCachedState(st);
      bridgeEnqueueOp(path, { ...body, date: ex.date });
      triggerSyncSoon();
      return { ok: true, exam: ex, reward, state: st };
    }

    if (path === "/api/shop/buy") {
      const items = (st.economy && st.economy.shop_items) || [];
      const item = items.find((i) => i.id === body.item_id);
      if (!item) return { ok: false, error: "Ödül bulunamadı." };
      if (Number(st.economy.balance || 0) < Number(item.cost || 0)) {
        return { ok: false, error: "Yetersiz NC kredi." };
      }
      st.economy.balance -= Number(item.cost || 0);
      st.economy.total_spent = Number(st.economy.total_spent || 0) + Number(item.cost || 0);
      st.economy.purchase_history = st.economy.purchase_history || [];
      st.economy.purchase_history.push({
        id: "loc_pur_" + Date.now().toString(36),
        item_id: item.id,
        name: item.name,
        icon: item.icon || "🎁",
        cost: item.cost,
        timer_minutes: item.timer_minutes || 0,
        timestamp: nowIso,
      });
      saveCachedState(st);
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, item, state: st };
    }

    if (path === "/api/shop/add") {
      const item = {
        id: "loc_shop_" + Date.now().toString(36),
        name: body.name,
        cost: Number(body.cost || 30),
        timer_minutes: Number(body.timer_minutes || 20),
        icon: body.icon || "★",
      };
      if (st.economy) {
        st.economy.shop_items = st.economy.shop_items || [];
        st.economy.shop_items.push(item);
      }
      saveCachedState(st);
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, item, state: st };
    }

    if (path === "/api/burnout/brake") {
      if (st.profile.gamification.daily_load) st.profile.gamification.daily_load.smart_brake_used = true;
      saveCachedState(st);
      bridgeEnqueueOp(path, {});
      triggerSyncSoon();
      return { ok: true, state: st };
    }

    if (path === "/api/notes/resolve") {
      if (Array.isArray(st.unread_notes)) st.unread_notes = [];
      saveCachedState(st);
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, state: st };
    }

    if (path === "/api/daily/carryover" || path === "/api/sprint/week" || path === "/api/mastery/review/dismiss" || path === "/api/mastery/quiz/submit" || path === "/api/deck/second-round" || path === "/api/guided/request" || path === "/api/auto/toggle") {
      bridgeEnqueueOp(path, body);
      triggerSyncSoon();
      return { ok: true, queued_offline: true, state: st, message: "Kuyruğa alındı — PC bağlanınca otomatik işlenecek." };
    }

    // Hardware/PC-only actions (ADB, Syncthing, scrcpy, PDF capture)
    if (path.startsWith("/api/tablet/") || path === "/api/radar/scan" || path === "/api/mastery/capture" || path === "/api/mastery/quiz/send-tablet") {
      return { ok: false, offline_pc_only: true, error: "Bu işlem PC/tablet bağlantısı üzerinden çalışır." };
    }

    return { ok: false, error: "Çevrimdışı işlem desteklenmiyor: " + path };
  }

  // ---------------- FETCH & BEACON INTERCEPTOR ----------------
  if (navigator.sendBeacon) {
    navigator.sendBeacon = function (url, data) {
      if (String(url).includes("/api/flow/save") && data) {
        try {
          if (typeof data === "string") {
            applyLocalMutation("/api/flow/save", JSON.parse(data));
          } else if (data instanceof Blob) {
            data.text().then((t) => applyLocalMutation("/api/flow/save", safeParse(t, {}))).catch(() => {});
          }
        } catch (_) {}
      }
      return true;
    };
  }

  // Open external YouTube links via Android Intent
  window.open = function (url, target, features) {
    if (url && /^https?:\/\//i.test(String(url)) && AB && typeof AB.openExternal === "function") {
      try { AB.openExternal(String(url)); return null; } catch (_) {}
    }
    return origOpen ? origOpen(url, target, features) : null;
  };

  window.fetch = async function (input, init) {
    const urlStr = typeof input === "string" ? input : (input && input.url) || "";
    let u;
    try { u = new URL(urlStr, window.location.origin); } catch (_) { return origFetch(input, init); }
    const path = u.pathname;
    if (!path.startsWith("/api/")) return origFetch(input, init);

    const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    if (method === "GET") {
      if (path === "/api/state") return jsonRes(bridgeGetCache("state") || {});
      if (path === "/api/version") return jsonRes({ version: (bridgeGetCache("state") && bridgeGetCache("state").version) || "apk" });
      if (path === "/api/radar") return jsonRes(bridgeGetCache("radar") || { radar: {}, bridge: {} });
      if (path === "/api/mastery") return jsonRes(bridgeGetCache("mastery") || { ok: true, mastery: {} });
      if (path === "/api/decks") return jsonRes(bridgeGetCache("decks") || { ok: true, decks: [] });
      if (path === "/api/books/toc") return jsonRes(bridgeGetCache("books_toc") || { ok: true, books: [] });
      if (path === "/api/flow/active") return jsonRes(bridgeGetCache("flow_active") || { ok: true, active_session: { active_flow: null, paused_park: [], break_timer: null } });
      if (path === "/api/auto/status") return jsonRes(bridgeGetCache("auto_status") || { enabled: false, events: [] });
      if (path.startsWith("/api/deck/")) {
        const id = path.slice("/api/deck/".length).replace(/[^a-zA-Z0-9_-]/g, "");
        let dk = bridgeGetCache("deck:" + id);
        if (!dk && AB && typeof AB.fetchDeckNow === "function") {
          try {
            const fetched = safeParse(AB.fetchDeckNow(id), null);
            if (fetched && fetched.ok) {
              bridgePutCache("deck:" + id, fetched);
              dk = fetched;
            }
          } catch (_) {}
        }
        return dk ? jsonRes(dk) : jsonRes({ ok: false, error: "Sunum henüz telefona indirilmedi — PC'ye bağlanıp Eşitle'ye bas." }, 404);
      }
      return jsonRes({ ok: false, error: "Uç nokta çevrimdışı modda yok." }, 404);
    }

    let body = {};
    try {
      if (init && typeof init.body === "string") body = JSON.parse(init.body);
    } catch (_) {}
    const res = applyLocalMutation(path, body);
    return jsonRes(res, 200);
  };

  // ---------------- NATIVE TIMER BRIDGE (Two-Way Authoritative Shade Control) ----------------
  function initNativeRev() {
    if (!AB || typeof AB.getNativeTimerState !== "function") return;
    const snap = safeParse(AB.getNativeTimerState(), null);
    if (snap && typeof snap.nativeRev === "number") {
      lastAckedNativeRev = Math.max(lastAckedNativeRev, snap.nativeRev);
    }
  }

  function syncNativeTimerFromPayload(af, force = false) {
    if (applyingNativeSync || !AB || typeof AB.updateTimer !== "function") return;
    if (!af || (!af.running && Number(af.accumulated_sec || 0) <= 0)) {
      if (force || lastNotifiedTimerKey !== "idle") {
        lastNotifiedTimerKey = "idle";
        try { AB.updateTimer(false, "", "", 0, 0, 0, lastAckedNativeRev); } catch (_) {}
      }
      return;
    }
    const running = Boolean(af.running);
    const topic = String(af.topic || af.subject || "Odak Oturumu");
    const subject = String(af.subject || "YKS");
    const accSec = Math.max(0, Math.floor(Number(af.accumulated_sec || 0)));
    const pausedTotalSec = Math.max(0, Math.floor(Number(af.paused_total_sec || 0)));
    const startEpochMs = running ? Date.now() - accSec * 1000 : 0;
    const key = `${running}|${subject}|${topic}|${running ? Math.floor(accSec / 5) : accSec}`;
    if (!force && key === lastNotifiedTimerKey) return;
    lastNotifiedTimerKey = key;
    try {
      AB.updateTimer(running, subject, topic, accSec, startEpochMs, pausedTotalSec, lastAckedNativeRev);
    } catch (_) {}
  }

  function applyNativeTimerSnapshot(snap) {
    if (!snap || typeof snap !== "object") return;
    if (typeof snap.nativeRev === "number" && snap.nativeRev >= lastAckedNativeRev) {
      lastAckedNativeRev = snap.nativeRev;
    }
    if (typeof flowState === "undefined") return;
    applyingNativeSync = true;
    try {
      if (!snap.active) {
        if (flowState.running || Number(flowState.accumulatedSec || 0) > 0) {
          flowState.running = false;
          flowState.startedAtMs = null;
          flowState.accumulatedSec = 0;
          flowState.pausedAtMs = null;
          flowState.pausedTotalSec = 0;
          if (typeof flowInterval !== "undefined" && flowInterval) {
            clearInterval(flowInterval);
            flowInterval = null;
          }
          try { localStorage.setItem("neuro_yks_flow_sw_v3", JSON.stringify(flowState)); } catch (_) {}
          if (typeof renderFlowStopwatchUI === "function") renderFlowStopwatchUI();
        }
        lastNotifiedTimerKey = "idle";
        return;
      }

      const now = Date.now();
      const acc = Math.max(0, Math.floor(Number(snap.accSec || 0)));
      flowState.running = Boolean(snap.running);
      flowState.accumulatedSec = acc;
      flowState.pausedTotalSec = Math.max(0, Math.floor(Number(snap.pausedTotalSec || 0)));
      if (snap.subject) flowState.subject = String(snap.subject);
      if (snap.topic) flowState.topic = String(snap.topic);

      if (flowState.running) {
        flowState.startedAtMs = now;
        flowState.pausedAtMs = null;
        if (!flowState.sessionStartIso) flowState.sessionStartIso = localIsoNow();
      } else {
        flowState.startedAtMs = null;
        flowState.pausedAtMs = snap.pausedAtMs ? Number(snap.pausedAtMs) : now;
      }

      lastNotifiedTimerKey = `${flowState.running}|${flowState.subject}|${flowState.topic}|${flowState.running ? Math.floor(acc / 5) : acc}`;
      try { localStorage.setItem("neuro_yks_flow_sw_v3", JSON.stringify(flowState)); } catch (_) {}
      if (typeof ensureFlowTick === "function") ensureFlowTick();
      if (typeof renderFlowStopwatchUI === "function") renderFlowStopwatchUI();
      if (typeof persistSessionToDisk === "function") persistSessionToDisk(false);
    } finally {
      applyingNativeSync = false;
    }
  }

  window.__neuroSyncNativeTimer = function (rawJson) {
    const snap = safeParse(rawJson, null);
    if (!snap) return;
    applyNativeTimerSnapshot(snap);
  };

  window.__neuroOnNotifAction = function (action, rawJson) {
    const snap = safeParse(rawJson, null);
    if (snap && snap.active) {
      applyNativeTimerSnapshot(snap);
    }
    const runAction = () => {
      if (action === "finish") {
        if (typeof openStudyingState === "function") openStudyingState();
        if (typeof openStudyFinishPanel === "function") openStudyFinishPanel();
        if (typeof renderFlowStopwatchUI === "function") renderFlowStopwatchUI();
      } else if (action === "open") {
        if (typeof openStudyingState === "function") openStudyingState();
      }
    };
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => setTimeout(runAction, 120), { once: true });
    } else {
      setTimeout(runAction, 80);
    }
  };

  function triggerSyncSoon() {
    if (AB && typeof AB.requestSync === "function") {
      try { AB.requestSync(false); } catch (_) {}
    }
  }

  function refreshNativeSyncStatus() {
    if (AB && typeof AB.getSyncStatus === "function") {
      const st = safeParse(AB.getSyncStatus(), null);
      if (st) syncStatus = { ...syncStatus, ...st };
    }
    updateSyncUi();
  }

  // ---------------- UI CHROME (SYNC PILL + OTA BANNER + BOTTOM SHEET) ----------------
  function labelForSync() {
    const p = Number(syncStatus.pendingCount || 0);
    if (syncStatus.state === "syncing") return "Eşitleniyor…";
    if (p > 0) return `${p} bekliyor`;
    if (syncStatus.state === "online") return syncStatus.syncMode === "lan" ? "PC Eşit" : "Bulut Eşit";
    if (syncStatus.state === "error") return "Hata";
    return "Çevrimdışı";
  }

  function updateSyncUi() {
    const dot = document.getElementById("sync-dot");
    const lbl = document.getElementById("sync-label");
    const p = Number(syncStatus.pendingCount || 0);
    const txt = labelForSync();
    if (dot) {
      dot.classList.remove("offline", "syncing", "pending", "error");
      if (syncStatus.state === "syncing") dot.classList.add("syncing");
      else if (p > 0) dot.classList.add("pending");
      else if (syncStatus.state === "error") dot.classList.add("error");
      else if (syncStatus.state !== "online") dot.classList.add("offline");
    }
    if (lbl && lbl.textContent !== txt) lbl.textContent = txt;

    const pillBtn = document.getElementById("apk-sync-pill-btn");
    if (pillBtn) {
      pillBtn.classList.remove("has-pending", "is-online", "is-syncing");
      if (syncStatus.state === "syncing") pillBtn.classList.add("is-syncing");
      else if (p > 0) pillBtn.classList.add("has-pending");
      else if (syncStatus.state === "online") pillBtn.classList.add("is-online");
      const span = pillBtn.querySelector(".apk-pill-txt");
      if (span) span.textContent = txt;
    }

    if (sheetOpen) renderSheetStatus();
  }

  function buildSyncSheet() {
    if (document.getElementById("apk-sheet-backdrop")) return;

    // Add compact sync pill into header right cluster
    const hudRight = document.querySelector(".hud-right");
    if (hudRight && !document.getElementById("apk-sync-pill-btn")) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "apk-sync-pill-btn";
      btn.className = "apk-sync-pill-btn";
      btn.innerHTML = `<span class="apk-pill-dot"></span><span class="apk-pill-txt">Çevrimdışı</span>`;
      btn.addEventListener("click", openSyncSheet);
      hudRight.insertBefore(btn, hudRight.firstChild);
    }

    // Make brand-sub clickable too
    const brandSub = document.querySelector(".brand-sub");
    if (brandSub) {
      brandSub.addEventListener("click", openSyncSheet);
    }

    const backdrop = document.createElement("div");
    backdrop.id = "apk-sheet-backdrop";
    backdrop.className = "apk-sheet-backdrop";
    backdrop.innerHTML = `
      <div class="apk-sheet" role="dialog" aria-modal="true" aria-label="Senkron ve Ayarlar">
        <div class="apk-sheet-handle"></div>
        <div class="apk-sheet-head">
          <div>
            <span class="eyebrow" style="margin:0;">NEURO-YKS 27 · Mobil</span>
            <h3>PC Senkron &amp; Hızlı Kontroller</h3>
          </div>
          <button type="button" class="icon-btn" id="apk-sheet-close" aria-label="Kapat">✕</button>
        </div>

        <div class="apk-section">
          <div class="apk-section-title">
            <span>Durum</span>
            <span class="mono" id="apk-sheet-endpoint">—</span>
          </div>
          <div class="apk-status-grid">
            <div class="apk-stat-box">
              <small>Bağlantı</small>
              <strong id="apk-st-conn">Çevrimdışı</strong>
            </div>
            <div class="apk-stat-box">
              <small>Kuyruk</small>
              <strong id="apk-st-pending">0 işlem</strong>
            </div>
            <div class="apk-stat-box">
              <small>Son Eşitleme</small>
              <strong id="apk-st-last">—</strong>
            </div>
          </div>
          <div class="apk-actions-row">
            <button type="button" class="btn-gold" id="apk-btn-sync-now">Şimdi Eşitle</button>
            <button type="button" class="btn-subtle" id="apk-btn-test-conn">Bağlantıyı Test Et</button>
          </div>
          <div class="apk-test-msg" id="apk-test-msg">İnternet yokken her işlem telefona kaydedilir; PC görünür olunca otomatik gönderilir.</div>
          <div class="apk-outbox-list hidden" id="apk-outbox-list"></div>
        </div>

        <div class="apk-section">
          <div class="apk-section-title"><span>Hızlı Kontroller</span></div>
          <div class="apk-quick-grid">
            <button type="button" class="apk-quick-btn" id="apk-q-quarantine">
              <span>Karantina (+25%)</span>
              <span class="mono" id="apk-q-quarantine-val">Kapalı</span>
            </button>
            <button type="button" class="apk-quick-btn" id="apk-q-checkin">
              <span>Günlük Check-in</span>
              <span class="mono">Aç</span>
            </button>
            <button type="button" class="apk-quick-btn" id="apk-q-theme">
              <span>Tema</span>
              <span class="mono" id="apk-q-theme-val">Koyu</span>
            </button>
            <button type="button" class="apk-quick-btn" id="apk-q-auto">
              <span>Otomatik Analiz</span>
              <span class="mono">Aç</span>
            </button>
          </div>
          <label class="apk-toggle-row" style="margin-top:8px;">
            <span>Odak modunda ekranı açık tut</span>
            <input type="checkbox" id="apk-cfg-keepon" />
          </label>
        </div>

        <div class="apk-section">
          <div class="apk-section-title">
            <span>Uygulama Güncelleme</span>
            <span class="mono" id="apk-ota-ver">v${window.__NEURO_APP_VERSION__ || "1.1.0"}</span>
          </div>
          <div class="apk-test-msg" id="apk-ota-msg">Yeni APK sürümleri GitHub Releases üzerinden SHA-256 doğrulamalı olarak tek dokunuşla kurulur.</div>
          <div class="apk-ota-changelog hidden" id="apk-ota-changelog"></div>
          <div class="apk-ota-progress hidden" id="apk-ota-progress"><div class="apk-ota-progress-bar" id="apk-ota-bar"></div></div>
          <div class="apk-actions-row">
            <button type="button" class="btn-subtle" id="apk-btn-ota-check">Güncellemeyi Kontrol Et</button>
            <button type="button" class="btn-gold hidden" id="apk-btn-ota-install">İndir &amp; Kur</button>
          </div>
        </div>

        <div class="apk-section">
          <div class="apk-section-title"><span>7/24 Bulut Senkron (Sıfır IP)</span></div>
          <div class="apk-field">
            <label for="apk-cfg-cloud">Bulut Senkron Adresi (PC kapalıyken bile çalışır)</label>
            <input type="url" id="apk-cfg-cloud" placeholder="https://<senin-worker>.workers.dev" />
          </div>
          <div class="apk-field">
            <label for="apk-cfg-cloudkey">Bulut Erişim Anahtarı</label>
            <div class="apk-input-row">
              <input type="password" id="apk-cfg-cloudkey" placeholder="Öğrenci Anahtarı" />
              <button type="button" class="btn-subtle btn-xs" id="apk-btn-ck-vis">Göster</button>
            </div>
          </div>
          <details class="apk-advanced">
            <summary>Gelişmiş: Yerel Ev Wi-Fi / VPN Yedek Ayarları (Opsiyonel)</summary>
            <div class="apk-field">
              <label for="apk-cfg-lan">Ev Wi-Fi Adresi (LAN)</label>
              <input type="url" id="apk-cfg-lan" placeholder="Opsiyonel · boş bırakılabilir" />
            </div>
            <div class="apk-field">
              <label for="apk-cfg-remote">Uzaktan Adres (Tünel / VPN)</label>
              <input type="url" id="apk-cfg-remote" placeholder="Opsiyonel" />
            </div>
            <div class="apk-field">
              <label for="apk-cfg-token">LAN Eşleştirme Anahtarı (Token)</label>
              <div class="apk-input-row">
                <input type="password" id="apk-cfg-token" placeholder="PC Token" />
                <button type="button" class="btn-subtle btn-xs" id="apk-btn-tok-vis">Göster</button>
              </div>
            </div>
          </details>
          <div class="apk-actions-row">
            <button type="button" class="btn-subtle" id="apk-btn-save-cfg">Ayarları Kaydet &amp; Eşitle</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);

    // Floating in-app OTA banner at top of main content (visible only when newer APK exists)
    const mainEl = document.querySelector(".container") || document.body;
    if (!document.getElementById("apk-ota-banner")) {
      const ban = document.createElement("div");
      ban.id = "apk-ota-banner";
      ban.className = "apk-ota-banner hidden";
      ban.innerHTML = `<div><strong id="apk-ota-banner-title">Yeni güncelleme hazır</strong><small id="apk-ota-banner-sub">Verilerin korunarak güncellenir.</small></div><button type="button" class="btn-gold btn-xs" id="apk-ota-banner-btn">Güncelle</button>`;
      mainEl.insertBefore(ban, mainEl.firstChild);
      ban.querySelector("#apk-ota-banner-btn").addEventListener("click", () => {
        openSyncSheet();
        renderOtaUi();
      });
    }

    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeSyncSheet();
    });
    document.getElementById("apk-sheet-close").addEventListener("click", closeSyncSheet);
    document.getElementById("apk-btn-sync-now").addEventListener("click", () => {
      setMsg("Eşitleniyor…", "");
      if (AB && typeof AB.requestSync === "function") AB.requestSync(true);
    });
    document.getElementById("apk-btn-test-conn").addEventListener("click", () => {
      saveSettingsFromSheet(false);
      setMsg("Bağlantı test ediliyor…", "");
      if (AB && typeof AB.testConnection === "function") AB.testConnection();
    });
    document.getElementById("apk-btn-save-cfg").addEventListener("click", () => {
      saveSettingsFromSheet(true);
    });
    document.getElementById("apk-btn-ota-check").addEventListener("click", () => {
      otaState = { ...otaState, type: "checking", message: "Yeni sürüm kontrol ediliyor…" };
      renderOtaUi();
      if (AB && typeof AB.checkForUpdate === "function") AB.checkForUpdate(true);
    });
    document.getElementById("apk-btn-ota-install").addEventListener("click", () => {
      if (AB && typeof AB.installLatestUpdate === "function") AB.installLatestUpdate();
    });
    document.getElementById("apk-btn-ck-vis").addEventListener("click", (e) => {
      const inp = document.getElementById("apk-cfg-cloudkey");
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      e.target.textContent = show ? "Gizle" : "Göster";
    });
    document.getElementById("apk-btn-tok-vis").addEventListener("click", (e) => {
      const inp = document.getElementById("apk-cfg-token");
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      e.target.textContent = show ? "Gizle" : "Göster";
    });
    document.getElementById("apk-cfg-keepon").addEventListener("change", (e) => {
      if (AB && typeof AB.setKeepScreenOn === "function") AB.setKeepScreenOn(Boolean(e.target.checked));
    });
    document.getElementById("apk-q-quarantine").addEventListener("click", () => {
      const realBtn = document.getElementById("btn-phone-lock");
      if (realBtn) realBtn.click();
      setTimeout(renderSheetStatus, 100);
    });
    document.getElementById("apk-q-checkin").addEventListener("click", () => {
      closeSyncSheet();
      const realBtn = document.getElementById("btn-open-checkin");
      if (realBtn) realBtn.click();
    });
    document.getElementById("apk-q-theme").addEventListener("click", () => {
      const realBtn = document.getElementById("btn-theme-toggle");
      if (realBtn) realBtn.click();
      setTimeout(() => { syncThemeToAndroid(); renderSheetStatus(); }, 80);
    });
    document.getElementById("apk-q-auto").addEventListener("click", () => {
      closeSyncSheet();
      const realBtn = document.getElementById("btn-auto-drawer");
      if (realBtn) realBtn.click();
    });
  }

  function setMsg(text, kind) {
    const el = document.getElementById("apk-test-msg");
    if (!el) return;
    el.className = "apk-test-msg" + (kind ? " " + kind : "");
    el.textContent = text;
  }

  function saveSettingsFromSheet(syncAfter) {
    const cloudUrl = document.getElementById("apk-cfg-cloud").value.trim();
    const cloudKey = document.getElementById("apk-cfg-cloudkey").value.trim();
    const lan = document.getElementById("apk-cfg-lan").value.trim();
    const remote = document.getElementById("apk-cfg-remote").value.trim();
    const token = document.getElementById("apk-cfg-token").value.trim();
    if (AB && typeof AB.saveSettings === "function") {
      AB.saveSettings(cloudUrl, cloudKey, lan, remote, token);
      setMsg("Ayarlar kaydedildi.", "ok");
      if (syncAfter && typeof AB.requestSync === "function") {
        setTimeout(() => AB.requestSync(true), 120);
      }
    }
  }

  function renderOtaUi() {
    const banner = document.getElementById("apk-ota-banner");
    const verEl = document.getElementById("apk-ota-ver");
    const msgEl = document.getElementById("apk-ota-msg");
    const logEl = document.getElementById("apk-ota-changelog");
    const progWrap = document.getElementById("apk-ota-progress");
    const barEl = document.getElementById("apk-ota-bar");
    const instBtn = document.getElementById("apk-btn-ota-install");
    const chkBtn = document.getElementById("apk-btn-ota-check");

    if (verEl) verEl.textContent = `v${otaState.currentVersionName} (${otaState.currentVersionCode})`;
    if (banner) {
      if (otaState.hasUpdate && otaState.release) {
        banner.classList.remove("hidden");
        const bt = document.getElementById("apk-ota-banner-title");
        const bs = document.getElementById("apk-ota-banner-sub");
        if (bt) bt.textContent = `Yeni sürüm hazır: v${otaState.release.versionName}`;
        if (bs) bs.textContent = "Tek dokunuşla SHA-256 doğrulamalı güncelle · Verilerin korunur.";
      } else {
        banner.classList.add("hidden");
      }
    }
    if (msgEl && otaState.message) {
      msgEl.textContent = otaState.message;
      msgEl.className = "apk-test-msg" + (otaState.type === "error" ? " err" : (otaState.type === "available" || otaState.type === "up_to_date" || otaState.type === "installing") ? " ok" : "");
    }
    if (logEl) {
      const notes = otaState.release && otaState.release.changelog;
      if (otaState.hasUpdate && notes) {
        logEl.textContent = notes;
        logEl.classList.remove("hidden");
      } else {
        logEl.classList.add("hidden");
      }
    }
    if (progWrap && barEl) {
      const busyDl = otaState.type === "downloading" || otaState.type === "verifying" || otaState.type === "installing";
      progWrap.classList.toggle("hidden", !busyDl);
      barEl.style.width = `${Math.max(0, Math.min(100, Number(otaState.progress || 0)))}%`;
    }
    if (instBtn) {
      instBtn.classList.toggle("hidden", !otaState.hasUpdate);
      instBtn.disabled = otaState.type === "downloading" || otaState.type === "verifying";
    }
    if (chkBtn) chkBtn.disabled = otaState.type === "checking" || otaState.type === "downloading";
  }

  function describeOutboxOp(op) {
    const p = op.path || "";
    const b = safeParse(op.bodyJson, {}) || {};
    if (p === "/api/flow/log") {
      const mins = Math.max(0, Math.round(Number(b.duration_seconds || 0) / 60));
      return `${b.subject || "Çalışma"} · ${mins} dk (${b.mission_outcome || "done"})`;
    }
    if (p === "/api/mission/toggle") return `Görev ${b.done ? "tamamlandı" : "geri alındı"}`;
    if (p === "/api/phone-lock") return `Karantina ${b.active ? "açıldı" : "kapandı"}`;
    if (p === "/api/checkin") return `Check-in (${b.energy || 6}/10)`;
    if (p === "/api/exam/add") return `Deneme: ${b.name || ""}`;
    if (p === "/api/saga/toggle") return `Yol haritası taşı güncellendi`;
    if (p === "/api/topic/update") return `Konu ilerlemesi güncellendi`;
    if (p === "/api/shop/buy") return `Ödül kullanımı`;
    return p.replace("/api/", "");
  }

  function renderSheetStatus() {
    const st = getCachedState();
    const conn = document.getElementById("apk-st-conn");
    const pend = document.getElementById("apk-st-pending");
    const last = document.getElementById("apk-st-last");
    const ep = document.getElementById("apk-sheet-endpoint");
    if (conn) conn.textContent = syncStatus.state === "online" ? (syncStatus.syncMode === "lan" ? "PC Bağlı" : "Bulut Bağlı") : syncStatus.state === "syncing" ? "Eşitleniyor" : syncStatus.state === "error" ? "Hata" : "Çevrimdışı";
    if (pend) pend.textContent = `${Number(syncStatus.pendingCount || 0)} işlem`;
    if (last) last.textContent = fmtShortTime(syncStatus.lastSyncAt);
    if (ep) ep.textContent = syncStatus.activeEndpoint || "Bağlı değil";

    const qBtn = document.getElementById("apk-q-quarantine");
    const qVal = document.getElementById("apk-q-quarantine-val");
    const locked = Boolean(st && st.profile && st.profile.gamification && st.profile.gamification.phone_lock_active);
    if (qBtn) qBtn.classList.toggle("active", locked);
    if (qVal) qVal.textContent = locked ? "Açık" : "Kapalı";

    const thVal = document.getElementById("apk-q-theme-val");
    if (thVal) thVal.textContent = document.documentElement.getAttribute("data-theme") === "light" ? "Açık" : "Koyu";

    const listEl = document.getElementById("apk-outbox-list");
    if (listEl && AB && typeof AB.getPendingOps === "function") {
      const ops = safeParse(AB.getPendingOps(), []) || [];
      if (ops.length > 0) {
        listEl.classList.remove("hidden");
        listEl.innerHTML = ops.slice(0, 15).map((op) => `
          <div class="apk-outbox-item">
            <span>${describeOutboxOp(op)}</span>
            <span class="mono">${fmtShortTime(op.createdAt)}</span>
          </div>`).join("");
      } else {
        listEl.classList.add("hidden");
        listEl.innerHTML = "";
      }
    }
    if (syncStatus.lastError && syncStatus.state === "error") {
      setMsg("Son hata: " + syncStatus.lastError, "err");
    } else if (syncStatus.state === "online") {
      setMsg(syncStatus.syncMode === "lan" ? "PC ile yerel ağ üzerinden eşitlendi." : "7/24 Bulut ile eşitlendi — PC kapalı olsa bile çalışır.", "ok");
    }
    renderOtaUi();
  }

  function openSyncSheet() {
    buildSyncSheet();
    if (AB && typeof AB.getSettings === "function") {
      const cfg = safeParse(AB.getSettings(), {}) || {};
      document.getElementById("apk-cfg-cloud").value = cfg.cloudUrl || "";
      document.getElementById("apk-cfg-cloudkey").value = cfg.cloudKey || "";
      document.getElementById("apk-cfg-lan").value = cfg.lanUrl || "";
      document.getElementById("apk-cfg-remote").value = cfg.remoteUrl || "";
      document.getElementById("apk-cfg-token").value = cfg.token || "";
      document.getElementById("apk-cfg-keepon").checked = Boolean(cfg.keepScreenOn);
    }
    if (AB && typeof AB.getAppInfo === "function") {
      const info = safeParse(AB.getAppInfo(), null);
      if (info) {
        otaState.currentVersionName = info.versionName || otaState.currentVersionName;
        otaState.currentVersionCode = info.versionCode || otaState.currentVersionCode;
      }
    }
    sheetOpen = true;
    refreshNativeSyncStatus();
    const bd = document.getElementById("apk-sheet-backdrop");
    const sh = bd && bd.querySelector(".apk-sheet");
    if (sh) sh.scrollTop = 0;
    if (bd) bd.classList.add("open");
  }

  function closeSyncSheet() {
    sheetOpen = false;
    const bd = document.getElementById("apk-sheet-backdrop");
    if (bd) bd.classList.remove("open");
  }

  function syncThemeToAndroid() {
    const theme = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
    if (AB && typeof AB.setSystemBarTheme === "function") {
      try { AB.setSystemBarTheme(theme); } catch (_) {}
    }
  }

  // ---------------- CALLBACKS FROM NATIVE KOTLIN ----------------
  window.__neuroOnSyncStatus = function (rawJson) {
    const st = safeParse(rawJson, null);
    if (st) syncStatus = { ...syncStatus, ...st };
    updateSyncUi();
  };

  window.__neuroOnSyncComplete = function (rawJson) {
    const info = safeParse(rawJson, {}) || {};
    const changed = info.dataChanged !== false;
    refreshNativeSyncStatus();
    if (!changed) return;

    // Invalidate cached keys so fresh DB snapshot loads cleanly
    delete MEMORY_CACHE["state"];
    delete MEMORY_CACHE["radar"];
    delete MEMORY_CACHE["mastery"];
    delete MEMORY_CACHE["decks"];
    delete MEMORY_CACHE["books_toc"];
    delete MEMORY_CACHE["auto_status"];
    Object.keys(MEMORY_CACHE).forEach((k) => { if (k.startsWith("deck:")) delete MEMORY_CACHE[k]; });

    if (info.applied && Number(info.applied) > 0 && typeof window.toast === "function") {
      window.toast(info.mode === "cloud" ? `Buluta aktarıldı (${info.applied} işlem).` : `PC eşitlendi (${info.applied} işlem aktarıldı).`, "sage");
    }
    // Reload live UI safely without interrupting an active study overlay or deck player
    const deckOpen = !document.getElementById("deck-overlay")?.classList.contains("hidden");
    const studyOpen = !document.getElementById("study-overlay")?.classList.contains("hidden");
    if (!deckOpen && !studyOpen && typeof window.loadState === "function") {
      window.loadState(false).then(() => updateSyncUi()).catch(() => {});
    } else {
      updateSyncUi();
    }
  };

  window.__neuroOnOtaEvent = function (rawJson) {
    const ev = safeParse(rawJson, null);
    if (!ev) return;
    if (ev.type === "available") {
      otaState = { ...otaState, ...ev, hasUpdate: true };
      if (typeof window.toast === "function" && ev.release) {
        window.toast(`Yeni güncelleme hazır: v${ev.release.versionName}`, "gold");
      }
    } else if (ev.type === "up_to_date" || ev.type === "no_release") {
      otaState = { ...otaState, ...ev, hasUpdate: false };
    } else if (ev.type === "downloading" || ev.type === "verifying" || ev.type === "installing" || ev.type === "checking" || ev.type === "error" || ev.type === "permission_needed") {
      otaState = { ...otaState, ...ev };
    }
    renderOtaUi();
  };

  window.__neuroOnTestResult = function (rawJson) {
    const r = safeParse(rawJson, {}) || {};
    setMsg(r.message || (r.ok ? "PC bağlantısı başarılı!" : "PC'ye ulaşılamadı."), r.ok ? "ok" : "err");
  };

  window.__neuroSetInsets = function (topPx, bottomPx) {
    document.documentElement.style.setProperty("--apk-inset-top", `${Math.max(0, Number(topPx || 0))}px`);
    document.documentElement.style.setProperty("--apk-inset-bottom", `${Math.max(0, Number(bottomPx || 0))}px`);
  };

  window.__neuroHandleBack = function () {
    // 1. Close APK sync sheet
    if (sheetOpen) { closeSyncSheet(); return true; }
    // 2. Close Deck player
    const deck = document.getElementById("deck-overlay");
    if (deck && !deck.classList.contains("hidden")) {
      document.getElementById("btn-deck-close")?.click();
      return true;
    }
    // 3. Close Auto drawer
    const drawer = document.getElementById("auto-drawer");
    if (drawer && !drawer.classList.contains("hidden")) {
      document.getElementById("btn-close-auto-drawer")?.click();
      return true;
    }
    // 4. Close open modals
    for (const id of ["quiz-modal", "boss-picker-modal", "checkin-modal"]) {
      const m = document.getElementById(id);
      if (m && !m.classList.contains("hidden")) {
        const closeBtn = m.querySelector(".icon-btn");
        if (closeBtn) closeBtn.click();
        else m.classList.add("hidden");
        return true;
      }
    }
    // 5. Minimize fullscreen focus timer instead of exiting!
    const study = document.getElementById("study-overlay");
    if (study && !study.classList.contains("hidden")) {
      document.getElementById("btn-minimize-study")?.click();
      return true;
    }
    // 6. Switch back to Bugün tab if on another tab
    const activeTab = document.querySelector(".nav-tab.active");
    if (activeTab && activeTab.dataset.tab !== "command") {
      document.querySelector('.nav-tab[data-tab="command"]')?.click();
      document.querySelectorAll(".mobile-nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === "command"));
      window.scrollTo({ top: 0, behavior: "smooth" });
      return true;
    }
    return false;
  };

  // ---------------- BOOT ----------------
  document.addEventListener("DOMContentLoaded", () => {
    buildSyncSheet();
    refreshNativeSyncStatus();
    syncThemeToAndroid();

    // Keep sync label honest even after app.js loadState() writes desktop text
    const syncLbl = document.getElementById("sync-label");
    if (syncLbl && window.MutationObserver) {
      new MutationObserver(() => {
        const want = labelForSync();
        if (syncLbl.textContent !== want) syncLbl.textContent = want;
      }).observe(syncLbl, { childList: true, characterData: true, subtree: true });
    }
    // Mirror theme changes to native Android status/nav bars
    if (window.MutationObserver) {
      new MutationObserver(() => syncThemeToAndroid()).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }
    // Quick 1-tap mission complete/undo on checkbox inside APK
    const mList = document.getElementById("mission-list");
    if (mList) {
      mList.addEventListener("click", (ev) => {
        const chk = ev.target.closest(".mission-check");
        if (!chk) return;
        const row = chk.closest(".mission-item");
        const mid = row && row.dataset && row.dataset.mid;
        if (!mid) return;
        ev.stopPropagation();
        ev.preventDefault();
        if (typeof window.apiPost === "function") {
          window.apiPost("/api/mission/toggle", { mission_id: mid }).then((res) => {
            if (res && res.ok && typeof window.toast === "function") {
              window.toast(res.mission && res.mission.done ? "Görev tamamlandı — PC kuyruğuna eklendi." : "Görev geri açıldı.", res.mission && res.mission.done ? "sage" : "amber");
            }
          }).catch(() => {});
        }
      }, true);
    }

    // Gracefully hide missing optional crop images (e.g. if a deck crop isn't generated yet on PC)
    document.addEventListener("error", (ev) => {
      const t = ev.target;
      if (t && t.tagName === "IMG" && String(t.getAttribute("src") || "").startsWith("/quiz-crops/")) {
        const wrap = t.closest("a") || t;
        wrap.style.display = "none";
      }
    }, true);

    // Instant notification sync whenever app starts/pauses/resumes/resets/finishes stopwatch
    initNativeRev();
    if (typeof window.saveFlowState === "function") {
      const origSaveFlowState = window.saveFlowState;
      window.saveFlowState = function (syncDisk) {
        const res = origSaveFlowState.call(this, syncDisk);
        try {
          if (typeof window.buildActiveFlowPayload === "function") {
            syncNativeTimerFromPayload(window.buildActiveFlowPayload(), true);
          }
        } catch (_) {}
        return res;
      };
    }

    // Also reconcile immediately if native notification holds a newer Pause/Resume state
    if (AB && typeof AB.getNativeTimerState === "function") {
      const snap = safeParse(AB.getNativeTimerState(), null);
      if (snap && snap.active) {
        applyNativeTimerSnapshot(snap);
      }
    }

    // Lightweight safety heartbeat (updates notification progress/state if anything drifted)
    setInterval(() => {
      try {
        if (typeof window.buildActiveFlowPayload === "function") {
          syncNativeTimerFromPayload(window.buildActiveFlowPayload(), false);
        }
      } catch (_) {}
    }, 2000);
  });
})();
