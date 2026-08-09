"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { fetchInsightTracks } from "@/lib/api";
import type { InsightTrack } from "@/lib/api";

const STATE_CONFIG: Record<string, { color: string; label: string }> = {
  energized: { color: "#10b981", label: "Energized" },
  focus:     { color: "#6366f1", label: "Focus"     },
  calm:      { color: "#f59e0b", label: "Calm"      },
  recovery:  { color: "#0ea5e9", label: "Recovery"  },
  sleep:     { color: "#8b5cf6", label: "Sleep"     },
  idle:      { color: "#475569", label: "Unscored"  },
};

const PAD = 48; // canvas padding for axis breathing room

interface Star {
  t: InsightTrack;
  x: number;      // 0..1 energy
  y: number;      // 0..1 valence (inverted for canvas)
  r: number;
  color: string;
  state: string;
}

function buildStars(tracks: InsightTrack[]): Star[] {
  return tracks
    .filter((t) => t.energy != null && t.valence != null)
    .map((t) => {
      const state = t.dominant_state ?? "idle";
      return {
        t,
        x: t.energy as number,
        y: 1 - (t.valence as number),
        r: Math.max(1.6, Math.min(10, 1.6 + Math.sqrt(t.play_count) * 1.4)),
        color: STATE_CONFIG[state]?.color ?? STATE_CONFIG.idle.color,
        state,
      };
    });
}

