import { afterEach, expect, it, vi } from "vitest";
import { book } from "../app/[locale]/(public)/actions";
import { bookingState } from "./booking";
import type { BookingView } from "./types";

const jar = { get: vi.fn(), set: vi.fn(), delete: vi.fn() };
vi.mock("next/headers", () => ({ headers: async () => new Headers(), cookies: async () => jar }));
vi.mock("next/server", () => ({ connection: async () => undefined }));
vi.mock("next/navigation", () => ({
  redirect: (path: string) => {
    throw new Error(path);
  },
}));
vi.mock("next-intl/server", () => ({ getLocale: async () => "en" }));

afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

const attempt = crypto.randomUUID();
const booking = { booking_id: "bkg_1", status: "booked", slot: { slot_id: "slt_1" } } as BookingView;
function form() {
  const data = new FormData();
  data.set("_idem", attempt);
  data.set("token", "person_abc");
  data.set("slot_id", "slt_1");
  return data;
}

it("does not attempt confirmation when another person took the last seat", async () => {
  const send = vi.fn(async () =>
    Response.json({ type: "about:blank", code: "slot_full", status: 409 }, { status: 409 }),
  );
  vi.stubGlobal("fetch", send);
  await expect(book(form())).rejects.toThrow("/en/me/person_abc?error=slot_full");
  expect(send).toHaveBeenCalledTimes(1);
  expect(bookingState(null, "booked", "slot_full", 0)).toMatchObject({ alternatives: true, notice: undefined });
});

it("resumes a lost confirmation only on explicit retry with the same two distinct keys", async () => {
  const keys: (string | null)[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    keys.push(request.headers.get("idempotency-key"));
    if (keys.length === 2) throw new Error("lost acknowledgement");
    return Response.json(keys.length % 2 ? { hold_token: "sensitive" } : booking);
  });
  await expect(book(form())).rejects.toThrow("?error=booking_unknown");
  expect(keys).toEqual([attempt, attempt + ":confirm"]);
  expect(jar.set).toHaveBeenCalledWith(
    "fori_booking_attempt",
    JSON.stringify(["slt_1", attempt]),
    expect.objectContaining({ httpOnly: true }),
  );
  await expect(book(form())).rejects.toThrow("?notice=booked");
  expect(keys).toEqual([attempt, attempt + ":confirm", attempt, attempt + ":confirm"]);
  expect(jar.delete).toHaveBeenCalledWith("fori_booking_attempt");
  expect(bookingState(booking, undefined, "booking_unknown", 0)).toMatchObject({ receipt: true, error: undefined });
});

it("does not announce success for another slot", async () => {
  const send = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ hold_token: "sensitive" }))
    .mockResolvedValueOnce(Response.json({ ...booking, slot: { slot_id: "different" } }));
  vi.stubGlobal("fetch", send);
  await expect(book(form())).rejects.toThrow("?error=booking_unknown");
});

it("does not create a new key for an invalid attempt", async () => {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  const data = form();
  data.delete("_idem");
  await expect(book(data)).rejects.toThrow("?error=invalid_booking_request");
  expect(send).not.toHaveBeenCalled();
});

it("expires a hold before the scheduled cleanup runs", () => {
  const held = { ...booking, status: "held", hold_expires_at: new Date(100).toISOString() };
  expect(bookingState(held, "booked", "booking_unknown", 99)).toMatchObject({
    notice: undefined,
    held: true,
    alternatives: false,
  });
  expect(bookingState(held, "booked", undefined, 100)).toMatchObject({
    notice: undefined,
    held: false,
    alternatives: true,
    error: "hold_expired",
  });
});
