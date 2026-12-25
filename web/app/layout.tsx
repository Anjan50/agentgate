import type { Metadata } from "next";
import Link from "next/link";
import { PowerPill } from "@/components/PowerPill";
import "./globals.css";

export const metadata: Metadata = {
  title: "AgentGate",
  description: "Security gate for AI agent skills and MCP servers.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <div className="top-in">
            <Link href="/" className="brand">Agent<span>Gate</span></Link>
            <nav>
              <Link href="/">Scan</Link>
              <Link href="/admin">Admin</Link>
            </nav>
            <PowerPill />
          </div>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
