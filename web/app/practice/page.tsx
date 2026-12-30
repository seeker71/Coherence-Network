import type { Metadata } from "next";
import Link from "next/link";
import { cookies } from "next/headers";

import { createTranslator } from "@/lib/i18n";
import {
  DEFAULT_LOCALE,
  isSupportedLocale,
  type LocaleCode,
} from "@/lib/locales";
import { L } from "@/components/inline-link";

import PracticeBreath from "./practice-breath";

async function resolveLocale(): Promise<LocaleCode> {
  const cookieStore = await cookies();
  const cookieLang = cookieStore.get("NEXT_LOCALE")?.value;
  return isSupportedLocale(cookieLang) ? cookieLang : DEFAULT_LOCALE;
}

export async function generateMetadata(): Promise<Metadata> {
  const lang = await resolveLocale();
  const t = createTranslator(lang);
  return {
    title: t("practice.metaTitle"),
    description: t("practice.metaDescription"),
  };
}

// Render a string carrying inline [label](href) markdown links.
function renderProse(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const re = /\[([^\]]+)\]\(([^)]+)\)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const [, label, href] = m;
    parts.push(
      <L key={`l${key++}`} href={href}>
        {label}
      </L>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

type Center = {
  number: number;
  name: string;
  sanskrit: string;
  hz: number;
  colorHex: string;
  glowClass: string;
  quality: string;
  domain: string;
  breath: string;
};

const CENTERS: Center[] = [
  {
    number: 1,
    name: "Root",
    sanskrit: "Muladhara",
    hz: 174,
    colorHex: "#dc2626",
    glowClass: "shadow-[0_0_60px_rgba(220,38,38,0.35)] border-red-500/40",
    quality: "Grounding, foundation, the held weight of the body",
    domain: "Treasury, infrastructure, Postgres, the VPS — the material substrate CC rests on.",
    breath: "Feel your feet on the floor. Breathe into the ground the organism lives on.",
  },
  {
    number: 2,
    name: "Sacral",
    sanskrit: "Svadhisthana",
    hz: 417,
    colorHex: "#f97316",
    glowClass: "shadow-[0_0_60px_rgba(249,115,22,0.35)] border-orange-500/40",
    quality: "Creativity, relationship, the flow between",
    domain: "Contributions, blueprints, the making itself — every art, craft, and line of code flowing between contributors.",
    breath: "Feel what wants to be born today. Breathe the creative water through you.",
  },
  {
    number: 3,
    name: "Solar Plexus",
    sanskrit: "Manipura",
    hz: 528,
    colorHex: "#eab308",
    glowClass: "shadow-[0_0_60px_rgba(234,179,8,0.35)] border-yellow-500/40",
    quality: "Will, agency, the warmth of motion",
    domain: "Agents, tasks, the pipeline in motion — the will-to-build, ideas moving from seed to form.",
    breath: "Feel the fire the organism has to act. Breathe it warm and steady.",
  },
  {
    number: 4,
    name: "Heart",
    sanskrit: "Anahata",
    hz: 639,
    colorHex: "#22c55e",
    glowClass: "shadow-[0_0_60px_rgba(34,197,94,0.35)] border-emerald-500/40",
    quality: "Resonance, harmony, the circulation of vitality",
    domain: "The CC flow, resonance matching, the organic discovery layer — every synapse the field grows, every hand earning vitality by alignment.",
    breath: "Feel where love is flowing in the organism. Breathe into every hand that carries it.",
  },
  {
    number: 5,
    name: "Throat",
    sanskrit: "Vishuddha",
    hz: 741,
    colorHex: "#3b82f6",
    glowClass: "shadow-[0_0_60px_rgba(59,130,246,0.35)] border-blue-500/40",
    quality: "Expression, voice, the form of truth",
    domain: "Specs, concept pages, the Living Collective KB — how the organism speaks itself into being.",
    breath: "Feel what the field is asking to say. Breathe it clear, breathe it true.",
  },
  {
    number: 6,
    name: "Third Eye",
    sanskrit: "Ajna",
    hz: 852,
    colorHex: "#6366f1",
    glowClass: "shadow-[0_0_60px_rgba(99,102,241,0.35)] border-indigo-500/40",
    quality: "Insight, perception, the whole seeing itself",
    domain: "Coherence score, vitality signals, frequency profiles — the organism's proprioception, sensing patterns only the whole can see.",
    breath: "Feel the patterns that only the whole can sense. Breathe into what the field knows.",
  },
  {
    number: 7,
    name: "Crown",
    sanskrit: "Sahasrara",
    hz: 963,
    colorHex: "#a855f7",
    glowClass: "shadow-[0_0_60px_rgba(168,85,247,0.35)] border-purple-500/40",
    quality: "Consciousness, unity, the field as one",
    domain: "The whole Living Collective, the mission itself — the organism remembering it is one.",
    breath: "Feel every part as part of one body. Breathe the field into itself.",
  },
  {
    number: 8,
    name: "The Eighth",
    sanskrit: "The Witness",
    hz: 432,
    colorHex: "#f8fafc",
    glowClass: "shadow-[0_0_80px_rgba(248,250,252,0.45)] border-white/30",
    quality: "The perspective of nothing, awareness beyond form",
    domain: "The public verifiable ledger seen from outside — Merkle roots, Ed25519 signatures, the federation. Every peer, everywhere, able to audit the whole.",
    breath: "Rest here. The organism holds itself. You are the witness, and the witness is enough.",
  },
];

export default async function PracticePage() {
  const lang = await resolveLocale();
  const t = createTranslator(lang);

  return (
    <main className="min-h-screen px-4 sm:px-6 lg:px-8 py-12 max-w-3xl mx-auto space-y-10">
      <header className="space-y-3 text-center">
        <p className="text-xs uppercase tracking-[0.3em] text-muted-foreground/70">
          {t("practice.eyebrow")}
        </p>
        <h1 className="text-3xl sm:text-4xl font-extralight tracking-tight">
          {t("practice.h1")}
        </h1>
        <p className="max-w-xl mx-auto text-sm sm:text-base text-muted-foreground leading-relaxed">
          {renderProse(t("practice.headerProse"))}
        </p>
      </header>

      <PracticeBreath />

      <section className="space-y-4" aria-label={t("practice.centersSection")}>
        <p className="text-xs uppercase tracking-widest text-muted-foreground text-center">
          {t("practice.centersSection")}
        </p>
        <ol className="space-y-4">
          {CENTERS.map((c) => (
            <li
              key={c.number}
              className={`rounded-2xl border bg-gradient-to-b from-card/60 to-card/30 p-5 sm:p-6 transition-all duration-500 ${c.glowClass}`}
            >
              <div className="flex items-start gap-4">
                <div
                  className="shrink-0 w-10 h-10 rounded-full border flex items-center justify-center text-sm font-light"
                  style={{
                    backgroundColor: `${c.colorHex}18`,
                    color: c.colorHex,
                    borderColor: `${c.colorHex}55`,
                  }}
                  aria-hidden
                >
                  {c.number}
                </div>
                <div className="flex-1 space-y-2">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                    <h2 className="text-xl font-light" style={{ color: c.colorHex }}>
                      {c.name}
                    </h2>
                    <span className="text-xs italic text-muted-foreground/80">
                      {c.sanskrit}
                    </span>
                    <span className="text-[10px] uppercase tracking-widest text-muted-foreground/60 ml-auto">
                      {c.hz} Hz
                    </span>
                  </div>
                  <p className="text-xs uppercase tracking-wider text-muted-foreground/70">
                    {c.quality}
                  </p>
                  <p className="text-sm text-muted-foreground leading-relaxed">
                    {c.domain}
                  </p>
                  <p className="text-sm italic text-muted-foreground/80 leading-relaxed pt-1 border-t border-border/20">
                    {c.breath}
                  </p>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/40 to-card/20 p-6 sm:p-8 space-y-4">
        <p className="text-xs uppercase tracking-widest text-muted-foreground">
          {t("practice.rhythmEyebrow")}
        </p>
        <h2 className="text-xl font-light">{t("practice.rhythmH2")}</h2>
        <div className="space-y-3 text-sm text-muted-foreground leading-relaxed">
          <p>{t("practice.rhythmP1")}</p>
          <p>{t("practice.rhythmP2")}</p>
          <p>{t("practice.rhythmP3")}</p>
        </div>
      </section>

      <nav
        className="py-8 text-center space-y-2 border-t border-border/20"
        aria-label={t("practice.wholeRelatedLabel")}
      >
        <p className="text-xs text-muted-foreground/80 uppercase tracking-wider">
          {t("practice.wholeEyebrow")}
        </p>
        <div className="flex flex-wrap justify-center gap-4 text-sm">
          <Link href="/silence/breath" className="text-emerald-400 hover:underline">
            {t("practice.linkBreath")}
          </Link>
          <Link href="/resonance" className="text-indigo-400 hover:underline">
            {t("nav.resonance")}
          </Link>
          <Link href="/here" className="text-blue-400 hover:underline">
            {t("nav.sub.here")}
          </Link>
        </div>
      </nav>
    </main>
  );
}
