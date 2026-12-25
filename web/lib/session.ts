// Admin sign-in. One password, checked on the server, remembered in a signed cookie.
import { createHmac, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";

const COOKIE = "gate_admin";
const HOURS = 8;

function secret(): string {
  const value = process.env.SESSION_SECRET || "";
  if (value.length < 16) throw new Error("SESSION_SECRET is missing or too short.");
  return value;
}

function sign(payload: string): string {
  return createHmac("sha256", secret()).update(payload).digest("hex");
}

function safeEqual(a: string, b: string): boolean {
  // Compare hashes, so the comparison takes the same time whatever the input length is.
  const left = createHmac("sha256", "cmp").update(a).digest();
  const right = createHmac("sha256", "cmp").update(b).digest();
  return timingSafeEqual(left, right);
}

export function passwordMatches(candidate: string): boolean {
  const real = process.env.ADMIN_PASSWORD || "";
  return real.length > 0 && safeEqual(candidate, real);
}

export async function startSession(): Promise<void> {
  const expires = Date.now() + HOURS * 3600_000;
  const jar = await cookies();
  jar.set(COOKIE, `${expires}.${sign(String(expires))}`, {
    httpOnly: true, // page scripts cannot read it
    secure: process.env.NODE_ENV === "production",
    sameSite: "strict", // other sites cannot make the browser send it
    path: "/",
    maxAge: HOURS * 3600,
  });
}

export async function endSession(): Promise<void> {
  (await cookies()).delete(COOKIE);
}

export async function isAdmin(): Promise<boolean> {
  const raw = (await cookies()).get(COOKIE)?.value || "";
  const [expires, signature] = raw.split(".");
  if (!expires || !signature || Number(expires) < Date.now()) return false;
  try {
    return safeEqual(signature, sign(expires));
  } catch {
    return false;
  }
}

// Slow down password guessing. Kept in memory, so it is per server instance: good enough to
// stop casual guessing, not a replacement for a long password.
const attempts = new Map<string, { count: number; resetAt: number }>();

export function tooManyAttempts(ip: string): boolean {
  const now = Date.now();
  const entry = attempts.get(ip);
  if (!entry || entry.resetAt < now) {
    attempts.set(ip, { count: 1, resetAt: now + 10 * 60_000 });
    return false;
  }
  entry.count += 1;
  return entry.count > 5;
}

export function clearAttempts(ip: string): void {
  attempts.delete(ip);
}
