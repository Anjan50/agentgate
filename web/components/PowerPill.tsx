"use client";
import { useEffect, useState } from "react";
import { call, type PowerInfo } from "@/lib/api";

const WORDS: Record<string, string> = {
  running: "Scanner on", stopped: "Scanner off", starting: "Scanner starting", stopping: "Scanner stopping", unknown: "Scanner unknown",
};

export function usePower(intervalMs = 5000): PowerInfo | null {
  const [power, setPower] = useState<PowerInfo | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => call<PowerInfo>("/api/power").then((p) => alive && setPower(p)).catch(() => {});
    load();
    const timer = setInterval(load, intervalMs);
    return () => { alive = false; clearInterval(timer); };
  }, [intervalMs]);
  return power;
}

export function PowerPill() {
  const power = usePower();
  const state = power?.state ?? "unknown";
  return (
    <span className="pill" role="status" title={power ? WORDS[state] : "Checking"}>
      <span className={`dot ${state}`} />
      <span className="pill-word">{power ? WORDS[state] : "Checking"}</span>
    </span>
  );
}
