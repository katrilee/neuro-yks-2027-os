import { onRequest } from "./router.js";

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // 1. Authenticated 24/7 Cloud Sync & Release API (Cloudflare D1)
    if (url.pathname.startsWith("/api/sync/")) {
      const rest = url.pathname.slice("/api/sync/".length).replace(/^\/+|\/+$/g, "");
      return onRequest({
        request,
        env,
        params: { route: rest ? rest.split("/") : [] },
        waitUntil: ctx.waitUntil.bind(ctx),
      });
    }

    // 2. Private unguessable-token APK download route (no indexing, no directory listing)
    if (url.pathname.startsWith("/dl/") && url.pathname.endsWith(".apk") && env.ASSETS) {
      const res = await env.ASSETS.fetch(request);
      if (res.status === 200 || res.status === 206) {
        const headers = new Headers(res.headers);
        headers.set("Content-Type", "application/vnd.android.package-archive");
        headers.set("Content-Disposition", 'attachment; filename="NEURO-YKS-27.apk"');
        headers.set("X-Robots-Tag", "noindex, nofollow, noarchive");
        headers.set("Cache-Control", "private, no-store");
        return new Response(res.body, { status: res.status, headers });
      }
      return res;
    }

    return new Response(JSON.stringify({ ok: false, error: "Not found" }), {
      status: 404,
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "X-Robots-Tag": "noindex, nofollow",
      },
    });
  },
};
