/* NEURO-YKS 2027 — Live MMORPG Boss Arena, Campaign Roadmap & Zero-Friction Flow OS */

let STATE = null;
let RADAR_DATA = null;
let TOC_BOOKS = [];
let SELECTED_TOC_BOOK = null;
let TOC_SEARCH = "";
let TOC_ONLY_GUIDED = false;
let CURRENT_VERSION = null;
let SELECTED_REALM_ID = "ayt_kimya";
let SELECTED_EXAM_TYPE = "tyt";
let SOUND_ENABLED = true;

const FLOW_STORAGE_KEY = "neuro_yks_flow_sw_v3";
let flowInterval = null;
let flowSparkNotified = false;
let STUDY_OVERLAY_OPEN = false;
let flowState = loadSavedFlowState();

let breakInterval = null;
let breakSeconds = 0;
let ACTIVE_BREAK_META = null;
let PAUSED_PARK = [];
let DISK_RESTORED_ONCE = false;
let LAST_DISK_HB_MS = 0;

function defaultFlowState() {
  return {
    running: false,
    startedAtMs: null,
    sessionStartIso: null,
    pausedAtMs: null,
    pausedTotalSec: 0,
    accumulatedSec: 0,
    subject: "AYT Matematik",
    source: "Orijinal AYT Matematik",
    topic: "Trigonometrik Denklemler — Sarı Test 22 (Kazanım · Kolay)",
    topicId: "am_trigo",
    missionId: "d2_mat_trigo_t22",
    missionTitle: "Trigonometrik Denklemler — Sarı Test 22 (Kazanım · Kolay)",
    pageRange: "Sayfa 130–131",
  };
}

function loadSavedFlowState() {
  try {
    const raw = localStorage.getItem(FLOW_STORAGE_KEY);
    if (!raw) return defaultFlowState();
    return { ...defaultFlowState(), ...JSON.parse(raw) };
  } catch (_) {
    return defaultFlowState();
  }
}

function buildActiveFlowPayload() {
  const sec = getFlowElapsedSeconds();
  if (!flowState.running && sec <= 0) return null;
  return {
    status: flowState.running ? "running" : "paused",
    running: Boolean(flowState.running),
    subject: flowState.subject || "AYT Matematik",
    source: flowState.source || "",
    topic: flowState.topic || "",
    topic_id: flowState.topicId || null,
    mission_id: flowState.missionId || null,
    mission_title: flowState.missionTitle || null,
    page_range: flowState.pageRange || null,
    accumulated_sec: sec,
    paused_total_sec: Math.max(0, Number(flowState.pausedTotalSec || 0)),
    session_start_iso: flowState.sessionStartIso || null,
    paused_at_iso: flowState.pausedAtMs ? new Date(flowState.pausedAtMs).toISOString().slice(0, 19) : null,
  };
}

function persistSessionToDisk(useBeacon = false) {
  const payload = {
    active_flow: buildActiveFlowPayload(),
    paused_park: PAUSED_PARK,
    break_timer:
      ACTIVE_BREAK_META && breakSeconds > 0
        ? { title: ACTIVE_BREAK_META.title, remaining_sec: breakSeconds }
        : null,
  };
  try {
    if (useBeacon && navigator.sendBeacon) {
      const blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
      navigator.sendBeacon("/api/flow/save", blob);
      return;
    }
    fetch("/api/flow/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => {});
  } catch (_) {}
}

function saveFlowState(syncDisk = true) {
  try { localStorage.setItem(FLOW_STORAGE_KEY, JSON.stringify(flowState)); } catch (_) {}
  if (syncDisk) {
    LAST_DISK_HB_MS = Date.now();
    persistSessionToDisk(false);
  }
}

function parkCurrentFlowIfNeeded(targetTopicId = null, targetMissionId = null) {
  const sec = getFlowElapsedSeconds();
  if (sec <= 0) return false;
  // Same exact mission/topic already loaded -> keep continuing it, don't duplicate
  if (
    (targetMissionId && flowState.missionId === targetMissionId) ||
    (!targetMissionId && targetTopicId && flowState.topicId === targetTopicId && !flowState.missionId)
  ) {
    return false;
  }
  if (flowInterval) { clearInterval(flowInterval); flowInterval = null; }
  const entry = {
    id: `park_${Date.now().toString(36)}`,
    subject: flowState.subject || "AYT Matematik",
    source: flowState.source || "",
    topic: flowState.topic || flowState.subject || "Oturum",
    topic_id: flowState.topicId || null,
    mission_id: flowState.missionId || null,
    mission_title: flowState.missionTitle || null,
    page_range: flowState.pageRange || null,
    accumulated_sec: sec,
    paused_total_sec: Math.max(0, Number(flowState.pausedTotalSec || 0)),
    session_start_iso: flowState.sessionStartIso || null,
    paused_at_iso: new Date().toISOString().slice(0, 19),
  };
  // Replace existing park item for same mission/topic so list stays clean
  PAUSED_PARK = PAUSED_PARK.filter(
    (p) => !((entry.mission_id && p.mission_id === entry.mission_id) || (!entry.mission_id && p.topic === entry.topic && p.page_range === entry.page_range))
  );
  PAUSED_PARK.unshift(entry);
  PAUSED_PARK = PAUSED_PARK.slice(0, 10);

  flowState.running = false;
  flowState.startedAtMs = null;
  flowState.sessionStartIso = null;
  flowState.pausedAtMs = null;
  flowState.pausedTotalSec = 0;
  flowState.accumulatedSec = 0;
  flowSparkNotified = false;
  toast(`⏸️ Önceki oturum (${fmtStopwatch(sec)}) duraklatılanlara kaydedildi — kaldığın yerden devam edebilirsin.`, "gold");
  return true;
}

function resumeParkedSession(parkId, autoOpen = true) {
  const idx = PAUSED_PARK.findIndex((p) => p.id === parkId);
  if (idx === -1) return;
  const item = PAUSED_PARK[idx];
  // Park current paused/running session first if it has elapsed time
  if (getFlowElapsedSeconds() > 0) {
    parkCurrentFlowIfNeeded(item.topic_id, item.mission_id);
  }
  PAUSED_PARK = PAUSED_PARK.filter((p) => p.id !== parkId);

  flowState.running = false;
  flowState.startedAtMs = null;
  flowState.subject = item.subject || "AYT Matematik";
  flowState.source = item.source || "";
  flowState.topic = item.topic || "";
  flowState.topicId = item.topic_id || null;
  flowState.missionId = item.mission_id || null;
  flowState.missionTitle = item.mission_title || null;
  flowState.pageRange = item.page_range || null;
  flowState.accumulatedSec = Math.max(0, Number(item.accumulated_sec || 0));
  flowState.pausedTotalSec = Math.max(0, Number(item.paused_total_sec || 0));
  flowState.sessionStartIso = item.session_start_iso || new Date().toISOString().slice(0, 19);
  flowState.pausedAtMs = Date.now();
  flowSparkNotified = flowState.accumulatedSec >= 180;

  saveFlowState(true);
  syncFlowInputsFromState();
  renderLiveBossArena();
  renderFlowStopwatchUI();
  renderPausedParkList();
  if (autoOpen) {
    startFlowAndEnterStudyingState();
  }
}

function discardParkedSession(parkId) {
  PAUSED_PARK = PAUSED_PARK.filter((p) => p.id !== parkId);
  persistSessionToDisk(false);
  renderPausedParkList();
}

function renderPausedParkList() {
  const wrap = document.getElementById("paused-park-wrap");
  const list = document.getElementById("paused-park-list");
  if (!wrap || !list) return;
  if (!PAUSED_PARK.length) {
    wrap.classList.add("hidden");
    list.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  list.innerHTML = PAUSED_PARK.map(
    (p) => `
      <div class="paused-park-row">
        <div class="paused-park-info">
          <strong>${escapeHtml(p.topic || p.subject)}</strong>
          <small class="muted-xs">${escapeHtml(p.subject)}${p.page_range ? ` · ${escapeHtml(p.page_range)}` : ""}</small>
        </div>
        <div class="paused-park-actions">
          <span class="tag amber mono">${fmtStopwatch(p.accumulated_sec || 0)}</span>
          <button type="button" class="btn-gold btn-teacher-sm btn-resume-park" data-pid="${escapeHtml(p.id)}">▶ Devam</button>
          <button type="button" class="btn-subtle btn-teacher-sm btn-drop-park" data-pid="${escapeHtml(p.id)}" title="Sil">✕</button>
        </div>
      </div>`
  ).join("");
  list.querySelectorAll(".btn-resume-park").forEach((b) => {
    b.addEventListener("click", () => resumeParkedSession(b.dataset.pid, true));
  });
  list.querySelectorAll(".btn-drop-park").forEach((b) => {
    b.addEventListener("click", () => discardParkedSession(b.dataset.pid));
  });
}

function getFlowElapsedSeconds() {
  let total = flowState.accumulatedSec || 0;
  if (flowState.running && flowState.startedAtMs) {
    total += Math.floor((Date.now() - flowState.startedAtMs) / 1000);
  }
  return Math.max(0, total);
}

function fmtStopwatch(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function fmtClock(sec) {
  return `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;
}

const SOURCE_DEFAULTS = {
  "AYT Kimya": "2025 Orbital AYT Kimya",
  "AYT Biyoloji": "345 AYT Biyoloji",
  "AYT Fizik": "345 AYT Fizik",
  "AYT Matematik": "Orijinal AYT Matematik",
  "TYT-AYT Geometri": "Kenan Kara TYT-AYT Geometri VDK",
  "TYT Kimya": "Orbital TYT Kimya",
  "TYT Biyoloji": "Biyotik TYT Biyoloji",
  "TYT Dil Bilgisi": "Hız ve Renk TYT Dil Bilgisi",
  "TYT Matematik": "TYT Matematik Soru Bankası",
  "TYT Türkçe": "TYT Türkçe",
};

const FEELING_LABELS = {
  flow: "Aktı & Oturdu",
  grind: "Kritik — Zorladı ama Çözdüm",
  fog: "Tekrar Lazım",
};

const REASON_LABELS = {
  bilgi_eksigi: "Bilgi Eksiği",
  dikkat: "Dikkat Hatası",
  yorum: "Yorum / Tuzak",
  islem: "İşlem / Hız",
  tekrar_lazim: "Tekrar Lazım (Akış)",
};

const EXAM_TEMPLATES = {
  tyt: [
    { key: "Turkce", label: "Türkçe (40)", max: 40 },
    { key: "Sosyal", label: "Sosyal (20)", max: 20 },
    { key: "Matematik", label: "Matematik (40)", max: 40 },
    { key: "Fen", label: "Fen (20)", max: 20 },
  ],
  ayt: [
    { key: "Matematik", label: "AYT Mat (40)", max: 40 },
    { key: "Fizik", label: "AYT Fizik (14)", max: 14 },
    { key: "Kimya", label: "AYT Kimya (13)", max: 13 },
    { key: "Biyoloji", label: "AYT Biyo (13)", max: 13 },
  ],
};

// ---------------- MINIMAL ACADEMIC GEOMETRIC EMBLEMS ----------------
function bossSvgMarkup(emblem, defeated = false) {
  const cls = `boss-svg${defeated ? " defeated" : ""}`;
  const shapes = {
    dragon: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 21 7 21 17 12 22 3 17 3 7 12 2"/><path d="M12 7v10M7.5 9.5L12 12l4.5-2.5"/></svg>`,
    hydra: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><circle cx="5" cy="7" r="2"/><circle cx="19" cy="7" r="2"/><circle cx="5" cy="17" r="2"/><circle cx="19" cy="17" r="2"/><path d="M6.7 8.3l3.1 2.2M17.3 8.3l-3.1 2.2M6.7 15.7l3.1-2.2M17.3 15.7l-3.1-2.2"/></svg>`,
    serpent: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 16c3-9 6-9 9 0s6 9 9 0"/><circle cx="12" cy="12" r="9" opacity="0.3"/></svg>`,
    golem: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="3"/><line x1="8" y1="12" x2="16" y2="12"/><line x1="12" y1="8" x2="12" y2="16"/></svg>`,
    monolith: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 20 12 12 22 4 12 12 2"/><circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none"/></svg>`,
    ent: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3c4 3 6 6.5 6 10a6 6 0 1 1-12 0c0-3.5 2-7 6-10z"/><line x1="12" y1="9" x2="12" y2="18"/></svg>`,
    wisp: `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M8 12h8M12 8l4 4-4 4"/></svg>`,
  };
  if (defeated) {
    return `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="var(--sage)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9" opacity="0.35"/><polyline points="8.5 12.5 11 15 16 9.5"/></svg>`;
  }
  return shapes[emblem] || shapes.monolith;
}

function stripAcademicEmoji(txt) {
  return String(txt || "")
    .replace(/^[\p{Extended_Pictographic}\uFE0F\s]+/gu, "")
    .replace(/[\p{Extended_Pictographic}\uFE0F]/gu, "")
    .replace(/\s+/g, " ")
    .trim();
}

function academicRealmLabel(subj) {
  if (!subj) return "DERS";
  const exam = subj.exam_type ? `${subj.exam_type} · ` : "";
  return `${exam}${subj.name || ""}`;
}

// ---------------- WEB AUDIO IMPACT & CHIMES ----------------
function playChime(kind = "xp") {
  if (!SOUND_ENABLED) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (kind === "hit" || kind === "crit") {
      // Punchy RPG sword strike + resonant chord
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(kind === "crit" ? 260 : 190, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(55, ctx.currentTime + 0.16);
      g.gain.setValueAtTime(0.14, ctx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.19);
      osc.connect(g); g.connect(ctx.destination);
      osc.start(); osc.stop(ctx.currentTime + 0.2);

      const notes = kind === "crit" ? [523.25, 659.25, 783.99, 1046.5] : [440, 554.37, 659.25];
      notes.forEach((f, i) => {
        const o2 = ctx.createOscillator();
        const g2 = ctx.createGain();
        o2.type = "triangle";
        o2.frequency.value = f;
        const t = ctx.currentTime + 0.08 + i * 0.065;
        g2.gain.setValueAtTime(0.001, t);
        g2.gain.exponentialRampToValueAtTime(0.075, t + 0.02);
        g2.gain.exponentialRampToValueAtTime(0.001, t + 0.24);
        o2.connect(g2); g2.connect(ctx.destination);
        o2.start(t); o2.stop(t + 0.26);
      });
      return;
    }

    const notes =
      kind === "level" ? [523.25, 659.25, 783.99, 1046.5] :
      kind === "alarm" ? [784, 587, 784, 587] :
      [440, 554.37, 659.25];
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const t = ctx.currentTime + idx * 0.08;
      gain.gain.setValueAtTime(0.001, t);
      gain.gain.exponentialRampToValueAtTime(0.07, t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
      osc.connect(gain); gain.connect(ctx.destination);
      osc.start(t); osc.stop(t + 0.24);
    });
  } catch (_) {}
}

function toast(msg, tone = "gold") {
  const wrap = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${tone}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

// ---------------- COMBAT ANIMATION ENGINE ----------------
function playBossHitAnimation(combat) {
  if (!combat) return;
  const stage = document.getElementById("boss-stage");
  const spriteWrap = document.getElementById("boss-sprite-wrap");
  const slash = document.getElementById("slash-fx");
  const floatLayer = document.getElementById("damage-float-layer");
  const logEl = document.getElementById("combat-log");
  const ghostBar = document.getElementById("arena-hp-ghost");
  const fillBar = document.getElementById("arena-hp-fill");

  // Elden-Ring style delayed gold ghost-damage trail!
  if (ghostBar && fillBar && typeof combat.hp_before === "number" && typeof combat.hp_after === "number") {
    const maxHp = Math.max(1, combat.hp_max || 100);
    const beforePct = Math.max(0, Math.min(100, Math.round((combat.hp_before / maxHp) * 100)));
    const afterPct = Math.max(0, Math.min(100, Math.round((combat.hp_after / maxHp) * 100)));
    ghostBar.style.transition = "none";
    ghostBar.style.width = `${beforePct}%`;
    fillBar.style.width = `${afterPct}%`;
    void ghostBar.offsetWidth;
    ghostBar.style.transition = "";
    requestAnimationFrame(() => {
      ghostBar.style.width = `${afterPct}%`;
    });
  }

  if (stage) {
    stage.classList.remove("hit-flash");
    void stage.offsetWidth;
    stage.classList.add("hit-flash");
  }
  if (spriteWrap) {
    spriteWrap.classList.remove("shake");
    void spriteWrap.offsetWidth;
    spriteWrap.classList.add("shake");
  }
  if (slash) {
    slash.classList.remove("hidden", "active");
    void slash.offsetWidth;
    slash.classList.add("active");
    setTimeout(() => slash.classList.add("hidden"), 460);
  }
  if (floatLayer) {
    const pop = document.createElement("div");
    pop.className = `dmg-pop${combat.is_crit ? " crit" : ""}`;
    pop.textContent = combat.is_crit ? `KRİTİK! -${combat.damage}` : `-${combat.damage} DMG`;
    floatLayer.appendChild(pop);
    setTimeout(() => pop.remove(), 1400);

    if (combat.defeated) {
      setTimeout(() => {
        const slain = document.createElement("div");
        slain.className = "dmg-pop slain";
        slain.textContent = `BOSS YENİLDİ! +${combat.bounty_xp} XP`;
        floatLayer.appendChild(slain);
        setTimeout(() => slain.remove(), 1600);
      }, 360);
    }
  }
  if (logEl) {
    logEl.classList.remove("hidden");
    const pctNow = Math.round(100 - ((combat.hp_after / Math.max(1, combat.hp_max)) * 100));
    logEl.textContent = combat.defeated
      ? `Konu tamamlandı · Bonus +${combat.bounty_xp} XP & +${combat.bounty_gold} NC.`
      : `İlerleme güncellendi · %${pctNow}`;
  }
  playChime(combat.is_crit || combat.defeated ? "crit" : "hit");
}

function announceReward(reward, combatEvent = null) {
  if (combatEvent) {
    playBossHitAnimation(combatEvent);
  }
  if (!reward) return;
  const multTag = reward.multiplier > 1 ? ` (Karantina ${reward.multiplier}x)` : "";
  toast(`+${reward.xp_gain} XP · +${reward.gold_gain} NC${multTag}`, "emerald");
  if (!combatEvent) playChime(reward.leveled_up ? "level" : "xp");

  if (reward.leveled_up) toast(`Seviye atladın: Sv. ${reward.new_level}`, "gold");
  if (reward.streak_incremented) toast("Günlük seri +1 arttı.", "gold");
  (reward.unlocked_badges || []).forEach((b) => toast(`Yeni başarım: ${b.name}`, "gold"));
}

// ---------------- API LAYER ----------------
async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  return r.json();
}

async function apiPost(url, body = {}) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json();
  if (data.state) {
    STATE = data.state;
    CURRENT_VERSION = STATE.version;
    renderAll();
  }
  return data;
}

async function loadState(fromPoll = false) {
  try {
    const reqs = [
      apiGet("/api/state"),
      apiGet("/api/radar"),
      apiGet("/api/books/toc").catch(() => ({ ok: false, books: [] })),
    ];
    if (!DISK_RESTORED_ONCE) {
      reqs.push(apiGet("/api/flow/active").catch(() => ({ ok: false, active_session: null })));
    }
    const [data, radarResp, tocResp, activeResp] = await Promise.all(reqs);
    STATE = data;
    RADAR_DATA = radarResp;
    if (tocResp && Array.isArray(tocResp.books)) {
      TOC_BOOKS = tocResp.books;
      if (!SELECTED_TOC_BOOK && TOC_BOOKS.length) {
        SELECTED_TOC_BOOK = TOC_BOOKS[0].book_file;
      }
    }
    if (!DISK_RESTORED_ONCE) {
      DISK_RESTORED_ONCE = true;
      restoreSessionFromDisk(activeResp?.active_session || null);
    }
    CURRENT_VERSION = data.version;
    syncArenaWithActiveSprint(!fromPoll);
    document.getElementById("sync-dot").classList.remove("offline");
    document.getElementById("sync-label").textContent = "Disk senkronu açık";
    renderAll();
    if (fromPoll) toast("Veri güncellendi.", "gold");
  } catch (_) {
    document.getElementById("sync-dot").classList.add("offline");
    document.getElementById("sync-label").textContent = "Bağlantı kesildi";
  }
}

function restoreSessionFromDisk(diskSess) {
  if (!diskSess || typeof diskSess !== "object") return;

  if (Array.isArray(diskSess.paused_park)) {
    PAUSED_PARK = diskSess.paused_park;
  }

  const af = diskSess.active_flow;
  if (af && typeof af === "object" && (Number(af.accumulated_sec || 0) > 0 || af.status === "paused" || af.status === "running")) {
    const diskSec = Math.max(0, Number(af.accumulated_sec || 0));
    const localSec = getFlowElapsedSeconds();
    // Prefer disk snapshot whenever localStorage is empty/behind OR disk auto-paused after PC reboot!
    if (diskSec >= localSec || af.auto_paused || !flowState.running) {
      if (flowInterval) { clearInterval(flowInterval); flowInterval = null; }
      flowState.subject = af.subject || flowState.subject;
      flowState.source = af.source || "";
      flowState.topic = af.topic || "";
      flowState.topicId = af.topic_id || null;
      flowState.missionId = af.mission_id || null;
      flowState.missionTitle = af.mission_title || null;
      flowState.pageRange = af.page_range || null;
      flowState.accumulatedSec = diskSec;
      flowState.pausedTotalSec = Math.max(0, Number(af.paused_total_sec || 0));
      flowState.sessionStartIso = af.session_start_iso || null;
      flowState.running = af.status === "running" && !af.auto_paused;
      flowState.startedAtMs = flowState.running ? Date.now() : null;
      flowState.pausedAtMs = flowState.running ? null : Date.now();
      flowSparkNotified = diskSec >= 180;
      saveFlowState(false);
      syncFlowInputsFromState();
      if (flowState.running) ensureFlowTick();

      if (diskSec > 0) {
        const msg = af.auto_paused
          ? `⏸️ PC/sekme kapanmadan önceki oturumun (${fmtStopwatch(diskSec)} · ${flowState.topic}) korundu — Devam Et'e basabilirsin!`
          : `⏸️ Duraklatılmış oturumun geri yüklendi: ${fmtStopwatch(diskSec)} · ${flowState.topic}`;
        setTimeout(() => toast(msg, "gold"), 350);
      }
    }
  } else if (getFlowElapsedSeconds() > 0) {
    // Local had an unsynced paused session before this upgrade — immediately save it to disk!
    persistSessionToDisk(false);
  }

  const bt = diskSess.break_timer;
  if (bt && bt.title && Number(bt.remaining_sec || 0) > 0 && !breakInterval) {
    startBreakTimer(bt.title, 0, Number(bt.remaining_sec));
  }
}

function syncArenaWithActiveSprint(syncRealm = false) {
  if (!STATE || !STATE.sprint) return;
  const missions = STATE.sprint.missions || [];
  if (!missions.length) return;
  const firstOpen =
    missions.find((m) => !m.done && Number(m.in_progress_sec || 0) > 0) ||
    missions.find((m) => !m.done && m.category === "rush") ||
    missions.find((m) => !m.done) ||
    missions[0];
  if (!firstOpen) return;

  // Auto-align default realm tab on initial load to active Rush subject
  if (syncRealm && firstOpen.topic_id) {
    const found = findTopicById(firstOpen.topic_id);
    if (found && found.subject && found.subject.id) {
      SELECTED_REALM_ID = found.subject.id;
    }
  }

  // Only switch idle stopwatch/arena when the previously loaded mission no longer belongs to this sprint (or is done)
  if (flowState.running || (flowState.accumulatedSec || 0) > 0) return;
  const curMission = missions.find((m) => m.id === flowState.missionId);
  const sprintChanged = !curMission || curMission.done;
  if (sprintChanged) {
    flowState.subject = firstOpen.subject === "Hata = Loot" ? "AYT Matematik" : firstOpen.subject;
    flowState.source = firstOpen.source || "";
    flowState.topic = firstOpen.title || "";
    flowState.topicId = firstOpen.topic_id || null;
    flowState.missionId = firstOpen.id;
    flowState.missionTitle = firstOpen.title || null;
    flowState.pageRange = firstOpen.page_range || null;
    saveFlowState();
    syncFlowInputsFromState();
  }
}

