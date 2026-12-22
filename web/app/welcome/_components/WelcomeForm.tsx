"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { SignInPrompt, useSignIn } from "@/components/identity/SignIn";
import { SpareKey } from "@/components/identity/SpareKey";
import { Button } from "@/components/ui/button";

type Props = {
  initialName: string;
};

export function WelcomeForm({ initialName }: Props) {
  const router = useRouter();
  const [name, setName] = useState(initialName);
  const [welcomed, setWelcomed] = useState("");
  const session = useSignIn();

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setWelcomed("");
    void session.asContributor(name.trim(), (contributorId) => {
      setWelcomed(contributorId);
      router.refresh();
    });
  }

  return (
    <div className="space-y-4">
      <form onSubmit={handleSubmit} className="space-y-4">
        <label className="block space-y-2">
          <span className="text-sm font-medium">What would you like to be called here?</span>
          <input
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={80}
            autoFocus
            disabled={session.busy}
            className="w-full rounded border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
            placeholder="a name you respond to"
          />
        </label>

        <div className="flex items-center gap-3">
          <Button type="submit" disabled={session.busy || !name.trim()}>
            {session.busy ? "Welcoming..." : "Be welcomed"}
          </Button>
          {welcomed ? <span className="text-sm text-green-700">Welcome, {welcomed}.</span> : null}
        </div>
      </form>
      <SignInPrompt {...session} />
      {welcomed ? <SpareKey name={welcomed} /> : null}
    </div>
  );
}
