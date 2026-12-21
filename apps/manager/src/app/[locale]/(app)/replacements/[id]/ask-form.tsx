"use client";

import { Badge } from "@resana/ui/badge";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionForm, SubmitButton } from "@/components/action-form";
import { AppLink } from "@/components/app-link";
import { Status } from "@/components/status";
import { askPeople } from "../actions";

export interface Person {
  id: string;
  name: string;
  phone: string;
  status: string;
  facts: { text: string; good: boolean }[];
}

/** The people who could take the seat; the manager ticks whom to ask, nobody is ticked for them. */
export function AskForm({ id, people, most }: { id: string; people: Person[]; most: number }) {
  const t = useTranslations("replacements");
  const [chosen, setChosen] = useState<string[]>([]);
  const toggle = (person: string) =>
    setChosen((now) => (now.includes(person) ? now.filter((x) => x !== person) : [...now, person]));
  return (
    <ActionForm
      action={askPeople}
      onSuccess={() => setChosen([])}
      className="flex flex-col gap-4"
      aria-label={t("candidates")}
    >
      <input type="hidden" name="replacement_id" value={id} />
      <input type="hidden" name="expected_count" value={chosen.length} />
      <ul className="divide-y divide-line">
        {people.map((person) => (
          <li key={person.id} className="flex items-start gap-3 py-3">
            <input
              type="checkbox"
              name="application_ids"
              value={person.id}
              checked={chosen.includes(person.id)}
              disabled={!chosen.includes(person.id) && chosen.length >= most}
              onChange={() => toggle(person.id)}
              aria-label={t("select", { name: person.name })}
              className="mt-0.5 size-5 shrink-0 accent-[var(--color-product)]"
            />
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <p className="flex flex-wrap items-center gap-2">
                <AppLink href={`/applications/${person.id}`} className="font-medium hover:underline">
                  <bdi>{person.name}</bdi>
                </AppLink>
                <span className="text-sm text-muted" dir="ltr">
                  …{person.phone}
                </span>
                <Status value={person.status} />
              </p>
              <ul className="flex flex-wrap gap-1.5">
                {person.facts.map((fact) => (
                  <li key={fact.text}>
                    <Badge tone={fact.good ? "product" : "neutral"}>{fact.text}</Badge>
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ul>
      <p className="text-sm text-muted">{t("askHint")}</p>
      <SubmitButton disabled={chosen.length === 0} className="self-start">
        {t("ask", { count: chosen.length })}
      </SubmitButton>
    </ActionForm>
  );
}
