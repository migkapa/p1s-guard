import { askForCheck, getStatus } from "@/lib/store";

export async function POST() {
  if (!(await getStatus()).running) return Response.json({ error: "The guard is not running." }, { status: 409 });
  await askForCheck();
  return Response.json({ ok: true }, { status: 202 });
}
