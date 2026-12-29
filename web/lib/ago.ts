"use client";

import { useCallback, useEffect, useState } from "react";

import { useLocale, useT } from "@/components/MessagesProvider";

const MINUTE = 60_000;
const DAYS_AS_DATE = 30;

/**
 * Says how long ago something was, and keeps saying it right while the page stays open:
 * whoever uses it renders again twice a minute, without asking the server.
 */
export function useAgo(): (at: string | number | null | undefined) => string {
  const t = useT();
  const lang = useLocale();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), MINUTE / 2);
    return () => window.clearInterval(timer);
  }, []);
  return useCallback(
    (at) => {
      const then = new Date(at ?? Number.NaN).getTime();
      if (Number.isNaN(then)) return "–";
      const minutes = Math.floor((now - then) / MINUTE);
      if (minutes < 1) return t("time.justNow");
      if (minutes < 60) return t("time.minutesAgo", { n: minutes });
      if (minutes < 24 * 60) return t("time.hoursAgo", { n: Math.floor(minutes / 60) });
      const days = Math.floor(minutes / (24 * 60));
      return days < DAYS_AS_DATE ? t("time.daysAgo", { n: days }) : new Date(then).toLocaleDateString(lang);
    },
    [lang, now, t],
  );
}