function findGuidedDeckForTopic(topicId, pageRange = null) {
  const decks = STATE?.mastery?.decks || [];
  const guided = decks.filter((d) => d.source_kind === "guided_lesson");
  if (!guided.length) return null;
  if (pageRange) {
    const norm = (s) => String(s || "").toLowerCase().replace(/sayfa/g, "s.").replace(/[–—]/g, "-").replace(/\s+/g, " ").trim();
    const pr = norm(pageRange);
    const exact = guided.find((d) => d.page_range && norm(d.page_range) === pr);
    if (exact) return exact;
  }
  if (topicId) {
    return guided.find((d) => d.topic_id === topicId) || null;
  }
  return null;
}

function parseGeoPageBounds(pageRange) {
  if (!pageRange) return null;
  const s = String(pageRange);
  const m = s.match(/(?:s\.|sayfa)\s*(\d+)(?:\s*[–\-—]\s*(\d+))?/i);
  if (!m) return null;
  const p0 = Number(m[1]);
  const p1 = m[2] ? Math.max(p0, Number(m[2])) : p0;
  return { start: p0, end: p1 };
}

function getCurrentGeoNextPage() {
  const kk = STATE?.physical_books_toc?.books?.kenan_kara_geometri_vdk;
  const nxt = Number(kk?.next_page || 0);
  if (nxt >= 9) return nxt;
  const lastDone = Number(kk?.last_completed_page || 0);
  return lastDone >= 9 ? Math.min(282, lastDone + 1) : 30;
}

function resolveGeoVideosForRange(pageRange = null) {
  const pl = STATE?.video_playlists?.playlists?.kenan_kara_50_gun_geometri;
  const vids = pl?.videos || [];
  if (!vids.length) return [];
  const bounds = parseGeoPageBounds(pageRange);
  const p0 = bounds ? bounds.start : getCurrentGeoNextPage();
  const p1 = bounds ? bounds.end : p0;
  const matches = vids.filter(
    (v) => v.page_start != null && v.page_end != null && Number(v.page_start) <= p1 && Number(v.page_end) >= p0
  );
  return matches.length ? matches : vids.filter((v) => v.page_start != null).slice(0, 1);
}

function resolveMissionVideos(missionOrTopic) {
  if (!missionOrTopic) return [];
  if (Array.isArray(missionOrTopic.videos) && missionOrTopic.videos.length) {
    return missionOrTopic.videos;
  }
  const tid = missionOrTopic.topic_id || missionOrTopic.topicId || missionOrTopic.id || "";
  const subj = String(missionOrTopic.subject || "");
  if (tid === "tm_geometri_vdk" || subj.toLowerCase().includes("geometri")) {
    return resolveGeoVideosForRange(missionOrTopic.page_range || missionOrTopic.pageRange || null);
  }
  return [];
}

function openYouTubeLessonVideo(videoObj, silent = false) {
  if (!videoObj || !videoObj.url) return false;
  window.open(videoObj.url, "_blank", "noopener");
  if (!silent) {
    const lbl = videoObj.short_title || videoObj.title || "Ders Videosu";
    const pr = videoObj.page_range_label ? ` (${videoObj.page_range_label})` : "";
    toast(`📺 YouTube açıldı: ${lbl}${pr}`, "gold");
  }
  return true;
}

setInterval(async () => {
  try {
    const v = await apiGet("/api/version");
    document.getElementById("sync-dot").classList.remove("offline");
    if (CURRENT_VERSION && v.version && v.version !== CURRENT_VERSION) {
      await loadState(true);
    }
  } catch (_) {
    document.getElementById("sync-dot").classList.add("offline");
  }
}, 3000);

// ---------------- TOPIC / BOSS RESOLVER ----------------
function findActiveBossTopic() {
  if (!STATE) return null;
  const subjects = STATE.curriculum.subjects || [];
  if (flowState.topicId) {
    for (const s of subjects) {
      const t = s.topics.find((x) => x.id === flowState.topicId);
      if (t) return { subject: s, topic: t };
    }
  }
  // Fallback to first undefeated topic in matching subject or Organik Kimya
  const sLow = (flowState.subject || "").toLowerCase();
  for (const s of subjects) {
    if (s.name.toLowerCase().includes(sLow) || sLow.includes(s.name.toLowerCase())) {
      const t = s.topics.find((x) => !x.boss?.defeated) || s.topics[0];
      if (t) return { subject: s, topic: t };
    }
  }
  return subjects[0] && subjects[0].topics[0] ? { subject: subjects[0], topic: subjects[0].topics[0] } : null;
}

function engageTopicBoss(subjectObj, topicObj, customTitle = null, missionId = null, autoStartStudy = true, customPageRange = null, autoOpenVideo = true) {
  if (flowState.running) {
    openStudyingState();
    return;
  }
  // Never wipe an existing paused session when switching to a different mission/boss — park it safely to disk!
  if (getFlowElapsedSeconds() > 0) {
    parkCurrentFlowIfNeeded(topicObj.id, missionId);
  }
  const isGeo = topicObj.id === "tm_geometri_vdk" || (topicObj.name || "").includes("Geometri");
  flowState.subject = subjectObj.id === "tyt_mikro"
    ? (isGeo ? "TYT-AYT Geometri" : topicObj.name.startsWith("TYT Dil") ? "TYT Dil Bilgisi" : topicObj.name.startsWith("TYT Biyo") ? "TYT Biyoloji" : "TYT Kimya")
    : subjectObj.name;
  flowState.source = topicObj.pdf_book || subjectObj.source || SOURCE_DEFAULTS[flowState.subject] || "";
  flowState.topic = customTitle || topicObj.name;
  flowState.topicId = topicObj.id;
  flowState.missionId = missionId;
  flowState.missionTitle = missionId ? customTitle : null;
  flowState.pageRange = customPageRange || topicObj.page_range || null;

  // Auto-open matching Kenan Kara YouTube lesson video for current/mission Geometri VDK page!
  const matchedVideos = isGeo ? resolveGeoVideosForRange(flowState.pageRange) : [];
  const primaryVideo = matchedVideos[0] || null;
  flowState.videoUrl = primaryVideo ? primaryVideo.url : null;
  flowState.videoLabel = primaryVideo ? `${primaryVideo.short_title} (${primaryVideo.page_range_label})` : null;
  if (autoStartStudy && autoOpenVideo && primaryVideo) {
    openYouTubeLessonVideo(primaryVideo);
  }

  saveFlowState(true);
  syncFlowInputsFromState();
  renderCommandCenter();
  renderCampaignRoadmap();
  document.getElementById("flow-finish-box").classList.add("hidden");
  if (autoStartStudy) {
    startFlowAndEnterStudyingState();
  } else {
    document.querySelector('.nav-tab[data-tab="command"]').click();
  }
}

// ---------------- RENDERING ----------------
function renderAll() {
  if (!STATE) return;
  renderHud();
  renderAutoStatusUI();
  renderCommandCenter();
  renderCampaignRoadmap();
  renderTabletRadar();
  renderLootVault();
  renderAnalytics();
  renderShopAndBadges();
}

function applyTheme(theme) {
  const t = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("neuro_yks_theme", t); } catch (_) {}
  const btn = document.getElementById("btn-theme-toggle");
  if (btn && window.uiIcon) {
    btn.innerHTML = uiIcon(t === "dark" ? "sun" : "moon", 16);
    btn.title = t === "dark" ? "Açık temaya geç (Warm Paper)" : "Koyu temaya geç (Soft Slate)";
  }
}

function renderAutoStatusUI() {
  const auto = STATE?.auto_status || { enabled: true, events: [], pending_queue: [] };
  const events = auto.events || [];
  const pending = auto.pending_queue || [];
  const dot = document.getElementById("auto-badge-dot");
  if (dot) dot.classList.toggle("hidden", pending.length === 0 && events.length === 0);

  const toggleBtn = document.getElementById("btn-auto-toggle");
  if (toggleBtn) {
    toggleBtn.textContent = auto.enabled ? "Açık" : "Kapalı";
    toggleBtn.className = `btn-xs ${auto.enabled ? "btn-gold" : "btn-subtle"}`;
  }

  const meta = document.getElementById("auto-drawer-meta");
  if (meta) {
    meta.textContent = pending.length
      ? `${pending.length} kitapta değişiklik algılandı — 20 sn sessizlik sonrası otomatik yakalanacak.`
      : "Çizim yapılan PDF sayfaları ve tamamlanan testler sessizce yakalanır, cevap anahtarıyla eşlenir.";
  }

  const renderEvents = (el, list, emptyMsg) => {
    if (!el) return;
    if (!list.length) {
      el.innerHTML = `<div class="empty-state">${emptyMsg}</div>`;
      return;
    }
    el.innerHTML = list
      .map((ev) => {
        const ts = (ev.timestamp || "").slice(11, 16);
        const tag = ev.kind === "auto_pdf" ? "PDF Değişimi" : "Görev Bitişi";
        return `
          <div class="auto-event-row">
            <div class="auto-event-top">
              <span class="auto-event-title">${escapeHtml(ev.title || "")}</span>
              <span class="muted-xs mono">${escapeHtml(ts)}</span>
            </div>
            <div class="muted-xs">${escapeHtml(ev.detail || "")}</div>
            <div class="tag-row" style="margin-top:3px;">
              <span class="tag blue">${tag}</span>
              ${ev.answer_key_mode ? `<span class="tag sage">Anahtar (${ev.answer_key_mode === "json" ? "JSON" : "PNG"})</span>` : ""}
            </div>
          </div>`;
      })
      .join("");
  };

  renderEvents(document.getElementById("auto-drawer-events"), events, "Henüz otomatik yakalanmış test olayı yok.");

  const todayCard = document.getElementById("today-auto-card");
  if (todayCard) {
    todayCard.classList.toggle("hidden", events.length === 0);
    if (events.length) {
      renderEvents(document.getElementById("today-auto-list"), events.slice(0, 3), "");
    }
  }
}

function renderHud() {
  const g = STATE.profile.gamification;
  const a = STATE.analytics;
  const eco = STATE.economy;

  document.getElementById("hud-level").textContent = `Sv. ${g.level}`;
  document.getElementById("hud-rank").textContent = g.rank_title;
  document.getElementById("hud-xp-text").textContent = `${g.xp} / ${g.xp_to_next_level} XP`;
  document.getElementById("hud-xp-fill").style.width = `${Math.min(100, Math.round((g.xp / Math.max(1, g.xp_to_next_level)) * 100))}%`;

  document.getElementById("hud-gold").textContent = eco.balance;
  document.getElementById("hud-streak").textContent = g.streak_days;
  document.getElementById("hud-freeze").textContent = `· ${g.streak_freeze_tokens} kalkan`;
  document.getElementById("hud-days").textContent = a.days_to_exam;

  const lockBtn = document.getElementById("btn-phone-lock");
  const lockLbl = document.getElementById("phone-lock-label");
  lockBtn.classList.toggle("active", !!g.phone_lock_active);
  lockLbl.textContent = g.phone_lock_active ? "Karantina +25%" : "Karantina";

  const ma = STATE.mastery?.analytics || {};
  const decksCount = (STATE.mastery?.decks || []).length;
  const attentionCount = (ma.ready_quizzes_count || 0) + (ma.pending_reviews_count || 0) + decksCount;
  const dueBadge = document.getElementById("badge-due-mistakes");
  if (attentionCount > 0) {
    dueBadge.textContent = attentionCount;
    dueBadge.classList.remove("hidden");
  } else {
    dueBadge.classList.add("hidden");
  }
}

function renderCommandCenter() {
  const g = STATE.profile.gamification;
  const sp = STATE.sprint;
  const a = STATE.analytics;

  const savedPill = document.getElementById("day-saved-pill");
  savedPill.textContent = g.daily_load.day_saved ? "Hedef açıldı" : "Hazır";
  savedPill.className = g.daily_load.day_saved ? "tag sage" : "tag";

  // Daily load meter (slim 1-line strip)
  const b = a.burnout;
  const bFill = document.getElementById("burnout-fill");
  bFill.style.width = `${Math.min(100, b.percent)}%`;
  bFill.className = `meter-fill ${b.state === "overheat" ? "overheat" : b.state === "peak" ? "peak" : ""}`;
  const bPill = document.getElementById("burnout-pct-pill");
  bPill.textContent = `%${b.percent}`;
  bPill.className = `muted-xs mono ${b.state === "overheat" ? "crimson-txt" : b.state === "peak" ? "amber-txt" : ""}`;
  document.getElementById("burnout-label").textContent = b.label.replace(/^[^\s]+\s/, "");

  const brakeBtn = document.getElementById("btn-smart-brake");
  if (b.brake_used) {
    brakeBtn.disabled = true;
    brakeBtn.textContent = "Mola alındı";
  } else if (b.can_pull_brake) {
    brakeBtn.disabled = false;
    brakeBtn.textContent = "Mola Ver (+30 XP)";
  } else {
    brakeBtn.disabled = true;
    brakeBtn.textContent = "Dinlenme eşiği %75";
  }

  // Day-by-Day Guided Schedule Strip (Faz 0: 14–31 Aralık)
  const ds = STATE.daily_schedule;
  const calWrap = document.getElementById("daily-cal-wrap");
  const calStrip = document.getElementById("daily-cal-strip");
  const isDailyMode = sp.mode === "daily";
  if (calWrap && calStrip && ds && Array.isArray(ds.days) && ds.days.length) {
    calWrap.classList.remove("hidden");
    const todayDate = ds.today_date || "";
    const activeDate = sp.active_daily_date || ds.active_date || ds.days[0].date;
    const activeDayIdx = Math.max(0, ds.days.findIndex((d) => d.date === activeDate));
    const activeDayObj = ds.days[activeDayIdx];
    const totalDoneDays = ds.days.filter((d) => d.missions.length > 0 && d.missions.every((x) => x.done)).length;

    const phaseLbl = document.getElementById("daily-phase-label");
    if (phaseLbl) {
      phaseLbl.textContent = `📅 ${ds.phase_title || "Günü Gününe Plan"} · ${totalDoneDays}/${ds.days.length} Gün Tam`;
    }

    const rollBanner = document.getElementById("daily-rollover-banner");
    if (rollBanner) {
      const summaryTxt = (ds.rollover_summary || "").trim();
      if (summaryTxt) {
        rollBanner.textContent = `↻ ${summaryTxt}`;
        rollBanner.classList.remove("hidden");
      } else {
        rollBanner.textContent = "";
        rollBanner.classList.add("hidden");
      }
    }

    calStrip.innerHTML = ds.days
      .map((d) => {
        const tot = d.missions.length;
        const done = d.missions.filter((x) => x.done).length;
        const allDone = tot > 0 && done === tot;
        const rolledOnly = tot === 0 && Number(d.rolled_out_count || 0) > 0;
        const isToday = d.date === todayDate;
        const isAct = isDailyMode && d.date === activeDate;
        const icon = d.tag === "castle" ? " 🏰" : d.tag === "weekend_exam" ? " 📝" : "";
        const dayOnly = d.date.slice(8, 10);
        const progLabel = allDone ? "✓" : rolledOnly ? "↪" : `${done}/${tot}`;
        return `
          <button type="button" class="day-pill tag-${d.tag || "normal"} ${isToday ? "is-today" : ""} ${isAct ? "is-active" : ""} ${allDone ? "is-complete" : ""} ${rolledOnly ? "is-rolled" : ""}" data-date="${d.date}" title="${escapeHtml(`${d.label} ${d.weekday_short} — ${d.theme_title}`)}">
            <span class="day-pill-wd">${escapeHtml(d.weekday_short)}${icon}</span>
            <span class="day-pill-num mono">${dayOnly}</span>
            <span class="day-pill-prog mono">${progLabel}</span>
          </button>`;
      })
      .join("");

    const switchToDate = async (dateStr) => {
      try {
        const res = await apiPost("/api/daily/select", { date: dateStr });
        if (res && res.ok) {
          syncArenaWithActiveSprint(true);
          renderAll();
          playChime("xp");
          const d = res.day;
          toast(`📅 ${d.label} ${d.weekday_short} (Gün ${d.day_num}) yüklendi — sadece sıradaki sayfaları çöz!`, "gold");
        }
      } catch (err) {
        toast(`Gün değiştirilemedi: ${err.message}`, "rose");
      }
    };

    calStrip.querySelectorAll(".day-pill").forEach((btn) => {
      btn.addEventListener("click", () => switchToDate(btn.dataset.date));
    });

    const prevBtn = document.getElementById("btn-daily-prev");
    const nextBtn = document.getElementById("btn-daily-next");
    const todayBtn = document.getElementById("btn-daily-today");
    const carryBtn = document.getElementById("btn-daily-carryover");

    if (prevBtn) {
      prevBtn.disabled = activeDayIdx <= 0;
      prevBtn.onclick = () => {
        if (activeDayIdx > 0) switchToDate(ds.days[activeDayIdx - 1].date);
      };
    }
    if (nextBtn) {
      nextBtn.disabled = activeDayIdx >= ds.days.length - 1;
      nextBtn.onclick = () => {
        if (activeDayIdx < ds.days.length - 1) switchToDate(ds.days[activeDayIdx + 1].date);
      };
    }
    if (todayBtn) {
      const targetToday = ds.days.find((d) => d.date === todayDate) ? todayDate : ds.days[0].date;
      todayBtn.onclick = () => switchToDate(targetToday);
    }
    if (carryBtn) {
      const hasOpen = activeDayObj && activeDayObj.missions.some((x) => !x.done);
      carryBtn.disabled = !isDailyMode || !hasOpen || activeDayIdx >= ds.days.length - 1;
      carryBtn.onclick = async () => {
        if (!activeDayObj) return;
        const res = await apiPost("/api/daily/carryover", { date: activeDayObj.date });
        if (res && res.ok) {
          syncArenaWithActiveSprint(true);
          renderAll();
          playChime("xp");
          toast(`📦 ${res.moved_count} açık görev ${res.to_label} gününe aktarıldı — sıfır suçluluk!`, "emerald");
        } else if (res && res.error) {
          toast(res.error, "gold");
        }
      };
    }

    // Keep active day pill visible in horizontal strip without throwing scrollIntoView enum error
    const activePillEl = calStrip.querySelector(".day-pill.is-active");
    if (activePillEl) {
      activePillEl.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    }
  } else if (calWrap) {
    calWrap.classList.add("hidden");
  }

  // Unread session notes inbox banner (surfaces student notes automatically until processed!)
  const notesBanner = document.getElementById("unread-notes-banner");
  const unreadNotes = STATE.unread_notes || [];
  if (notesBanner) {
    if (unreadNotes.length) {
      notesBanner.classList.remove("hidden");
      const preview = unreadNotes
        .slice(0, 2)
        .map((n) => `<span>• <strong>${escapeHtml(n.subject || "")}:</strong> ${escapeHtml(n.note)}</span>`)
        .join("");
      const more = unreadNotes.length > 2 ? ` <span class="muted-xs">(+${unreadNotes.length - 2} not daha)</span>` : "";
      notesBanner.innerHTML = `
        <div class="unread-notes-body">
          <strong>📝 ${unreadNotes.length} yeni notun var</strong> ${preview}${more}
        </div>
        <button type="button" class="btn-subtle btn-xs" id="btn-resolve-unread-notes">Okundu ✓</button>`;
      notesBanner.querySelector("#btn-resolve-unread-notes")?.addEventListener("click", async () => {
        const res = await apiPost("/api/notes/resolve", {});
        if (res && res.ok) {
          STATE = res.state;
          renderCommandCenter();
          toast("Notlar okundu olarak işaretlendi.", "emerald");
        }
      });
    } else {
      notesBanner.classList.add("hidden");
      notesBanner.innerHTML = "";
    }
  }

  // Sprint quests (Single standard schedule — no energy mode filtering)
  document.getElementById("sprint-title").textContent = stripAcademicEmoji(sp.title);
  document.getElementById("sprint-subtitle").textContent = stripAcademicEmoji(sp.subtitle);
  document.getElementById("sprint-day-pill").textContent = stripAcademicEmoji(sp.day_label);

  const visibleMissions = sp.missions || [];
  const mList = document.getElementById("mission-list");
  const ic = (n, s = 13) => (window.uiIcon ? window.uiIcon(n, s) : "");
  mList.innerHTML = visibleMissions
    .map((m, idx) => {
      const isLoaded = flowState.missionId === m.id;
      const cleanTitle = stripAcademicEmoji(m.title);
      const cleanDetail = stripAcademicEmoji(m.detail);
      const stepNum = m.order_step ? String(m.order_step) : String(idx + 1);
      const metaParts = [escapeHtml(m.subject)];
      if (m.page_range) metaParts.push(`<span class="meta-strong mono">${escapeHtml(m.page_range)}</span>`);
      if (m.est_minutes) metaParts.push(`<span class="mono">~${m.est_minutes} dk</span>`);
      if (m.source) metaParts.push(escapeHtml(m.source));

      const statusBadges = [];
      if ((Number(m.in_progress_sec || 0) > 0 || m.stopped_page) && !m.done) {
        statusBadges.push(`<span class="tag amber mono">${m.stopped_page ? `${escapeHtml(m.stopped_page)} · ` : ""}${fmtStopwatch(Number(m.in_progress_sec || 0))} devam</span>`);
      }
      if (m.carried_from && !m.done) {
        statusBadges.push(`<span class="tag">${escapeHtml(m.carried_from)}'dan taşındı</span>`);
      }

      const guidedMatch = findGuidedDeckForTopic(m.topic_id, m.page_range);
      const missionVideos = resolveMissionVideos(m);
      const videoRowHtml = missionVideos.length && !m.done
        ? `<div class="mission-video-row">${missionVideos
            .map(
              (v) =>
                `<button type="button" class="btn-video btn-video-sm btn-mission-video" data-vurl="${escapeHtml(v.url)}" data-vlabel="${escapeHtml(`${v.short_title} (${v.page_range_label})`)}" title="${escapeHtml(`${v.title} · ${v.page_range_label} · ${v.duration}`)}">${ic("video", 12)} ${escapeHtml(v.short_title)} <span class="mono">${escapeHtml(v.page_range_label)}</span></button>`
            )
            .join("")}</div>`
        : "";
      const actionBtnLabel = isLoaded && flowState.running
        ? "Devam Et"
        : Number(m.in_progress_sec || 0) > 0
          ? "Devam Et"
          : missionVideos.length
            ? "Video & Başla"
            : "Başla";
      return `
        <div class="mission-item ${m.done ? "done" : ""} ${isLoaded ? "loaded" : ""}" data-mid="${m.id}">
          <div class="mission-check">${m.done ? ic("check", 13) : `<span class="mono">${stepNum}</span>`}</div>
          <div class="mission-body" ${!m.done ? `data-action="load"` : ""}>
            <div class="mission-title">${escapeHtml(cleanTitle)}</div>
            <div class="mission-meta">${metaParts.join('<span class="sep">·</span>')}${statusBadges.join("")}</div>
            ${cleanDetail ? `<div class="mission-detail">${escapeHtml(cleanDetail)}</div>` : ""}
            ${videoRowHtml}
          </div>
          <div class="mission-right">
            <div class="mission-actions">
              ${guidedMatch ? `<button type="button" class="btn-teacher btn-teacher-sm btn-mission-guided" data-did="${guidedMatch.id}" title="${escapeHtml(guidedMatch.title)}">${ic("gradCap", 13)} Ders</button>` : ""}
              ${!m.done ? `<button type="button" class="btn-fight-sm" data-action="load">${ic("play", 10)} ${actionBtnLabel}</button>` : (m.skipped ? `<span class="tag amber">Atlandı</span>` : `<span class="tag sage">Tamamlandı</span>`)}
            </div>
            ${!m.done ? `<span class="mission-reward-line">+${m.xp} XP · ${m.gold} NC</span>` : ""}
          </div>
        </div>`;
    })
    .join("");

  mList.querySelectorAll(".btn-mission-guided").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openQuizDeck(btn.dataset.did);
    });
  });

  mList.querySelectorAll(".btn-mission-video").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openYouTubeLessonVideo({ url: btn.dataset.vurl, short_title: btn.dataset.vlabel, page_range_label: "" });
    });
  });

  mList.querySelectorAll(".mission-item").forEach((el) => {
    const mid = el.dataset.mid;
    const mission = sp.missions.find((x) => x.id === mid);
    el.querySelectorAll('[data-action="load"]').forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (!mission || mission.done) return;
        const found = findTopicById(mission.topic_id);
        if (found) {
          engageTopicBoss(found.subject, found.topic, mission.title, mission.id, true, mission.page_range || null, true);
        } else {
          const mVideos = resolveMissionVideos(mission);
          if (mVideos[0]) openYouTubeLessonVideo(mVideos[0]);
          flowState.subject = mission.subject === "Hata = Loot" ? "AYT Kimya" : mission.subject;
          flowState.source = mission.source;
          flowState.topic = mission.title;
          flowState.missionId = mission.id;
          flowState.missionTitle = mission.title;
          flowState.pageRange = mission.page_range || null;
          flowState.videoUrl = mVideos[0] ? mVideos[0].url : null;
          flowState.videoLabel = mVideos[0] ? `${mVideos[0].short_title} (${mVideos[0].page_range_label})` : null;
          saveFlowState();
          syncFlowInputsFromState();
          startFlowAndEnterStudyingState();
        }
      });
    });
  });

  // Interactive 4-Week Campaign Rotation (Click any week to jump ahead or switch!)
  const rotGrid = document.getElementById("rotation-grid");
  const weeksData = sp.weeks_data || {};
  const activeWeekNum = Number(sp.sprint_number || 1);
  rotGrid.innerHTML = sp.rush_rotation
    .map((r) => {
      const isAct = !isDailyMode && (Number(r.week) === activeWeekNum || r.status === "active");
      const wd = weeksData[String(r.week)];
      const ms = wd && Array.isArray(wd.missions) ? wd.missions : isAct ? sp.missions : [];
      const doneCnt = ms.filter((x) => x.done).length;
      const totCnt = ms.length;
      const pct = totCnt > 0 ? Math.round((doneCnt / totCnt) * 100) : 0;
      const pillTxt = isAct ? "● Aktif" : "Geç →";
      return `
      <button type="button" class="rot-card ${isAct ? "active" : ""}" data-week="${r.week}" title="Hafta ${r.week} görevlerine geç">
        <div class="rot-card-top">
          <span class="rot-week-tag mono">Hafta ${r.week}</span>
          <span class="rot-action-pill mono">${pillTxt}</span>
        </div>
        <strong>${escapeHtml(r.focus)}</strong>
        <small>${escapeHtml(r.roi_note)}</small>
        ${
          totCnt > 0
            ? `<div class="rot-prog-row">
                 <div class="rot-prog-track"><div class="rot-prog-fill" style="width:${pct}%"></div></div>
                 <span class="mono muted-xs">${doneCnt}/${totCnt}</span>
               </div>`
            : ""
        }
      </button>`;
    })
    .join("");

  rotGrid.querySelectorAll(".rot-card").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const wk = Number(btn.dataset.week);
      if (!wk || (!isDailyMode && wk === Number(STATE?.sprint?.sprint_number || 1))) return;
      btn.disabled = true;
      try {
        const res = await apiPost("/api/sprint/week", { week: wk });
        if (res.ok) {
          syncArenaWithActiveSprint(true);
          renderAll();
          playChime("xp");
          toast(`Hafta ${wk} açıldı: ${res.title}`, "gold");
        } else {
          toast(res.error || "Hafta değiştirilemedi.", "rose");
        }
      } catch (_) {
        toast("Hafta geçişinde hata oluştu.", "rose");
      } finally {
        btn.disabled = false;
      }
    });
  });

  // Live Boss Arena
  renderLiveBossArena();
  renderFlowStopwatchUI();

  // 35-Day Heatmap
  document.getElementById("heatmap-grid").innerHTML = a.heatmap_35d
    .map((day) => `<div class="hm-cell hm-${day.level}" title="${day.date} · ${day.xp} XP">${day.date.slice(8, 10)}</div>`)
    .join("");

  const lc = a.last_checkin;
  document.getElementById("last-checkin-bar").textContent = lc
    ? `Son check-in (${lc.date}): Odak ${lc.energy}/10 — ${lc.friction || lc.note}`
    : "Henüz check-in kaydı yok.";
}

