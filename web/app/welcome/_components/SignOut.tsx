"use client";

import { useT } from "@/components/MessagesProvider";
import { SpareKey } from "@/components/identity/SpareKey";
import { Button } from "@/components/ui/button";

/** Opens first, so that a spare key is offered before this browser lets go of its own. */
export function SignOut({ name }: { name: string }) {
  const t = useT();
  return (
    <details className="text-sm">
      <summary className="cursor-pointer underline">{t("signIn.signOut")}</summary>
      <div className="mt-3 space-y-4">
        <SpareKey name={name} />
        <form method="post" action="/session/logout">
          <Button type="submit" variant="destructive">
            {t("signIn.signOut")}
          </Button>
        </form>
      </div>
    </details>
  );
}
