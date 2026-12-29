import { Suspense } from "react";

import { DashboardLive } from "./DashboardLive";
import { LearningSection } from "./LearningSection";

export default function DashboardPage() {
  return (
    <main className="min-h-screen px-4 pb-24 pt-6 sm:px-6 md:pb-8 lg:px-8">
      <div className="mx-auto w-full max-w-7xl space-y-5">
        <DashboardLive />
        <Suspense>
          <LearningSection />
        </Suspense>
      </div>
    </main>
  );
}
