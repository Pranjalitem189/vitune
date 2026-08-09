"use client";

import { useEffect, useState, useCallback } from "react";
import { fetchRecommendations, fetchMLStatus, trainModel, sendFeedback } from "@/lib/api";
import type { Recommendation, RecommendationResponse, MLStatus } from "@/lib/api";

const STATE_CONFIG: Record<string, { color: string; label: string; description: string }> = {
  energized: { color: "#10b981", label: "Energized", description: "High recovery — music to match your energy" },
  focus:     { color: "#6366f1", label: "Focus",     description: "Good recovery + sleep — deep work music"   },
  calm:      { color: "#f59e0b", label: "Calm",      description: "Mid recovery — steady, grounding tracks"   },
  recovery:  { color: "#0ea5e9", label: "Recovery",  description: "Low recovery — slow, restorative listening" },
  sleep:     { color: "#8b5cf6", label: "Sleep",     description: "Poor sleep — soft, ambient, minimal"       },
};

const FEATURE_LABELS: Record<string, string> = {
  tempo_norm:                "Tempo",
  energy:                    "Energy",
  valence:                   "Mood",
  danceability:              "Danceability",
  acousticness:              "Acousticness",
  instrumentalness:          "Instrumentalness",
  speechiness:               "Speechiness",
  mode:                      "Key mode",
  recovery:                  "Recovery",
  strain:                    "Strain",
  sleep:                     "Sleep quality",
  hrv:                       "HRV",
  energy_x_recovery:         "Energy × Recovery",
  acoustic_x_low_recovery:   "Acoustic × Low recovery",
  tempo_x_strain:            "Tempo × Strain",
  valence_x_sleep:           "Mood × Sleep",
  low_energy_x_low_recovery: "Low energy × Low recovery",
  track_completion_rate:     "Song completion history",
  track_familiarity:         "Song familiarity",
  hour_sin:                  "Time of day",
  hour_cos:                  "Time of day",
};

function ScoreBar({ value, color, dim }: { value: number; color: string; dim?: boolean }) {
  return (
    <div className="flex-1 h-1.5 rounded-full bg-white/8">
      <div
        className="h-full rounded-full transition-all"
        style={{ width: `${Math.round(value * 100)}%`, background: dim ? "rgba(255,255,255,0.18)" : color }}
      />
    </div>
  );
}

function ThumbButton({
  up,
  active,
  onClick,
}: {
  up: boolean;
  active: boolean;
  onClick: (e: React.MouseEvent) => void;
}) {
  const color = up ? "#10b981" : "#f43f5e";
  return (
    <button
      onClick={onClick}
      title={up ? "More like this" : "Not for this state"}
      className="p-2 rounded-full border transition-all hover:scale-110"
      style={{
        borderColor: active ? `${color}60` : "rgba(255,255,255,0.10)",
        background:  active ? `${color}1a` : "transparent",
      }}
    >
      <svg
        width="13" height="13" viewBox="0 0 24 24"
        fill={active ? color : "none"}
        stroke={active ? color : "rgba(255,255,255,0.35)"}
        strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
        style={up ? undefined : { transform: "rotate(180deg)" }}
      >
        <path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3" />
      </svg>
    </button>
  );
}

