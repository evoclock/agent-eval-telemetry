// Serves the static dashboard from ./public, but only to requests that carry a
// valid Cloudflare Access JWT for an allow-listed email. Empty team/aud => serve nothing.
const CFG = {
  team: "<your-team>.cloudflareaccess.com", // Zero Trust team domain
  aud: "<access-application-audience-tag>", // Access app > Overview > Application Audience (AUD) Tag
  emails: ["you@example.com", "you@example.org"], // same emails as the Access allow policy
};

const HDRS = {
  "cache-control": "private, no-store",
  "x-robots-tag": "noindex, nofollow",
  "referrer-policy": "no-referrer",
  "x-content-type-options": "nosniff",
};
let jwks = null, jwksAt = 0;
const b64u = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
async function keys() {
  if (!jwks || Date.now() - jwksAt > 3600e3) {
    const r = await fetch(`https://${CFG.team}/cdn-cgi/access/certs`);
    jwks = (await r.json()).keys; jwksAt = Date.now();
  }
  return jwks;
}
async function verify(token) {
  if (!CFG.team || !CFG.aud || !token) return null;
  try {
    const [h, p, s] = token.split(".");
    if (!h || !p || !s) return null;
    const head = JSON.parse(new TextDecoder().decode(b64u(h)));
    const jwk = (await keys()).find((k) => k.kid === head.kid);
    if (!jwk || head.alg !== "RS256") return null;
    const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64u(s), new TextEncoder().encode(`${h}.${p}`));
    if (!ok) return null;
    const c = JSON.parse(new TextDecoder().decode(b64u(p)));
    const aud = Array.isArray(c.aud) ? c.aud : [c.aud];
    if (!aud.includes(CFG.aud) || c.iss !== `https://${CFG.team}` || c.exp * 1000 < Date.now()) return null;
    const email = String(c.email || "").toLowerCase();
    if (email && CFG.emails.includes(email)) return { email };
    return null;
  } catch {
    return null;
  }
}
const deny = (msg, status) => new Response(msg, { status, headers: { ...HDRS, "content-type": "text/plain; charset=utf-8" } });

export default {
  async fetch(request, env) {
    const who = await verify(request.headers.get("Cf-Access-Jwt-Assertion"));
    if (!who) return deny("Forbidden: Cloudflare Access login required.", 403);
    if (request.method !== "GET" && request.method !== "HEAD") return deny("Method not allowed", 405);
    const res = await env.ASSETS.fetch(request);
    const out = new Response(res.body, res);
    for (const [k, v] of Object.entries(HDRS)) out.headers.set(k, v);
    return out;
  },
};