function findTopicById(tid) {
  if (!STATE || !tid) return null;
  for (const s of STATE.curriculum.subjects) {
    const t = s.topics.find((x) => x.id === tid);
    if (t) return { subject: s, topic: t };
  }
  return null;
}

function renderLiveBossArena() {
  const pair = findActiveBossTopic();
  if (!pair) return;
  const { subject, topic } = pair;
  const boss = topic.boss || { name: topic.name, tier: "Konu", emblem: "monolith", hp_max: 100, hp_current: 100 - topic.progress, reward_xp: 200, reward_gold: 100 };
  const pctDone = Math.max(0, Math.min(100, Math.round(100 - ((boss.hp_current / Math.max(1, boss.hp_max)) * 100))));

  document.getElementById("arena-realm-label").textContent = academicRealmLabel(subject).toUpperCase();
  document.getElementById("arena-boss-name").textContent = topic.name;
  const tierEl = document.getElementById("arena-boss-tier");
  tierEl.textContent = boss.defeated ? "Tamamlandı" : `%${pctDone}`;
  tierEl.className = `tier-badge${boss.defeated ? " slain" : ""}`;
  const activePageTag = flowState.pageRange || topic.page_range;
  document.getElementById("arena-topic-sub").textContent = `${subject.name}${activePageTag ? ` · ${activePageTag}` : ""}`;
  document.getElementById("arena-boss-bounty").textContent = "Konu ilerlemesi";

  document.getElementById("arena-hp-text").textContent = `%${pctDone}`;
  document.getElementById("arena-hp-fill").style.width = `${pctDone}%`;
  document.getElementById("arena-hp-ghost").style.width = `${pctDone}%`;

  const spriteWrap = document.getElementById("boss-sprite-wrap");
  if (spriteWrap.dataset.emblem !== `${boss.emblem}_${boss.defeated}`) {
    spriteWrap.innerHTML = bossSvgMarkup(boss.emblem, boss.defeated);
    spriteWrap.dataset.emblem = `${boss.emblem}_${boss.defeated}`;
  }
}

// ---------------- 7-MONTH 3D CANDY-CRUSH SAGA PATH ----------------
let SELECTED_SAGA_STONE_ID = null;
let SAGA_LAST_CURRENT_ID = null;
let SAGA_VIEWPORT_WIRED = false;
let SAGA_COORDS_CACHE = [];

function computeSagaLayout(stones) {
  const startX = 115;
  const stepX = 109;
  const canvasW = Math.max(3180, startX * 2 + Math.max(0, stones.length - 1) * stepX + 60);
  const canvasH = 454;
  const pts = stones.map((st, i) => {
    const x = startX + i * stepX;
    // Natural winding S-curve keeping plenty of sky above (for Hero Pawn + biome crest) and ground below (for labels)
    const y = Math.round(234 + Math.sin(i * 0.72 - 0.65) * 82);
    return { x, y, stone: st, idx: i };
  });
  return { pts, canvasW, canvasH };
}

function buildCatmullRomSegments(pts) {
  if (!pts.length) return [];
  const segs = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    const cp1x = (p1.x + (p2.x - p0.x) / 6).toFixed(1);
    const cp1y = (p1.y + (p2.y - p0.y) / 6).toFixed(1);
    const cp2x = (p2.x - (p3.x - p1.x) / 6).toFixed(1);
    const cp2y = (p2.y - (p3.y - p1.y) / 6).toFixed(1);
    segs.push(`C ${cp1x} ${cp1y}, ${cp2x} ${cp2y}, ${p2.x} ${p2.y}`);
  }
  return segs;
}

function wireSagaViewportControls() {
  if (SAGA_VIEWPORT_WIRED) return;
  const vp = document.getElementById("saga-viewport");
  if (!vp) return;
  SAGA_VIEWPORT_WIRED = true;

  let isDown = false;
  let startX = 0;
  let startScroll = 0;
  let moved = false;

  vp.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    isDown = true;
    moved = false;
    startX = e.pageX;
    startScroll = vp.scrollLeft;
  });

  window.addEventListener("mousemove", (e) => {
    if (!isDown) return;
    const dx = e.pageX - startX;
    if (Math.abs(dx) > 6) {
      moved = true;
      vp.classList.add("is-dragging");
      vp.scrollLeft = startScroll - dx;
    }
  });

  window.addEventListener("mouseup", () => {
    if (!isDown) return;
    isDown = false;
    setTimeout(() => vp.classList.remove("is-dragging"), 20);
  });

  // Prevent accidental click right after dragging
  vp.addEventListener("click", (e) => {
    if (moved) {
      e.stopPropagation();
      e.preventDefault();
      moved = false;
    }
  }, true);

  // Smooth horizontal glide with mouse wheel over the 3D map
  vp.addEventListener("wheel", (e) => {
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
      const canScrollLeft = vp.scrollLeft > 0;
      const canScrollRight = vp.scrollLeft < vp.scrollWidth - vp.clientWidth - 1;
      if ((e.deltaY < 0 && canScrollLeft) || (e.deltaY > 0 && canScrollRight)) {
        e.preventDefault();
        vp.scrollLeft += e.deltaY * 1.15;
      }
    }
  }, { passive: false });

  document.getElementById("btn-saga-center")?.addEventListener("click", () => {
    centerSagaOnCurrentStone(true);
  });
}

function scrollSagaToX(x, smooth = true) {
  const vp = document.getElementById("saga-viewport");
  if (!vp) return;
  const target = Math.max(0, x - vp.clientWidth * 0.42);
  if (smooth) {
    vp.scrollTo({ left: target, behavior: "smooth" });
  } else {
    vp.scrollLeft = target;
  }
}

function centerSagaOnCurrentStone(smooth = true) {
  if (!SAGA_COORDS_CACHE.length) return;
  const cur = SAGA_COORDS_CACHE.find((p) => !p.stone.done) || SAGA_COORDS_CACHE[SAGA_COORDS_CACHE.length - 1];
  if (cur) {
    SELECTED_SAGA_STONE_ID = cur.stone.id;
    renderSagaTrail(false);
    scrollSagaToX(cur.x, smooth);
  }
}

function findCurriculumTopicById(tid) {
  const subjects = STATE?.curriculum?.subjects || [];
  for (const subj of subjects) {
    const t = subj.topics.find((x) => x.id === tid);
    if (t) return { subj, topic: t };
  }
  return null;
}

function renderSagaTrail(autoCenter = false) {
  const stage = document.getElementById("saga-stage-3d");
  const nav = document.getElementById("saga-month-nav");
  const insp = document.getElementById("saga-inspector");
  const countEl = document.getElementById("saga-progress-count");
  if (!stage || !nav || !insp) return;

  const mp = STATE?.master_plan;
  const stones = mp?.saga_stones || [];
  const zones = mp?.zones || [];
  if (!stones.length) {
    stage.innerHTML = `<div class="muted-sm" style="padding:24px;">7 aylık yol haritası verisi henüz yüklenmedi.</div>`;
    return;
  }

  wireSagaViewportControls();

  const { pts, canvasW, canvasH } = computeSagaLayout(stones);
  SAGA_COORDS_CACHE = pts;
  stage.style.width = `${canvasW}px`;

  const doneCount = stones.filter((s) => s.done).length;
  if (countEl) countEl.textContent = `${doneCount} / ${stones.length} Taş`;

  // Active Hero Pawn sits on the first incomplete stone (or grand summit if all done!)
  const firstOpenIdx = stones.findIndex((s) => !s.done);
  const activeIdx = firstOpenIdx >= 0 ? firstOpenIdx : stones.length - 1;
  const activeStone = stones[activeIdx];
  const justAdvanced = Boolean(SAGA_LAST_CURRENT_ID && SAGA_LAST_CURRENT_ID !== activeStone.id);
  SAGA_LAST_CURRENT_ID = activeStone.id;

  if (!SELECTED_SAGA_STONE_ID || !stones.some((s) => s.id === SELECTED_SAGA_STONE_ID)) {
    SELECTED_SAGA_STONE_ID = activeStone.id;
  }
  const selectedStone = stones.find((s) => s.id === SELECTED_SAGA_STONE_ID) || activeStone;

  // Compute zone X ranges from their stones
  const zoneRanges = zones.map((z, zi) => {
    const zPts = pts.filter((p) => p.stone.zone === z.id);
    const firstX = zPts.length ? zPts[0].x : 115;
    const lastX = zPts.length ? zPts[zPts.length - 1].x : 300;
    const left = zi === 0 ? 0 : Math.round(firstX - 54);
    const right = zi === zones.length - 1 ? canvasW : Math.round(lastX + 54);
    const zDone = zPts.filter((p) => p.stone.done).length;
    const pct = zPts.length ? Math.round((zDone / zPts.length) * 100) : 0;
    return { zone: z, left, width: Math.max(120, right - left), centerX: Math.round((firstX + lastX) / 2), zPts, zDone, pct };
  });

  // 1) Render 7 Month Quick-Jump Pills
  nav.innerHTML = zoneRanges
    .map(({ zone, zPts, zDone, pct }) => {
      const isActiveZone = selectedStone.zone === zone.id;
      return `
        <button type="button" class="saga-month-pill ${isActiveZone ? "active-zone" : ""}" data-zid="${zone.id}" style="--zone-accent:${zone.accent};">
          <div class="saga-month-pill-top">
            <span>${escapeHtml(zone.short)}</span>
            <span class="mono">${zDone}/${zPts.length}</span>
          </div>
          <div class="saga-month-pill-net mono">${zone.target_tyt} TYT · ${zone.target_ayt} AYT</div>
          <div class="saga-month-pill-bar"><div class="saga-month-pill-fill" style="width:${pct}%"></div></div>
        </button>`;
    })
    .join("");

  nav.querySelectorAll(".saga-month-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const zr = zoneRanges.find((r) => r.zone.id === btn.dataset.zid);
      if (!zr) return;
      const castle = zr.zPts.find((p) => p.stone.kind === "milestone" || p.stone.kind === "summit") || zr.zPts[0];
      if (castle) SELECTED_SAGA_STONE_ID = castle.stone.id;
      renderSagaTrail(false);
      scrollSagaToX(zr.centerX, true);
    });
  });

  // 2) Build Smooth 3D Extruded SVG Path + Scenic Parallax Mountains + Props
  const segs = buildCatmullRomSegments(pts);
  const fullPathD = `M ${pts[0].x} ${pts[0].y} ` + segs.join(" ");
  const progressEndIdx = firstOpenIdx === -1 ? pts.length - 1 : Math.max(0, activeIdx);
  const progPathD = progressEndIdx > 0
    ? `M ${pts[0].x} ${pts[0].y} ` + segs.slice(0, progressEndIdx).join(" ")
    : "";

  // Scenic layered mountain silhouettes across the panorama
  let ridgeFar = `M 0 ${canvasH} L 0 112 `;
  let ridgeNear = `M 0 ${canvasH} L 0 380 `;
  for (let x = 0; x <= canvasW; x += 140) {
    const hFar = 74 + Math.round(Math.sin(x * 0.008) * 26 + Math.cos(x * 0.019) * 14);
    ridgeFar += `L ${x + 70} ${hFar} L ${x + 140} ${hFar + 28} `;
    const hNear = 382 + Math.round(Math.cos(x * 0.011) * 18);
    ridgeNear += `L ${x + 70} ${hNear - 18} L ${x + 140} ${hNear + 8} `;
  }
  ridgeFar += `L ${canvasW} ${canvasH} Z`;
  ridgeNear += `L ${canvasW} ${canvasH} Z`;

  // Stylized low-poly trees / crystal spires nestled away from stones
  const propsSvg = pts
    .filter((_, i) => i % 2 === 0)
    .map((p, k) => {
      const above = p.y > 235;
      const px = p.x + (k % 2 === 0 ? 34 : -34);
      const py = above ? Math.max(76, p.y - 108) : Math.min(395, p.y + 98);
      if (p.stone.zone === "z1" || p.stone.zone === "z4") {
        // Faceted glowing crystal cluster
        const c = p.stone.zone === "z1" ? "#58a6ff" : "#b07ef0";
        return `
          <g opacity="0.45" transform="translate(${px},${py})">
            <polygon points="0,-20 7,-4 3,8 -5,8 -8,-6" fill="${c}" fill-opacity="0.32" stroke="${c}" stroke-width="1"/>
            <polygon points="8,-12 14,0 10,8 4,8" fill="${c}" fill-opacity="0.22" stroke="${c}" stroke-width="0.8"/>
          </g>`;
      }
      // Stylized dark obsidian pine silhouette
      return `
        <g opacity="0.42" transform="translate(${px},${py})">
          <polygon points="0,-20 10,-2 -10,-2" fill="#1e2924" stroke="#365143" stroke-width="0.9"/>
          <polygon points="0,-10 13,8 -13,8" fill="#17211d" stroke="#2c4438" stroke-width="0.9"/>
          <rect x="-2" y="8" width="4" height="5" fill="#2a2119"/>
        </g>`;
    })
    .join("");

  const biomeBandsHtml = zoneRanges
    .map(({ zone, left, width }) => `
      <div class="saga-biome-band" style="left:${left}px;width:${width}px;background:linear-gradient(180deg, ${zone.accent}18 0%, transparent 45%, ${zone.accent}0b 100%);">
        <div class="saga-biome-header">
          <span class="saga-biome-dot" style="background:${zone.accent};color:${zone.accent};"></span>
          <span class="saga-biome-title">${escapeHtml(stripAcademicEmoji(zone.label))}</span>
          <span class="saga-biome-net mono">🎯 ${zone.target_tyt} / ${zone.target_ayt}</span>
        </div>
      </div>`)
    .join("");

  const embersHtml = Array.from({ length: 24 }, (_, idx) => {
    const ex = 80 + ((idx * 131) % (canvasW - 140));
    const ey = 95 + ((idx * 67) % 270);
    const delay = ((idx * 0.53) % 5.5).toFixed(2);
    return `<span class="saga-ember" style="left:${ex}px;top:${ey}px;animation-delay:${delay}s;"></span>`;
  }).join("");

  const svgHtml = `
    <svg class="saga-svg-layer" viewBox="0 0 ${canvasW} ${canvasH}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="sagaRoadSurf" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#3c3730"/>
          <stop offset="50%" stop-color="#2e313d"/>
          <stop offset="100%" stop-color="#453a28"/>
        </linearGradient>
        <linearGradient id="sagaGoldStream" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#4c9f70"/>
          <stop offset="65%" stop-color="#d4a64a"/>
          <stop offset="100%" stop-color="#fff0b8"/>
        </linearGradient>
        <filter id="sagaRoadBlur" x="-5%" y="-20%" width="110%" height="140%">
          <feGaussianBlur stdDeviation="7"/>
        </filter>
        <filter id="sagaGoldGlow" x="-5%" y="-30%" width="110%" height="160%">
          <feGaussianBlur stdDeviation="4" result="b"/>
          <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
      </defs>

      <!-- Layered 3D Scenic Ridges -->
      <path d="${ridgeFar}" fill="#14161f" fill-opacity="0.72"/>
      <path d="${ridgeNear}" fill="#0d0e14" fill-opacity="0.9"/>
      ${propsSvg}

      <!-- 3D Extruded Winding Cobblestone Path (5 stacked depth layers) -->
      <path d="${fullPathD}" transform="translate(0, 18)" fill="none" stroke="rgba(0,0,0,0.75)" stroke-width="46" stroke-linecap="round" filter="url(#sagaRoadBlur)"/>
      <path d="${fullPathD}" transform="translate(0, 11)" fill="none" stroke="#16151c" stroke-width="38" stroke-linecap="round"/>
      <path d="${fullPathD}" transform="translate(0, 5)" fill="none" stroke="#2c2933" stroke-width="34" stroke-linecap="round"/>
      <path d="${fullPathD}" fill="none" stroke="url(#sagaRoadSurf)" stroke-width="28" stroke-linecap="round"/>
      <path d="${fullPathD}" fill="none" stroke="rgba(255,238,200,0.14)" stroke-width="18" stroke-linecap="butt" stroke-dasharray="5 15"/>

      <!-- Illuminated Molten-Gold Progress Path up to Active Hero Pawn -->
      ${progPathD ? `
        <path d="${progPathD}" fill="none" stroke="rgba(246,209,120,0.34)" stroke-width="18" stroke-linecap="round" filter="url(#sagaGoldGlow)"/>
        <path d="${progPathD}" fill="none" stroke="url(#sagaGoldStream)" stroke-width="8" stroke-linecap="round"/>
        <path class="saga-trail-flow" d="${progPathD}" fill="none" stroke="#fff6d4" stroke-width="3" stroke-linecap="round" stroke-dasharray="10 14"/>
      ` : ""}
    </svg>`;

  // 3) Render 28 Raised 3D Candy-Crush Stepping Stones & Towering Castles
  const stonesHtml = pts
    .map(({ x, y, stone, idx }) => {
      const isDone = Boolean(stone.done);
      const isCurrent = idx === activeIdx;
      const isSelected = stone.id === selectedStone.id;
      const kindCls = `kind-${stone.kind || "topic"}`;
      const pct = Number(stone.live_progress || 0);
      const isCastle = stone.kind === "milestone" || stone.kind === "summit";

      const badgeHtml = isDone
        ? `<span class="saga-done-badge">✓</span>`
        : (!isCastle && pct > 0 ? `<span class="saga-pct-chip mono">%${pct}</span>` : "");

      const starsHtml = isDone ? `<div class="saga-stars-row">★★★</div>` : "";

      const pawnHtml = isCurrent
        ? `
          <div class="saga-pulse-ring"></div>
          <div class="saga-hero-pawn ${justAdvanced ? "just-advanced" : ""}">
            <span class="saga-pawn-tag">${escapeHtml((state?.profile?.student?.name || "ADAY").toUpperCase().slice(0, 10))}</span>
            <div class="saga-pawn-orb"><span>⚔️</span></div>
          </div>`
        : "";

      const captionHtml = isCastle
        ? `
          <div class="saga-stone-label">
            <span class="saga-castle-title">${escapeHtml(stone.short)}</span>
            <span class="saga-castle-net mono">${escapeHtml(stone.badge || "")}</span>
          </div>`
        : `<div class="saga-stone-label">${escapeHtml(stone.short)}</div>`;

      return `
        <div class="saga-stone-wrap ${kindCls} ${isDone ? "is-done" : ""} ${isCurrent ? "is-current" : ""} ${isSelected ? "is-selected" : ""}" style="left:${x}px;top:${y}px;">
          ${pawnHtml}
          <button type="button" class="saga-stone-btn theme-${escapeHtml(stone.theme || "mat")}" data-sid="${stone.id}" title="${escapeHtml(stone.title)}">
            <span class="saga-stone-num mono">${stone.index}</span>
            <span class="saga-stone-icon">${stone.icon || "◆"}</span>
            ${badgeHtml}
            ${starsHtml}
          </button>
          ${captionHtml}
        </div>`;
    })
    .join("");

  stage.innerHTML = biomeBandsHtml + embersHtml + svgHtml + stonesHtml;

  stage.querySelectorAll(".saga-stone-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      SELECTED_SAGA_STONE_ID = btn.dataset.sid;
      renderSagaTrail(false);
    });
  });

  // 4) Render Tactile Inspector Card for Selected Stone
  const selIdx = stones.findIndex((s) => s.id === selectedStone.id);
  const selZone = zones.find((z) => z.id === selectedStone.zone) || zones[0];
  const linkedInfos = (selectedStone.linked_topic_ids || [])
    .map((tid) => findCurriculumTopicById(tid))
    .filter(Boolean);
  const firstLinked = linkedInfos[0] || null;
  const isCastle = selectedStone.kind === "milestone" || selectedStone.kind === "summit";
  const xpReward = isCastle ? 100 : 50;

  insp.innerHTML = `
    <div class="saga-insp-left">
      <div class="saga-insp-meta">
        <span class="tag gold mono">Taş ${selectedStone.index} / ${stones.length}</span>
        ${selZone ? `<span class="tag" style="border-color:${selZone.accent}55;color:${selZone.accent};">${escapeHtml(selZone.label)}</span>` : ""}
        ${selectedStone.badge ? `<span class="tag sage mono">🎯 ${escapeHtml(selectedStone.badge)}</span>` : ""}
        ${selectedStone.done ? `<span class="tag sage">✓ Tamamlandı</span>` : (selectedStone.id === activeStone.id ? `<span class="tag amber">⚡ Şu Anki Durağın</span>` : `<span class="tag">Sırada</span>`)}
      </div>
      <h3 class="saga-insp-title">${selectedStone.icon || "◆"} ${escapeHtml(selectedStone.title)}</h3>
      <p class="saga-insp-detail">${escapeHtml(selectedStone.detail)} <span class="mono" style="opacity:0.78;">· ${escapeHtml(selectedStone.source || "")}</span></p>
      ${linkedInfos.length ? `
        <div class="saga-insp-topics">
          ${linkedInfos.map(({ topic }) => `
            <span class="saga-topic-chip">
              <span>${escapeHtml(topic.boss?.name || topic.name)}</span>
              <strong class="mono gold-txt">%${topic.progress || 0}</strong>
            </span>`).join("")}
        </div>` : ""}
    </div>
    <div class="saga-insp-actions">
      <div class="saga-step-nav">
        <button type="button" class="btn-subtle" id="btn-saga-prev" ${selIdx <= 0 ? "disabled" : ""} title="Önceki Taş">‹</button>
        <button type="button" class="btn-subtle" id="btn-saga-next" ${selIdx >= stones.length - 1 ? "disabled" : ""} title="Sonraki Taş">›</button>
      </div>
      ${firstLinked ? `<button type="button" class="btn-subtle btn-sm" id="btn-saga-fight">Çalışmaya Başla</button>` : ""}
      <button type="button" class="${selectedStone.done ? "btn-subtle btn-sm" : "btn-gold btn-sm"}" id="btn-saga-toggle">
        ${selectedStone.done ? "Tamamlandı (Geri Al)" : `Durağı Tamamla (+${xpReward} XP)`}
      </button>
    </div>`;

  document.getElementById("btn-saga-prev")?.addEventListener("click", () => {
    if (selIdx > 0) {
      SELECTED_SAGA_STONE_ID = stones[selIdx - 1].id;
      renderSagaTrail(false);
      scrollSagaToX(pts[selIdx - 1].x, true);
    }
  });
  document.getElementById("btn-saga-next")?.addEventListener("click", () => {
    if (selIdx < stones.length - 1) {
      SELECTED_SAGA_STONE_ID = stones[selIdx + 1].id;
      renderSagaTrail(false);
      scrollSagaToX(pts[selIdx + 1].x, true);
    }
  });
  document.getElementById("btn-saga-fight")?.addEventListener("click", () => {
    if (firstLinked) {
      engageTopicBoss(firstLinked.subj, firstLinked.topic, null, null, true);
    }
  });
  document.getElementById("btn-saga-toggle")?.addEventListener("click", async () => {
    const res = await apiPost("/api/saga/toggle", { stone_id: selectedStone.id });
    if (res && res.ok) {
      const wasDone = res.stone?.done;
      playChime(wasDone ? (isCastle ? "boss" : "xp") : "tick");
      if (res.reward) announceReward(res.reward);
      if (wasDone) {
        const nextOpen = (STATE?.master_plan?.saga_stones || []).find((s) => !s.done);
        if (nextOpen) {
          SELECTED_SAGA_STONE_ID = nextOpen.id;
          renderSagaTrail(false);
          const nextPt = SAGA_COORDS_CACHE.find((p) => p.stone.id === nextOpen.id);
          if (nextPt) scrollSagaToX(nextPt.x, true);
        }
        toast(`Patikada ilerledin! Piyon yeni taşa geçti 🏆`, "emerald");
      } else {
        toast(`Taş tekrar açık hale alındı.`, "gold");
      }
    }
  });

  if (autoCenter) {
    requestAnimationFrame(() => scrollSagaToX(pts[activeIdx].x, false));
  }
}

