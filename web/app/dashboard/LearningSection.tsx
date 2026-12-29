import { PANEL } from "@/app/pipeline/parts";
import { getApiBase } from "@/lib/api";
import { fetchJsonOrNull } from "@/lib/fetch";
import { createTranslator } from "@/lib/i18n";
import { resolveRequestLocale } from "@/lib/request-locale";

type Learning = {
  models: { executor: string; model_id: string; fallback_rank?: number | null }[];
  native_training_artifacts: {
    artifact_id: string;
    native_accuracy_ppm: number;
    oracle_accuracy_ppm: number;
    correct_count: number;
    heldout_count: number;
  }[];
  recent_proof_runs: { run_id: string; model_used: string; pass_fail: string }[];
};

const RUNS_SHOWN = 6;
// These are files of the repository: they change when it is deployed.
const KEPT_SECONDS = 3600;

const percent = (ppm: number) => `${(ppm / 10_000).toFixed(1)}%`;

export async function LearningSection() {
  const t = createTranslator(await resolveRequestLocale());
  const learning = await fetchJsonOrNull<Learning>(
    `${getApiBase()}/api/models/learning-dashboard`, { next: { revalidate: KEPT_SECONDS } }, 5000, 0,
  );
  const byExecutor = new Map<string, string[]>();
  for (const model of [...(learning?.models ?? [])].sort((a, b) => (a.fallback_rank ?? 99) - (b.fallback_rank ?? 99))) {
    byExecutor.set(model.executor, [...(byExecutor.get(model.executor) ?? []), model.model_id]);
  }
  return (
    <section className={`${PANEL} space-y-4 p-5`}>
      <h2 className="text-lg font-medium">{t("dashboard.learning")}</h2>
      {!learning && <p className="text-sm text-amber-700 dark:text-amber-300">{t("dashboard.learningFailed")}</p>}
      {learning && (
        <div className="grid gap-6 text-sm md:grid-cols-3">
          <div className="min-w-0 space-y-2">
            <h3 className="text-muted-foreground">{t("dashboard.ownModels")}</h3>
            {learning.native_training_artifacts.length === 0 && <p>{t("dashboard.noOwnModels")}</p>}
            {learning.native_training_artifacts.map((made) => (
              <div key={made.artifact_id}>
                <p className="break-words">{made.artifact_id}</p>
                <p className="text-xs text-muted-foreground">
                  {t("dashboard.ownModelScore", {
                    own: percent(made.native_accuracy_ppm),
                    other: percent(made.oracle_accuracy_ppm),
                    n: made.correct_count,
                    all: made.heldout_count,
                  })}
                </p>
              </div>
            ))}
          </div>
          <div className="min-w-0 space-y-2">
            <h3 className="text-muted-foreground">{t("dashboard.proofRuns")}</h3>
            <ul className="space-y-1.5">
              {learning.recent_proof_runs.slice(0, RUNS_SHOWN).map((run) => (
                <li key={run.run_id} className="flex justify-between gap-3">
                  <span className="min-w-0 truncate" title={run.run_id}>{run.run_id}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {t(run.pass_fail === "pass" ? "pipeline.runOk" : "pipeline.runFailed")}
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div className="min-w-0 space-y-2">
            <h3 className="text-muted-foreground">{t("dashboard.models")}</h3>
            <ul className="space-y-1.5">
              {[...byExecutor].map(([executor, models]) => (
                <li key={executor}>
                  {executor} <span className="break-words text-xs text-muted-foreground">{models.join(", ")}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
