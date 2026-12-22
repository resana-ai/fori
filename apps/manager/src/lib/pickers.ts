"use server";

import type { Found, Hits } from "@/components/record-picker";
import { api } from "./api/client";
import { unwrap } from "./api/server";

const words = (q: string) => (typeof q === "string" ? q.slice(0, 100) || undefined : undefined);

const branch = (b: { id: string; code: string; name: string }): Found => ({ id: b.id, label: b.name, note: b.code });
const need = (r: { id: string; title: string }): Found => ({ id: r.id, label: r.title, note: r.id.slice(-6) });

/** Branches for a picker: searched in the database, with the rights of the person who types. */
export async function findBranches(q: string, cursor?: string): Promise<Hits> {
  const page = unwrap(
    await (await api()).GET("/v1/branches", { params: { query: { q: words(q), cursor, limit: 20 } } }),
  );
  return { items: page.items.map(branch), total: page.total ?? null, next: page.next_cursor ?? null };
}

export async function findActiveBranches(q: string, cursor?: string): Promise<Hits> {
  const query = { q: words(q), cursor, status: "active", limit: 20 } as const;
  const page = unwrap(await (await api()).GET("/v1/branches", { params: { query } }));
  return { items: page.items.map(branch), total: page.total ?? null, next: page.next_cursor ?? null };
}

export async function findRequisitions(q: string, cursor?: string): Promise<Hits> {
  const page = unwrap(
    await (await api()).GET("/v1/requisitions", { params: { query: { q: words(q), cursor, limit: 20 } } }),
  );
  return { items: page.items.map(need), total: page.total ?? null, next: page.next_cursor ?? null };
}

/** The entry an address names, or null when this person may not open it. */
export async function branchById(id: string): Promise<Found | null> {
  const { data } = await (await api()).GET("/v1/branches/{branch_id}", { params: { path: { branch_id: id } } });
  return data ? branch(data) : null;
}

export async function requisitionById(id: string): Promise<Found | null> {
  const path = { requisition_id: id };
  const { data } = await (await api()).GET("/v1/requisitions/{requisition_id}", { params: { path } });
  return data ? need(data) : null;
}
