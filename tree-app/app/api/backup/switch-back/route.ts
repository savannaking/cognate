import { passOn } from "@/lib/api";

export const POST = (req: Request) => passOn(req, "/backup/switch-back");
