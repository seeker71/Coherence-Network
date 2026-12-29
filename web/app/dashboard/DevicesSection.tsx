"use client";

import { PANEL, PartState } from "@/app/pipeline/parts";
import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import { useLiveData } from "@/lib/live";

import { readDevices } from "./data";

export function DevicesSection() {
  const t = useT();
  const ago = useAgo();
  const devices = useLiveData("nodes", readDevices);
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <h2 className="text-lg font-medium">{t("dashboard.devices")}</h2>
      <PartState of={devices} loading={t("common.loading")} />
      {devices.data?.length === 0 && <p className="text-sm text-muted-foreground">{t("dashboard.noDevices")}</p>}
      <ul className="space-y-2 text-sm">
        {devices.data?.map((device) => (
          <li key={device.organ_id} className="flex justify-between gap-3">
            <span className="min-w-0 truncate">
              {device.display_name || device.organ_id}
              <span className="text-muted-foreground">
                {[device.dwelling_name, device.battery_level_ppm ? `${Math.round(device.battery_level_ppm / 10_000)}%` : ""]
                  .filter(Boolean)
                  .map((more) => ` · ${more}`)
                  .join("")}
              </span>
            </span>
            <span className="shrink-0 text-xs text-muted-foreground">{ago(device.last_seen_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
