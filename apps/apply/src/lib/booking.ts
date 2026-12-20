import type { BookingView } from "./types";

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function bookingAttempt(value?: string) {
  return value && uuid.test(value) ? value : null;
}

export function booked(booking?: Partial<BookingView> | null) {
  return Boolean(
    booking?.booking_id && booking.slot?.slot_id && ["booked", "confirmed"].includes(booking.status ?? ""),
  );
}

export function bookingState(
  booking: BookingView | null | undefined,
  notice: string | undefined,
  error: string | undefined,
  now: number,
) {
  const receipt = booked(booking);
  const expired = booking?.status === "held" && !!booking.hold_expires_at && Date.parse(booking.hold_expires_at) <= now;
  const held = booking?.status === "held" && !expired;
  const collision = error === "slot_full" || error === "seat_taken" || error === "hold_expired" || expired;
  const inProgress =
    error === "active_booking_exists" || error === "idempotency_in_progress" || error === "booking_unknown";
  return {
    receipt,
    held,
    alternatives: !receipt && !held && collision,
    notice: notice === "booked" && !receipt ? undefined : notice,
    error:
      receipt && (collision || inProgress)
        ? undefined
        : expired
          ? "hold_expired"
          : inProgress && !held
            ? "booking_unknown"
            : inProgress
              ? undefined
              : error,
  };
}