function TrackCard({
  track,
  stateColor,
  rank,
  onFeedback,
}: {
  track: Recommendation;
  stateColor: string;
  rank: number;
  onFeedback: (liked: boolean) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const isML = track.model_used === "ml_ensemble";

  return (
    <div
      className="rounded-2xl border bg-white/[0.02] p-5 cursor-pointer hover:bg-white/[0.04] transition-colors"
      style={{ borderColor: rank <= 3 ? `${stateColor}30` : "rgba(255,255,255,0.06)" }}
      onClick={() => setExpanded(!expanded)}
    >
      <div className="flex items-center gap-4">
        <span
          className="text-2xl font-bold shrink-0 w-8 text-right tabular-nums"
          style={{ color: rank <= 3 ? stateColor : "rgba(255,255,255,0.15)" }}
        >
          {rank}
        </span>

        <div className="flex-1 min-w-0">
          <p className="font-semibold text-white/90 truncate">{track.track_name}</p>
          <p className="text-sm text-white/40 truncate">{track.artist_name ?? "Unknown artist"}</p>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <ThumbButton
            up
            active={track.feedback === 1}
            onClick={(e) => { e.stopPropagation(); onFeedback(true); }}
          />
          <ThumbButton
            up={false}
            active={track.feedback === -1}
            onClick={(e) => { e.stopPropagation(); onFeedback(false); }}
          />
        </div>

        <div className="text-right shrink-0">
          <p className="text-lg font-bold tabular-nums" style={{ color: stateColor }}>
            {Math.round(track.final_score * 100)}
          </p>
          <p className="text-[10px] text-white/20">score</p>
        </div>
      </div>

      {expanded && (
        <div className="mt-4 pt-4 border-t border-white/8 space-y-3">
          <div className="space-y-2">
            {track.ml_score != null && (
              <div className="flex items-center gap-2 text-xs">
                <span className="w-28 text-white/30 text-right">Will you finish it?</span>
                <ScoreBar value={track.ml_score} color={stateColor} />
                <span className="w-8 text-white/50 text-right tabular-nums">
                  {Math.round(track.ml_score * 100)}%
                </span>
              </div>
            )}
            <div className="flex items-center gap-2 text-xs">
              <span className="w-28 text-white/30 text-right">Fits your state?</span>
              <ScoreBar value={track.rule_score} color={stateColor} dim={isML} />
              <span className="w-8 text-white/30 text-right tabular-nums">
                {Math.round(track.rule_score * 100)}%
              </span>
            </div>
          </div>

          {isML && (
            <p className="text-[10px] text-white/20">
              Final score = 70% completion prediction (ML) + 30% state fit (audio profile)
            </p>
          )}

          {track.audio_features && (
            <div className="flex gap-2 flex-wrap">
              {track.audio_features.tempo != null && (
                <span className="px-2.5 py-1 rounded-full text-xs bg-white/5 text-white/40 border border-white/8">
                  {Math.round(track.audio_features.tempo)} BPM
                </span>
              )}
              {track.audio_features.energy != null && (
                <span className="px-2.5 py-1 rounded-full text-xs bg-white/5 text-white/40 border border-white/8">
                  Energy {Math.round(track.audio_features.energy * 100)}%
                </span>
              )}
              {track.audio_features.valence != null && (
                <span className="px-2.5 py-1 rounded-full text-xs bg-white/5 text-white/40 border border-white/8">
                  Mood {Math.round(track.audio_features.valence * 100)}%
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function FeatureImportances({ importances, color }: { importances: Record<string, number>; color: string }) {
  const sorted = Object.entries(importances)
    .sort(([, a], [, b]) => b - a)
    .slice(0, 5);
  const max = sorted[0]?.[1] ?? 1;

  return (
    <div className="space-y-2">
      {sorted.map(([name, val]) => (
        <div key={name} className="flex items-center gap-2 text-xs">
          <span className="w-44 text-white/35 text-right truncate">
            {FEATURE_LABELS[name] ?? name}
          </span>
          <div className="flex-1 h-1 rounded-full bg-white/8">
            <div
              className="h-full rounded-full"
              style={{ width: `${Math.round((val / max) * 100)}%`, background: color }}
            />
          </div>
          <span className="w-8 text-white/25 text-right tabular-nums">
            {Math.round(val * 100)}%
          </span>
        </div>
      ))}
    </div>
  );
}

export default function RecommendationsPage() {
  const [data, setData]         = useState<RecommendationResponse | null>(null);
  const [mlStatus, setMLStatus] = useState<MLStatus | null>(null);
  const [loading, setLoading]   = useState(true);
  const [training, setTraining] = useState(false);
  const [trainError, setTrainError] = useState<string | null>(null);

  const loadRecos = useCallback(() => {
    setLoading(true);
    fetchRecommendations(undefined, 15)
      .then(setData)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadRecos();
    fetchMLStatus().then(setMLStatus).catch(() => {});
  }, [loadRecos]);

  const handleFeedback = async (track: Recommendation, liked: boolean) => {
    try {
      const res = await sendFeedback(track.track_id, liked);
      setData((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) =>
                t.track_id === track.track_id ? { ...t, feedback: res.feedback } : t
              ),
            }
          : prev
      );
    } catch {
      // best-effort; leave UI unchanged on failure
    }
  };

  const handleTrain = async () => {
    setTraining(true);
    setTrainError(null);
    try {
      await trainModel();
      const [status, recos] = await Promise.all([
        fetchMLStatus(),
        fetchRecommendations(undefined, 15),
      ]);
      setMLStatus(status);
      setData(recos);
    } catch (err: unknown) {
      setTrainError(err instanceof Error ? err.message : "Training failed");
    } finally {
      setTraining(false);
    }
  };

  const cfg = STATE_CONFIG[data?.state ?? "focus"] ?? STATE_CONFIG.focus;
  const modelReady  = data?.model_ready ?? mlStatus?.model_ready ?? false;
  const importances = mlStatus?.metrics?.feature_importances;

  return (
    <div className="min-h-screen px-6 py-10 max-w-2xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold">For You</h1>
        <p className="text-white/40 text-sm mt-1">
          Fresh Whoop data is pulled the moment you open this page
        </p>
      </div>

      {/* Current state — detected, not selected */}
      {data && (
        <div
          className="rounded-2xl border p-5 flex items-center gap-4"
          style={{
            borderColor: `${cfg.color}35`,
            background: `linear-gradient(135deg, ${cfg.color}14, transparent 70%)`,
          }}
        >
          <span
            className="h-3 w-3 rounded-full shrink-0 animate-pulse"
            style={{ background: cfg.color, boxShadow: `0 0 12px ${cfg.color}` }}
          />
          <div className="flex-1">
            <p className="text-[10px] text-white/35 uppercase tracking-widest">Right now you&apos;re</p>
            <p className="text-xl font-bold" style={{ color: cfg.color }}>{cfg.label}</p>
            <p className="text-xs text-white/40 mt-0.5">{cfg.description}</p>
          </div>
          <button
            onClick={loadRecos}
            disabled={loading}
            className="text-xs px-3 py-1.5 rounded-full border border-white/10 text-white/40 hover:text-white/70 hover:border-white/25 transition-colors disabled:opacity-40"
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      )}

      {/* Model not trained */}
      {!modelReady && (
        <div className="rounded-2xl border border-yellow-400/20 bg-yellow-400/[0.04] p-4 space-y-3">
          <div className="flex items-start gap-3">
            <div className="h-2 w-2 rounded-full bg-yellow-400 shrink-0 mt-1.5" />
            <div className="flex-1">
              <p className="text-sm font-medium text-white/80">ML model not yet trained</p>
              <p className="text-xs text-white/35 mt-1">
                Scores below use only the audio-profile match until the model is trained on your listening history.
              </p>
            </div>
          </div>
          {trainError && <p className="text-xs text-red-400 pl-5">{trainError}</p>}
          <button
            onClick={handleTrain}
            disabled={training}
            className="ml-5 px-4 py-1.5 rounded-full text-xs font-medium bg-white/10 text-white/80 hover:bg-white/15 transition-colors disabled:opacity-40"
          >
            {training ? "Training…" : "Train model"}
          </button>
        </div>
      )}

      {/* Track list */}
      {loading ? (
        <div className="text-center py-16 text-white/30 text-sm">Reading your current state…</div>
      ) : !data?.tracks.length ? (
        <div className="text-center py-16 space-y-2">
          <p className="text-white/30 text-sm">No recommendations yet.</p>
          <p className="text-white/20 text-xs">Connect Spotify and Whoop, then play some music.</p>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-white/25 uppercase tracking-widest">
            Top {data.tracks.length} for your state · tap for the why · thumbs teach the model
          </p>
          {data.tracks.map((track, i) => (
            <TrackCard
              key={track.track_id}
              track={track}
              stateColor={cfg.color}
              rank={i + 1}
              onFeedback={(liked) => handleFeedback(track, liked)}
            />
          ))}
        </div>
      )}

      {/* Model info — bottom, out of the way */}
      {modelReady && mlStatus?.metrics && (
        <div className="rounded-2xl border border-white/8 bg-white/[0.02] p-4 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full" style={{ background: cfg.color }} />
              <p className="text-xs font-medium text-white/60">ML model active</p>
            </div>
            <div className="flex gap-3 text-[10px] text-white/30">
              <span>{mlStatus.metrics.n_samples.toLocaleString()} plays learned from</span>
              {mlStatus.metrics.temporal_auc != null ? (
                <span title="Trained on your older history, tested on your most recent 20% — the honest number">
                  held-out AUC {mlStatus.metrics.temporal_auc.toFixed(2)}
                </span>
              ) : (
                mlStatus.metrics.cv_auc_mean != null && (
                  <span>CV AUC {mlStatus.metrics.cv_auc_mean.toFixed(2)}</span>
                )
              )}
              <span>retrains nightly at 3am</span>
            </div>
          </div>
          {importances && (
            <div className="pt-2 border-t border-white/8">
              <p className="text-[10px] text-white/25 uppercase tracking-widest mb-2">What drives your predictions</p>
              <FeatureImportances importances={importances} color={cfg.color} />
            </div>
          )}
          <button
            onClick={handleTrain}
            disabled={training}
            className="text-[10px] text-white/25 hover:text-white/50 transition-colors disabled:opacity-40"
          >
            {training ? "Retraining…" : "Retrain model"}
          </button>
        </div>
      )}
    </div>
  );
}
