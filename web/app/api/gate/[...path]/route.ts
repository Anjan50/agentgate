// The only door to the backend. The browser talks to this route; this route talks to the server.
// That keeps the API key and the server address out of the browser, and avoids mixed-content errors.
import { NextResponse } from "next/server";
import { getPower } from "@/lib/power";
import { isAdmin } from "@/lib/session";

export const dynamic = "force-dynamic";

// Method + path shapes that may pass through. Anything else is refused here.
const ALLOWED: [string, RegExp][] = [
  ["GET", /^scans$/],
  ["POST", /^scans$/],
  ["POST", /^scans\/upload$/],
  ["GET", /^scans\/[0-9a-f]{12}$/],
  ["GET", /^scans\/[0-9a-f]{12}\/sarif$/],
  ["GET", /^badge\/[0-9a-f]{12}\.svg$/],
  ["GET", /^policy$/],
  ["PUT", /^policy$/],
];

async function forward(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const path = (await context.params).path.join("/");
  if (!ALLOWED.some(([method, shape]) => method === request.method && shape.test(path))) {
    return NextResponse.json({ detail: "Not found." }, { status: 404 });
  }
  const admin = await isAdmin();
  if (request.method === "PUT" && !admin) {
    return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  }
  const power = await getPower();
  if (!power.ready || !power.url) {
    return NextResponse.json({ detail: "The scanner is switched off.", state: power.state }, { status: 503 });
  }

  // Headers are built from scratch: nothing the browser sent can pose as the key or the admin flag.
  const headers = new Headers({ "X-Gate-Key": process.env.GATE_API_KEY || "" });
  if (admin) headers.set("X-Gate-Admin", "1");
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);

  const hasBody = request.method !== "GET";
  try {
    const upstream = await fetch(`${power.url}/api/${path}`, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });
    const out = new Headers();
    for (const name of ["content-type", "content-disposition", "cache-control"]) {
      const value = upstream.headers.get(name);
      if (value) out.set(name, value);
    }
    return new NextResponse(upstream.body, { status: upstream.status, headers: out });
  } catch {
    return NextResponse.json({ detail: "The scanner did not answer." }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT };
