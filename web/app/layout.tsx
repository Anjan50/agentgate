import type { Metadata } from "next";
import { Barlow_Condensed, IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import Link from "next/link";
import { Nav } from "@/components/Nav";
import { PowerPill } from "@/components/PowerPill";
import "./globals.css";

// Barlow comes from road and gate signage, which is what this product is: a checkpoint.
const display = Barlow_Condensed({ subsets: ["latin"], weight: ["600", "700"], variable: "--font-display" });
const body = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-body" });
const mono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "500"], variable: "--font-mono" });

export const metadata: Metadata = {
  title: { default: "AgentGate", template: "%s | AgentGate" },
  description: "Check an AI agent skill or MCP server before you install it. Three scan engines, one answer: pass, warn or fail.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable} ${mono.variable}`}>
      <body>
        <header className="top">
          <div className="top-in">
            <Link href="/" className="brand" aria-label="AgentGate home">
              <span className="brand-mark" aria-hidden="true" />
              <span className="word">AgentGate</span>
            </Link>
            <Nav />
            <PowerPill />
          </div>
        </header>
        <main>{children}</main>
        <footer className="foot">
          <div className="foot-in">
            <span>AgentGate reads files and never runs them. A pass means nothing was found, not that the code is proven safe.</span>
            <a href="https://github.com/Anjan50/agentgate">Source on GitHub</a>
            <Link href="/how">How it works</Link>
          </div>
        </footer>
      </body>
    </html>
  );
}
