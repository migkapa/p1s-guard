import { parseSettings, saveSettings } from "@/lib/store";

export async function PUT(req: Request) {
  const settings = parseSettings(await req.json().catch(() => null));
  if (!settings) return Response.json({ error: "Those settings are out of range." }, { status: 400 });
  await saveSettings(settings);
  return Response.json(settings);
}
