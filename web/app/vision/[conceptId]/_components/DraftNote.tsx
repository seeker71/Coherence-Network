import type { Translator } from "@/lib/i18n";
import type { Wording } from "@/lib/types/vision";

const MAKERS: Array<[RegExp, string]> = [
  [/hy-mt3/i, "Hy-MT3"],
  [/claude/i, "Claude"],
];

/** Says that a machine made this wording, who that was, and where a better word can be left. */
export function DraftNote({
  wording,
  t,
  onImage,
  invite,
}: {
  wording: Wording | null;
  t: Translator;
  onImage: boolean;
  /** The page has a place for voices to link to. */
  invite: boolean;
}) {
  if (wording?.author_type !== "translation_machine") return null;
  const maker = MAKERS.filter(([name]) => name.test(wording.translator_model ?? ""))
    .map(([, shown]) => shown)
    .join(" & ");
  return (
    <p className={`text-sm ${onImage ? "text-stone-300" : "text-muted-foreground"}`}>
      {maker ? t("vision.draftBy", { maker }) : t("vision.draftByMachine")}
      {invite && (
        <>
          {" "}
          <a href="#voices" className="underline underline-offset-4 hover:text-amber-300 transition-colors">
            {t("vision.draftInvite")}
          </a>
        </>
      )}
    </p>
  );
}
