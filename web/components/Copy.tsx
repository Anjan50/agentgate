"use client";
import { useState } from "react";

// Copies text and says so on the button itself for a moment.
export function Copy({ text, label = "Copy", className = "copy" }: { text: string; label?: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className={className}
      onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); })}
    >
      {done ? "Copied" : label}
    </button>
  );
}
