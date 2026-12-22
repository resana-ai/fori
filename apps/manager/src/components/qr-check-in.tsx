"use client";

import { Button } from "@resana/ui/button";
import { Camera, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { FormAction } from "@/lib/action-result";
import { ActionForm } from "./action-form";

type Detected = { rawValue: string };
type Detector = { detect: (source: HTMLVideoElement) => Promise<Detected[]> };
type DetectorClass = new (options: { formats: string[] }) => Detector;

function detectorClass(): DetectorClass | undefined {
  return (window as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
}

const never = () => () => {};
const canScan = () => Boolean(detectorClass() && navigator.mediaDevices?.getUserMedia);

/**
 * Checks an applicant in by scanning the QR on their phone with this phone's camera
 * (BarcodeDetector). Hidden where the browser has no detector; the four-digit code and tapping
 * the name always work.
 */
export function QrCheckIn({ slotId, action }: { slotId: string; action: FormAction }) {
  const t = useTranslations("today");
  // false on the server and during hydration, then what this browser can do
  const supported = useSyncExternalStore(never, canScan, () => false);
  const [scanning, setScanning] = useState(false);
  const [denied, setDenied] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const token = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const Detector = detectorClass();
    if (!scanning || !Detector) return;
    const detector = new Detector({ formats: ["qr_code"] });
    let stream: MediaStream | undefined;
    let timer: number | undefined;
    let stopped = false;
    const tick = async (el: HTMLVideoElement) => {
      if (stopped) return;
      const [code] = await detector.detect(el).catch(() => []);
      if (code?.rawValue && token.current) {
        token.current.value = code.rawValue;
        token.current.form?.requestSubmit();
        setScanning(false);
        return;
      }
      timer = window.setTimeout(() => void tick(el), 250);
    };
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        const el = video.current;
        if (stopped || !el) return;
        el.srcObject = stream;
        await el.play();
        void tick(el);
      } catch {
        setDenied(true);
        setScanning(false);
      }
    })();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      for (const track of stream?.getTracks() ?? []) track.stop();
    };
  }, [scanning]);

  if (!supported) return null;
  return (
    <div className="flex flex-col gap-3">
      <ActionForm action={action} aria-label={t("scan")}>
        <input type="hidden" name="slot_id" value={slotId} />
        <input ref={token} type="hidden" name="qr_token" />
      </ActionForm>
      {scanning ? (
        <>
          <video
            ref={video}
            muted
            playsInline
            aria-label={t("scanHint")}
            className="aspect-square w-full max-w-xs rounded-card border border-line bg-black object-cover"
          />
          <p className="text-sm text-muted">{t("scanHint")}</p>
          <Button type="button" variant="outline" className="self-start" onClick={() => setScanning(false)}>
            <X aria-hidden /> {t("scanStop")}
          </Button>
        </>
      ) : (
        <Button
          type="button"
          variant="outline"
          className="self-start"
          onClick={() => {
            setDenied(false);
            setScanning(true);
          }}
        >
          <Camera aria-hidden /> {t("scan")}
        </Button>
      )}
      {denied ? <p className="text-sm text-danger-fg">{t("cameraDenied")}</p> : null}
    </div>
  );
}
