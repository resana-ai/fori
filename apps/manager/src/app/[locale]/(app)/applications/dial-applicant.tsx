"use client";

import { Button } from "@resana/ui/button";
import { Phone } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState, useTransition } from "react";
import { dialApplicant } from "./actions";

export function DialApplicant({ id }: { id: string }) {
  const t = useTranslations("applications");
  const [pending, start] = useTransition();
  const [link, setLink] = useState<{ tel: string; until: number } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!link) return;
    const reset = () => setLink(null);
    const timeout = window.setTimeout(reset, Math.max(0, link.until - Date.now()));
    window.addEventListener("pagehide", reset);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener("pagehide", reset);
    };
  }, [link]);
  if (link)
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <Button asChild size="sm">
          <a
            href={link.tel}
            onClick={(event) => {
              if (Date.now() > link.until) {
                event.preventDefault();
                setLink(null);
              }
            }}
          >
            <Phone aria-hidden />
            {t("dial")}
          </a>
        </Button>
        <span className="text-xs text-muted" role="status">
          {t("dialHint")}
        </span>
      </span>
    );
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button
        variant="outline"
        size="sm"
        loading={pending}
        onClick={() =>
          start(async () => {
            setFailed(false);
            try {
              const result = await dialApplicant(id);
              if (result) setLink(result);
              else setFailed(true);
            } catch {
              setFailed(true);
            }
          })
        }
      >
        <Phone aria-hidden />
        {t("call")}
      </Button>
      {failed ? (
        <span role="alert" className="text-xs text-muted">
          {t("noDial")}
        </span>
      ) : null}
    </span>
  );
}
