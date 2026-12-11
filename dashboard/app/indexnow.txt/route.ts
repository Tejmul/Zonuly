/*  The IndexNow key file (2026-12-12). Served at /<INDEXNOW_KEY>.txt through the rewrite in next.config.ts; the body is
    the key and nothing else. IndexNow reads it to check that a submission (jobhunter/indexnow.py) comes from the site's
    owner. The key is public by design. Without INDEXNOW_KEY set in the hosting project there is no key file: 404. */

export const dynamic = "force-static";

export function GET() {
  const key = (process.env.INDEXNOW_KEY ?? "").trim();
  if (!/^[A-Za-z0-9-]{8,128}$/.test(key)) return new Response("Not found", { status: 404 });
  return new Response(key, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
