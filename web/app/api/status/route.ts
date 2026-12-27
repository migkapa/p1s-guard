import { getStatus } from "@/lib/store";
export const dynamic = "force-dynamic";
export const GET = async () => Response.json(await getStatus());