// ---------------- MMORPG CAMPAIGN ROADMAP ----------------
function renderCampaignRoadmap() {
  renderSagaTrail(false);
  const subjects = STATE.curriculum.subjects;
  const a = STATE.analytics;

  let totalTopics = 0;
  let totalSlain = 0;
  subjects.forEach((s) => {
    s.topics.forEach((t) => {
      totalTopics++;
      if (t.boss?.defeated || t.progress >= 100) totalSlain++;
    });
  });
  document.getElementById("campaign-slain-count").textContent = `${totalSlain} / ${totalTopics}`;

  // Top 3 ROI Bosses
  document.getElementById("roi-grid").innerHTML = a.roi_radar
    .slice(0, 3)
    .map(
      (r, idx) => `
      <div class="roi-card">
        <span class="eyebrow">Öncelik #${idx + 1} · Yüksek Net Getirisi</span>
        <strong>${escapeHtml(r.subject)} — ${escapeHtml(r.topic)}</strong>
        <small class="muted-xs">${escapeHtml(r.source)} · İlerleme %${r.progress}</small>
      </div>`
    )
    .join("");

  // Realm Tabs
  const realmWrap = document.getElementById("realm-tabs");
  realmWrap.innerHTML = subjects
    .map((s) => {
      const slain = s.topics.filter((t) => t.boss?.defeated || t.progress >= 100).length;
      const pct = Math.round(s.topics.reduce((acc, t) => acc + (t.progress || 0), 0) / Math.max(1, s.topics.length));
      return `
        <button type="button" class="realm-tab ${SELECTED_REALM_ID === s.id ? "active" : ""}" data-rid="${s.id}">
          <span>${escapeHtml(s.name)}</span>
          <span class="tag mono">${slain}/${s.topics.length}</span>
        </button>`;
    })
    .join("");

  realmWrap.querySelectorAll(".realm-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      SELECTED_REALM_ID = btn.dataset.rid;
      renderCampaignRoadmap();
    });
  });

  // Active Realm Trail
  const activeSubj = subjects.find((s) => s.id === SELECTED_REALM_ID) || subjects[0];
  const realmPct = Math.round(activeSubj.topics.reduce((acc, t) => acc + (t.progress || 0), 0) / Math.max(1, activeSubj.topics.length));

  document.getElementById("active-realm-meta").textContent = `${activeSubj.exam_type || "YKS"} · ${activeSubj.rush_tag || "Plan"}`;
  document.getElementById("active-realm-title").textContent = activeSubj.name;
  document.getElementById("active-realm-source").textContent = `Kaynak: ${activeSubj.source}`;
  document.getElementById("active-realm-pct").textContent = `%${realmPct}`;

  const trailWrap = document.getElementById("campaign-trail");
  trailWrap.innerHTML = activeSubj.topics
    .map((t, idx) => {
      const boss = t.boss || { name: t.name, tier: "Konu", emblem: "monolith", hp_max: 100, hp_current: 100 - t.progress, reward_xp: 180, reward_gold: 90, defeated: t.progress >= 100 };
      const isDefeated = boss.defeated || boss.hp_current <= 0;
      const pctDone = Math.max(0, Math.min(100, Math.round(100 - ((boss.hp_current / Math.max(1, boss.hp_max)) * 100))));
      const isActiveTarget = flowState.topicId === t.id;
      const statusCls = isDefeated ? "defeated" : (pctDone > 0 ? "in-progress" : "");
      const tierTag = isDefeated
        ? `<span class="tag sage">Tamamlandı</span>`
        : pctDone > 0
          ? `<span class="tag gold mono">%${pctDone}</span>`
          : `<span class="tag">Başlanmadı</span>`;
      const pagePill = t.page_range
        ? `<span class="tag mono">${escapeHtml(t.pdf_book ? `${t.pdf_book} · ${t.page_range}` : t.page_range)}</span>`
        : "";
      const breakdownLine = t.page_breakdown
        ? `<div class="muted-xs" style="margin-top:2px;">${escapeHtml(stripAcademicEmoji(t.page_breakdown))}</div>`
        : "";
      return `
        <div class="trail-node ${statusCls} ${isActiveTarget ? "active-target" : ""}" data-tid="${t.id}">
          <div class="trail-node-left">
            <div class="boss-sprite-wrap" style="width:40px;height:40px;border-radius:11px;">${bossSvgMarkup(boss.emblem, isDefeated)}</div>
            <div style="min-width:0;flex:1;">
              <div class="tag-row" style="margin-bottom:2px;">
                <span class="mono muted-xs">${String(idx + 1).padStart(2, "0")}</span>
                <strong style="font-size:0.9rem;">${escapeHtml(t.name)}</strong>
                ${tierTag}
                ${pagePill}
              </div>
              <div class="muted-xs">${t.grade === "TYT" ? "TYT" : `${t.grade}. Sınıf`} · Öncelik ${t.roi}/5</div>
              ${breakdownLine}
            </div>
          </div>
          <div class="trail-node-right">
            ${(() => {
              const gd = findGuidedDeckForTopic(t.id);
              return gd ? `<button type="button" class="btn-teacher btn-teacher-sm btn-node-guided" data-did="${gd.id}" title="${escapeHtml(gd.title)}">${window.uiIcon ? uiIcon("gradCap", 13) : ""} Ders</button>` : "";
            })()}
            <button type="button" class="btn-gold btn-sm btn-engage-boss" data-tid="${t.id}">${isDefeated ? "Tekrar Çalış" : "Çalışmaya Başla"}</button>
          </div>
        </div>`;
    })
    .join("");

  trailWrap.querySelectorAll(".btn-node-guided").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openQuizDeck(btn.dataset.did);
    });
  });

  trailWrap.querySelectorAll(".btn-engage-boss").forEach((btn) => {
    btn.addEventListener("click", () => {
      const t = activeSubj.topics.find((x) => x.id === btn.dataset.tid);
      if (t) engageTopicBoss(activeSubj, t, null, null, true);
    });
  });
}

// ---------------- TABLET & PDF RADAR ----------------
function renderTabletRadar() {
  if (!RADAR_DATA) return;
  const { radar, bridge } = RADAR_DATA;

  const adbPill = document.getElementById("radar-adb-pill");
  const adbInfo = document.getElementById("radar-adb-info");
  const devs = bridge.connected_devices || [];
  if (devs.length) {
    adbPill.textContent = `Bağlı (${devs[0].connection.toUpperCase()})`;
    adbPill.className = "tag sage";
    adbInfo.textContent = `${devs[0].model} (${devs[0].serial}) kablosuz bağlı.`;
  } else {
    adbPill.textContent = bridge.saved_wifi_ip ? `IP: ${bridge.saved_wifi_ip}` : "Bağlı Değil";
    adbPill.className = "tag amber";
    adbInfo.textContent = "Wi-Fi Bağla ile tabletine bağlanabilirsin.";
  }

  const syncPill = document.getElementById("radar-sync-pill");
  const syncInfo = document.getElementById("radar-sync-info");
  syncPill.textContent = bridge.syncthing_running ? "Aktif" : "Kapalı";
  syncPill.className = bridge.syncthing_running ? "tag sage" : "tag";
  syncInfo.textContent = bridge.syncthing_running
    ? "Yerel Wi-Fi üzerinden YKS_KITAPLAR klasörü eşleniyor."
    : "Syncthing Başlat ile yerel eşlemeyi açabilirsin.";

  const books = radar.books || [];
  document.getElementById("radar-books-pill").textContent = `${books.length} Kitap`;
  document.getElementById("radar-last-scan").textContent = radar.last_scan
    ? `Son Tarama: ${radar.last_scan.slice(11, 19)}`
    : "Hazır";

  const rBadge = document.getElementById("badge-radar-books");
  if (books.length > 0) {
    rBadge.textContent = books.length;
    rBadge.classList.remove("hidden");
  } else {
    rBadge.classList.add("hidden");
  }

  const grid = document.getElementById("radar-books-grid");
  if (!books.length) {
    grid.innerHTML = `<div class="empty-state">books_sync/ klasöründe taranmış kitap yok.</div>`;
    return;
  }

  grid.innerHTML = books
    .map((b) => {
      const thumb = b.preview_image
        ? `<a href="/radar-previews/${encodeURIComponent(b.preview_image)}?t=${Date.now()}" target="_blank" title="Tam boy aç"><img class="radar-thumb" src="/radar-previews/${encodeURIComponent(b.preview_image)}?t=${Date.now()}" alt="Sayfa" /></a>`
        : `<div class="radar-thumb-empty">Önizleme yok</div>`;
      const pageLabel = b.last_drawn_page
        ? `Sayfa ${b.last_drawn_page} / ${b.total_pages} (${b.drawn_pages_count} çizili)`
        : `Henüz çizim yok (${b.total_pages} sayfa)`;
      return `
        <div class="radar-book-card">
          ${thumb}
          <div class="radar-book-meta">
            <div class="radar-pills">
              <span class="tag gold">${escapeHtml(b.subject || "Genel")}</span>
              <span class="tag">${escapeHtml((b.format || "pdf").toUpperCase())}</span>
            </div>
            <h4>${escapeHtml(b.book_name || b.filename)}</h4>
            <div class="radar-kv"><strong>Son Çizim:</strong> ${escapeHtml(pageLabel)}</div>
            <div class="radar-kv"><strong>Konu:</strong> ${escapeHtml(b.detected_topic || "—")}</div>
            <div class="radar-kv"><strong>Test:</strong> ${escapeHtml(b.detected_test || "—")}</div>
            <div class="btn-row" style="margin-top:8px;">
              <button type="button" class="btn-gold btn-sm btn-radar-flow" data-bid="${b.book_id}">Çalışmaya Yükle</button>
              ${b.curriculum_match ? `<button type="button" class="btn-subtle btn-radar-cur" data-tid="${b.curriculum_match.topic_id}">İlerlet</button>` : ""}
            </div>
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll(".btn-radar-flow").forEach((btn) => {
    btn.addEventListener("click", () => {
      const b = books.find((x) => x.book_id === btn.dataset.bid);
      if (!b) return;
      const matched = b.curriculum_match ? findTopicById(b.curriculum_match.topic_id) : null;
      const title = `${b.detected_topic || ""} — ${b.detected_test || ""}`.replace(/^ — | — $/g, "");
      if (matched) {
        engageTopicBoss(matched.subject, matched.topic, title, null);
      } else {
        flowState.subject = b.subject || "AYT Kimya";
        flowState.source = b.book_name || b.filename;
        flowState.topic = title;
        flowState.missionId = null;
        flowState.missionTitle = null;
        saveFlowState();
        syncFlowInputsFromState();
        renderCommandCenter();
        document.querySelector('.nav-tab[data-tab="command"]').click();
      }
    });
  });

  grid.querySelectorAll(".btn-radar-cur").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await apiPost("/api/topic/update", { topic_id: btn.dataset.tid, cycle: true });
      if (res.reward) announceReward(res.reward);
    });
  });
}

// ---------------- MASTERY, GAP-CLOSURE & LOOT VAULT ----------------
let ACTIVE_QUIZ_ID = null;
let ACTIVE_QUIZ_ANSWERS = {};
let DECK_FILTER = "all";

const CAUSE_LABELS_MASTERY = {
  bilgi_eksigi: "Bilgi Eksiği",
  kavram_yanilgisi: "Kavram Yanılgısı",
  yorum_tuzagi: "ÖSYM Yorum / Tuzak",
  islem_hatasi: "İşlem / Dikkat",
  bos_cozemedi: "Boş / Başlayamadı",
  dikkat: "Dikkat Hatası",
};

function renderLootVault() {
  const ms = STATE.mastery || { test_reviews: [], weak_patterns: [], quizzes: [], decks: [], analytics: {} };
  const ma = ms.analytics || {};
  const decks = ms.decks || [];

  // Row 1: Mastery KPIs
  const guidedDecks = decks.filter((d) => d.source_kind === "guided_lesson").length;
  const bookDecks = decks.filter((d) => d.source_kind === "book_test" || (!d.source_kind && d.source_kind !== "remedial_quiz")).length;
  const quizDecks = decks.filter((d) => d.source_kind === "remedial_quiz").length;
  document.getElementById("ms-active-gaps").textContent = ma.active_gaps ?? 0;
  document.getElementById("ms-active-sub").textContent =
    (ma.active_gaps || 0) > 0 ? "Konu sonu quizinde kapatılacak" : "Açık eksik kazanım yok";
  document.getElementById("ms-mastered-gaps").textContent = ma.mastered_gaps ?? 0;
  document.getElementById("ms-closure-rate").textContent = `Kapatma oranı: %${ma.closure_rate ?? 0}`;
  document.getElementById("ms-ready-quizzes").textContent = decks.length;
  document.getElementById("ms-pending-reviews").textContent =
    `${guidedDecks} öğretmenle çöz · ${bookDecks} analiz · ${quizDecks} quiz`;
  document.getElementById("ms-top-qtype").textContent = ma.top_question_type || "—";
  document.getElementById("ms-loot-summary").textContent =
    `${ma.total_reviews_count ?? 0} test tarandı · çözdükçe öğrenme aktif`;
  document.getElementById("ms-total-gaps-pill").textContent = `${ma.total_gaps ?? 0} kazanım`;

  // Row 2A: Remedial Quizzes (S-Pen PDF + Fullscreen Analysis Deck)
  const qList = document.getElementById("quiz-list");
  const quizzes = ms.quizzes || [];
  if (!quizzes.length) {
    qList.innerHTML = `<div class="empty-state">Henüz telafi quizi yok. Eksikler konu boyunca birikir; konu bitiminde veya sen istediğinde tablete A4 S-Pen PDF quiz yollanır.</div>`;
  } else {
    qList.innerHTML = quizzes
      .map((q) => {
        const done = q.status === "completed";
        const hasDeck = !!q.deck_id;
        const statusTag = done
          ? `<span class="tag sage">Tamamlandı · ${q.score_correct}/${q.score_total}</span>`
          : `<span class="tag gold">Çözüme Hazır · ${q.score_total} Soru</span>`;
        const tabletTag = q.pdf_filename
          ? (q.tablet_pushed
              ? `<span class="tag sage">📲 Tablette (XNotes)</span>`
              : `<span class="tag amber">📄 PDF Hazır (Syncthing)</span>`)
          : "";
        const deckTag = hasDeck ? `<span class="tag gold">🎬 Sunum Hazır</span>` : "";
        return `
          <div class="quiz-card ${done ? "completed" : "ready"}">
            <div class="card-row-between">
              <div>
                <div class="tag-row" style="margin-bottom:4px;">
                  <span class="tag">${escapeHtml(q.subject)}</span>
                  ${statusTag}
                  ${tabletTag}
                  ${deckTag}
                </div>
                <strong>${escapeHtml(q.title)}</strong>
              </div>
              <div class="tag-row">
                ${hasDeck ? `<button type="button" class="btn-gold btn-open-deck" data-did="${q.deck_id}">🎬 Analiz Sunumunu Başlat</button>` : ""}
                <button type="button" class="${hasDeck ? "btn-subtle" : "btn-gold"} btn-send-quiz-tablet" data-qid="${q.id}">
                  ${q.tablet_pushed ? "📲 Tekrar Yolla" : "📲 Tablete PDF Yolla"}
                </button>
                ${q.pdf_filename ? `<a class="btn-subtle" href="/quiz-pdfs/${encodeURIComponent(q.pdf_filename)}?t=${Date.now()}" target="_blank" style="text-decoration:none;">📄 PDF</a>` : ""}
                <button type="button" class="btn-subtle btn-open-quiz" data-qid="${q.id}">
                  ${done ? "Cevaplar" : "PC'den Çöz"}
                </button>
              </div>
            </div>
            <p class="muted-xs">${escapeHtml(q.description || "")}${q.pdf_filename ? ` · Dosya: ${escapeHtml(q.pdf_filename)}` : ""}</p>
          </div>`;
      })
      .join("");

    qList.querySelectorAll(".btn-open-deck").forEach((btn) => {
      btn.addEventListener("click", () => openQuizDeck(btn.dataset.did));
    });
    qList.querySelectorAll(".btn-send-quiz-tablet").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const orig = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Yollanıyor...";
        try {
          const res = await apiPost("/api/mastery/quiz/send-tablet", { quiz_id: btn.dataset.qid });
          if (res.ok) toast(res.detail || "Quiz PDF'i tablete gönderildi!", res.tablet_pushed ? "emerald" : "gold");
          else toast(res.error || "Gönderilemedi", "rose");
        } finally {
          btn.disabled = false;
          btn.textContent = orig;
        }
      });
    });
    qList.querySelectorAll(".btn-open-quiz").forEach((btn) => {
      btn.addEventListener("click", () => openQuizModal(btn.dataset.qid));
    });
  }

  // Deck Archive List (Unified: Guided Lessons + Book Tests + Remedial Quizzes with filter!)
  const dList = document.getElementById("deck-archive-list");
  if (dList) {
    document.querySelectorAll(".deck-filter-btn[data-df]").forEach((b) => {
      b.classList.toggle("active", b.dataset.df === DECK_FILTER);
    });
    const filteredDecks = decks.filter((d) => {
      if (DECK_FILTER === "all") return true;
      const kind =
        d.source_kind === "guided_lesson"
          ? "guided_lesson"
          : d.source_kind === "remedial_quiz"
          ? "remedial_quiz"
          : "book_test";
      return kind === DECK_FILTER;
    });
    if (!filteredDecks.length) {
      dList.innerHTML = `<div class="empty-state">Bu filtrede henüz sunum yok. Çözdüğün bir testi analiz ettirebilir veya aşağıdaki katalogdan bilmediğin bir test için <strong>🎓 Öğretmenle Çöz</strong> isteyebilirsin.</div>`;
    } else {
      dList.innerHTML = filteredDecks
        .map((d) => {
          const isGuided = d.source_kind === "guided_lesson";
          const isQuiz = d.source_kind === "remedial_quiz";
          const kindBadge = isGuided
            ? `<span class="tag sage">🎓 Öğretmenle Çöz</span>`
            : isQuiz
            ? `<span class="tag sage">🎯 Telafi Quizi</span>`
            : `<span class="tag gold">📖 Kitap Testi</span>`;
          const rangeBadge = d.page_range ? `<span class="tag mono">${escapeHtml(d.page_range)}</span>` : "";
          const scoreBadge = isGuided
            ? `<span class="tag gold mono">${d.score_total || Math.max(1, (d.slide_count || 2) - 2)} Soru Anlatımı</span>`
            : `<span class="tag sage mono">${d.score_correct}/${d.score_total} Doğru</span>`;
          const actionBtn = isGuided
            ? `<button type="button" class="btn-teacher btn-open-deck-arch" data-did="${d.id}">🎓 Öğretmenle Çöz</button>`
            : `<button type="button" class="btn-gold btn-open-deck-arch" data-did="${d.id}">🎬 Sunumu Aç</button>`;
          return `
          <div class="quiz-card ${isGuided ? "guided" : "completed"}">
            <div class="card-row-between">
              <div>
                <div class="tag-row" style="margin-bottom:4px;">
                  ${kindBadge}
                  <span class="tag">${escapeHtml(d.subject || "")}</span>
                  ${rangeBadge}
                  ${scoreBadge}
                  <span class="tag">${d.slide_count} Slayt</span>
                </div>
                <strong>${escapeHtml(d.title)}</strong>
              </div>
              ${actionBtn}
            </div>
            ${d.summary_verdict ? `<p class="muted-xs">${escapeHtml(d.summary_verdict)}</p>` : ""}
          </div>`;
        })
        .join("");
      dList.querySelectorAll(".btn-open-deck-arch").forEach((btn) => {
        btn.addEventListener("click", () => openQuizDeck(btn.dataset.did));
      });
    }
  }

  // Row 2.5: Book Test Catalog ('Öğretmenle Çöz')
  renderBookTocCatalog();

  // Row 2B: Automatic Post-Test XNotes Capture & Ink/Tick Radar
  const rList = document.getElementById("test-review-list");
  const reviews = ms.test_reviews || [];
  if (!reviews.length) {
    rList.innerHTML = `<div class="empty-state">Henüz yakalanmış test snapshot'ı yok. Testi bitirdiğinde veya yukarıdaki butona bastığında otomatik düşer.</div>`;
  } else {
    rList.innerHTML = reviews
      .slice(0, 6)
      .map((r) => {
        const isPend = r.status === "pending_review";
        const isSkipped = r.status === "skipped";
        const ak = r.answer_key || null;
        const akTag = ak ? `<span class="tag sage">${ak.mode === "json" ? `Anahtar ✓ (${ak.question_count || "?"} soru)` : "Anahtar PNG ✓"}</span>` : "";
        const tel = r.ink_telemetry || {};
        const flagged = tel.flagged_count || 0;
        const thumbs = (r.snapshot_images || [])
          .map((img, i) => {
            const pnum = (r.pages || [])[i] || "";
            return `
              <a class="snap-thumb-link" href="/test-snapshots/${encodeURIComponent(img)}?t=${Date.now()}" target="_blank" title="Tam boy aç">
                <img class="snap-thumb" src="/test-snapshots/${encodeURIComponent(img)}?t=${Date.now()}" alt="s.${pnum}" />
                <span class="mono">s. ${pnum}</span>
              </a>`;
          })
          .join("");
        return `
          <div class="review-card ${isPend ? "pending" : ""}">
            <div class="card-row-between">
              <div>
                <div class="tag-row" style="margin-bottom:4px;">
                  <span class="tag gold mono">${escapeHtml(r.page_range || "")}</span>
                  <span class="tag ${isPend ? "amber" : isSkipped ? "" : "sage"}">${isPend ? "Analiz Bekliyor" : isSkipped ? "Atlandı" : "Analiz Edildi ✓"}</span>
                  ${akTag}
                  ${flagged > 0 ? `<span class="tag crimson">${flagged} tik'siz / boş bölge</span>` : `<span class="tag sage">Tüm bölgeler tikli</span>`}
                </div>
                <strong>${escapeHtml(r.book_name)} — ${escapeHtml(r.test_name)}</strong>
              </div>
              <div class="tag-row">
                ${r.deck_id ? `<button type="button" class="btn-gold btn-open-rev-deck" data-did="${r.deck_id}">🎬 Sunumu Aç</button>` : ""}
                ${isPend ? `<button type="button" class="btn-subtle btn-xs btn-dismiss-rev" data-rid="${r.id}" title="Boş veya yanlış yakalanmış incelemeyi kapat">Kapat ✕</button>` : ""}
                <span class="muted-xs mono">${escapeHtml((r.created_at || "").slice(5, 16).replace("T", " "))}</span>
              </div>
            </div>
            <p class="muted-xs">${escapeHtml(r.summary || "")}</p>
            ${thumbs ? `<div class="snap-strip">${thumbs}</div>` : ""}
          </div>`;
      })
      .join("");
    rList.querySelectorAll(".btn-open-rev-deck").forEach((btn) => {
      btn.addEventListener("click", () => openQuizDeck(btn.dataset.did));
    });
    rList.querySelectorAll(".btn-dismiss-rev").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await apiPost("/api/mastery/review/dismiss", {
          review_id: btn.dataset.rid,
          reason: "Kullanıcı tarafından kapatıldı",
        });
        if (res && res.ok) {
          STATE = res.state;
          renderMasteryTab();
          toast("İnceleme kuyruğundan kaldırıldı.", "emerald");
        }
      });
    });
  }

  // Row 3A: Weak Learning Objectives Memory (Kazanım Hafızası)
  const gList = document.getElementById("gap-list");
  const gaps = ms.weak_patterns || [];
  if (!gaps.length) {
    gList.innerHTML = `<div class="empty-state">Kayıtlı eksik kazanım yok. Çözdüğün testlerde kaçan her soru türü burada kalıcı hafızaya alınır.</div>`;
  } else {
    gList.innerHTML = gaps
      .map((g) => {
        const stCls = g.status === "mastered" ? "mastered" : g.status === "reinforcing" ? "reinforcing" : "active";
        const stTag =
          g.status === "mastered"
            ? `<span class="tag sage">Kapatıldı ✓</span>`
            : g.status === "reinforcing"
            ? `<span class="tag amber">Pekiştiriliyor</span>`
            : `<span class="tag crimson">Aktif Eksik</span>`;
        const evStr = (g.examples || [])
          .slice(-3)
          .map((ex) => `${ex.source || ""}${ex.page ? ` s.${ex.page}` : ""}${ex.question_no ? ` S.${ex.question_no}` : ""}${ex.user_answer && ex.correct_answer ? ` (${ex.user_answer}→${ex.correct_answer})` : ""}`)
          .join(" · ");
        return `
          <div class="gap-card ${stCls}">
            <div class="card-row-between">
              <div>
                <div class="tag-row" style="margin-bottom:4px;">
                  ${stTag}
                  <span class="tag gold">${escapeHtml(g.question_type || "")}</span>
                  <span class="tag">${escapeHtml(CAUSE_LABELS_MASTERY[g.root_cause] || g.root_cause)}</span>
                </div>
                <strong>${escapeHtml(g.kazanim)}</strong>
                <div class="muted-xs">${escapeHtml(g.subject)} · ${escapeHtml(g.topic_name)}</div>
              </div>
              <span class="tag mono">${g.occurrences}x takıldı</span>
            </div>
            <div class="mastery-bar-row">
              <span class="muted-xs">Ustalık</span>
              <div class="mastery-track"><div class="mastery-fill" style="width:${g.mastery_score || 0}%"></div></div>
              <span class="mono muted-xs">%${g.mastery_score || 0} (${g.quiz_correct || 0}/${g.quiz_attempts || 0} quiz)</span>
            </div>
            ${g.golden_rule ? `<div class="gap-rule-box">${escapeHtml(g.golden_rule)}</div>` : ""}
            ${evStr ? `<div class="gap-evidence">Kanıt: ${escapeHtml(evStr)}</div>` : ""}
          </div>`;
      })
      .join("");
  }

  // Row 3B: Question Type & Root Cause Metrics
  const qtWrap = document.getElementById("qtype-bars");
  const qtypes = ma.by_question_type || [];
  qtWrap.innerHTML = qtypes.length
    ? qtypes
        .map(
          (x) => `
          <div class="sf-row">
            <div class="sf-head">
              <strong>${escapeHtml(x.type)}</strong>
              <span class="mono muted-xs">${x.count} soru (%${x.pct})</span>
            </div>
            <div class="sf-track"><div class="sf-fill" style="width:${x.pct}%"></div></div>
          </div>`
        )
        .join("")
    : `<div class="empty-state">Soru türü verisi test analizleri biriktikçe burada oluşur.</div>`;

  const rcWrap = document.getElementById("cause-bars");
  const causes = ma.by_root_cause || [];
  rcWrap.innerHTML = causes.length
    ? causes
        .map(
          (x) => `
          <div class="sf-row">
            <div class="sf-head">
              <strong>${escapeHtml(x.label)}</strong>
              <span class="mono muted-xs">${x.count} (%${x.pct})</span>
            </div>
            <div class="sf-track"><div class="sf-fill crimson" style="width:${x.pct}%"></div></div>
          </div>`
        )
        .join("")
    : `<div class="empty-state">Henüz kök sebep kaydı yok.</div>`;
}

// ---------------- BOOK TEST CATALOG ('ÖĞRETMENLE ÇÖZ') ----------------
function renderBookTocCatalog() {
  const tabsWrap = document.getElementById("toc-book-tabs");
  const listWrap = document.getElementById("toc-test-list");
  const sumPill = document.getElementById("toc-guided-summary");
  const onlyBtn = document.getElementById("btn-toc-only-guided");
  if (!tabsWrap || !listWrap) return;

  if (onlyBtn) onlyBtn.classList.toggle("active", TOC_ONLY_GUIDED);

  const totalGuided = TOC_BOOKS.reduce((acc, b) => acc + (b.guided_count || 0), 0);
  if (sumPill) {
    sumPill.textContent = `${totalGuided} öğretici ders hazır`;
  }

  if (!TOC_BOOKS.length) {
    tabsWrap.innerHTML = "";
    listWrap.innerHTML = `<div class="empty-state">Kitap içindekiler haritası yükleniyor...</div>`;
    return;
  }

  if (!SELECTED_TOC_BOOK || !TOC_BOOKS.some((b) => b.book_file === SELECTED_TOC_BOOK)) {
    SELECTED_TOC_BOOK = TOC_BOOKS[0].book_file;
  }

  tabsWrap.innerHTML = TOC_BOOKS.map((b) => {
    const active = b.book_file === SELECTED_TOC_BOOK;
    const cntPill = b.guided_count > 0 ? `<span class="toc-pill-cnt mono">🎓 ${b.guided_count}</span>` : "";
    return `
      <button type="button" class="toc-book-tab ${active ? "active" : ""}" data-bfile="${escapeHtml(b.book_file)}">
        <span>${escapeHtml(b.book_name)}</span>
        ${cntPill}
      </button>`;
  }).join("");

  tabsWrap.querySelectorAll(".toc-book-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      SELECTED_TOC_BOOK = btn.dataset.bfile;
      renderBookTocCatalog();
    });
  });

  const q = (TOC_SEARCH || "").trim().toLowerCase();
  const activeBook = TOC_BOOKS.find((b) => b.book_file === SELECTED_TOC_BOOK) || TOC_BOOKS[0];

  let rows = [];
  if (TOC_ONLY_GUIDED) {
    TOC_BOOKS.forEach((bk) => {
      (bk.entries || []).forEach((e) => {
        if (e.guided_deck_id) rows.push({ book: bk, entry: e });
      });
    });
  } else {
    (activeBook.entries || []).forEach((e) => rows.push({ book: activeBook, entry: e }));
  }

  if (q) {
    rows = rows.filter(({ book, entry }) => {
      const hay = `${book.book_name} ${entry.unit || ""} ${entry.test || ""} ${entry.page_range || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }

  // Float ready guided lessons and requested tests to the top when not searching
  if (!q) {
    rows.sort((a, b) => {
      const sa = a.entry.guided_deck_id ? 2 : a.entry.guided_requested ? 1 : 0;
      const sb = b.entry.guided_deck_id ? 2 : b.entry.guided_requested ? 1 : 0;
      return sb - sa;
    });
  }

  if (!rows.length) {
    listWrap.innerHTML = TOC_ONLY_GUIDED
      ? `<div class="empty-state">Henüz hazır Öğretmenle Çöz dersi yok. Aşağıdan bir test seçip "+ Öğretmenle Çöz İste" de veya koçuna "Orbital AYT Test 2 öğretici slayt ekle" de!</div>`
      : `<div class="empty-state">Aramana uyan test bulunamadı.</div>`;
    return;
  }

  const MAX_SHOW = 80;
  const visible = rows.slice(0, MAX_SHOW);
  listWrap.innerHTML = visible
    .map(({ book, entry }, idx) => {
      const hasGuided = !!entry.guided_deck_id;
      const hasAnalysis = !!entry.analysis_deck_id;
      const isReq = !!entry.guided_requested;
      const primaryBtn = hasGuided
        ? `<button type="button" class="btn-teacher btn-teacher-sm btn-toc-open-guided" data-did="${entry.guided_deck_id}">🎓 Öğretmenle Çöz</button>`
        : isReq
        ? `<span class="tag amber">⏳ Slayt İstendi</span>`
        : `<button type="button" class="btn-subtle btn-toc-req-guided" data-ridx="${idx}">+ Öğretmenle Çöz İste</button>`;
      const analysisBtn = hasAnalysis
        ? `<button type="button" class="btn-gold btn-teacher-sm btn-toc-open-analysis" data-did="${entry.analysis_deck_id}">🎬 Analiz</button>`
        : "";
      return `
        <div class="toc-test-row ${hasGuided ? "has-guided" : ""}">
          <div class="toc-test-info">
            <div class="toc-test-meta">
              <span class="tag gold mono">${escapeHtml(entry.page_range || `s. ${entry.page}`)}</span>
              ${TOC_ONLY_GUIDED ? `<span class="tag">${escapeHtml(book.book_name)}</span>` : ""}
              <span class="muted-xs">${escapeHtml(entry.unit || "")}</span>
            </div>
            <div class="toc-test-title">${escapeHtml(entry.test || entry.unit || "")}</div>
          </div>
          <div class="toc-test-actions">
            ${primaryBtn}
            ${analysisBtn}
            <button type="button" class="btn-subtle btn-xs btn-toc-solve" data-ridx="${idx}" title="Kronometreyle çözmeye başla">Çöz</button>
          </div>
        </div>`;
    })
    .join("") + (rows.length > MAX_SHOW ? `<div class="muted-xs" style="text-align:center;padding:8px;">+${rows.length - MAX_SHOW} test daha var — yukarıdaki arama kutusuyla daraltabilirsin.</div>` : "");

  listWrap.querySelectorAll(".btn-toc-open-guided, .btn-toc-open-analysis").forEach((btn) => {
    btn.addEventListener("click", () => openQuizDeck(btn.dataset.did));
  });

  listWrap.querySelectorAll(".btn-toc-req-guided").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = visible[Number(btn.dataset.ridx)];
      if (!item) return;
      btn.disabled = true;
      btn.textContent = "Kaydediliyor...";
      try {
        const res = await apiPost("/api/guided/request", {
          book_file: item.book.book_file,
          book_name: item.book.book_name,
          subject: item.book.subject,
          unit: item.entry.unit,
          test_name: item.entry.test,
          page_range: item.entry.page_range,
          start_page: item.entry.page,
          end_page: item.entry.end_page,
          topic_id: item.entry.topic_id,
        });
        if (res.ok) {
          if (Array.isArray(res.books)) TOC_BOOKS = res.books;
          renderBookTocCatalog();
          toast(res.message || "Öğretmenle Çöz talebi kaydedildi!", "emerald");
        } else {
          toast(res.error || "Talep kaydedilemedi.", "rose");
        }
      } catch (_) {
        toast("Talep gönderilirken hata oluştu.", "rose");
      }
    });
  });

  listWrap.querySelectorAll(".btn-toc-solve").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = visible[Number(btn.dataset.ridx)];
      if (!item) return;
      const found = findTopicById(item.entry.topic_id);
      const title = `${item.entry.unit ? item.entry.unit.replace(/^\d+\.\s*Ünite\s*—\s*/, "") + " — " : ""}${item.entry.test}`;
      if (found) {
        engageTopicBoss(found.subject, found.topic, title, null, true, item.entry.page_range || null);
      } else {
        flowState.subject = item.book.subject || "AYT Kimya";
        flowState.source = item.book.book_name;
        flowState.topic = title;
        flowState.topicId = item.entry.topic_id || null;
        flowState.missionId = null;
        flowState.missionTitle = null;
        flowState.pageRange = item.entry.page_range || null;
        saveFlowState();
        syncFlowInputsFromState();
        startFlowAndEnterStudyingState();
      }
    });
  });
}

