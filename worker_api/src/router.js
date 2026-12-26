// NEURO-YKS 2027 OS — Always-On Two-Way Cloud Sync Router (Cloudflare Workers + D1)
// All personal coaching data is protected behind Bearer token auth (STUDENT_KEY for phone, ADMIN_KEY for PC).

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Neuro-Token",
    },
  });
}

function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || !a || !b) return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function getBearer(request) {
  const tok = request.headers.get("X-Neuro-Token") || "";
  if (tok.trim()) return tok.trim();
  const h = request.headers.get("Authorization") || "";
  if (h.toLowerCase().startsWith("bearer ")) return h.slice(7).trim();
  const u = new URL(request.url);
  return (u.searchParams.get("k") || "").trim();
}

function isPhoneAuth(request, env) {
  const tok = getBearer(request);
  const studentKey = env.STUDENT_KEY || env.ARDA_KEY || "";
  return safeEqual(tok, studentKey) || safeEqual(tok, env.ADMIN_KEY);
}

function isAdminAuth(request, env) {
  return safeEqual(getBearer(request), env.ADMIN_KEY);
}

async function readJson(request) {
  try {
    return await request.json();
  } catch {
    return {};
  }
}

function nowIso() {
  return new Date().toISOString();
}

const ALLOWED_PHONE_PATHS = new Set([
  "/api/phone-lock",
  "/api/spark",
  "/api/mission/toggle",
  "/api/daily/select",
  "/api/daily/carryover",
  "/api/sprint/week",
  "/api/flow/save",
  "/api/flow/clear",
  "/api/flow/log",
  "/api/notes/resolve",
  "/api/mastery/review/dismiss",
  "/api/session/log",
  "/api/mistake/add",
  "/api/mistake/review",
  "/api/exam/add",
  "/api/topic/update",
  "/api/saga/toggle",
  "/api/shop/buy",
  "/api/shop/add",
  "/api/burnout/brake",
  "/api/checkin",
  "/api/mastery/quiz/submit",
  "/api/mastery/quiz/reset",
  "/api/auto/toggle",
  "/api/deck/second-round",
  "/api/guided/request",
]);

