/* NEURO-YKS 2027 — Static Read-Only PWA Fetch Shim
 * Activated ONLY in dist_pwa/index.html (window.__NEURO_STATIC_PWA__ = true).
 * Never alters live desktop server behavior on http://127.0.0.1:8727.
 */
(function () {
  if (!window.__NEURO_STATIC_PWA__) return;
  document.documentElement.setAttribute("data-pwa", "static");

  const origFetch = window.fetch.bind(window);
  let cachedState = null;

  function jsonRes(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  async function loadLocalJson(path) {
    const r = await origFetch(path, { cache: "no-cache" });
    if (!r.ok) return null;
    return await r.json();
  }

  // Disable sendBeacon writes gracefully in read-only mode
  if (navigator.sendBeacon) {
    navigator.sendBeacon = function () { return true; };
  }

  window.fetch = async function (input, init) {
    const urlStr = typeof input === "string" ? input : (input && input.url) || "";
    let u;
    try {
      u = new URL(urlStr, window.location.origin);
    } catch (_) {
      return origFetch(input, init);
    }
    const path = u.pathname;
    if (!path.startsWith("/api/")) {
      return origFetch(input, init);
    }
    const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();

    // Serve pre-baked GET endpoints
    if (method === "GET") {
      if (path === "/api/state") {
        if (!cachedState) cachedState = await loadLocalJson("/data/state.json");
        return jsonRes(cachedState || {});
      }
      if (path === "/api/version") return jsonRes((await loadLocalJson("/data/version.json")) || { version: "pwa" });
      if (path === "/api/radar") return jsonRes((await loadLocalJson("/data/radar.json")) || { radar: {}, bridge: {} });
      if (path === "/api/mastery") return jsonRes((await loadLocalJson("/data/mastery.json")) || { ok: true, mastery: {} });
      if (path === "/api/decks") return jsonRes((await loadLocalJson("/data/decks.json")) || { ok: true, decks: [] });
      if (path === "/api/books/toc") return jsonRes((await loadLocalJson("/data/books_toc.json")) || { ok: true, books: [] });
      if (path === "/api/flow/active") return jsonRes((await loadLocalJson("/data/flow_active.json")) || { ok: true, active_session: {} });
      if (path === "/api/auto/status") return jsonRes((await loadLocalJson("/data/auto_status.json")) || { enabled: false, events: [] });
      if (path.startsWith("/api/deck/")) {
        const id = path.slice("/api/deck/".length).replace(/[^a-zA-Z0-9_-]/g, "");
        const d = await loadLocalJson("/data/deck/" + id + ".json");
        if (!d) return jsonRes({ ok: false, error: "Sunum bu mobil pakette bulunamadı." }, 404);
        return jsonRes(d);
      }
      return jsonRes({ ok: false, error: "Bu uç nokta çevrimdışı pakette yok." }, 404);
    }

    // Read-only friendly handlers for navigation POSTs (calendar day browsing)
    let body = {};
    try {
      if (init && typeof init.body === "string") body = JSON.parse(init.body);
    } catch (_) {}

    if (path === "/api/daily/select" && body.date && cachedState && cachedState.daily_schedule) {
      cachedState.daily_schedule.active_date = body.date;
      return jsonRes({ ok: true, state: cachedState });
    }
    if (path === "/api/flow/save" || path === "/api/flow/clear") {
      return jsonRes({ ok: true, readonly: true });
    }

    return jsonRes({
      ok: false,
      readonly: true,
      error: "Salt-okunur mobil görünüm — değişiklikler PC üzerinden yapılır.",
    }, 200);
  };
})();