// ---------------- FULLSCREEN INTERACTIVE DECK PLAYER (ANALYSIS + GUIDED LESSON) ----------------
let ACTIVE_DECK = null;
let DECK_SLIDE_IDX = 0;
let DECK_REVEAL_COUNT = 0;
let DECK_GUESSES = {};

async function openQuizDeck(deckId) {
  try {
    const res = await apiGet(`/api/deck/${encodeURIComponent(deckId)}`);
    if (!res.ok || !res.deck) return toast(res.error || "Sunum yüklenemedi.", "rose");
    ACTIVE_DECK = res.deck;
    DECK_SLIDE_IDX = 0;
    DECK_REVEAL_COUNT = 1;
    DECK_GUESSES = {};
    document.getElementById("deck-top-title").textContent = ACTIVE_DECK.title || "Test Analiz Sunumu";
    const kindBadge = document.getElementById("deck-kind-badge");
    if (kindBadge) {
      if (ACTIVE_DECK.source_kind === "guided_lesson") {
        kindBadge.textContent = "🎓 ÖĞRETMENLE ÇÖZ · ÖĞRETİCİ MOD";
        kindBadge.className = "tag sage";
      } else if (ACTIVE_DECK.source_kind === "remedial_quiz") {
        kindBadge.textContent = "TELAFİ QUİZİ ANALİZİ";
        kindBadge.className = "tag gold";
      } else {
        kindBadge.textContent = "KİTAP TESTİ ANALİZİ";
        kindBadge.className = "tag gold";
      }
    }
    document.getElementById("deck-overlay").classList.remove("hidden");
    renderDeckSlide();
    playChime("xp");
  } catch (_) {
    toast("Sunum açılırken hata oluştu.", "rose");
  }
}

function closeQuizDeck() {
  ACTIVE_DECK = null;
  DECK_GUESSES = {};
  document.getElementById("deck-overlay").classList.add("hidden");
}

function getCurrentSlideTotalSteps(slide) {
  if (!slide) return 0;
  if (slide.type === "question_deep" || slide.type === "guided_question") {
    return (slide.steps || []).reduce((acc, st) => {
      if (st && st.kind === "math_flow") return acc + Math.max(1, (st.nodes || []).length);
      return acc + 1;
    }, 0);
  }
  return 0;
}

function renderMathBoardNode(node, isNew) {
  const newCls = isNew ? "is-new" : "";
  const k = node.kind || "op";

  if (k === "result") {
    return `
      <div class="mb-result-node ${newCls}">
        <div>
          <div class="mb-result-formula mono">${escapeHtml(node.formula || "")}</div>
          ${node.detail ? `<div class="mb-result-detail">${escapeHtml(node.detail)}</div>` : ""}
        </div>
        ${node.answer ? `<div class="mb-result-pill mono">✓ Doğru Cevap: ${escapeHtml(node.answer)}</div>` : ""}
      </div>`;
  }

  let bodyHtml = "";
  if (k === "op") {
    const acc = node.accent || "gold";
    bodyHtml = `
      <div class="mb-op-row">
        <span class="mb-op-expr mono">${escapeHtml(node.expr || "")}</span>
        <span class="mb-op-eq">=</span>
        <span class="mb-op-res mono ${escapeHtml(acc)}">${escapeHtml(node.result || "")}</span>
      </div>`;
  } else if (k === "fracs") {
    const cards = (node.items || [])
      .map(
        (it) => `
        <div class="mb-frac-card ${escapeHtml(it.accent || "gold")}">
          <span class="mb-frac-label">${escapeHtml(it.label || "")}</span>
          <div class="mb-frac-math mono">
            <span class="mb-frac-num">${escapeHtml(it.num ?? "")}</span>
            <span class="mb-frac-bar"></span>
            <span class="mb-frac-den">${escapeHtml(it.den ?? "")}</span>
          </div>
          <span class="mb-frac-eq mono">= ${escapeHtml(it.eq ?? "")}</span>
        </div>`
      )
      .join("");
    bodyHtml = `<div class="mb-fracs-grid">${cards}</div>`;
  } else if (k === "scale") {
    const factor = escapeHtml(node.factor || "");
    const items = (node.pairs || [])
      .map(
        (p) => `
        <div class="mb-scale-item">
          <span class="mb-scale-lbl">${escapeHtml(p.label || "")}</span>
          <span class="mb-scale-from mono">${escapeHtml(p.from ?? "")}</span>
          <span class="mb-scale-arrow mono">${factor} →</span>
          <span class="mb-scale-to mono">${escapeHtml(p.to ?? "")}</span>
        </div>`
      )
      .join("");
    bodyHtml = `<div class="mb-scale-list">${items}</div>`;
  } else if (k === "solve") {
    const rows = (node.lines || [])
      .map(
        (ln, i) => `
        ${i > 0 ? `<span class="mb-solve-mini-arrow">↓</span>` : ""}
        <div class="mb-solve-row mono">
          <span>${escapeHtml(ln.eq || "")}</span>
          ${ln.hint ? `<span class="mb-solve-hint">${escapeHtml(ln.hint)}</span>` : ""}
        </div>`
      )
      .join("");
    bodyHtml = `
      <div class="mb-solve-ladder">
        ${rows}
        ${node.result ? `<span class="mb-solve-mini-arrow">↓</span><div class="mb-solve-final mono">${escapeHtml(node.result)}</div>` : ""}
      </div>`;
  } else if (k === "split") {
    const branches = (node.branches || [])
      .map(
        (b) => `
        <div class="mb-split-branch ${escapeHtml(b.accent || "gold")}">
          <span class="mb-split-btag">${escapeHtml(b.tag || "")}</span>
          <span class="mb-split-bcalc mono">${escapeHtml(b.calc || "")}</span>
          <span class="mb-split-bres mono">${escapeHtml(b.result || "")}</span>
        </div>`
      )
      .join("");
    bodyHtml = `
      <div class="mb-split-root mono">
        <span>${escapeHtml(node.root_label || "")}</span>
        <strong>${escapeHtml(node.root_val || "")}</strong>
      </div>
      <div class="mb-split-branches">${branches}</div>`;
  } else if (k === "checklist") {
    const items = (node.items || [])
      .map(
        (it) => `
        <div class="mb-chk-item ${it.ok ? "is-ok" : "is-no"}">
          <div class="mb-chk-left">
            ${it.code ? `<span class="mb-chk-code mono">${escapeHtml(it.code)}</span>` : ""}
            <div>
              <span class="mb-chk-txt">${escapeHtml(it.text || "")}</span>
              ${it.why ? `<span class="mb-chk-why">${escapeHtml(it.why)}</span>` : ""}
            </div>
          </div>
          <span class="mb-chk-mark">${it.ok ? "✓" : "✗"}</span>
        </div>`
      )
      .join("");
    bodyHtml = `<div class="mb-checklist">${items}</div>`;
  }

  return `
    <div class="mb-node ${newCls}">
      <div class="mb-node-head">
        <span class="mb-node-tag">${escapeHtml(node.tag || "")}</span>
        ${node.op_badge || node.factor ? `<span class="mb-node-badge mono">${escapeHtml(node.op_badge || node.factor)}</span>` : ""}
      </div>
      ${bodyHtml}
      ${node.note ? `<div class="mb-node-note">${escapeHtml(node.note)}</div>` : ""}
    </div>`;
}

function renderStepSequence(steps, revealBudget, isStepOnly, opts = {}) {
  const mode = opts.mode || "guided"; // "guided" | "analysis"
  const correctAnswer = opts.correctAnswer || "";
  const styleMap =
    mode === "guided"
      ? {
          hook: { cls: "hook", label: "🧠 SORUYA İLK BAKIŞ" },
          teach: { cls: "teach", label: "🎓 ÖĞRETMEN ANLATIMI" },
          walkthrough: { cls: "walkthrough", label: "✏️ ADIM ADIM ÇÖZÜM" },
          takeaway: { cls: "takeaway", label: "💎 CEBİNE AT (5 SN ÖZET)" },
          shortcut: { cls: "shortcut", label: "⚡ ÖSYM KISAYOLU" },
          diagnosis: { cls: "diagnosis", label: "🔍 KRİTİK DETAY" },
        }
      : {
          shortcut: { cls: "shortcut", label: "ÖSYM 10 SANİYE KISAYOLU" },
          diagnosis: { cls: "diagnosis", label: "TEŞHİS & TUZAK RÖNTGENİ" },
          hook: { cls: "hook", label: "SORUYA İLK BAKIŞ" },
          teach: { cls: "teach", label: "KURAL & MANTIK" },
          takeaway: { cls: "takeaway", label: "CEBİNE AT" },
        };

  let consumed = 0;
  let answerUnlocked = false;
  const htmlParts = [];

  for (let idx = 0; idx < steps.length; idx++) {
    if (consumed >= revealBudget) break;
    const st = steps[idx];
    if (!st) continue;

    if (st.kind === "math_flow") {
      const nodes = st.nodes || [];
      const showCount = Math.min(nodes.length, revealBudget - consumed);
      const boardJustOpened = isStepOnly && consumed + 1 === revealBudget;
      const chainParts = [];
      for (let ni = 0; ni < showCount; ni++) {
        const nd = nodes[ni];
        const isNodeNew = isStepOnly && consumed + ni + 1 === revealBudget;
        if (nd.kind === "result") answerUnlocked = true;
        if (ni > 0) {
          chainParts.push(`
            <div class="mb-connector ${isNodeNew ? "is-new" : ""}">
              <svg viewBox="0 0 20 22" fill="none">
                <line x1="10" y1="0" x2="10" y2="16" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
                <polygon points="10,22 5,14 15,14" fill="currentColor"/>
              </svg>
            </div>`);
        }
        chainParts.push(renderMathBoardNode(nd, isNodeNew));
      }
      consumed += showCount;
      htmlParts.push(`
        <div class="deck-step-card math-board ${boardJustOpened ? "is-new" : "no-anim"}">
          <div class="mb-flow-head">
            <div>
              <span class="eyebrow">${escapeHtml(st.eyebrow || "🧮 ADIM ADIM İŞLEM TAHTASI")}</span>
              ${st.title ? `<h4>${escapeHtml(st.title)}</h4>` : ""}
            </div>
            <span class="mb-flow-progress mono">${showCount} / ${nodes.length} İşlem</span>
          </div>
          <div class="mb-chain">${chainParts.join("")}</div>
        </div>`);
      continue;
    }

    consumed += 1;
    const isCardNew = isStepOnly && consumed === revealBudget;
    const animState = isStepOnly ? (isCardNew ? "is-new" : "no-anim") : "";

    if (st.kind === "visual" && st.svg) {
      htmlParts.push(`
        <div class="deck-step-card visual ${animState}">
          <span class="eyebrow">ADIM ${idx + 1} · 📐 GÖRSEL ANLATIM</span>
          ${st.title ? `<h4>${escapeHtml(st.title)}</h4>` : ""}
          ${st.svg}
          ${st.caption ? `<p class="muted-xs">${escapeHtml(st.caption)}</p>` : ""}
        </div>`);
    } else if (st.kind === "compare") {
      htmlParts.push(`
        <div class="deck-step-card ${animState}">
          <span class="eyebrow">ADIM ${idx + 1} · ${mode === "guided" ? "KARŞILAŞTIRMA" : "ZİHİN MODELİ DÜZELTMESİ"}</span>
          ${st.title ? `<h4>${escapeHtml(st.title)}</h4>` : ""}
          <div class="deck-compare-grid">
            <div class="deck-cmp-box wrong-side">
              <strong>${escapeHtml(st.left_label || (mode === "guided" ? "Karıştırılan" : "Senin Düşündüğün / Tuzak"))}</strong>
              ${escapeHtml(st.left_text || "")}
            </div>
            <div class="deck-cmp-box right-side">
              <strong>${escapeHtml(st.right_label || (mode === "guided" ? "Doğrusu" : "Gerçek Kural"))}</strong>
              ${escapeHtml(st.right_text || "")}
            </div>
          </div>
        </div>`);
    } else {
      const meta = styleMap[st.kind] || { cls: mode === "guided" ? "teach" : "diagnosis", label: st.eyebrow || "NOT" };
      const showSeal = mode === "guided" && st.kind === "walkthrough" && correctAnswer;
      if (st.kind === "walkthrough" || st.kind === "takeaway") answerUnlocked = true;
      htmlParts.push(`
        <div class="deck-step-card ${meta.cls} ${animState}">
          <span class="eyebrow">ADIM ${idx + 1} · ${escapeHtml(st.eyebrow || meta.label)}</span>
          ${st.title ? `<h4>${escapeHtml(st.title)}</h4>` : ""}
          <p>${escapeHtml(st.body || "")}</p>
          ${showSeal ? `<div class="answer-reveal-pill mono">✓ Doğru Cevap: ${escapeHtml(correctAnswer)}</div>` : ""}
        </div>`);
    }
  }

  return { html: htmlParts.join(""), answerUnlocked };
}

