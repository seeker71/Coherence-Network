import type { NextConfig } from "next";
import path from "node:path";

const securityHeaders = [
  {
    key: "X-Content-Type-Options",
    value: "nosniff",
  },
  {
    key: "X-Frame-Options",
    value: "DENY",
  },
  {
    key: "Referrer-Policy",
    value: "strict-origin-when-cross-origin",
  },
  {
    key: "Permissions-Policy",
    // geolocation=(self): our own pages may ASK for location — the hub's
    // places are pinned by standing at them, and the grocery ledger fills
    // its description from the shop you are at. The browser still prompts
    // the person; this header only decides whether the API exists at all.
    // Camera and microphone stay closed; cross-origin frames stay closed.
    value: "camera=(), microphone=(), geolocation=(self)",
  },
  {
    key: "X-DNS-Prefetch-Control",
    value: "on",
  },
];

// Addresses that were pages once, and the page that serves the same wish now.
const retiredPages = [
  { source: "/usage", destination: "/resonance" },
  { source: "/runtime", destination: "/resonance" },
  { source: "/remote-ops", destination: "/resonance" },
  { source: "/pipeline", destination: "/resonance" },
  { source: "/activity", destination: "/resonance" },
  { source: "/coherence", destination: "/resonance" },
  { source: "/vitality", destination: "/resonance" },
  { source: "/today", destination: "/resonance" },
  { source: "/signals", destination: "/resonance" },
  { source: "/analytics", destination: "/resonance" },
  { source: "/come-in", destination: "/join" },
  { source: "/begin", destination: "/vision/join" },
  { source: "/share", destination: "/vision/join" },
  { source: "/verify", destination: "/join" },
  { source: "/propose", destination: "/ideas/new" },
  { source: "/contribute", destination: "/ideas/new" },
  { source: "/contributions", destination: "/ideas" },
  { source: "/invest", destination: "/ideas" },
  { source: "/flow", destination: "/ideas" },
  { source: "/dashboard", destination: "/ideas" },
  { source: "/governance", destination: "/ideas" },
  { source: "/lineage/:path*", destination: "/blog" },
  { source: "/projects/:path*", destination: "/ideas" },
  { source: "/specs/:path*", destination: "/ideas" },
  { source: "/tasks/:path*", destination: "/ideas" },
  { source: "/ideas/:id/resonance", destination: "/ideas/:id" },
  { source: "/one-sheet", destination: "/silence" },
  { source: "/weave", destination: "/silence" },
  { source: "/breath", destination: "/silence" },
  { source: "/stewardship/:path*", destination: "/with-us" },
  { source: "/vision/economy", destination: "/vision/realize" },
  { source: "/vision/:id(visual-.*)", destination: "/vision" },
  { source: "/vision/:id/edit", destination: "/vision/:id" },
  { source: "/explore/concept", destination: "/vision" },
  { source: "/concepts/garden", destination: "/concepts" },
  { source: "/ontology", destination: "/concepts" },
  { source: "/ontology/contribute", destination: "/concepts" },
  { source: "/ontology/stats", destination: "/concepts" },
  { source: "/contributors", destination: "/people" },
  { source: "/contributors/:id/portfolio/:path*", destination: "/people/:id" },
  { source: "/profile/:id/:path*", destination: "/people/:id" },
  { source: "/claim/:id", destination: "/people/:id/edit" },
  { source: "/peers", destination: "/people" },
  { source: "/assets/:path*", destination: "/presences" },
  { source: "/graph/:path*", destination: "/presences" },
  { source: "/graphs", destination: "/presences" },
  { source: "/network/cells", destination: "/presences" },
  { source: "/nodes", destination: "/presences" },
  { source: "/nodes/:id", destination: "/people/:id" },
  { source: "/identity", destination: "/identity/keys" },
  { source: "/settings/:path*", destination: "/me" },
  { source: "/portfolio", destination: "/me" },
  { source: "/my-portfolio", destination: "/me" },
  { source: "/me/aliases", destination: "/me" },
  { source: "/me/work", destination: "/feed/you" },
  { source: "/agent/:path*", destination: "/" },
  { source: "/api-health", destination: "/" },
  { source: "/automation", destination: "/" },
  { source: "/beliefs", destination: "/" },
  { source: "/demo", destination: "/" },
  { source: "/federation", destination: "/" },
  { source: "/meta", destination: "/" },
  { source: "/pulse", destination: "/" },
  { source: "/substrate/:path*", destination: "/" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.join(process.cwd(), ".."),
  turbopack: {
    root: path.join(process.cwd(), ".."),
  },
  async redirects() {
    return [
      ...retiredPages.map((page) => ({ ...page, permanent: true })),
      // The body holds urs across two graph nodes that the migration
      // did not collapse: `contributor:urs` carries the woven story
      // (presence_content + the static /people/urs page); `contributor:
      // seeker71` (slug `urs-muff`) carries the contributes-to edges
      // to every work. Visitors arriving at /people/urs-muff land on a
      // sparse PresencePage that shows works but none of the woven
      // prose — almost the entire story.
      //
      // Until the two nodes are reconciled in the graph, every visitor
      // converges on the doorway that holds the story.
      // Also funnel the legacy seeker71 handle — the github username Urs
      // built behind before the wrapper went public — into the same
      // doorway. seeker71 is the slug-less id that contributor:seeker71
      // still answers to. The graph-id URL forms (contributor:*) already
      // resolve to the right node via the dynamic [id] route.
      { source: "/people/urs-muff", destination: "/people/urs", permanent: true },
      { source: "/people/urs-muff/lineage", destination: "/people/urs/lineage", permanent: true },
      { source: "/people/seeker71", destination: "/people/urs", permanent: true },
      { source: "/people/seeker71/lineage", destination: "/people/urs/lineage", permanent: true },
    ];
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: securityHeaders,
      },
    ];
  },
  // /api/:path* is served by the catchall route handler in
  // app/api/[...path]/route.ts. The handler runs server-side and
  // translates the httpOnly contributor cookie set by /session/welcome
  // into upstream X-API-Key + Authorization headers — a static rewrite
  // here would bypass that translation, so the proxy lives in code, not
  // routing config.
};

export default nextConfig;
