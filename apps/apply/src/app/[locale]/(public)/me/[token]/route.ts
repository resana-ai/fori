import { render, receive } from "@/mobile/render";
import page from "./screen";
type Context = { params: Promise<{ locale: string; token: string }> };
export async function GET(request: Request, context: Context) {
  return render(request, await context.params, "portal", page);
}
export async function POST(request: Request, context: Context) {
  return receive(request, await context.params, "portal");
}
