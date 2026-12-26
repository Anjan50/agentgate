"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", name: "Scan", match: (path: string) => path === "/" || path.startsWith("/scans") },
  { href: "/how", name: "How it works", match: (path: string) => path.startsWith("/how") },
  { href: "/admin", name: "Admin", match: (path: string) => path.startsWith("/admin") },
];

export function Nav() {
  const path = usePathname();
  return (
    <nav aria-label="Main">
      {LINKS.map((link) => (
        <Link key={link.href} href={link.href} aria-current={link.match(path) ? "page" : undefined}>{link.name}</Link>
      ))}
    </nav>
  );
}
