"use client";

import { useEffect, useState } from "react";
import { fetchStatus } from "@/lib/api";
import type { Status } from "@/lib/api";

function ServiceCard({
  name,
  description,
  connected,
  authPath,
  color,
  dotColor,
  details,
}: {
  name: string;
  description: string;
  connected: boolean;
  authPath: string;
  color: string;
  dotColor: string;
  details?: { label: string; value: string | null }[];
}) {
  return (
    <div
      className="rounded-2xl border bg-white/[0.02] p-6 space-y-5"
      style={{ borderColor: connected ? `${dotColor}40` : "rgba(255,255,255,0.08)" }}
    >
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-2.5 mb-1">
            <span
              className="h-2.5 w-2.5 rounded-full"
              style={{
                background: connected ? dotColor : "#374151",
                boxShadow: connected ? `0 0 8px ${dotColor}` : "none",
              }}
            />
            <h2 className="text-lg font-semibold">{name}</h2>
          </div>
          <p className="text-sm text-white/40">{description}</p>
        </div>
        <span
          className="text-xs font-medium px-3 py-1 rounded-full"
          style={{
            background: connected ? `${dotColor}18` : "rgba(255,255,255,0.05)",
            color: connected ? dotColor : "rgba(255,255,255,0.3)",
          }}
        >
          {connected ? "Connected" : "Not connected"}
        </span>
      </div>

      {connected && details && details.length > 0 && (
        <div className="grid grid-cols-2 gap-3">
          {details.map(({ label, value }) => (
            <div key={label} className="rounded-xl bg-white/[0.03] border border-white/5 px-4 py-3">
              <p className="text-lg font-bold" style={{ color: dotColor }}>
                {value ?? "—"}
              </p>
              <p className="text-xs text-white/30 mt-0.5">{label}</p>
            </div>
          ))}
        </div>
      )}

      {!connected && (
        <a
          href={authPath}
          className="block w-full text-center py-3 rounded-xl font-medium text-sm transition-opacity hover:opacity-90"
          style={{ background: color, color: "#000" }}
        >
          Connect {name}
        </a>
      )}

      {connected && (
        <a
          href={authPath}
          className="block w-full text-center py-3 rounded-xl font-medium text-sm border border-white/10 text-white/40 hover:text-white/60 hover:border-white/20 transition-colors"
        >
          Reconnect
        </a>
      )}
    </div>
  );
}

export default function ConnectPage() {
  const [status, setStatus] = useState<Status | null>(null);

  useEffect(() => {
    fetchStatus().then(setStatus).catch(() => {});
    const id = setInterval(() => fetchStatus().then(setStatus).catch(() => {}), 10_000);
    return () => clearInterval(id);
  }, []);

  const health = status?.latest_health;

  return (
    <div className="min-h-screen px-6 py-10 max-w-2xl mx-auto space-y-8">
      <div>
        <h1 className="text-2xl font-bold">Connections</h1>
        <p className="text-white/40 text-sm mt-1">
          Both services must be connected for Vitune to work
        </p>
      </div>

      <div className="space-y-4">
        <ServiceCard
          name="Spotify"
          description="Tracks what you're listening to in real time and pulls your recent history"
          connected={status?.spotify_connected ?? false}
          authPath="/auth/spotify"
          color="#1DB954"
          dotColor="#1DB954"
        />

        <ServiceCard
          name="Whoop"
          description="Pulls daily recovery, strain, sleep score, HRV, and resting heart rate"
          connected={status?.whoop_connected ?? false}
          authPath="/auth/whoop"
          color="#00C2FF"
          dotColor="#00C2FF"
          details={
            health
              ? [
                  { label: "Recovery",  value: health.recovery_score != null ? `${Math.round(health.recovery_score)}%` : null },
                  { label: "Strain",    value: health.strain_score   != null ? health.strain_score.toFixed(1) : null },
                  { label: "Sleep",     value: health.sleep_score    != null ? `${Math.round(health.sleep_score)}%` : null },
                  { label: "HRV",       value: health.hrv            != null ? `${Math.round(health.hrv)} ms` : null },
                ]
              : []
          }
        />
      </div>

      {status?.spotify_connected && status?.whoop_connected && (
        <div className="rounded-2xl border border-white/8 bg-white/[0.02] p-5 text-sm text-white/50 space-y-1">
          <p className="text-white/70 font-medium">Both services connected</p>
          <p>Spotify is polled every 30 seconds. Whoop refreshes on demand when you open For You, plus a nightly full sync.</p>
          <p>
            Scheduler:{" "}
            <span className={status.scheduler_running ? "text-green-400" : "text-red-400"}>
              {status.scheduler_running ? "Running" : "Stopped"}
            </span>
          </p>
        </div>
      )}
    </div>
  );
}