function scrollDeckToNewestStep() {
  const stage = document.getElementById("deck-stage");
  if (!stage) return;
  const target = stage.querySelector(".mb-node.is-new, .mb-result-node.is-new, .deck-step-card.is-new");
  if (target) {
    requestAnimationFrame(() => target.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  }
}

function deckAdvance() {
  if (!ACTIVE_DECK) return;
  const slides = ACTIVE_DECK.slides || [];
  const cur = slides[DECK_SLIDE_IDX];
  const totalSteps = getCurrentSlideTotalSteps(cur);

  if (totalSteps > 0 && DECK_REVEAL_COUNT < totalSteps) {
    DECK_REVEAL_COUNT++;
    renderDeckSlide(true);
    playChime("xp");
    return;
  }
  if (DECK_SLIDE_IDX + 1 < slides.length) {
    DECK_SLIDE_IDX++;
    const nextSlide = slides[DECK_SLIDE_IDX];
    DECK_REVEAL_COUNT = getCurrentSlideTotalSteps(nextSlide) > 0 ? 1 : 0;
    renderDeckSlide(false);
    playChime(nextSlide.type === "mastery_closing" || nextSlide.type === "lesson_outro" ? "level" : "xp");
  } else {
    closeQuizDeck();
  }
}

function deckBack() {
  if (!ACTIVE_DECK) return;
  const slides = ACTIVE_DECK.slides || [];
  const cur = slides[DECK_SLIDE_IDX];
  if (getCurrentSlideTotalSteps(cur) > 0 && DECK_REVEAL_COUNT > 1) {
    DECK_REVEAL_COUNT--;
    renderDeckSlide(true);
    return;
  }
  if (DECK_SLIDE_IDX > 0) {
    DECK_SLIDE_IDX--;
    const prevSlide = slides[DECK_SLIDE_IDX];
    DECK_REVEAL_COUNT = getCurrentSlideTotalSteps(prevSlide);
    renderDeckSlide(false);
  }
}

function renderDeckSlide(isStepOnly = false) {
  if (!ACTIVE_DECK) return;
  const slides = ACTIVE_DECK.slides || [];
  const slide = slides[DECK_SLIDE_IDX];
  if (!slide) return;

  // Progress bar segments
  const segWrap = document.getElementById("deck-segments");
  segWrap.innerHTML = slides
    .map(
      (_, i) =>
        `<button type="button" class="deck-seg ${i < DECK_SLIDE_IDX ? "done" : ""} ${i === DECK_SLIDE_IDX ? "active" : ""}" data-sidx="${i}" title="Slayt ${i + 1}"></button>`
    )
    .join("");
  segWrap.querySelectorAll(".deck-seg").forEach((b) => {
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      DECK_SLIDE_IDX = Number(b.dataset.sidx);
      const tgt = slides[DECK_SLIDE_IDX];
      DECK_REVEAL_COUNT = getCurrentSlideTotalSteps(tgt) > 0 ? 1 : 0;
      renderDeckSlide(false);
    });
  });

  document.getElementById("deck-slide-counter").textContent = `${DECK_SLIDE_IDX + 1} / ${slides.length}`;
  document.getElementById("btn-deck-prev").disabled = DECK_SLIDE_IDX === 0 && DECK_REVEAL_COUNT <= 1;

  const totalSteps = getCurrentSlideTotalSteps(slide);
  const nextBtn = document.getElementById("btn-deck-next");
  const hintEl = document.getElementById("deck-step-hint");
  if (totalSteps > 0 && DECK_REVEAL_COUNT < totalSteps) {
    nextBtn.textContent = `Sonraki Adım (${DECK_REVEAL_COUNT}/${totalSteps}) →`;
    hintEl.textContent = `Adım ${DECK_REVEAL_COUNT} / ${totalSteps} · Devamı için sahneye tıkla veya → bas`;
  } else if (DECK_SLIDE_IDX + 1 < slides.length) {
    nextBtn.textContent = "Sonraki Slayt →";
    hintEl.textContent = "Sonraki slayta geçmek için tıkla veya → tuşuna bas";
  } else {
    nextBtn.textContent = "Sunumu Bitir ✓";
    hintEl.textContent = "Analiz tamamlandı · ESC veya Bitir ile çıkabilirsin";
  }

  const stage = document.getElementById("deck-stage");
  const animCls = isStepOnly ? "" : "deck-slide";

  if (slide.type === "cover") {
    const sc = Number(slide.score_correct ?? ACTIVE_DECK.score_correct ?? 0);
    const tot = Math.max(1, Number(slide.score_total ?? ACTIVE_DECK.score_total ?? 1));
    const pct = Math.round((sc / tot) * 100);
    const circ = 2 * Math.PI * 60;
    const offset = circ * (1 - pct / 100);
    const statsPills = (slide.stats || [])
      .map((p) => `<div class="deck-stat-pill"><span class="${escapeHtml(p.tone || "")}">${escapeHtml(p.label)}</span>: <strong class="mono">${escapeHtml(p.value)}</strong></div>`)
      .join("");
    stage.innerHTML = `
      <div class="${animCls} deck-cover">
        <span class="eyebrow">${escapeHtml(slide.eyebrow || `${ACTIVE_DECK.subject} · ${ACTIVE_DECK.topic_name}`)}</span>
        <h1 class="serif-title">${escapeHtml(slide.title || ACTIVE_DECK.title)}</h1>
        <div class="deck-score-ring">
          <svg viewBox="0 0 140 140">
            <circle cx="70" cy="70" r="60" stroke="rgba(255,255,255,0.08)" stroke-width="8" fill="none"/>
            <circle class="ring-fg" cx="70" cy="70" r="60" stroke="${pct >= 80 ? "#4c9f70" : pct >= 50 ? "#d4a64a" : "#d64545"}" stroke-width="8" stroke-linecap="round" fill="none" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"/>
          </svg>
          <div class="deck-score-center">
            <strong class="mono">${sc}/${tot}</strong>
            <span>%${pct} İsabet</span>
          </div>
        </div>
        ${slide.verdict ? `<p class="muted-sm" style="max-width:560px;font-size:0.96rem;color:#e5dfd4;">${escapeHtml(slide.verdict)}</p>` : ""}
        <div class="deck-cover-stats">${statsPills}</div>
        <button type="button" class="btn-gold study-btn" id="btn-deck-cover-go">Analiz Sunumuna Başla →</button>
      </div>`;
    document.getElementById("btn-deck-cover-go")?.addEventListener("click", (e) => { e.stopPropagation(); deckAdvance(); });
    return;
  }

  if (slide.type === "fast_wins") {
    const items = (slide.items || [])
      .map(
        (it, idx) => `
        <div class="deck-win-card" style="animation-delay:${idx * 0.08}s">
          <div class="card-row-between">
            <span class="tag sage mono">Soru ${it.question_no} · Doğru (${escapeHtml(it.answer || "")}) ✓</span>
            <span class="tag">${escapeHtml(it.mastery_verdict || "Net Kavrandı")}</span>
          </div>
          <strong>${escapeHtml(it.kazanim || "")}</strong>
          ${it.speed_tip ? `<p class="muted-xs">⚡ ${escapeHtml(it.speed_tip)}</p>` : ""}
        </div>`
      )
      .join("");
    stage.innerHTML = `
      <div class="${animCls}">
        <span class="eyebrow">AKILLI FİLTRE · HIZLI ÖZET</span>
        <h2 class="serif-title" style="font-size:1.65rem;margin-top:4px;">${escapeHtml(slide.title || "Temiz Çözdüğün Sorular")}</h2>
        <p class="muted-sm">${escapeHtml(slide.subtitle || "Bu sorularda işlem izin ve kavrayışın sağlam — zaman kaybetmeden geçiyoruz.")}</p>
        <div class="deck-wins-grid">${items}</div>
      </div>`;
    return;
  }

  if (slide.type === "question_deep") {
    const outcomeCls = slide.outcome === "correct" ? "sage" : slide.outcome === "blank" ? "amber" : "crimson";
    const outcomeLbl = slide.outcome === "correct" ? "DOĞRU" : slide.outcome === "blank" ? "BOŞ" : "YANLIŞ";
    const rendered = renderStepSequence(slide.steps || [], DECK_REVEAL_COUNT, isStepOnly, {
      mode: "analysis",
      correctAnswer: slide.correct_answer || "",
    });
    const remaining = totalSteps - DECK_REVEAL_COUNT;
    const ghostPrompt = remaining > 0
      ? `<div class="deck-next-step-ghost">Tıkla veya → bas: Sonraki analiz adımı (${remaining} adım kaldı)</div>`
      : "";

    const imgVer = encodeURIComponent(ACTIVE_DECK.created_at || "1");
    const cropHtml = slide.crop_image
      ? `<a href="/quiz-crops/${encodeURIComponent(slide.crop_image)}?v=${imgVer}" target="_blank" title="Tam boy aç" class="deck-crop-frame" onclick="event.stopPropagation()"><img src="/quiz-crops/${encodeURIComponent(slide.crop_image)}?v=${imgVer}" alt="Soru ${slide.question_no}" /></a>`
      : `<div class="empty-state">Soru metni: ${escapeHtml(slide.stem_preview || "")}</div>`;

    stage.innerHTML = `
      <div class="${animCls} deck-q-split">
        <div class="deck-handwriting-card">
          <div class="card-row-between">
            <div class="tag-row">
              <span class="tag gold mono">Soru ${slide.question_no}</span>
              <span class="tag ${outcomeCls}">${outcomeLbl}</span>
              ${slide.confidence_tag ? `<span class="tag amber">${escapeHtml(slide.confidence_tag)}</span>` : ""}
            </div>
            <span class="muted-xs">${escapeHtml(slide.question_type || "")}</span>
          </div>
          <strong style="font-size:0.9rem;">${escapeHtml(slide.kazanim || "")}</strong>
          ${cropHtml}
          <div class="deck-ans-strip">
            <span>Senin Cevabın: <strong class="mono ${outcomeCls === "sage" ? "sage-txt" : "crimson-txt"}">${escapeHtml(slide.user_answer || "BOŞ")}</strong></span>
            <span>Doğru Cevap: <strong class="mono sage-txt">${escapeHtml(slide.correct_answer || "")}</strong></span>
          </div>
        </div>
        <div class="deck-steps-col" id="deck-steps-col">
          ${rendered.html}
          ${ghostPrompt}
        </div>
      </div>`;
    if (isStepOnly) scrollDeckToNewestStep();
    return;
  }

  if (slide.type === "mastery_closing") {
    const gapRows = (slide.gaps || [])
      .map((g) => {
        const closed = g.after >= 90 || g.status === "mastered";
        return `
          <div class="deck-mastery-row ${closed ? "closed" : ""}">
            <div class="card-row-between">
              <strong>${escapeHtml(g.kazanim)}</strong>
              <span class="tag ${closed ? "sage" : "amber"} mono">%${g.before} → %${g.after} ${closed ? "KAPATILDI ✓" : "PEKİŞTİRİLİYOR"}</span>
            </div>
            <div class="mastery-track"><div class="mastery-fill" style="width:${g.after}%;background:${closed ? "#4c9f70" : "#d4a64a"};"></div></div>
            ${g.note ? `<small class="muted-xs">${escapeHtml(g.note)}</small>` : ""}
          </div>`;
      })
      .join("");
    const hasOpen = (slide.gaps || []).some((g) => g.after < 90 && g.status !== "mastered");
    stage.innerHTML = `
      <div class="${animCls} deck-closing">
        <span class="eyebrow">USTALIK KARNESİ · KAPANIŞ</span>
        <h2 class="serif-title" style="font-size:1.8rem;">${escapeHtml(slide.title || "Kazanım Kapanış Raporu")}</h2>
        ${slide.summary ? `<p class="muted-sm">${escapeHtml(slide.summary)}</p>` : ""}
        ${gapRows}
        ${slide.reward_line ? `<div class="combat-log">${escapeHtml(slide.reward_line)}</div>` : ""}
        <div class="btn-row" style="justify-content:center;margin-top:10px;">
          ${hasOpen ? `<button type="button" class="btn-gold study-btn" id="btn-deck-round2">📲 Kalan Eksiklerden 2. Tur PDF İste</button>` : ""}
          <button type="button" class="${hasOpen ? "btn-subtle" : "btn-gold"} study-btn" id="btn-deck-done">Sunumu Kapat</button>
        </div>
      </div>`;
    document.getElementById("btn-deck-done")?.addEventListener("click", (e) => { e.stopPropagation(); closeQuizDeck(); });
    document.getElementById("btn-deck-round2")?.addEventListener("click", async (e) => {
      e.stopPropagation();
      const res = await apiPost("/api/deck/second-round", {
        quiz_id: ACTIVE_DECK.quiz_id || null,
        topic_id: ACTIVE_DECK.topic_id || null,
      });
      if (res.ok) toast(res.message || "Telafi quiz talebi kaydedildi!", "emerald");
    });
    return;
  }

  // ---- GUIDED LESSON SLIDE 1: LESSON INTRO ----
  if (slide.type === "lesson_intro") {
    const concepts = (slide.key_concepts || [])
      .map(
        (c, idx) => `
        <div class="lesson-concept-card" style="animation-delay:${idx * 0.08}s">
          <span class="eyebrow">ALTIN FİKİR #${idx + 1}</span>
          <strong>${escapeHtml(c.title || "")}</strong>
          <p>${escapeHtml(c.body || "")}</p>
        </div>`
      )
      .join("");
    const pills = (slide.stats || [])
      .map((p) => `<div class="deck-stat-pill"><span class="${escapeHtml(p.tone || "")}">${escapeHtml(p.label)}</span>: <strong class="mono">${escapeHtml(p.value)}</strong></div>`)
      .join("");

    stage.innerHTML = `
      <div class="${animCls} lesson-intro-wrap">
        <span class="eyebrow">${escapeHtml(slide.eyebrow || `🎓 ÖĞRETMENLE ÇÖZ · ${ACTIVE_DECK.book_name || ""}`)}</span>
        <h1 class="serif-title">${escapeHtml(slide.title || ACTIVE_DECK.title)}</h1>
        ${slide.teacher_note ? `<div class="lesson-teacher-note">🎓 ${escapeHtml(slide.teacher_note)}</div>` : ""}
        ${pills ? `<div class="deck-cover-stats">${pills}</div>` : ""}
        ${concepts ? `<div class="lesson-concepts-grid">${concepts}</div>` : ""}
        <button type="button" class="btn-teacher study-btn" id="btn-lesson-start">🎓 İlk Soruyla Başlayalım →</button>
      </div>`;
    document.getElementById("btn-lesson-start")?.addEventListener("click", (e) => {
      e.stopPropagation();
      deckAdvance();
    });
    return;
  }

  // ---- GUIDED LESSON SLIDE 2..N: INTERACTIVE TEACHER WALKTHROUGH PER QUESTION ----
  if (slide.type === "guided_question") {
    const qKey = `q_${slide.question_no}_${DECK_SLIDE_IDX}`;
    const picked = DECK_GUESSES[qKey] || null;
    const correctLetter = String(slide.correct_answer || "").trim().charAt(0).toUpperCase();

    const rendered = renderStepSequence(slide.steps || [], DECK_REVEAL_COUNT, isStepOnly, {
      mode: "guided",
      correctAnswer: slide.correct_answer || "",
    });

    const remaining = totalSteps - DECK_REVEAL_COUNT;
    const ghostPrompt = remaining > 0
      ? `<div class="deck-next-step-ghost">Tıkla veya → bas: Sonraki işlem / adım (${remaining} adım kaldı)</div>`
      : `<div class="deck-next-step-ghost" style="border-color:rgba(76,159,112,0.45);color:#9be0b7;">Bu soru tamamdır ✓ — Sıradaki soruya geçmek için tıkla veya → bas</div>`;

    const imgVer = encodeURIComponent(ACTIVE_DECK.created_at || "1");
    const cropHtml = slide.crop_image
      ? `<a href="/quiz-crops/${encodeURIComponent(slide.crop_image)}?v=${imgVer}" target="_blank" title="Tam boy aç" class="deck-crop-frame" onclick="event.stopPropagation()"><img src="/quiz-crops/${encodeURIComponent(slide.crop_image)}?v=${imgVer}" alt="Soru ${slide.question_no}" /></a>`
      : `<div class="empty-state">${escapeHtml(slide.stem_preview || "Soru görseli yok")}</div>`;

    const guessBtns = ["A", "B", "C", "D", "E"]
      .map((ltr) => {
        let cls = "";
        if (picked === ltr) {
          cls = ltr === correctLetter ? "picked-right" : "picked-nudge";
        }
        return `<button type="button" class="guess-opt-btn ${cls}" data-ltr="${ltr}">${ltr}</button>`;
      })
      .join("");

    let guessFb = "";
    if (picked) {
      if (picked === correctLetter) {
        guessFb = `<div class="guided-guess-fb right">🎯 Süper sezgi! <strong>${picked}</strong> doğru — sağdaki işlem adımlarıyla mantığını da kilitleyelim.</div>`;
      } else {
        guessFb = `<div class="guided-guess-fb nudge">💡 <strong>${picked}</strong> iyi deneme ama küçük bir ayrıntı var — sağdaki görsel adımlara tıkla, hemen netleşecek!</div>`;
      }
    }

    const answerUnlocked = rendered.answerUnlocked;

    stage.innerHTML = `
      <div class="${animCls} deck-q-split">
        <div class="deck-handwriting-card">
          <div class="card-row-between">
            <div class="tag-row">
              <span class="tag sage mono">Soru ${slide.question_no}</span>
              ${slide.difficulty_tag ? `<span class="tag">${escapeHtml(slide.difficulty_tag)}</span>` : ""}
              ${answerUnlocked && slide.correct_answer ? `<span class="tag gold mono">Cevap: ${escapeHtml(correctLetter)} ✓</span>` : `<span class="tag">Öğretmenle Çöz</span>`}
            </div>
            <span class="muted-xs">${escapeHtml(slide.page_label || "")}</span>
          </div>
          <strong style="font-size:0.9rem;">${escapeHtml(slide.kazanim || "")}</strong>
          ${cropHtml}
          <div class="guided-guess-bar" onclick="event.stopPropagation()">
            <div class="guided-guess-top">
              <span>İstersen önce tahmin et (isteğe bağlı)</span>
              <span class="muted-xs">Baskı yok, pas geçebilirsin</span>
            </div>
            <div class="guided-guess-opts">${guessBtns}</div>
            ${guessFb}
          </div>
        </div>
        <div class="deck-steps-col" id="deck-steps-col">
          ${rendered.html}
          ${ghostPrompt}
        </div>
      </div>`;

    stage.querySelectorAll(".guess-opt-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const ltr = btn.dataset.ltr;
        DECK_GUESSES[qKey] = ltr;
        playChime(ltr === correctLetter ? "level" : "xp");
        renderDeckSlide(true);
      });
    });
    if (isStepOnly) scrollDeckToNewestStep();
    return;
  }

  // ---- GUIDED LESSON FINAL SLIDE: LESSON OUTRO & READY TO SOLVE ----
  if (slide.type === "lesson_outro") {
    const tRows = (slide.takeaways || [])
      .map(
        (t, idx) => `
        <div class="lesson-takeaway-row">
          <span class="lesson-takeaway-num mono">#${idx + 1}</span>
          <span>${escapeHtml(t)}</span>
        </div>`
      )
      .join("");
    stage.innerHTML = `
      <div class="${animCls} deck-closing">
        <span class="eyebrow">🎓 ÖĞRETMENLE ÇÖZ TAMAMLANDI · CEP ÖZETİ</span>
        <h2 class="serif-title" style="font-size:1.85rem;">${escapeHtml(slide.title || "Konuyu Birlikte Çözdük!")}</h2>
        ${slide.summary ? `<p class="muted-sm">${escapeHtml(slide.summary)}</p>` : ""}
        ${tRows}
        ${slide.next_action_note ? `<div class="combat-log">${escapeHtml(slide.next_action_note)}</div>` : ""}
        <div class="btn-row" style="justify-content:center;margin-top:10px;">
          <button type="button" class="btn-gold study-btn" id="btn-lesson-go-solve">⚔️ Şimdi Bu Testi Kronometreyle Çöz</button>
          <button type="button" class="btn-subtle study-btn" id="btn-lesson-done">Dersi Kapat</button>
        </div>
      </div>`;
    document.getElementById("btn-lesson-done")?.addEventListener("click", (e) => {
      e.stopPropagation();
      closeQuizDeck();
    });
    document.getElementById("btn-lesson-go-solve")?.addEventListener("click", (e) => {
      e.stopPropagation();
      const dk = ACTIVE_DECK;
      closeQuizDeck();
      if (!dk) return;
      const found = findTopicById(dk.topic_id);
      const tTitle = dk.test_name ? `${dk.topic_name || ""} — ${dk.test_name}` : dk.title;
      if (found) {
        engageTopicBoss(found.subject, found.topic, tTitle, null, true, dk.page_range || null);
      } else {
        flowState.subject = dk.subject || "AYT Kimya";
        flowState.source = dk.book_name || "";
        flowState.topic = tTitle;
        flowState.topicId = dk.topic_id || null;
        flowState.pageRange = dk.page_range || null;
        saveFlowState();
        syncFlowInputsFromState();
        startFlowAndEnterStudyingState();
      }
    });
  }
}

function openQuizModal(quizId) {
  const quizzes = STATE?.mastery?.quizzes || [];
  const quiz = quizzes.find((q) => q.id === quizId);
  if (!quiz) return;
  ACTIVE_QUIZ_ID = quizId;
  ACTIVE_QUIZ_ANSWERS = {};
  (quiz.questions || []).forEach((q) => {
    if (q.user_choice) ACTIVE_QUIZ_ANSWERS[q.id] = q.user_choice;
  });

  document.getElementById("quiz-modal-meta").textContent = `${quiz.subject} · ${quiz.topic_name}`;
  document.getElementById("quiz-modal-title").textContent = quiz.title;
  document.getElementById("quiz-modal-sub").textContent = quiz.description || "";
  renderQuizModalBody(quiz);
  document.getElementById("quiz-modal").classList.remove("hidden");
}

