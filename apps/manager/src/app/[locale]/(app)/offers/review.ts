import { getLocale } from "next-intl/server";
import { api } from "@/lib/api/client";
import { optional } from "@/lib/api/server";
import { formatter } from "@/lib/format";
import { payLine, type PayView } from "@/lib/pay";
import { payWords } from "@/lib/pay-words";
import type { Draft } from "./send-form";

export interface OfferView {
  id: string;
  applicant: { first_name: string; phone_last4: string } | null;
  branch: { name: string };
  role_title: string;
  shift_label: string;
  pay: PayView;
  start_date: string;
  status: string;
  start_status: string;
  expires_at: string | null;
  review: Draft["review"];
}

export async function readyOffers(applicationId?: string, batchId?: string): Promise<Draft[]> {
  const f = formatter(await getLocale());
  const words = await payWords();
  const client = await api();
  const ready = optional(
    await client.GET("/v1/offers", {
      params: { query: { ready: true, application_id: applicationId, batch_id: batchId } },
    }),
  ) as unknown as OfferView[] | null;
  return (ready ?? [])
    .filter((o) => o.review)
    .map((o) => ({
      id: o.id,
      review: o.review,
      name: o.applicant?.first_name ?? "",
      phone: o.applicant?.phone_last4 ?? "",
      branch: o.branch.name,
      role: o.role_title,
      shift: o.shift_label,
      pay: payLine(o.pay, f, words),
      start: f.date(o.start_date),
    }));
}
