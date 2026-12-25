import { NextResponse } from "next/server";
import { clearAttempts, endSession, isAdmin, passwordMatches, startSession, tooManyAttempts } from "@/lib/session";

export async function GET() {
  return NextResponse.json({ admin: await isAdmin() });
}

export async function POST(request: Request) {
  const ip = (request.headers.get("x-forwarded-for") || "local").split(",")[0].trim();
  if (tooManyAttempts(ip)) {
    return NextResponse.json({ detail: "Too many attempts. Wait 10 minutes." }, { status: 429 });
  }
  const body = await request.json().catch(() => ({}));
  await new Promise((resolve) => setTimeout(resolve, 400)); // every guess costs time
  if (typeof body.password !== "string" || !passwordMatches(body.password)) {
    return NextResponse.json({ detail: "Wrong password." }, { status: 401 });
  }
  clearAttempts(ip);
  await startSession();
  return NextResponse.json({ admin: true });
}

export async function DELETE() {
  await endSession();
  return NextResponse.json({ admin: false });
}
