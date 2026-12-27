import { isIP } from "node:net";

/** Only addresses used at home, so a website elsewhere can't reach this app by pointing its name here. */
export function isHomeHost(host: string | null): boolean {
  if (!host) return false;
  const name = host.replace(/:\d+$/, "").replace(/^\[|\]$/g, "").toLowerCase();
  return name === "localhost" || name.endsWith(".local") || isIP(name) !== 0;
}

/** Changes must come from this page itself, not from another site open in the browser. */
export function isOwnPage(origin: string | null, host: string | null): boolean {
  try {
    return !!origin && !!host && new URL(origin).host === host.toLowerCase();
  } catch {
    return false;
  }
}