function renderQuizModalBody(quiz) {
  const isCompleted = quiz.status === "completed";
  const banner = document.getElementById("quiz-result-banner");
  const submitBtn = document.getElementById("btn-submit-quiz");

  if (isCompleted) {
    banner.classList.remove("hidden");
    banner.textContent = `Sonuç: ${quiz.score_correct} / ${quiz.score_total} Doğru · Kazanım ustalık skorları güncellendi.`;
    submitBtn.classList.add("hidden");
  } else {
    banner.classList.add("hidden");
    submitBtn.classList.remove("hidden");
  }

  const wrap = document.getElementById("quiz-questions-wrap");
  wrap.innerHTML = (quiz.questions || [])
    .map((q, idx) => {
      const cardCls = isCompleted ? (q.is_correct ? "correct" : "wrong") : "";
      const optsHtml = Object.entries(q.options || {})
        .map(([k, val]) => {
          const picked = (isCompleted ? q.user_choice : ACTIVE_QUIZ_ANSWERS[q.id]) === k;
          let cls = "";
          if (isCompleted) {
            if (k === q.correct) cls = "is-correct";
            else if (picked && k !== q.correct) cls = "is-wrong";
          } else if (picked) {
            cls = "selected";
          }
          return `
            <button type="button" class="quiz-opt-btn ${cls}" data-qid="${q.id}" data-opt="${k}" ${isCompleted ? "disabled" : ""}>
              <span class="quiz-opt-key">${k})</span>
              <span>${escapeHtml(val)}</span>
            </button>`;
        })
        .join("");

      return `
        <div class="quiz-q-card ${cardCls}">
          <div class="card-row-between">
            <span class="tag gold mono">Soru ${idx + 1}</span>
            <span class="tag">${escapeHtml(q.question_type || "")}</span>
          </div>
          <div class="quiz-stem">${escapeHtml(q.stem)}</div>
          <div class="quiz-opts">${optsHtml}</div>
          ${isCompleted && q.explanation ? `<div class="quiz-exp"><strong>Çözüm (${q.correct}):</strong> ${escapeHtml(q.explanation)}</div>` : ""}
        </div>`;
    })
    .join("");

  if (!isCompleted) {
    wrap.querySelectorAll(".quiz-opt-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        ACTIVE_QUIZ_ANSWERS[btn.dataset.qid] = btn.dataset.opt;
        renderQuizModalBody(quiz);
      });
    });
  }
}

async function submitActiveQuiz() {
  if (!ACTIVE_QUIZ_ID) return;
  const quiz = (STATE?.mastery?.quizzes || []).find((q) => q.id === ACTIVE_QUIZ_ID);
  if (!quiz) return;
  const answered = Object.keys(ACTIVE_QUIZ_ANSWERS).length;
  if (answered < (quiz.questions || []).length) {
    toast("Lütfen tüm soruları işaretle.", "amber");
    return;
  }
  const res = await apiPost("/api/mastery/quiz/submit", {
    quiz_id: ACTIVE_QUIZ_ID,
    answers: ACTIVE_QUIZ_ANSWERS,
  });
  if (res.ok) {
    announceReward(res.reward);
    if (res.closed_gaps && res.closed_gaps.length) {
      toast(`Kazanım kapatıldı (Mastered): ${res.closed_gaps[0]}`, "emerald");
    }
    renderQuizModalBody(res.quiz);
  }
}

function fmtDurationShort(mins) {
  const m = Math.round(mins || 0);
  return m >= 60 ? `${Math.floor(m / 60)} sa ${m % 60} dk` : `${m} dk`;
}

function renderAnalytics() {
  const a = STATE.analytics;
  const stats = STATE.profile.gamification.stats;
  const fm = a.focus_metrics || { today_minutes: 0, week_minutes: 0, total_minutes: 0, avg_session_minutes: 0, peak_hour: null, daily_14d: [], by_subject: [] };

  document.getElementById("an-today-focus").textContent = fmtDurationShort(fm.today_minutes);
  document.getElementById("an-week-focus").textContent = `Son 7 gün: ${fmtDurationShort(fm.week_minutes)}`;
  document.getElementById("an-total-focus").textContent = fmtDurationShort(fm.total_minutes);
  document.getElementById("an-total-sessions").textContent = `${stats.total_sessions} oturum · Ort. ${fm.avg_session_minutes} dk`;

  document.getElementById("an-tyt-net").textContent = a.latest_tyt_net;
  document.getElementById("an-tyt-gap").textContent = a.tyt_gap > 0 ? `Hedefe -${a.tyt_gap} net` : "TYT hedefi aşıldı";
  document.getElementById("an-ayt-net").textContent = a.latest_ayt_net;
  document.getElementById("an-ayt-gap").textContent = a.ayt_gap > 0 ? `Hedefe -${a.ayt_gap} net` : "AYT hedefi aşıldı";

  const fc = a.feeling_counts || { flow: 0, grind: 0, fog: 0 };
  document.getElementById("an-feelings").textContent = `Aktı ${fc.flow} · Kritik ${fc.grind} · Tekrar ${fc.fog}`;
  document.getElementById("an-peak-hour").textContent =
    fm.peak_hour !== null
      ? `En verimli odak saatin: ${String(fm.peak_hour).padStart(2, "0")}:00 – ${String((fm.peak_hour + 1) % 24).padStart(2, "0")}:00 · En uzun oturum: ${fm.longest_session_minutes} dk`
      : "Kronometre oturumları kaydedildikçe günlük süre grafiğin ve altın saatin burada oluşur.";

  renderFocusBarChart(fm.daily_14d || []);
  renderSubjectFocusBars(fm.by_subject || []);
  renderExamSvgChart();

  const allExams = [
    ...STATE.exams.tyt.map((e) => ({ ...e, kind: "TYT" })),
    ...STATE.exams.ayt.map((e) => ({ ...e, kind: "AYT" })),
  ].sort((x, y) => y.date.localeCompare(x.date));

  document.getElementById("exam-history-list").innerHTML = allExams.length
    ? allExams.slice(0, 8).map((e) => `
        <div class="hist-row">
          <div><strong>[${e.kind}] ${escapeHtml(e.name)}</strong><small>${e.date}${e.note ? " · " + escapeHtml(e.note) : ""}</small></div>
          <span class="tag gold mono">${e.total_net} Net</span>
        </div>`).join("")
    : `<div class="empty-state">Henüz deneme kaydı yok.</div>`;

  const sessions = [...STATE.sessions.sessions].reverse();
  document.getElementById("session-history-list").innerHTML = sessions.length
    ? sessions.slice(0, 12).map((s) => {
        const timeRange = s.started_at && s.ended_at ? `${s.started_at.slice(11, 16)}–${s.ended_at.slice(11, 16)}` : "";
        return `
        <div class="hist-row">
          <div>
            <strong>${escapeHtml(s.subject)} — ${escapeHtml(stripAcademicEmoji(s.topic))}</strong>
            <small>${s.date} ${timeRange} · ${s.minutes} dk · ${FEELING_LABELS[s.feeling] || ""}</small>
          </div>
          <span class="tag sage mono">+${s.xp_earned} XP</span>
        </div>`;
      }).join("")
    : `<div class="empty-state">Henüz kronometre oturumu kaydedilmedi.</div>`;
}

function renderFocusBarChart(days) {
  const wrap = document.getElementById("focus-chart-wrap");
  if (!wrap) return;
  const W = 540, H = 175, padL = 32, padR = 12, padT = 22, padB = 26;
  const maxM = Math.max(60, ...days.map((d) => d.minutes || 0));
  const barW = (W - padL - padR) / Math.max(1, days.length);
  const plotH = H - padT - padB;

  const bars = days.map((d, i) => {
    const h = Math.max(d.minutes > 0 ? 4 : 2, (d.minutes / maxM) * plotH);
    const x = padL + i * barW + 4;
    const y = padT + (plotH - h);
    const w = Math.max(8, barW - 8);
    const fill = d.minutes > 0 ? "#d4a64a" : "rgba(255,255,255,0.06)";
    return `
      <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="${fill}">
        <title>${d.date}: ${d.minutes} dk (${d.sessions} oturum)</title>
      </rect>
      ${d.minutes > 0 ? `<text x="${(x + w / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" fill="#ece8e1" font-size="9">${d.minutes}</text>` : ""}
      <text x="${(x + w / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#6c6963" font-size="9">${d.date.slice(8, 10)}</text>
    `;
  }).join("");

  wrap.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="175">
      <line x1="${padL}" y1="${padT + plotH}" x2="${W - padR}" y2="${padT + plotH}" stroke="rgba(255,255,255,0.08)" />
      <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" fill="#6c6963" font-size="9">${maxM}d</text>
      <text x="${padL - 6}" y="${padT + plotH}" text-anchor="end" fill="#6c6963" font-size="9">0</text>
      ${bars}
    </svg>`;
}

function renderSubjectFocusBars(list) {
  const wrap = document.getElementById("subject-focus-bars");
  if (!wrap) return;
  if (!list.length) {
    wrap.innerHTML = `<div class="empty-state">İlk kronometre oturumundan sonra ders bazlı süre dağılımın burada görünecek.</div>`;
    return;
  }
  wrap.innerHTML = list.map((s) => `
    <div class="sf-row">
      <div class="sf-head">
        <strong>${escapeHtml(s.subject)}</strong>
        <span class="mono muted-xs">${fmtDurationShort(s.minutes)} (%${s.pct}) · ${s.sessions} oturum</span>
      </div>
      <div class="sf-track"><div class="sf-fill" style="width:${s.pct}%"></div></div>
    </div>`).join("");
}

function renderExamSvgChart() {
  const wrap = document.getElementById("exam-chart-wrap");
  const tytPoints = STATE.exams.tyt.length ? STATE.exams.tyt.map((e) => e.total_net) : [STATE.profile.student.baseline_tyt_est];
  const aytPoints = STATE.exams.ayt.length ? STATE.exams.ayt.map((e) => e.total_net) : [STATE.profile.student.baseline_ayt_est];

  const W = 540, H = 195, padL = 42, padR = 54, padT = 22, padB = 26, maxY = 120;
  const yOf = (v) => padT + ((maxY - v) / maxY) * (H - padT - padB);
  const maxLen = Math.max(tytPoints.length, aytPoints.length, 2);
  const xOf = (i, len) => (len <= 1 ? padL + 44 : padL + 8 + (i / (maxLen - 1)) * (W - padL - padR - 16));
  const pathOf = (pts) => pts.map((v, i) => `${i === 0 ? "M" : "L"}${xOf(i, pts.length).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");

  wrap.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="195">
      ${[0, 30, 60, 90, 120].map((t) => `
        <line x1="${padL}" y1="${yOf(t)}" x2="${W - padR}" y2="${yOf(t)}" stroke="var(--line-subtle)"/>
        <text x="${padL - 8}" y="${yOf(t) + 3}" text-anchor="end" fill="var(--muted)" font-size="10">${t}</text>`).join("")}
      <line x1="${padL}" y1="${yOf(95)}" x2="${W - padR}" y2="${yOf(95)}" stroke="var(--sage)" stroke-dasharray="4 4" stroke-opacity="0.65"/>
      <text x="${W - padR + 6}" y="${yOf(95) + 3}" text-anchor="start" fill="var(--sage)" font-size="9" font-weight="600">TYT 95</text>
      <line x1="${padL}" y1="${yOf(68)}" x2="${W - padR}" y2="${yOf(68)}" stroke="var(--crimson)" stroke-dasharray="4 4" stroke-opacity="0.65"/>
      <text x="${W - padR + 6}" y="${yOf(68) + 3}" text-anchor="start" fill="var(--crimson)" font-size="9" font-weight="600">AYT 68</text>
      ${tytPoints.length > 1 ? `<path d="${pathOf(tytPoints)}" fill="none" stroke="var(--gold)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>` : ""}
      ${aytPoints.length > 1 ? `<path d="${pathOf(aytPoints)}" fill="none" stroke="var(--crimson)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>` : ""}
      ${tytPoints.map((v, i) => `<circle cx="${xOf(i, tytPoints.length)}" cy="${yOf(v)}" r="4" fill="var(--gold)"/><text x="${xOf(i, tytPoints.length)}" y="${yOf(v) - 9}" text-anchor="middle" fill="var(--text)" font-size="10" font-weight="600">${v}</text>`).join("")}
      ${aytPoints.map((v, i) => `<circle cx="${xOf(i, aytPoints.length)}" cy="${yOf(v)}" r="4" fill="var(--crimson)"/><text x="${xOf(i, aytPoints.length)}" y="${yOf(v) + 15}" text-anchor="middle" fill="var(--text)" font-size="10" font-weight="600">${v}</text>`).join("")}
    </svg>`;
}

function renderShopAndBadges() {
  const eco = STATE.economy;
  document.getElementById("shop-balance").textContent = `${eco.balance} NC`;

  const sGrid = document.getElementById("shop-grid");
  sGrid.innerHTML = eco.shop_items.map((item) => {
    const can = eco.balance >= item.cost;
    return `
      <div class="shop-item">
        <div>
          <div class="shop-item-head">
            <span class="shop-icon">${item.icon}</span>
            <div><strong>${escapeHtml(item.name)}</strong><small class="muted-xs">${item.timer_minutes ? `${item.timer_minutes} dk geri sayım` : "Kalıcı kalkan"}</small></div>
          </div>
          <p>${escapeHtml(item.description || "")}</p>
        </div>
        <div class="shop-foot">
          <span class="mono gold-txt" style="font-weight:700;">${item.cost} NC</span>
          <button class="${can ? "btn-gold" : "btn-subtle"} btn-buy" data-id="${item.id}" ${can ? "" : "disabled"}>${can ? "Satın Al" : "Yetersiz"}</button>
        </div>
      </div>`;
  }).join("");

  sGrid.querySelectorAll(".btn-buy").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await apiPost("/api/shop/buy", { item_id: btn.dataset.id });
      if (!res.ok) return toast(res.error || "Satın alınamadı", "rose");
      playChime("level");
      toast(`Ödül açıldı: ${res.purchase.name}`, "gold");
      if (res.purchase.timer_minutes > 0) startBreakTimer(res.purchase.name, res.purchase.timer_minutes);
    });
  });

  const hist = [...eco.purchase_history].reverse();
  document.getElementById("purchase-history").innerHTML = hist.length
    ? hist.slice(0, 8).map((p) => `<div class="hist-row"><div><strong>${escapeHtml(p.name)}</strong><small>${p.timestamp.replace("T", " ")}</small></div><span class="tag gold mono">-${p.cost} NC</span></div>`).join("")
    : `<div class="empty-state">Henüz ödül satın alınmadı.</div>`;

  document.getElementById("badges-grid").innerHTML = STATE.profile.gamification.badges
    .map((b) => `<div class="badge-card ${b.unlocked ? "unlocked" : ""}"><span>${b.icon}</span><strong>${escapeHtml(b.name)}</strong><small>${escapeHtml(b.description)}</small></div>`)
    .join("");
}

// ---------------- FULLSCREEN STUDYING STATE & STOPWATCH ----------------
function syncFlowInputsFromState() {
  const subjEl = document.getElementById("flow-subject");
  if (!subjEl) return;
  if ([...subjEl.options].some((o) => o.value === flowState.subject)) subjEl.value = flowState.subject;
  document.getElementById("flow-source").value = flowState.source || "";
  document.getElementById("flow-topic").value = flowState.topic || "";
}

function renderStudyingOverlayBoss() {
  const pair = findActiveBossTopic();
  if (!pair) return;
  const { subject, topic } = pair;
  const boss = topic.boss || { name: topic.name, tier: "Konu", emblem: "monolith", hp_max: 100, hp_current: 100 - topic.progress, reward_xp: 200, reward_gold: 100 };
  const pctDone = Math.max(0, Math.min(100, Math.round(100 - ((boss.hp_current / Math.max(1, boss.hp_max)) * 100))));

  document.getElementById("study-realm-label").textContent = academicRealmLabel(subject).toUpperCase();
  document.getElementById("study-boss-name").textContent = topic.name;
  document.getElementById("study-boss-tier").textContent = boss.defeated ? "Tamamlandı" : `%${pctDone}`;
  const pageHint = flowState.pageRange || topic.page_range;
  document.getElementById("study-topic-label").textContent = `${flowState.subject} · ${stripAcademicEmoji(flowState.topic)}${pageHint ? ` · ${pageHint}` : ""}`;
  document.getElementById("study-boss-bounty").textContent = "Konu ilerlemesi";

  document.getElementById("study-hp-text").textContent = `%${pctDone}`;
  document.getElementById("study-hp-fill").style.width = `${pctDone}%`;
  document.getElementById("study-hp-ghost").style.width = `${pctDone}%`;

  const wrap = document.getElementById("study-sprite-wrap");
  if (wrap.dataset.emblem !== `${boss.emblem}_${boss.defeated}`) {
    wrap.innerHTML = bossSvgMarkup(boss.emblem, boss.defeated);
    wrap.dataset.emblem = `${boss.emblem}_${boss.defeated}`;
  }

  const qTag = document.getElementById("study-quarantine-tag");
  qTag.classList.toggle("hidden", !STATE?.profile?.gamification?.phone_lock_active);

  const vBtn = document.getElementById("btn-study-open-video");
  if (vBtn) {
    let vUrl = flowState.videoUrl || null;
    let vLbl = flowState.videoLabel || "Ders Videosu";
    if (!vUrl && (flowState.topicId === "tm_geometri_vdk" || (flowState.subject || "").includes("Geometri"))) {
      const mv = resolveGeoVideosForRange(flowState.pageRange);
      if (mv[0]) {
        vUrl = mv[0].url;
        vLbl = `${mv[0].short_title} (${mv[0].page_range_label})`;
      }
    }
    if (vUrl) {
      vBtn.classList.remove("hidden");
      vBtn.textContent = `📺 ${vLbl}`;
      vBtn.dataset.vurl = vUrl;
      vBtn.dataset.vlabel = vLbl;
    } else {
      vBtn.classList.add("hidden");
    }
  }
}

function openStudyingState() {
  STUDY_OVERLAY_OPEN = true;
  renderStudyingOverlayBoss();
  document.getElementById("study-finish-panel").classList.add("hidden");
  document.getElementById("study-result-panel").classList.add("hidden");
  document.getElementById("study-clock-area").classList.remove("hidden");
  document.getElementById("study-overlay").classList.remove("hidden");
  document.getElementById("study-mini-bar").classList.add("hidden");
  renderFlowStopwatchUI();
}

function minimizeStudyingState() {
  STUDY_OVERLAY_OPEN = false;
  document.getElementById("study-overlay").classList.add("hidden");
  renderFlowStopwatchUI();
}

function startFlowAndEnterStudyingState() {
  flowState.subject = document.getElementById("flow-subject").value;
  flowState.source = document.getElementById("flow-source").value.trim();
  flowState.topic = document.getElementById("flow-topic").value.trim() || flowState.subject;

  if (!flowState.running) {
    if (!flowState.sessionStartIso) {
      flowState.sessionStartIso = new Date().toISOString().slice(0, 19);
    }
    if (flowState.pausedAtMs) {
      flowState.pausedTotalSec += Math.max(0, Math.floor((Date.now() - flowState.pausedAtMs) / 1000));
      flowState.pausedAtMs = null;
    }
    flowState.running = true;
    flowState.startedAtMs = Date.now();
    ensureFlowTick();
    saveFlowState();
  }
  openStudyingState();
}

function renderFlowStopwatchUI() {
  const sec = getFlowElapsedSeconds();
  const formatted = fmtStopwatch(sec);

  // Command Center card clock
  const clockEl = document.getElementById("flow-clock");
  if (clockEl) {
    clockEl.textContent = formatted;
    document.getElementById("flow-clock-box").classList.toggle("running", flowState.running);
    const pill = document.getElementById("flow-status-pill");
    const toggleBtn = document.getElementById("btn-flow-toggle");
    const finishBtn = document.getElementById("btn-flow-finish");
    if (flowState.running) {
      pill.textContent = "Çalışmada";
      pill.className = "tag sage";
      toggleBtn.textContent = "Odak Ekranına Dön";
    } else if (sec > 0) {
      pill.textContent = "Duraklatıldı";
      pill.className = "tag amber";
      toggleBtn.textContent = "Devam Et";
    } else {
      pill.textContent = "Hazır";
      pill.className = "tag";
      toggleBtn.textContent = "Başlat";
    }
    finishBtn.disabled = sec < 10;

    const milestoneEl = document.getElementById("flow-milestone");
    if (milestoneEl) {
      milestoneEl.textContent =
        !flowState.running && sec > 0
          ? "Diskte saklanıyor"
          : "Serbest tempo";
    }

    const linkBar = document.getElementById("flow-linked-bar");
    if (flowState.missionId && flowState.missionTitle) {
      linkBar.classList.remove("hidden");
      document.getElementById("flow-linked-label").textContent = `Bağlı görev: ${flowState.missionTitle}`;
    } else {
      linkBar.classList.add("hidden");
    }
    renderPausedParkList();
  }

  // Fullscreen Studying State clock
  const sClock = document.getElementById("study-clock");
  if (sClock) {
    sClock.textContent = formatted;
    sClock.classList.toggle("running", flowState.running);
    const pBtn = document.getElementById("btn-study-pause");
    const fBtn = document.getElementById("btn-study-finish");
    const sDot = document.getElementById("study-live-dot");
    const sLbl = document.getElementById("study-state-label");
    const sHint = document.getElementById("study-hint");

    if (flowState.running) {
      pBtn.textContent = "⏸ Duraklat";
      sDot.className = "dot sage";
      sLbl.textContent = "STUDYING STATE";
    } else {
      pBtn.textContent = "▶ Devam Et";
      sDot.className = "dot amber";
      sLbl.textContent = "DURAKLATILDI";
    }
    fBtn.disabled = sec < 5;

    if (sec >= 3900) {
      sHint.textContent = "Uzun odak — testi bitirdiğinde Akıllı Frenle yarının enerjisini koru.";
    } else if (sec >= 180) {
      sHint.textContent = "3. dakika geçildi · Duvar Kırma (+25 XP) kilitlendi · Derin akıştasın.";
      if (flowState.running && !flowSparkNotified) {
        flowSparkNotified = true;
        playChime("xp");
      }
    } else {
      sHint.textContent = "Süre baskısı yok — kendi hızında çöz, bitince Boss'a vur.";
    }
  }

  // Minimized top bar when running outside overlay
  const miniBar = document.getElementById("study-mini-bar");
  if (miniBar) {
    const showMini = !STUDY_OVERLAY_OPEN && (flowState.running || sec > 0);
    miniBar.classList.toggle("hidden", !showMini);
    if (showMini) {
      const pair = findActiveBossTopic();
      const bname = pair?.topic?.name || stripAcademicEmoji(flowState.topic);
      document.getElementById("mini-study-label").textContent = flowState.running
        ? `Odak devam ediyor · ${bname}`
        : `Duraklatıldı · ${bname}`;
      document.getElementById("mini-study-clock").textContent = formatted;
    }
  }
}

function toggleStudyPause() {
  if (flowState.running) {
    flowState.accumulatedSec = getFlowElapsedSeconds();
    flowState.running = false;
    flowState.startedAtMs = null;
    flowState.pausedAtMs = Date.now();
    if (flowInterval) { clearInterval(flowInterval); flowInterval = null; }
  } else {
    if (flowState.pausedAtMs) {
      flowState.pausedTotalSec += Math.max(0, Math.floor((Date.now() - flowState.pausedAtMs) / 1000));
      flowState.pausedAtMs = null;
    }
    flowState.running = true;
    flowState.startedAtMs = Date.now();
    ensureFlowTick();
  }
  saveFlowState();
  renderFlowStopwatchUI();
}

function toggleFlowStopwatch() {
  if (flowState.running) {
    openStudyingState();
    return;
  }
  startFlowAndEnterStudyingState();
}

function ensureFlowTick() {
  if (flowInterval) clearInterval(flowInterval);
  if (flowState.running) {
    flowInterval = setInterval(() => {
      renderFlowStopwatchUI();
      // Silent 5-second disk heartbeat so sudden PC shutdown never loses more than a few seconds!
      const now = Date.now();
      if (now - LAST_DISK_HB_MS >= 5000) {
        LAST_DISK_HB_MS = now;
        try { localStorage.setItem(FLOW_STORAGE_KEY, JSON.stringify(flowState)); } catch (_) {}
        persistSessionToDisk(false);
      }
    }, 1000);
  }
}

let STUDY_OUTCOME = "done";

function applyStudyOutcomeUI(outcome) {
  STUDY_OUTCOME = outcome === "partial" || outcome === "skip" ? outcome : "done";
  document.querySelectorAll(".outcome-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.outcome === STUDY_OUTCOME);
  });
  const feelingGrid = document.getElementById("study-feeling-grid");
  const stoppedInp = document.getElementById("study-stopped-page");
  const killWrap = document.getElementById("study-kill-wrap");
  const skipBtn = document.getElementById("btn-study-skip-confirm");
  if (feelingGrid) feelingGrid.classList.toggle("hidden", STUDY_OUTCOME === "skip");
  if (stoppedInp) stoppedInp.classList.toggle("hidden", STUDY_OUTCOME !== "partial");
  if (killWrap) killWrap.classList.toggle("hidden", STUDY_OUTCOME !== "done");
  if (skipBtn) skipBtn.classList.toggle("hidden", STUDY_OUTCOME !== "skip");
  if (STUDY_OUTCOME !== "done") {
    const kb = document.getElementById("study-kill-boss");
    if (kb) kb.checked = false;
  }
}

function openStudyFinishPanel() {
  if (flowState.running) toggleStudyPause();
  const sec = getFlowElapsedSeconds();
  document.getElementById("study-finish-dur").textContent = `${fmtStopwatch(sec)} (${Math.max(1, Math.round(sec / 60))} dk)`;
  document.getElementById("study-kill-boss").checked = false;
  document.getElementById("study-note").value = "";
  const stoppedInp = document.getElementById("study-stopped-page");
  if (stoppedInp) stoppedInp.value = "";
  applyStudyOutcomeUI("done");
  document.getElementById("study-clock-area").classList.add("hidden");
  document.getElementById("study-finish-panel").classList.remove("hidden");
}

function openFlowFinishBox() {
  openStudyingState();
  openStudyFinishPanel();
}

function playFullscreenBossHit(combat, reward, durationSec) {
  const stage = document.getElementById("study-stage");
  const wrap = document.getElementById("study-sprite-wrap");
  const slash = document.getElementById("study-slash-fx");
  const layer = document.getElementById("study-damage-layer");
  const ghost = document.getElementById("study-hp-ghost");
  const fill = document.getElementById("study-hp-fill");
  const hpTxt = document.getElementById("study-hp-text");

  if (combat) {
    const maxHp = Math.max(1, combat.hp_max || 100);
    const beforePct = Math.max(0, Math.min(100, Math.round((combat.hp_before / maxHp) * 100)));
    const afterPct = Math.max(0, Math.min(100, Math.round((combat.hp_after / maxHp) * 100)));

    if (ghost && fill) {
      ghost.style.transition = "none";
      ghost.style.width = `${beforePct}%`;
      fill.style.width = `${afterPct}%`;
      void ghost.offsetWidth;
      ghost.style.transition = "";
      requestAnimationFrame(() => { ghost.style.width = `${afterPct}%`; });
    }
    if (hpTxt) hpTxt.textContent = `${combat.hp_after} / ${maxHp} HP`;
    if (combat.defeated) {
      document.getElementById("study-boss-tier").textContent = "Tamamlandı";
      document.getElementById("study-boss-tier").className = "tier-badge slain";
      wrap.innerHTML = bossSvgMarkup(combat.boss_emblem, true);
      wrap.dataset.emblem = `${combat.boss_emblem}_true`;
    }

    stage.classList.remove("hit-flash"); void stage.offsetWidth; stage.classList.add("hit-flash");
    wrap.classList.remove("shake"); void wrap.offsetWidth; wrap.classList.add("shake");
    slash.classList.remove("hidden", "active"); void slash.offsetWidth; slash.classList.add("active");
    setTimeout(() => slash.classList.add("hidden"), 480);

    const pop = document.createElement("div");
    pop.className = `dmg-pop${combat.is_crit ? " crit" : ""}`;
    pop.textContent = combat.is_crit ? `${combat.hit_label} -${combat.damage}` : `-${combat.damage} DMG`;
    layer.appendChild(pop);
    setTimeout(() => pop.remove(), 1450);

    if (combat.defeated) {
      setTimeout(() => {
        const slain = document.createElement("div");
        slain.className = "dmg-pop slain";
        slain.textContent = `BOSS YENİLDİ!`;
        layer.appendChild(slain);
        setTimeout(() => slain.remove(), 1700);
      }, 360);
    }
    playChime(combat.is_crit || combat.defeated ? "crit" : "hit");
  }

  const mins = Math.max(1, Math.round(durationSec / 60));
  document.getElementById("study-finish-panel").classList.add("hidden");
  document.getElementById("study-result-panel").classList.remove("hidden");
  document.getElementById("study-result-title").textContent = combat?.defeated
    ? "Konu Tamamlandı"
    : "Oturum Kaydedildi";
  document.getElementById("study-result-sub").textContent =
    `${mins} dk odak kaydedildi · +${reward?.xp_gain || 0} XP · +${reward?.gold_gain || 0} NC` +
    (combat?.defeated ? ` · Tamamlama bonusu: +${combat.bounty_xp} XP & +${combat.bounty_gold} NC` : "");
}

async function submitFlowSession(feeling, fromFullscreen = false, explicitOutcome = null) {
  const outcome = fromFullscreen ? (explicitOutcome || STUDY_OUTCOME || "done") : (document.getElementById("flow-complete-mission").checked ? "done" : "partial");
  const sec = getFlowElapsedSeconds();
  if (outcome !== "skip" && sec < 5) return toast("Önce en az birkaç saniye çalışmayı başlat.", "amber");

  const note = fromFullscreen
    ? document.getElementById("study-note").value.trim()
    : document.getElementById("flow-note").value.trim();
  const stoppedPage = fromFullscreen && outcome === "partial"
    ? (document.getElementById("study-stopped-page")?.value.trim() || "")
    : "";
  const killBoss = fromFullscreen && outcome === "done" ? document.getElementById("study-kill-boss").checked : false;
  const completeMission = outcome === "done";
  const endedIso = new Date().toISOString().slice(0, 19);

  const res = await apiPost("/api/flow/log", {
    subject: flowState.subject,
    source: flowState.source,
    topic: flowState.topic || flowState.subject,
    topic_id: flowState.topicId,
    duration_seconds: Math.max(outcome === "skip" ? 5 : 10, sec),
    started_at: flowState.sessionStartIso,
    ended_at: endedIso,
    paused_seconds: flowState.pausedTotalSec || 0,
    feeling,
    note,
    mission_id: flowState.missionId,
    complete_mission: completeMission,
    mission_outcome: outcome,
    stopped_page: stoppedPage || null,
    page_range: flowState.pageRange || null,
    kill_boss: killBoss,
  });

  if (res.ok) {
    if (outcome === "skip") {
      document.getElementById("study-finish-panel").classList.add("hidden");
      document.getElementById("study-result-panel").classList.remove("hidden");
      document.getElementById("study-result-title").textContent = "Görev Atlandı";
      document.getElementById("study-result-sub").textContent = note ? `Notun Gelen Kutusuna kaydedildi: "${note}"` : "Boş snapshot alınmadı ve hasar verilmedi.";
      toast("Görev atlandı — snapshot alınmadı.", "amber");
    } else if (outcome === "partial") {
      if (fromFullscreen) {
        playFullscreenBossHit(res.combat_event, res.reward, sec);
        document.getElementById("study-result-title").textContent = stoppedPage
          ? `Kaydedildi — ${stoppedPage}'de kaldın`
          : "İlerleme Kaydedildi (Görev Açık)";
      } else {
        announceReward(res.reward, res.combat_event);
      }
      toast(stoppedPage ? `⏸ ${stoppedPage}'de bırakıldı — görev açık kaldı!` : "⏸ Süre & XP yazıldı — görev yarım olarak açık kaldı.", "gold");
    } else if (fromFullscreen) {
      playFullscreenBossHit(res.combat_event, res.reward, sec);
    } else {
      announceReward(res.reward, res.combat_event);
    }
    if (res.revisit_created) toast("2 gün sonrası için Loot tekrar kuyruğuna eklendi.", "rose");
    if (res.auto_capture_started) toast("XNotes test sayfaları otomatik yakalanıyor — Eksik & Telafi sekmesine düşecek.", "gold");

    // Reset stopwatch state cleanly
    flowState.running = false;
    flowState.startedAtMs = null;
    flowState.sessionStartIso = null;
    flowState.pausedAtMs = null;
    flowState.pausedTotalSec = 0;
    flowState.accumulatedSec = 0;
    flowSparkNotified = false;
    if (completeMission || outcome === "skip") {
      flowState.missionId = null;
      flowState.missionTitle = null;
    }
    saveFlowState();
    document.getElementById("flow-note").value = "";
    document.getElementById("flow-finish-box").classList.add("hidden");
    renderFlowStopwatchUI();
  }
}

