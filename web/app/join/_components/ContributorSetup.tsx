"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useT } from "@/components/MessagesProvider";
import { SignInPrompt, useSignIn } from "@/components/identity/SignIn";
import { signedInName } from "@/lib/contributor-sign-in";
import { SpareKey } from "@/components/identity/SpareKey";
import { CONTRIBUTOR_KEY, NAME_KEY, readIdentity } from "@/lib/identity";

export function ContributorSetup() {
  const t = useT();
  const [contributorId, setContributorId] = useState("");
  const [joined, setJoined] = useState(false);
  const session = useSignIn();

  useEffect(() => setContributorId(signedInName() || readIdentity().contributorId), []);

  const chooseName = () =>
    session.asContributor(contributorId.trim(), (id) => {
      setContributorId(id);
      localStorage.setItem("coherence_contributor_id", id);
      localStorage.setItem(CONTRIBUTOR_KEY, id);
      localStorage.setItem(NAME_KEY, id);
      setJoined(true);
    });

  return (
    <div className="space-y-8">
      {!joined && (
        <section className="rounded-2xl border border-amber-500/30 bg-amber-900/5 p-6 space-y-4">
          <h2 className="text-lg font-light text-stone-300">{t("join.step1Title")}</h2>
          <p className="text-sm text-stone-400">{t("join.step1Body")}</p>
          <div className="flex gap-2">
            <input
              value={contributorId}
              onChange={(e) => setContributorId(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
              placeholder={t("join.step1Placeholder")}
              className="flex-1 px-3 py-2 bg-stone-900/50 border border-stone-800/40 rounded-xl text-sm text-stone-300 focus:outline-none focus:border-amber-500/30"
            />
            <button
              onClick={chooseName}
              disabled={session.busy || !contributorId.trim()}
              className="px-5 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300/90 hover:bg-amber-500/20 transition-all text-sm font-medium disabled:opacity-40"
            >
              {session.busy ? t("join.step1Registering") : t("join.step1Register")}
            </button>
          </div>
        </section>
      )}

      {joined && (
        <section className="rounded-2xl border border-emerald-800/20 bg-emerald-900/5 p-6 space-y-4">
          <h2 className="text-lg font-light text-emerald-300">{t("join.step4Title")}</h2>
          <p className="text-sm text-stone-400">
            {t("join.step4ContributorLabel")} <span className="text-stone-300 font-medium">{contributorId}</span>
          </p>
          <SpareKey name={contributorId} />
          <div className="flex flex-wrap gap-3 pt-4 border-t border-stone-800/20">
            <Link href="/ideas/new"
              className="px-5 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300/90 hover:bg-amber-500/20 transition-all text-sm font-medium">
              {t("ideas.shareIt")}
            </Link>
            <Link href="/vision"
              className="px-5 py-2.5 rounded-xl border border-stone-800/40 text-stone-500 hover:text-stone-300 transition-all text-sm">
              {t("join.step4BrowseConcepts")}
            </Link>
          </div>
        </section>
      )}

      <SignInPrompt {...session} />
    </div>
  );
}
