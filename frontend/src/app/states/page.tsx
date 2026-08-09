"use client";

import { useEffect, useState } from "react";
import { fetchTopTracks } from "@/lib/api";
import type { TopTrack } from "@/lib/api";

const STATES = ["energized", "focus", "calm", "recovery", "sleep"] as const;

const STATE_CONFIG: Record<string, {
  color: string; label: string; description: string;
  ideal: { tempo: string; energy: string; valence: string };
}> = {
  energized: {
    color: "#10b981", label: "Energized",
    description: "High recovery days. Your body is ready. These tracks push you forward.",
    ideal: { tempo: "130–160 BPM", energy: "High", valence: "Positive" },
  },
  focus: {
    color: "#6366f1", label: "Focus",
    description: "Good recovery + sleep. Tracks that create flow without distraction.",
    ideal: { tempo: "90–120 BPM", energy: "Medium", valence: "Neutral" },
  },
  calm: {
    color: "#f59e0b", label: "Calm",
    description: "Middle-of-the-road days. Steady, grounding music.",
    ideal: { tempo: "70–100 BPM", energy: "Low–Medium", valence: "Warm" },
  },
  recovery: {
    color: "#0ea5e9", label: "Recovery",
    description: "Low recovery or poor sleep. Gentle, slow, restorative listening.",
    ideal: { tempo: "60–85 BPM", energy: "Low", valence: "Soft" },
  },
  sleep: {
    color: "#8b5cf6", label: "Sleep",
    description: "Poor sleep score. Very low energy, highly acoustic, minimal vocals.",
    ideal: { tempo: "50–75 BPM", energy: "Very Low", valence: "Subdued" },
  },
};

function FeatureBar({ label, value }: { label: string; value: number | null }) {
  const pct = value != null ? Math.round(value * 100) : 0;
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className="w-16 text-white/30 text-right">{label}</span>
      <div className="flex-1 h-1 rounded-full bg-white/8">
        <div className="h-full rounded-full transition-all" style={{ width: `${pct}%`, background: "currentColor" }} />
      </div>
      <span className="w-7 text-white/30 text-right">{pct}%</span>
    </div>
  );
}

function StateCard({ state }: { state: string }) {
  const [tracks, setTracks] = useState<TopTrack[]>([]);
  const cfg = STATE_CONFIG[state];

  useEffect(() => {
    fetchTopTracks(state, 5).then(setTracks).catch(() => {});
  }, [state]);

  return (
    <div
      className="rounded-2xl border bg-white/[0.02] p-6 space-y-5"
      style={{ borderColor: `${cfg.color}30` }}
    >
      {/* Header */}
      <div className="flex items-start justify-between">
        <div>
          <h2 className="text-lg font-bold" style={{ color: cfg.color }}>{cfg.label}</h2>
          <p className="text-xs text-white/30 mt-1 max-w-xs">{cfg.description}</p>
        </div>
        <div className="text-right text-xs text-white/20 space-y-0.5">
          <p>{cfg.ideal.tempo}</p>
          <p>Energy: {cfg.ideal.energy}</p>
          <p>Mood: {cfg.ideal.valence}</p>
        </div>
      </div>

      {/* Top tracks */}
      {tracks.length === 0 ? (
        <p className="text-xs text-white/20">
          No tracks scored yet — trigger the correlator via{" "}
          <code className="text-white/30">POST /api/insights/run</code>
        </p>
      ) : (
        <div className="space-y-3">
          {tracks.map((t, i) => (
            <div key={i} className="space-y-1.5">
              <div className="flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-white/90 truncate">{t.track_name}</p>
                  <p className="text-xs text-white/35 truncate">{t.artist_name}</p>
                </div>
                <div className="text-right shrink-0 ml-3">
                  <p className="text-sm font-bold" style={{ color: cfg.color }}>
                    {Math.round((t.combined_score ?? 0) * 100)}
                  </p>
                  <p className="text-[10px] text-white/20">score</p>
                </div>
              </div>
              {t.audio_features && (
                <div className="space-y-0.5" style={{ color: cfg.color }}>
                  <FeatureBar label="Energy"  value={t.audio_features.energy} />
                  <FeatureBar label="Valence" value={t.audio_features.valence} />
                  <FeatureBar label="Dance"   value={t.audio_features.danceability} />
                </div>
              )}
              {i < tracks.length - 1 && <div className="border-b border-white/5 pt-1" />}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function StatesPage() {
  return (
    <div className="min-h-screen px-6 py-10 max-w-5xl mx-auto space-y-8">
      <div>
        <h1 className="text-2xl font-bold">State Profiles</h1>
        <p className="text-white/40 text-sm mt-1">
          Your top tracks for each health state, scored by behavior + audio features
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {STATES.map((s) => <StateCard key={s} state={s} />)}
      </div>
    </div>
  );
}