export async function onRequest(context) {
  const { request, env, params } = context;
  const method = request.method.toUpperCase();
  const routeParts = Array.isArray(params.route)
    ? params.route
    : params.route
      ? [params.route]
      : [];
  const route = routeParts.join("/");
  const db = env.DB;

  if (!db) return jsonResp({ ok: false, error: "D1 DB binding missing" }, 500);
  if (method === "OPTIONS") return jsonResp({ ok: true }, 204);

  if (route === "ping" && method === "GET") {
    return jsonResp({ ok: true, service: "neuro-yks-2027" });
  }

  if (route === "version" && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz erişim." }, 401);
    const verRow = await db.prepare("SELECT value, updated_at FROM kv_state WHERE key = 'version'").first();
    const pend = await db.prepare("SELECT COUNT(*) AS cnt FROM events WHERE processed = 0").first();
    return jsonResp({
      ok: true,
      version: verRow ? verRow.value : "empty",
      synced_at: verRow ? verRow.updated_at : null,
      pending_events: pend ? Number(pend.cnt || 0) : 0,
    });
  }

  if (route === "state" && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz erişim (anahtar gerekli)." }, 401);
    const row = await db.prepare("SELECT value, updated_at FROM kv_state WHERE key = 'state'").first();
    const verRow = await db.prepare("SELECT value FROM kv_state WHERE key = 'version'").first();
    const pend = await db.prepare("SELECT COUNT(*) AS cnt FROM events WHERE processed = 0").first();
    if (!row) return jsonResp({ ok: false, error: "Henüz PC'den ilk bulut yüklemesi yapılmadı." }, 404);
    let parsed = {};
    try { parsed = JSON.parse(row.value); } catch { return jsonResp({ ok: false, error: "Veri okunamadı." }, 500); }
    return jsonResp({
      ok: true,
      synced_at: row.updated_at,
      cloud_version: verRow ? verRow.value : "",
      pending_events: pend ? Number(pend.cnt || 0) : 0,
      state: parsed,
    });
  }

  if (route === "extras" && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz" }, 401);
    const row = await db.prepare("SELECT value, updated_at FROM kv_state WHERE key = 'extras'").first();
    if (!row) return jsonResp({ ok: true, extras: {} });
    return jsonResp({ ok: true, synced_at: row.updated_at, extras: JSON.parse(row.value || "{}") });
  }

  if (route === "decks" && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz" }, 401);
    const row = await db.prepare("SELECT value FROM kv_state WHERE key = 'decks'").first();
    return jsonResp({ ok: true, decks: row ? JSON.parse(row.value) : [] });
  }

  if (route === "release" && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz" }, 401);
    const row = await db.prepare("SELECT value, updated_at FROM kv_state WHERE key = 'latest_release'").first();
    if (!row) return jsonResp({ ok: false, error: "Henüz sürüm bilgisi yok." }, 404);
    try {
      return jsonResp({ ok: true, updated_at: row.updated_at, release: JSON.parse(row.value) });
    } catch {
      return jsonResp({ ok: false, error: "Sürüm bilgisi okunamadı." }, 500);
    }
  }

  if (route.startsWith("deck/") && method === "GET") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz" }, 401);
    const deckId = route.slice("deck/".length).replace(/[^a-zA-Z0-9_-]/g, "");
    const row = await db.prepare("SELECT value FROM kv_state WHERE key = ?").bind(`deck:${deckId}`).first();
    if (!row) return jsonResp({ ok: false, error: "Sunum bulunamadı." }, 404);
    return jsonResp({ ok: true, deck: JSON.parse(row.value) });
  }

  if (route === "event" && method === "POST") {
    if (!isPhoneAuth(request, env)) return jsonResp({ ok: false, error: "Yetkisiz erişim." }, 401);
    const payload = await readJson(request);
    const evId = String(payload.id || `ev_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`).slice(0, 80);
    const evPath = String(payload.path || "");
    const evBody = payload.body || {};

    if (!ALLOWED_PHONE_PATHS.has(evPath)) {
      return jsonResp({ ok: false, error: `Desteklenmeyen işlem: ${evPath}` }, 400);
    }
    const bodyStr = JSON.stringify(evBody);
    if (bodyStr.length > 200_000) {
      return jsonResp({ ok: false, error: "İstek çok büyük." }, 400);
    }
    await db
      .prepare("INSERT OR IGNORE INTO events (id, created_at, method, path, body, processed) VALUES (?, ?, 'POST', ?, ?, 0)")
      .bind(evId, payload.created_at || nowIso(), evPath, bodyStr)
      .run();

    return jsonResp({ ok: true, queued: true, event_id: evId });
  }

  if (route === "admin/pull" && method === "POST") {
    if (!isAdminAuth(request, env)) return jsonResp({ ok: false, error: "Admin yetkisi gerekli." }, 401);
    const evRows = await db
      .prepare("SELECT id, created_at, method, path, body FROM events WHERE processed = 0 ORDER BY created_at ASC LIMIT 200")
      .all();
    return jsonResp({
      ok: true,
      events: (evRows.results || []).map((r) => ({
        id: r.id,
        created_at: r.created_at,
        method: r.method,
        path: r.path,
        body: JSON.parse(r.body || "{}"),
      })),
    });
  }

  if (route === "admin/ack" && method === "POST") {
    if (!isAdminAuth(request, env)) return jsonResp({ ok: false, error: "Admin yetkisi gerekli." }, 401);
    const payload = await readJson(request);
    const evIds = Array.isArray(payload.event_ids) ? payload.event_ids : [];
    const ts = nowIso();
    for (const id of evIds) {
      await db.prepare("UPDATE events SET processed = 1, processed_at = ? WHERE id = ?").bind(ts, String(id)).run();
    }
    return jsonResp({ ok: true, acked_events: evIds.length });
  }

  if (route === "admin/push" && method === "POST") {
    if (!isAdminAuth(request, env)) return jsonResp({ ok: false, error: "Admin yetkisi gerekli." }, 401);
    const payload = await readJson(request);
    const ts = nowIso();
    const writes = [];
    const upsert = (key, val) =>
      db.prepare("INSERT INTO kv_state (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at")
        .bind(key, typeof val === "string" ? val : JSON.stringify(val), ts);

    if (payload.version) writes.push(upsert("version", String(payload.version)));
    if (payload.state) writes.push(upsert("state", payload.state));
    if (payload.extras) writes.push(upsert("extras", payload.extras));
    if (payload.latest_release && typeof payload.latest_release === "object") {
      writes.push(upsert("latest_release", payload.latest_release));
    }
    if (Array.isArray(payload.decks)) writes.push(upsert("decks", payload.decks));
    if (payload.deck_map && typeof payload.deck_map === "object") {
      for (const [did, dk] of Object.entries(payload.deck_map)) {
        const cleanId = String(did).replace(/[^a-zA-Z0-9_-]/g, "");
        if (cleanId && dk) writes.push(upsert(`deck:${cleanId}`, dk));
      }
    }
    if (writes.length > 0) await db.batch(writes);
    return jsonResp({ ok: true, synced_at: ts, items: writes.length });
  }

  return jsonResp({ ok: false, error: "Bulut uç noktası bulunamadı." }, 404);
}
