import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MessagesProvider } from "@/components/MessagesProvider";
import { SignInPrompt } from "@/components/identity/SignIn";
import { signedInName, type Refusal } from "@/lib/contributor-sign-in";
import { errorText } from "@/lib/error-text";
import { BUNDLES } from "@/messages/manifest";

afterEach(() => vi.unstubAllGlobals());

describe("errorText", () => {
  const refusal = (body: string) => new Response(body, { status: 422 });

  it("reads a sentence, a list of refused fields, and falls back for anything else", async () => {
    expect(await errorText(refusal('{"detail":"Not yours."}'), "Failed")).toBe("Not yours.");
    const fields = { detail: [{ msg: "Value error, unsupported provider 'x'" }, { msg: "Field required" }] };
    expect(await errorText(refusal(JSON.stringify(fields)), "Failed")).toBe("unsupported provider 'x'; Field required");
    for (const body of ["{}", "null", '{"detail":[]}', "<html>"]) {
      expect(await errorText(refusal(body), "Failed")).toBe("Failed");
    }
  });
});

describe("signedInName", () => {
  it("reads the name cookie, whatever characters the name holds", () => {
    vi.stubGlobal("document", { cookie: "NEXT_LOCALE=de; coh_contributor_name=Ana%20Mar%C3%ADa" });
    expect(signedInName()).toBe("Ana María");
    vi.stubGlobal("document", { cookie: "" });
    expect(signedInName()).toBe("");
  });
});

describe("SignInPrompt", () => {
  function prompt(error: Refusal, signedInAs?: string) {
    const question = { name: "alice", act: () => {}, options: {}, error, signedInAs };
    const session = { asContributor: async () => {}, busy: false, question };
    return renderToStaticMarkup(
      createElement(
        MessagesProvider,
        { lang: "en", messages: BUNDLES.en, fallback: BUNDLES.en, children: createElement(SignInPrompt, session) },
      ),
    );
  }

  it("offers a spare key before a switch away from another name", () => {
    const html = prompt("signed_in", "bob");
    expect(html).toContain("signed in as bob");
    expect(html.indexOf("Make a spare key")).toBeGreaterThan(-1);
    expect(html.indexOf("Make a spare key")).toBeLessThan(html.indexOf("Switch to alice"));
  });

  it("asks for the key of a held name, and for nothing when the network is away", () => {
    expect(prompt("name_held")).toContain('type="password"');
    expect(prompt("key_rejected")).toContain('type="password"');
    expect(prompt("api_unavailable")).not.toContain("<button");
  });
});