export default function GalaxyPage() {
  const canvasRef  = useRef<HTMLCanvasElement>(null);
  const wrapRef    = useRef<HTMLDivElement>(null);
  const starsRef   = useRef<Star[]>([]);
  const [tracks, setTracks]   = useState<InsightTrack[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter]   = useState<string | null>(null);
  const [hovered, setHovered] = useState<{ star: Star; px: number; py: number } | null>(null);

  useEffect(() => {
    fetchInsightTracks()
      .then(setTracks)
      .finally(() => setLoading(false));
  }, []);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;

    const dpr = window.devicePixelRatio || 1;
    const w = wrap.clientWidth;
    const h = Math.max(420, Math.round(w * 0.62));
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(dpr, dpr);

    // Deep space background
    const bg = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, Math.max(w, h) * 0.7);
    bg.addColorStop(0, "#0b0b16");
    bg.addColorStop(1, "#040408");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    // Faint quadrant guides
    ctx.strokeStyle = "rgba(255,255,255,0.05)";
    ctx.setLineDash([4, 6]);
    ctx.beginPath();
    ctx.moveTo(w / 2, PAD); ctx.lineTo(w / 2, h - PAD);
    ctx.moveTo(PAD, h / 2); ctx.lineTo(w - PAD, h / 2);
    ctx.stroke();
    ctx.setLineDash([]);

    // Quadrant labels
    ctx.font = "11px sans-serif";
    ctx.fillStyle = "rgba(255,255,255,0.16)";
    ctx.textAlign = "left";
    ctx.fillText("calm · happy",    PAD, PAD - 12);
    ctx.textAlign = "right";
    ctx.fillText("energized · happy", w - PAD, PAD - 12);
    ctx.textAlign = "left";
    ctx.fillText("low · melancholy", PAD, h - PAD + 24);
    ctx.textAlign = "right";
    ctx.fillText("intense · dark",   w - PAD, h - PAD + 24);

    // Stars — additive blending makes overlaps glow like a nebula
    ctx.globalCompositeOperation = "lighter";
    const stars = starsRef.current;
    for (const s of stars) {
      const dimmed = filter !== null && s.state !== filter;
      const px = PAD + s.x * (w - PAD * 2);
      const py = PAD + s.y * (h - PAD * 2);

      const glow = ctx.createRadialGradient(px, py, 0, px, py, s.r * 3.2);
      glow.addColorStop(0, s.color + (dimmed ? "14" : s.t.play_count > 3 ? "e8" : "77"));
      glow.addColorStop(0.45, s.color + (dimmed ? "08" : "33"));
      glow.addColorStop(1, s.color + "00");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(px, py, s.r * 3.2, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";

    // Hover highlight ring
    if (hovered) {
      const { star, px, py } = hovered;
      ctx.strokeStyle = star.color;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(px, py, star.r + 6, 0, Math.PI * 2);
      ctx.stroke();
    }
  }, [filter, hovered]);

  // Rebuild stars when data changes, then draw
  useEffect(() => {
    starsRef.current = buildStars(tracks);
    draw();
  }, [tracks, draw]);

  useEffect(() => {
    const onResize = () => draw();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [draw]);

  const onMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const w = rect.width, h = rect.height;

    let best: { star: Star; px: number; py: number } | null = null;
    let bestDist = 18; // px hit radius
    for (const s of starsRef.current) {
      if (filter !== null && s.state !== filter) continue;
      const px = PAD + s.x * (w - PAD * 2);
      const py = PAD + s.y * (h - PAD * 2);
      const d = Math.hypot(px - mx, py - my);
      if (d < bestDist) { bestDist = d; best = { star: s, px, py }; }
    }
    setHovered(best);
  };

  const played = tracks.filter((t) => t.energy != null && t.valence != null);
  const stateCounts = played.reduce<Record<string, number>>((acc, t) => {
    const s = t.dominant_state ?? "idle";
    acc[s] = (acc[s] ?? 0) + 1;
    return acc;
  }, {});

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center text-white/30 text-sm">Mapping your galaxy…</div>;
  }

  if (played.length === 0) {
    return (
      <div className="min-h-screen flex items-center justify-center text-center px-8">
        <div>
          <p className="text-white/40 text-sm">No tracks with audio features yet.</p>
          <p className="text-white/20 text-xs mt-2">Play some songs and let the backend analyze them.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen px-6 py-10 max-w-5xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Song Galaxy</h1>
        <p className="text-white/40 text-sm mt-1">
          {played.length.toLocaleString()} songs · energy → across, mood ↑ up ·
          brighter stars are played more · color = the state each song serves best
        </p>
      </div>

      {/* State filter chips */}
      <div className="flex flex-wrap gap-2">
        {Object.entries(STATE_CONFIG)
          .filter(([s]) => stateCounts[s])
          .map(([state, { color, label }]) => {
            const active = filter === state;
            return (
              <button
                key={state}
                onClick={() => setFilter(active ? null : state)}
                className="flex items-center gap-2 px-3 py-1.5 rounded-full border transition-all"
                style={{
                  borderColor: active ? `${color}70` : `${color}25`,
                  background:  active ? `${color}1e` : "transparent",
                  opacity:     filter !== null && !active ? 0.4 : 1,
                }}
              >
                <span className="h-2 w-2 rounded-full" style={{ background: color, boxShadow: `0 0 6px ${color}` }} />
                <span className="text-xs" style={{ color }}>{label}</span>
                <span className="text-xs text-white/30">{stateCounts[state]}</span>
              </button>
            );
          })}
        {filter && (
          <button onClick={() => setFilter(null)} className="text-xs text-white/30 hover:text-white/60 px-2">
            clear
          </button>
        )}
      </div>

      {/* The galaxy */}
      <div ref={wrapRef} className="relative rounded-2xl border border-white/8 overflow-hidden">
        <canvas
          ref={canvasRef}
          onMouseMove={onMouseMove}
          onMouseLeave={() => setHovered(null)}
          className="block w-full cursor-crosshair"
        />
        {/* Hover tooltip */}
        {hovered && (
          <div
            className="absolute pointer-events-none bg-[#0a0a14]/95 border border-white/12 rounded-xl px-3.5 py-2.5 text-xs shadow-2xl z-10 max-w-[220px]"
            style={{
              left: Math.min(hovered.px + 14, (wrapRef.current?.clientWidth ?? 600) - 230),
              top:  Math.max(hovered.py - 60, 8),
            }}
          >
            <p className="font-semibold text-white/90 leading-tight">{hovered.star.t.track_name}</p>
            <p className="text-white/40 mt-0.5">{hovered.star.t.artist_name}</p>
            <div className="flex gap-2 mt-1.5 flex-wrap items-center">
              <span style={{ color: hovered.star.color }}>
                {STATE_CONFIG[hovered.star.state]?.label}
              </span>
              {hovered.star.t.tempo != null && (
                <span className="text-white/40">{Math.round(hovered.star.t.tempo)} BPM</span>
              )}
              <span className="text-white/30">{hovered.star.t.play_count}×</span>
            </div>
          </div>
        )}
      </div>

      <p className="text-[11px] text-white/25">
        Hover a star for the song · click a state chip to isolate its constellation
      </p>
    </div>
  );
}
