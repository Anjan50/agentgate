import { NextResponse } from "next/server";
import { getPower, setPower } from "@/lib/power";
import { isAdmin } from "@/lib/session";

export const dynamic = "force-dynamic";

// Anyone may see whether the scanner is on. Only the admin may switch it.
export async function GET() {
  const power = await getPower();
  let health = null;
  if (power.ready && power.url) {
    health = await fetch(`${power.url}/api/health`, { cache: "no-store", signal: AbortSignal.timeout(2500) })
      .then((r) => r.json())
      .catch(() => null);
  }
  return NextResponse.json({ mode: power.mode, state: power.state, ready: power.ready, detail: power.detail, health });
}

export async function POST(request: Request) {
  if (!(await isAdmin())) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  const body = await request.json().catch(() => ({}));
  if (body.action !== "start" && body.action !== "stop") {
    return NextResponse.json({ detail: "action must be start or stop." }, { status: 400 });
  }
  try {
    await setPower(body.action);
  } catch (error) {
    return NextResponse.json({ detail: (error as Error).message }, { status: 400 });
  }
  // The server's address stays on this side: the browser only needs the state.
  const power = await getPower(true);
  return NextResponse.json({ mode: power.mode, state: power.state, ready: power.ready, detail: power.detail });
}
