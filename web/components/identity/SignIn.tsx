"use client";

import { useCallback, useEffect, useState } from "react";

import { useT } from "@/components/MessagesProvider";
import { SpareKey } from "@/components/identity/SpareKey";
import { Button } from "@/components/ui/button";
import { signIn, signedInName, type Refusal, type SignInOptions } from "@/lib/contributor-sign-in";

type Act = (contributorId: string) => Promise<void> | void;

/** A sign-in that was refused, with what is needed to try it again. */
type Question = {
  name: string;
  act: Act;
  options: SignInOptions;
  error: Refusal;
  signedInAs?: string;
};

/** The contributor this browser is signed in as, or "" (also before the page is ready). */
export function useSignedInName(): string {
  const [name, setName] = useState("");
  useEffect(() => setName(signedInName()), []);
  return name;
}

/**
 * Do things as a contributor. `asContributor(name, act)` signs this browser in
 * and then runs `act`. When the sign-in needs an answer from the person,
 * <SignInPrompt> asks for it and runs `act` afterwards.
 */
export function useSignIn() {
  const [question, setQuestion] = useState<Question | null>(null);
  const [busy, setBusy] = useState(false);

  const asContributor = useCallback(async (name: string, act: Act, options: SignInOptions = {}) => {
    setBusy(true);
    try {
      const answer = await signIn(name, options);
      setQuestion(answer.ok ? null : { name, act, options, ...answer });
      if (answer.ok) await act(answer.contributorId);
    } finally {
      setBusy(false);
    }
  }, []);

  return { asContributor, busy, question };
}

export function SignInPrompt({ asContributor, busy, question }: ReturnType<typeof useSignIn>) {
  const t = useT();
  const [apiKey, setApiKey] = useState("");
  if (!question) return null;

  const { name, act, options, error, signedInAs } = question;
  const retry = (more: SignInOptions) => asContributor(name, act, { ...options, ...more });

  return (
    <section role="alert" className="space-y-4 rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 text-sm">
      <p>{t(`signIn.${error}`, { name, signedInAs: signedInAs ?? "" })}</p>

      {signedInAs && (
        <>
          <SpareKey name={signedInAs} />
          <Button type="button" disabled={busy} onClick={() => retry({ switching: true })}>
            {t("signIn.switchTo", { name })}
          </Button>
        </>
      )}

      {(error === "name_held" || error === "key_rejected") && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setApiKey("");
            void retry({ apiKey: apiKey.trim() });
          }}
        >
          <label className="flex-1 space-y-2">
            <span>{t("signIn.keyLabel", { name })}</span>
            <input
              type="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder="cc_..."
              autoComplete="off"
              autoFocus
              spellCheck={false}
              className="w-full rounded-xl border border-border/50 bg-background px-4 py-2 font-mono focus:outline-none focus:ring-2 focus:ring-ring"
            />
          </label>
          <Button type="submit" disabled={busy || !apiKey.trim()}>
            {t("signIn.useKey")}
          </Button>
        </form>
      )}
    </section>
  );
}