function resetFlowStopwatch() {
  if (flowInterval) { clearInterval(flowInterval); flowInterval = null; }
  flowState.running = false;
  flowState.startedAtMs = null;
  flowState.sessionStartIso = null;
  flowState.pausedAtMs = null;
  flowState.pausedTotalSec = 0;
  flowState.accumulatedSec = 0;
  flowSparkNotified = false;
  saveFlowState(true);
  document.getElementById("flow-finish-box").classList.add("hidden");
  renderFlowStopwatchUI();
}

function startBreakTimer(title, minutes, overrideSeconds = null) {
  if (breakInterval) clearInterval(breakInterval);
  breakSeconds = overrideSeconds !== null ? Math.max(1, Math.round(overrideSeconds)) : Math.max(1, Math.round(minutes * 60));
  ACTIVE_BREAK_META = { title };
  document.getElementById("break-title").textContent = `${title} — Ödül Bloğu`;
  document.getElementById("break-clock").textContent = fmtClock(breakSeconds);
  document.getElementById("break-banner").classList.remove("hidden");
  persistSessionToDisk(false);
  breakInterval = setInterval(() => {
    breakSeconds--;
    document.getElementById("break-clock").textContent = fmtClock(Math.max(0, breakSeconds));
    if (breakSeconds > 0 && breakSeconds % 10 === 0) {
      persistSessionToDisk(false);
    }
    if (breakSeconds <= 0) {
      clearInterval(breakInterval); breakInterval = null;
      ACTIVE_BREAK_META = null;
      persistSessionToDisk(false);
      playChime("alarm");
      toast("Ödül bloğu tamamlandı — temiz dönüş!", "gold");
    }
  }, 1000);
}

function buildExamInputs() {
  const wrap = document.getElementById("exam-subject-inputs");
  wrap.innerHTML = EXAM_TEMPLATES[SELECTED_EXAM_TYPE].map((s) => `
    <div class="exam-subj-row" data-key="${s.key}">
      <strong>${s.label}</strong>
      <input type="number" class="ex-d" min="0" max="${s.max}" placeholder="D" value="0" />
      <input type="number" class="ex-y" min="0" max="${s.max}" placeholder="Y" value="0" />
      <span class="ex-net mono gold-txt" style="text-align:right;font-weight:700;">0.00</span>
    </div>`).join("");
  const recalc = () => {
    let total = 0;
    wrap.querySelectorAll(".exam-subj-row").forEach((row) => {
      const n = Number(row.querySelector(".ex-d").value || 0) - Number(row.querySelector(".ex-y").value || 0) * 0.25;
      row.querySelector(".ex-net").textContent = n.toFixed(2);
      total += n;
    });
    document.getElementById("live-exam-net").textContent = total.toFixed(2);
  };
  wrap.querySelectorAll("input").forEach((inp) => inp.addEventListener("input", recalc));
  recalc();
}

function escapeHtml(str) {
  return String(str ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// ---------------- EVENTS ----------------
function bindEvents() {
  document.querySelectorAll(".nav-tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach((x) => x.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      document.getElementById(`tab-${t.dataset.tab}`).classList.add("active");
      if (t.dataset.tab === "map") {
        requestAnimationFrame(() => centerSagaOnCurrentStone(false));
      }
    });
  });

  document.getElementById("btn-change-boss").addEventListener("click", () => {
    document.querySelector('.nav-tab[data-tab="map"]').click();
  });

  document.getElementById("btn-phone-lock").addEventListener("click", async () => {
    const res = await apiPost("/api/phone-lock", {});
    toast(res.phone_lock_active ? "Telefon karantinası açıldı (+25% XP)." : "Telefon karantinası kapatıldı.", res.phone_lock_active ? "sage" : "gold");
  });

  document.getElementById("btn-sound").addEventListener("click", (e) => {
    SOUND_ENABLED = !SOUND_ENABLED;
    if (window.uiIcon) {
      e.currentTarget.innerHTML = uiIcon(SOUND_ENABLED ? "volume" : "volumeOff", 16);
    }
  });

  // Theme toggle (Soft Warm Slate Dark <-> Warm Paper Light)
  applyTheme(document.documentElement.getAttribute("data-theme") || "dark");
  document.getElementById("btn-theme-toggle")?.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  // Auto-Analysis Activity Drawer
  const openAutoDrawer = () => document.getElementById("auto-drawer")?.classList.remove("hidden");
  const closeAutoDrawer = () => document.getElementById("auto-drawer")?.classList.add("hidden");
  document.getElementById("btn-auto-drawer")?.addEventListener("click", openAutoDrawer);
  document.getElementById("btn-today-auto-all")?.addEventListener("click", openAutoDrawer);
  document.getElementById("btn-close-auto-drawer")?.addEventListener("click", closeAutoDrawer);
  document.getElementById("auto-drawer")?.addEventListener("click", (ev) => {
    if (ev.target.id === "auto-drawer") closeAutoDrawer();
  });
  document.getElementById("btn-auto-toggle")?.addEventListener("click", async () => {
    const cur = STATE?.auto_status?.enabled !== false;
    const res = await apiPost("/api/auto/toggle", { enabled: !cur });
    if (res && res.ok) {
      STATE = res.state;
      renderAutoStatusUI();
      toast(!cur ? "Otomatik PDF yakalama açıldı." : "Otomatik PDF yakalama duraklatıldı.", !cur ? "sage" : "amber");
    }
  });

  document.getElementById("btn-flow-toggle").addEventListener("click", toggleFlowStopwatch);
  document.getElementById("btn-flow-finish").addEventListener("click", openFlowFinishBox);
  document.getElementById("btn-flow-reset").addEventListener("click", resetFlowStopwatch);
  document.getElementById("btn-detach-mission").addEventListener("click", () => {
    flowState.missionId = null; flowState.missionTitle = null; saveFlowState(); renderCommandCenter();
  });
  document.querySelectorAll("#flow-finish-box .feeling-btn").forEach((btn) => {
    btn.addEventListener("click", () => submitFlowSession(btn.dataset.feeling, false));
  });

  // Fullscreen Studying State bindings
  document.getElementById("btn-study-open-video")?.addEventListener("click", (e) => {
    const btn = e.currentTarget;
    if (btn.dataset.vurl) {
      openYouTubeLessonVideo({ url: btn.dataset.vurl, short_title: btn.dataset.vlabel, page_range_label: "" });
    }
  });
  document.getElementById("btn-minimize-study").addEventListener("click", minimizeStudyingState);
  document.getElementById("btn-reopen-study").addEventListener("click", openStudyingState);
  document.getElementById("btn-study-pause").addEventListener("click", toggleStudyPause);
  document.getElementById("btn-study-finish").addEventListener("click", openStudyFinishPanel);
  document.getElementById("btn-study-resume-cancel").addEventListener("click", () => {
    document.getElementById("study-finish-panel").classList.add("hidden");
    document.getElementById("study-clock-area").classList.remove("hidden");
    if (!flowState.running) toggleStudyPause();
  });
  document.querySelectorAll(".outcome-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyStudyOutcomeUI(btn.dataset.outcome));
  });
  document.getElementById("btn-study-skip-confirm")?.addEventListener("click", () => {
    submitFlowSession("flow", true, "skip");
  });
  document.querySelectorAll(".study-strike-btn").forEach((btn) => {
    btn.addEventListener("click", () => submitFlowSession(btn.dataset.feeling, true));
  });
  document.getElementById("btn-study-exit").addEventListener("click", () => {
    STUDY_OVERLAY_OPEN = false;
    document.getElementById("study-overlay").classList.add("hidden");
    document.getElementById("study-result-panel").classList.add("hidden");
    document.getElementById("study-clock-area").classList.remove("hidden");
    renderAll();
  });
  document.getElementById("btn-study-go-analysis")?.addEventListener("click", () => {
    STUDY_OVERLAY_OPEN = false;
    document.getElementById("study-overlay").classList.add("hidden");
    document.getElementById("study-result-panel").classList.add("hidden");
    document.getElementById("study-clock-area").classList.remove("hidden");
    document.querySelector('.nav-tab[data-tab="loot"]')?.click();
    renderAll();
  });
  document.getElementById("flow-subject").addEventListener("change", (e) => {
    if (SOURCE_DEFAULTS[e.target.value]) document.getElementById("flow-source").value = SOURCE_DEFAULTS[e.target.value];
    flowState.subject = e.target.value;
    flowState.source = document.getElementById("flow-source").value;
    flowState.topicId = null;
    saveFlowState();
    renderLiveBossArena();
  });
  document.getElementById("flow-source").addEventListener("input", (e) => { flowState.source = e.target.value; saveFlowState(); });
  document.getElementById("flow-topic").addEventListener("input", (e) => { flowState.topic = e.target.value; saveFlowState(); });

  document.getElementById("btn-smart-brake").addEventListener("click", async () => {
    const res = await apiPost("/api/burnout/brake");
    if (!res.ok) toast(res.error, "rose");
    else { announceReward(res.reward); toast("Akıllı Fren çekildi — yarının enerjisi güvende.", "emerald"); }
  });

  document.getElementById("btn-stop-break").addEventListener("click", () => {
    if (breakInterval) clearInterval(breakInterval);
    breakInterval = null;
    breakSeconds = 0;
    ACTIVE_BREAK_META = null;
    persistSessionToDisk(false);
    document.getElementById("break-banner").classList.add("hidden");
  });

  // Flush running/paused stopwatch & break timer to disk on tab close, refresh, sleep, or PC shutdown!
  const flushOnExit = () => {
    try { localStorage.setItem(FLOW_STORAGE_KEY, JSON.stringify(flowState)); } catch (_) {}
    if (flowState.running || getFlowElapsedSeconds() > 0 || PAUSED_PARK.length > 0 || (ACTIVE_BREAK_META && breakSeconds > 0)) {
      persistSessionToDisk(true);
    }
  };
  window.addEventListener("pagehide", flushOnExit);
  window.addEventListener("beforeunload", flushOnExit);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flushOnExit();
  });

  // Radar buttons
  document.getElementById("btn-radar-rescan").addEventListener("click", async () => {
    const res = await apiPost("/api/radar/scan", { force: false });
    if (res.ok) { RADAR_DATA = { radar: res.radar, bridge: res.bridge }; renderTabletRadar(); toast("Tarama tamamlandı.", "emerald"); }
  });
  document.getElementById("btn-start-syncthing").addEventListener("click", async () => {
    const res = await apiPost("/api/tablet/syncthing", { open_browser: false });
    if (res.ok && RADAR_DATA) { RADAR_DATA.bridge = res.bridge; renderTabletRadar(); toast("Syncthing aktif.", "emerald"); }
  });
  document.getElementById("btn-install-apk").addEventListener("click", async () => {
    const res = await apiPost("/api/tablet/install-apk", {});
    toast(res.ok ? "APK kuruldu." : (res.error || "Kurulamadı"), res.ok ? "emerald" : "rose");
  });
  document.getElementById("btn-tablet-wifi").addEventListener("click", async () => {
    const addr = prompt("Wi-Fi ADB IP:Port (kayıtlı IP için boş bırak):", "");
    if (addr === null) return;
    const res = await apiPost("/api/tablet/wifi", { address: addr.trim() || null });
    if (res.ok && RADAR_DATA) { RADAR_DATA.bridge = res.bridge; renderTabletRadar(); }
    toast(res.ok ? `Bağlandı: ${res.target}` : (res.error || "Bağlanamadı"), res.ok ? "emerald" : "rose");
  });
  document.getElementById("btn-tablet-pull").addEventListener("click", async () => {
    const res = await apiPost("/api/tablet/pull", {});
    if (res.ok) { RADAR_DATA = { radar: res.radar, bridge: res.bridge }; renderTabletRadar(); toast(`Güncellendi (${res.pulled_files.length} kitap).`, "emerald"); }
    else toast(res.error || "Çekilemedi", "rose");
  });
  document.getElementById("btn-tablet-scrcpy").addEventListener("click", async () => {
    const res = await apiPost("/api/tablet/scrcpy", {});
    toast(res.ok ? "Tablet ekranı açılıyor." : (res.error || "Açılamadı"), res.ok ? "emerald" : "rose");
  });

  // Forms
  document.querySelectorAll(".etype-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll(".etype-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      SELECTED_EXAM_TYPE = b.dataset.etype;
      buildExamInputs();
    });
  });
  document.getElementById("form-exam").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const breakdown = {};
    document.querySelectorAll("#exam-subject-inputs .exam-subj-row").forEach((row) => {
      breakdown[row.dataset.key] = { correct: Number(row.querySelector(".ex-d").value || 0), wrong: Number(row.querySelector(".ex-y").value || 0) };
    });
    const res = await apiPost("/api/exam/add", { exam_type: SELECTED_EXAM_TYPE, name: fd.get("name"), note: fd.get("note") || "", breakdown });
    if (res.ok) { announceReward(res.reward); e.target.reset(); buildExamInputs(); }
  });
  document.getElementById("form-shop-add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await apiPost("/api/shop/add", Object.fromEntries(new FormData(e.target).entries()));
    if (res.ok) { toast("Ödül eklendi.", "gold"); e.target.reset(); }
  });

  // Mastery capture & Quiz modal
  document.getElementById("btn-mastery-capture").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "Taranıyor...";
    try {
      const res = await apiPost("/api/mastery/capture", {});
      if (res.ok) {
        const fc = res.review?.ink_telemetry?.flagged_count ?? 0;
        toast(`Test yakalandı (${res.review?.page_range}) · ${fc} aday bölge işaretlendi.`, "emerald");
      } else {
        toast(res.error || "Test yakalanamadı", "rose");
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "Son Testi Yakala";
    }
  });

  const qModal = document.getElementById("quiz-modal");
  const closeQuiz = () => qModal.classList.add("hidden");
  document.getElementById("btn-close-quiz").addEventListener("click", closeQuiz);
  document.getElementById("btn-cancel-quiz").addEventListener("click", closeQuiz);
  qModal.addEventListener("click", (e) => { if (e.target === qModal) closeQuiz(); });
  document.getElementById("btn-submit-quiz").addEventListener("click", submitActiveQuiz);

  // Deck filter pills (Tümü / Öğretmenle Çöz / Kitap Testleri / Telafi Quizleri)
  document.querySelectorAll(".deck-filter-btn[data-df]").forEach((btn) => {
    btn.addEventListener("click", () => {
      DECK_FILTER = btn.dataset.df || "all";
      renderLootVault();
    });
  });

  // Book Test Catalog ('Öğretmenle Çöz') search & filter bindings
  document.getElementById("toc-search-input")?.addEventListener("input", (e) => {
    TOC_SEARCH = e.target.value || "";
    renderBookTocCatalog();
  });
  document.getElementById("btn-toc-only-guided")?.addEventListener("click", () => {
    TOC_ONLY_GUIDED = !TOC_ONLY_GUIDED;
    renderBookTocCatalog();
  });

  // Fullscreen Quiz Analysis Deck Player bindings
  document.getElementById("btn-deck-close").addEventListener("click", closeQuizDeck);
  document.getElementById("btn-deck-prev").addEventListener("click", deckBack);
  document.getElementById("btn-deck-next").addEventListener("click", deckAdvance);
  document.getElementById("deck-stage").addEventListener("click", (e) => {
    if (e.target.closest("button, a, input")) return;
    deckAdvance();
  });
  document.addEventListener("keydown", (e) => {
    if (!ACTIVE_DECK) return;
    if (e.key === "ArrowRight" || e.key === " " || e.key === "Enter") {
      e.preventDefault();
      deckAdvance();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      deckBack();
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeQuizDeck();
    }
  });

  // Check-in modal
  const modal = document.getElementById("checkin-modal");
  document.getElementById("btn-open-checkin").addEventListener("click", () => modal.classList.remove("hidden"));
  document.getElementById("btn-close-checkin").addEventListener("click", () => modal.classList.add("hidden"));
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.classList.add("hidden"); });
  document.getElementById("chk-energy-range").addEventListener("input", (e) => { document.getElementById("chk-energy-val").textContent = e.target.value; });
  document.getElementById("form-checkin").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await apiPost("/api/checkin", Object.fromEntries(new FormData(e.target).entries()));
    if (res.ok) { announceReward(res.reward); modal.classList.add("hidden"); e.target.reset(); document.getElementById("chk-energy-val").textContent = "6"; }
  });
}

bindEvents();
syncFlowInputsFromState();
if (flowState.running) ensureFlowTick();
buildExamInputs();
loadState(false);
