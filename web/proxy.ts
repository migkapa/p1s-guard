import { NextResponse, type NextRequest } from "next/server";
import { isHomeHost, isOwnPage } from "./lib/hosts";

export function proxy(req: NextRequest) {
  const host = req.headers.get("host");
  const reads = req.method === "GET" || req.method === "HEAD";
  if (!isHomeHost(host) || (!reads && !isOwnPage(req.headers.get("origin"), host))) {
    return NextResponse.json({ error: "Open this page from its home address." }, { status: 403 });
  }
  return NextResponse.next();
}
