"use server";

import type { ActionResult } from "@/lib/action-result";
import { settle } from "@/lib/actions";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { ifMatch } from "@/lib/api/server";

export async function saveCapacity(
  branch: string,
  version: number,
  items: components["schemas"]["CapacityTemplateIn"][],
): Promise<ActionResult<{ created: number; retired: number }>> {
  if (
    typeof branch !== "string" ||
    !/^[a-zA-Z0-9_-]{1,96}$/.test(branch) ||
    !Number.isSafeInteger(version) ||
    version < 0
  ) {
    throw new Error("Invalid branch reference");
  }
  const result = await (
    await api()
  ).PUT("/v1/branches/{branch_id}/capacity-templates", {
    params: { path: { branch_id: branch } },
    headers: ifMatch(version),
    body: { items },
  });
  const answer = await settle(result);
  if (!answer.ok) return answer;
  if (!result.data) throw new Error("Missing capacity confirmation");
  return { ok: true, data: { created: result.data.slots_created, retired: result.data.slots_removed } };
}
