import { render } from "@/mobile/render";
import page from "./screen";
type Context = { params: Promise<{ locale: string; code: string }> };
export async function GET(request: Request, context: Context) {
  return render(request, await context.params, "ad", page);
}
