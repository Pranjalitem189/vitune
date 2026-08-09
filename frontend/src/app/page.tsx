"use client";

import { useEffect, useState } from "react";
import { fetchStatus, fetchRecommendations } from "@/lib/api";
import type { Status, Recommendation } from "@/lib/api";
import Pulse from "@/components/Pulse";

const STATE_CONFIG: Record<string, { color: string; label: string }> = {
  energized: { color: "#10b981", label: "Energized" },
  focus:     { color: "#6366f1", label: "Focus"     },
  calm:      { color: "#f59e0b", label: "Calm"      },
  recovery:  { color: "#0ea5e9", label: "Recovery"  },
  sleep:     { color: "#8b5cf6", label: "Sleep"     },
  idle:      { color: "#64748b", label: "Idle"      },
};

function Stat({ value, label, color }: { value: string; label: string; color: string }) {
  return (
    <div className="text-center">
      <p className="text-xl font-bold tabular-nums" style={{ color }}>{value}</p>
      <p className="text-[10px] text-white/30 uppercase tracking-widest mt-0.5">{label}</p>
    </div>
  );
}

export default function HomePage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [topPick, setTopPick] = useState<Recommendation | null>(null);

  useEffect(() => {
    const load = () => fetchStatus().then(setStatus).catch(() => {});
    load();
    const id = setInterval(load, 10_000);
    return () => clearInterval(id);
  }, []);

  // One fetch on mount — used for the music half when nothing is playing
  useEffect(() => {
    fetchRecommendations(undefined, 1)
      .then((r) => setTopPick(r.tracks[0] ?? null))
      .catch(() => {});
  }, []);

  const now    = status?.currently_playing;
  const health = status?.latest_health;
  const state  = status?.current_state?.state ?? "idle";
  const cfg    = STATE_CONFIG[state] ?? STATE_CONFIG.idle;

  // Music half: live track wins, else the model's #1 pick for this state
  const trackName   = now?.track_name   ?? topPick?.track_name   ?? null;
  const trackArtist = now?.artist_name  ?? topPick?.artist_name  ?? null;
  const trackLabel  = now ? "Now playing" : topPick ? "Top pick for your state" : "";
  const af          = now?.audio_features ?? topPick?.audio_features ?? null;
  const tempo   = af?.tempo   ?? 100;
  const energy  = af?.energy  ?? 0.45;
  const valence = af?.valence ?? 0.5;

  const recovery = health?.recovery_score ?? 50;
  const hrv      = health?.hrv ?? 60;
  const rhr      = health?.heart_rate ?? 60;

  const energyWord =
    energy > 0.66 ? "high energy" : energy > 0.33 ? "steady energy" : "gentle energy";

  return (
    <div className="relative min-h-screen flex flex-col items-center justify-center overflow-hidden select-none px-6">
      {/* Setup prompt if not connected */}
      {status && (!status.spotify_connected || !status.whoop_connected) && (
        <div className="fixed bottom-8 left-1/2 -translate-x-1/2 flex gap-3 z-40">
          {!status.spotify_connected && (
            <a href="/auth/spotify" className="px-4 py-2 rounded-full text-xs font-medium bg-[#1DB954] text-black">
              Connect Spotify
            </a>
          )}
          {!status.whoop_connected && (
            <a href="/auth/whoop" className="px-4 py-2 rounded-full text-xs font-medium bg-[#00C2FF] text-black">
              Connect Whoop
            </a>
          )}
        </div>
      )}

      <div className="w-full max-w-5xl fade-up">
        {/* THE PULSE */}
        <Pulse
          stateColor={cfg.color}
          rhr={rhr}
          hrv={hrv}
          recovery={recovery}
          tempo={tempo}
          energy={energy}
          valence={valence}
        />

        {/* The causal chain — the whole project in one line */}
        <div className="flex items-center justify-center gap-3 mt-6 flex-wrap text-sm">
          <span className="text-white/50">
            Recovery <span className="font-bold text-rose-400">{Math.round(recovery)}%</span>
          </span>
          <span className="text-white/20">→</span>
          <span
            className="px-3 py-1 rounded-full text-xs font-bold uppercase tracking-widest"
            style={{ background: `${cfg.color}22`, color: cfg.color, border: `1px solid ${cfg.color}44` }}
          >
            {cfg.label}
          </span>
          <span className="text-white/20">→</span>
          <span className="text-white/50">
            <span className="font-bold text-cyan-400">{Math.round(tempo)} BPM</span>
            <span className="text-white/35"> · {energyWord}</span>
          </span>
        </div>

        {/* Body ←→ Music detail row */}
        <div className="grid grid-cols-1 sm:grid-cols-3 items-center gap-6 mt-8">
          {/* Body — warm side of the rainbow */}
          <div className="flex justify-center sm:justify-start gap-7">
            <Stat value={`${Math.round(recovery)}%`} label="Recovery" color="#f43f5e" />
            <Stat value={`${Math.round(hrv)}`}        label="HRV ms"   color="#fb923c" />
            <Stat value={`${Math.round(rhr)}`}        label="RHR"      color="#facc15" />
          </div>

          {/* Center — heartbeat becomes music */}
          <p className="text-center text-[11px] text-white/25 leading-relaxed">
            one signal, two forms —<br />
            your heartbeat, played back as sound
          </p>

          {/* Music — cool side of the rainbow */}
          <div className="text-center sm:text-right min-w-0">
            {trackName ? (
              <>
                <p className="text-[10px] uppercase tracking-widest mb-1" style={{ color: now ? "#22c55e" : "#8b5cf6" }}>
                  {trackLabel}
                </p>
                <p className="font-semibold text-white/90 truncate">{trackName}</p>
                <p className="text-sm text-white/40 truncate">{trackArtist ?? ""}</p>
                <div className="flex gap-2 mt-2 justify-center sm:justify-end flex-wrap">
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-cyan-400/10 text-cyan-300 border border-cyan-400/20">
                    {Math.round(tempo)} BPM
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-violet-400/10 text-violet-300 border border-violet-400/20">
                    Energy {Math.round(energy * 100)}%
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-fuchsia-400/10 text-fuchsia-300 border border-fuchsia-400/20">
                    Mood {Math.round(valence * 100)}%
                  </span>
                </div>
              </>
            ) : (
              <p className="text-white/25 text-sm">Waiting for your music…</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
