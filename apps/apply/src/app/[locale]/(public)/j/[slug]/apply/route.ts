import { render, receive } from "@/mobile/render";
import page from "./screen";
type Context = { params: Promise<{ locale: string; slug: string }> };
export async function GET(request: Request, context: Context) {
  return render(request, await context.params, "apply", page);
}
export async function POST(request: Request, context: Context) {
  return receive(request, await context.params, "apply");
}
