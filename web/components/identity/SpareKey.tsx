"use client";

import { useState } from "react";

import { useT } from "@/components/MessagesProvider";
import { Button } from "@/components/ui/button";
import { errorText } from "@/lib/error-text";

/** A new API key, which nobody can see again once the page is left. */
export function KeyShownOnce({ apiKey }: { apiKey: string }) {
  const t = useT();
  return (
    <div className="space-y-2 text-sm">
      <p className="text-amber-700 dark:text-amber-300">{t("signIn.shownOnce")}</p>
      <div className="flex items-center gap-2">
        <code className="flex-1 select-all break-all rounded-md bg-muted/40 px-3 py-2 text-xs">{apiKey}</code>
        <Button type="button" variant="outline" size="sm" onClick={() => navigator.clipboard?.writeText(apiKey)}>
          {t("signIn.copy")}
        </Button>
      </div>
    </div>
  );
}

/**
 * Offer the signed-in contributor a second key to keep. The browser's own key
 * is hidden from page scripts, so it cannot be shown; a spare can.
 */
export function SpareKey({ name }: { name: string }) {
  const t = useT();
  const [apiKey, setApiKey] = useState("");
  const [error, setError] = useState("");

  async function make() {
    setError("");
    try {
      const response = await fetch("/api/auth/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contributor_id: name, label: "spare" }),
      });
      if (response.ok) setApiKey((await response.json()).api_key);
      else setError(await errorText(response, t("signIn.api_unavailable")));
    } catch {
      setError(t("signIn.api_unavailable"));
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <p className="text-muted-foreground">{t("signIn.keepKey", { name })}</p>
      {apiKey ? (
        <KeyShownOnce apiKey={apiKey} />
      ) : (
        <Button type="button" variant="outline" onClick={make}>
          {t("signIn.makeSpare")}
        </Button>
      )}
      {error && <p className="text-destructive">{error}</p>}
    </div>
  );
}
