"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";

// TODO(legal): wording pending validation.
export const AGE_NOTICE_TEXT =
  "Jeu interdit aux mineurs. Jouer comporte des risques : endettement, isolement, dépendance. " +
  "Pour être aidé, appelez le 09 74 75 13 13 (appel non surtaxé).";

const ACK_STORAGE_KEY = "sp_age_ack_v1";

function hasAcknowledged(): boolean {
  try {
    return window.localStorage.getItem(ACK_STORAGE_KEY) === "1";
  } catch {
    return false; // storage blocked (private mode, WebView settings)
  }
}

// localStorage has no change events worth subscribing to here; the local
// "dismissed" state covers the confirmation within this page view.
const noSubscribe = () => () => {};

function rememberAcknowledged(): void {
  try {
    window.localStorage.setItem(ACK_STORAGE_KEY, "1");
  } catch {
    // Not persisted: the reminder simply shows again next visit.
  }
}

/**
 * Permanent 18+ / responsible-gambling footer on every page, plus a one-time
 * "I am 18 or older" confirmation on first visit. This is a reminder, not an
 * age verification.
 *
 * The bar is fixed to the bottom; its measured height is published as the
 * --legal-bar-h CSS variable so layouts (body padding, full-height pages)
 * never hide content behind it.
 */
export default function AgeNotice() {
  const barRef = useRef<HTMLDivElement>(null);
  // Server snapshot says "acknowledged" so the gate never renders during SSR
  // (no hydration mismatch); the client then reads the real value.
  const acknowledged = useSyncExternalStore(noSubscribe, hasAcknowledged, () => true);
  const [dismissed, setDismissed] = useState(false);
  const showGate = !acknowledged && !dismissed;

  useEffect(() => {
    const bar = barRef.current;
    if (!bar) return;
    const publish = () =>
      document.documentElement.style.setProperty("--legal-bar-h", `${bar.offsetHeight}px`);
    publish();
    const observer = new ResizeObserver(publish);
    observer.observe(bar);
    return () => observer.disconnect();
  }, []);

  function confirm() {
    rememberAcknowledged();
    setDismissed(true);
  }

  return (
    <>
      <div
        ref={barRef}
        role="note"
        className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 px-3 py-1.5 text-center text-[10px] leading-snug text-muted-foreground backdrop-blur"
      >
        <span className="mr-1 inline-flex h-4 items-center rounded bg-red-600 px-1 font-bold text-white">18+</span>
        {AGE_NOTICE_TEXT}
      </div>

      {showGate && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="age-gate-title"
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 px-4"
        >
          <div className="w-full max-w-sm rounded-2xl border border-border bg-card p-6 text-center shadow-lg">
            <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-red-600 text-sm font-bold text-white">
              18+
            </div>
            <h2 id="age-gate-title" className="mb-2 text-base font-semibold text-foreground">
              Réservé aux personnes majeures
            </h2>
            <p className="mb-5 text-xs leading-relaxed text-muted-foreground">{AGE_NOTICE_TEXT}</p>
            <button
              onClick={confirm}
              autoFocus
              className="w-full rounded-xl bg-blue-600 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-blue-700"
            >
              J&apos;ai 18 ans ou plus
            </button>
          </div>
        </div>
      )}
    </>
  );
}
