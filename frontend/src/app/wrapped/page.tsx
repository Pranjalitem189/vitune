"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchWeeklyWrapped } from "@/lib/api";
import type { WeeklyWrapped } from "@/lib/api";

const SLIDE_MS = 7000;

const STATE_CONFIG: Record<string, { color: string; label: string; blurb: string }> = {
  energized: { color: "#10b981", label: "Energized", blurb: "your body ran hot and ready" },
  focus:     { color: "#6366f1", label: "Focus",     blurb: "recovered, rested, locked in" },
  calm:      { color: "#f59e0b", label: "Calm",      blurb: "steady, grounded, cruising" },
  recovery:  { color: "#0ea5e9", label: "Recovery",  blurb: "your body asked for gentleness" },
  sleep:     { color: "#8b5cf6", label: "Sleep",     blurb: "running on empty, craving rest" },
};

/* ------------------------------------------------------------------ */
/* Small building blocks                                              */
/* ------------------------------------------------------------------ */

function CountUp({ to, className, style, delay = 0 }: {
  to: number; className?: string; style?: React.CSSProperties; delay?: number;
}) {
  const [v, setV] = useState(0);
  useEffect(() => {
    let raf = 0;
    const start = performance.now() + delay;
    const dur = 1300;
    const step = (t: number) => {
      const p = Math.min(1, Math.max(0, (t - start) / dur));
      setV(Math.round(to * (1 - Math.pow(1 - p, 3))));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to, delay]);
  return <span className={className} style={style}>{v.toLocaleString()}</span>;
}

function Delta({ now, prev, unit = "", goodUp = true }: {
  now: number | null; prev: number | null; unit?: string; goodUp?: boolean;
}) {
  if (now == null || prev == null) return null;
  const d = now - prev;
  if (Math.abs(d) < 0.5) return <span className="text-white/30 text-sm">— same as last week</span>;
  const up = d > 0;
  const good = up === goodUp;
  return (
    <span className="text-sm font-medium" style={{ color: good ? "#34d399" : "#fb7185" }}>
      {up ? "↑" : "↓"} {Math.abs(Math.round(d))}{unit} vs last week
    </span>
  );
}

function Sparkles({ n = 16, color = "#ffffff" }: { n?: number; color?: string }) {
  const dots = useRef(
    Array.from({ length: n }, () => ({
      left: Math.random() * 100,
      top: Math.random() * 100,
      size: 2 + Math.random() * 3,
      delay: Math.random() * 2.5,
    }))
  );
  return (
    <div className="absolute inset-0 pointer-events-none overflow-hidden">
      {dots.current.map((d, i) => (
        <span
          key={i}
          className="twinkle absolute rounded-full"
          style={{
            left: `${d.left}%`, top: `${d.top}%`,
            width: d.size, height: d.size,
            background: color, boxShadow: `0 0 8px ${color}`,
            animationDelay: `${d.delay}s`,
          }}
        />
      ))}
    </div>
  );
}

function Slide({ children, bg }: { children: React.ReactNode; bg: string }) {
  return (
    <div
      className="drift-bg absolute inset-0 flex flex-col items-center justify-center text-center px-8"
      style={{ backgroundImage: bg }}
    >
      {children}
    </div>
  );
}

const Kicker = ({ children, delay = 0 }: { children: React.ReactNode; delay?: number }) => (
  <p className="rise-in text-[11px] uppercase tracking-[0.35em] text-white/45 mb-4" style={{ animationDelay: `${delay}ms` }}>
    {children}
  </p>
);

/* ------------------------------------------------------------------ */
/* The story                                                          */
/* ------------------------------------------------------------------ */

export default function WrappedPage() {
  const [data, setData] = useState<WeeklyWrapped | null>(null);
  const [loading, setLoading] = useState(true);
  const [idx, setIdx] = useState(0);

  useEffect(() => {
    fetchWeeklyWrapped().then(setData).catch(() => {}).finally(() => setLoading(false));
  }, []);

  const fmtRange = (r?: { start: string; end: string }) => {
    if (!r) return "";
    const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
    // parse at midday so timezone offsets can't shift the calendar day
    return `${new Date(r.start + "T12:00:00").toLocaleDateString("en", opts)} – ${new Date(r.end + "T12:00:00").toLocaleDateString("en", opts)}`;
  };

  const L = data?.listening;
  const B = data?.body;
  const S = data?.sound;
  const days = data?.days ?? [];
  const dom = B?.dominant_state ? STATE_CONFIG[B.dominant_state] : null;
  const domColor = dom?.color ?? "#6366f1";

  const slides: { bg: string; el: React.ReactNode }[] = !data?.has_data ? [] : [

    /* 1 — cover */
    {
      bg: "linear-gradient(135deg, #1e1b4b, #4c1d95, #831843, #1e1b4b)",
      el: (
        <>
          <Sparkles n={22} color="#c4b5fd" />
          <div className="float-y">
            <p className="pop-in text-6xl mb-6">✨</p>
          </div>
          <Kicker>{fmtRange(data?.range)}</Kicker>
          <h1 className="pop-in text-5xl sm:text-6xl font-black leading-tight" style={{ animationDelay: "150ms" }}>
            Your Week,<br />
            <span className="bg-clip-text text-transparent bg-gradient-to-r from-rose-400 via-amber-300 to-violet-400">
              Wrapped
            </span>
          </h1>
          <p className="rise-in text-white/40 text-sm mt-6" style={{ animationDelay: "600ms" }}>
            seven days of your body and your music, one story
          </p>
        </>
      ),
    },

    /* 2 — body week */
    {
      bg: `linear-gradient(150deg, #030308, ${domColor}30, #030308)`,
      el: (
        <>
          <Kicker>Your body spent the week mostly</Kicker>
          <h2 className="pop-in text-6xl font-black" style={{ color: domColor, textShadow: `0 0 60px ${domColor}80`, animationDelay: "120ms" }}>
            {dom?.label ?? "—"}
          </h2>
          {dom && (
            <p className="rise-in text-white/50 text-sm mt-3" style={{ animationDelay: "400ms" }}>{dom.blurb}</p>
          )}
          <div className="flex gap-3 mt-10">
            {days.map((d, i) => {
              const c = d.state ? STATE_CONFIG[d.state]?.color ?? "#475569" : "#1e293b";
              return (
                <div key={d.date} className="pop-in flex flex-col items-center gap-2" style={{ animationDelay: `${550 + i * 110}ms` }}>
                  <span
                    className="h-9 w-9 rounded-full border"
                    style={{ background: `${c}30`, borderColor: `${c}90`, boxShadow: `0 0 14px ${c}50` }}
                  />
                  <span className="text-[10px] text-white/35">{d.weekday}</span>
                </div>
              );
            })}
          </div>
          {B?.avg.recovery != null && (
            <div className="rise-in mt-10" style={{ animationDelay: "1400ms" }}>
              <p className="text-4xl font-bold text-rose-400">
                <CountUp to={Math.round(B.avg.recovery)} delay={1400} />%
              </p>
              <p className="text-[11px] uppercase tracking-widest text-white/35 mt-1">avg recovery</p>
              <div className="mt-1"><Delta now={B.avg.recovery} prev={B.prev_avg.recovery} unit="%" /></div>
            </div>
          )}
        </>
      ),
    },

    /* 3 — listening volume */
    {
      bg: "linear-gradient(150deg, #030308, #0e3a3a, #052e2b, #030308)",
      el: (
        <>
          <Kicker>Meanwhile, in your ears</Kicker>
          <div className="grid grid-cols-2 gap-x-14 gap-y-10 mt-4">
            {[
              { v: L?.plays ?? 0,          label: "songs played",   color: "#34d399", d: 200 },
              { v: L?.minutes ?? 0,        label: "minutes",        color: "#22d3ee", d: 450 },
              { v: L?.unique_artists ?? 0, label: "artists",        color: "#facc15", d: 700 },
              { v: L?.new_tracks ?? 0,     label: "new discoveries",color: "#e879f9", d: 950 },
            ].map(({ v, label, color, d }) => (
              <div key={label} className="pop-in" style={{ animationDelay: `${d}ms` }}>
                <p className="text-5xl font-black tabular-nums" style={{ color, textShadow: `0 0 40px ${color}60` }}>
                  <CountUp to={v} delay={d} />
                </p>
                <p className="text-[11px] uppercase tracking-widest text-white/35 mt-2">{label}</p>
              </div>
            ))}
          </div>
        </>
      ),
    },

    /* 4 — top track */
    {
      bg: "linear-gradient(150deg, #030308, #713f12, #7c2d12, #030308)",
      el: (
        <>
          <Sparkles n={14} color="#fcd34d" />
          <Kicker>Your song of the week</Kicker>
          <p className="pop-in text-5xl mb-5" style={{ animationDelay: "100ms" }}>👑</p>
          <h2 className="pop-in text-4xl sm:text-5xl font-black text-amber-300 max-w-2xl leading-tight" style={{ animationDelay: "250ms", textShadow: "0 0 50px rgba(252,211,77,0.4)" }}>
            {L?.top_tracks[0]?.name ?? "—"}
          </h2>
          <p className="rise-in text-white/50 mt-3" style={{ animationDelay: "550ms" }}>
            {L?.top_tracks[0]?.artist ?? ""} · {L?.top_tracks[0]?.plays ?? 0} plays
          </p>
          {(L?.top_tracks.length ?? 0) > 1 && (
            <div className="mt-10 space-y-2.5 w-full max-w-sm">
              {L!.top_tracks.slice(1).map((t, i) => (
                <div key={t.name} className="rise-in flex items-center gap-3 text-left" style={{ animationDelay: `${850 + i * 200}ms` }}>
                  <span className="text-white/25 font-bold w-5 text-right">{i + 2}</span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-white/80 truncate">{t.name}</p>
                    <p className="text-xs text-white/35 truncate">{t.artist}</p>
                  </div>
                  <span className="text-xs text-white/30">{t.plays}×</span>
                </div>
              ))}
            </div>
          )}
        </>
      ),
    },

    /* 5 — top artist */
    {
      bg: "linear-gradient(150deg, #030308, #14532d, #052e16, #030308)",
      el: (
        <>
          <Sparkles n={12} color="#4ade80" />
          <Kicker>The voice you kept coming back to</Kicker>
          <h2 className="pop-in text-5xl sm:text-6xl font-black text-emerald-300 max-w-2xl leading-tight" style={{ animationDelay: "200ms", textShadow: "0 0 60px rgba(74,222,128,0.35)" }}>
            {L?.top_artist?.name ?? "—"}
          </h2>
          <p className="rise-in text-white/45 mt-5" style={{ animationDelay: "600ms" }}>
            <span className="text-emerald-300 font-bold">{L?.top_artist?.plays ?? 0}</span> plays across{" "}
            <span className="text-emerald-300 font-bold">{L?.unique_tracks ?? 0}</span> different songs this week
          </p>
        </>
      ),
    },

    /* 6 — sound of the week */
    {
      bg: "linear-gradient(150deg, #030308, #164e63, #3b0764, #030308)",
      el: (
        <>
          <Kicker>Your week sounded</Kicker>
          <h2 className="pop-in text-4xl sm:text-5xl font-black bg-clip-text text-transparent bg-gradient-to-r from-cyan-300 via-violet-300 to-fuchsia-300 leading-tight" style={{ animationDelay: "150ms" }}>
            {S?.vibe ?? "like you"}
          </h2>
          <div className="mt-12 w-full max-w-md space-y-6">
            {[
              { label: "Energy", v: S?.energy ?? 0, show: `${Math.round((S?.energy ?? 0) * 100)}%`, color: "#22d3ee", d: 500 },
              { label: "Mood",   v: S?.valence ?? 0, show: `${Math.round((S?.valence ?? 0) * 100)}%`, color: "#a78bfa", d: 750 },
              { label: "Tempo",  v: Math.min((S?.tempo ?? 0) / 180, 1), show: `${Math.round(S?.tempo ?? 0)} BPM`, color: "#e879f9", d: 1000 },
            ].map(({ label, v, show, color, d }) => (
              <div key={label} className="rise-in" style={{ animationDelay: `${d}ms` }}>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-white/40 uppercase tracking-widest">{label}</span>
                  <span className="font-bold" style={{ color }}>{show}</span>
                </div>
                <div className="h-2.5 rounded-full bg-white/8 overflow-hidden">
                  <div
                    className="grow-x h-full rounded-full"
                    style={{ width: `${v * 100}%`, background: `linear-gradient(90deg, ${color}70, ${color})`, boxShadow: `0 0 12px ${color}70`, animationDelay: `${d + 150}ms` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </>
      ),
    },

    /* 7 — body × music */
    {
      bg: `linear-gradient(150deg, #030308, #4a044e40, ${domColor}25, #030308)`,
      el: (
        <>
          <Kicker>Where body met music</Kicker>
          <div className="flex items-end gap-3 h-44 mt-4">
            {days.map((d, i) => {
              const c = d.state ? STATE_CONFIG[d.state]?.color ?? "#475569" : "#334155";
              const max = Math.max(...days.map((x) => x.plays), 1);
              const hPct = Math.max(6, (d.plays / max) * 100);
              return (
                <div key={d.date} className="flex flex-col items-center gap-2 h-full justify-end">
                  {d.recovery != null && (
                    <span className="pop-in text-[10px] font-bold" style={{ color: c, animationDelay: `${300 + i * 120}ms` }}>
                      {Math.round(d.recovery)}%
                    </span>
                  )}
                  <div
                    className="grow-y w-8 sm:w-10 rounded-t-lg"
                    style={{
                      height: `${hPct}%`,
                      background: `linear-gradient(180deg, ${c}, ${c}50)`,
                      boxShadow: `0 0 16px ${c}45`,
                      animationDelay: `${300 + i * 120}ms`,
                    }}
                  />
                  <span className="text-[10px] text-white/35">{d.weekday}</span>
                </div>
              );
            })}
          </div>
          <p className="rise-in text-[10px] uppercase tracking-widest text-white/25 mt-3" style={{ animationDelay: "1300ms" }}>
            bars = songs played · numbers = recovery · color = your state
          </p>
          {B?.best_day && (
            <p className="rise-in text-white/60 text-sm mt-7 max-w-md" style={{ animationDelay: "1600ms" }}>
              Your best-recovered day was{" "}
              <span className="font-bold" style={{ color: domColor }}>
                {B.best_day.weekday} ({Math.round(B.best_day.recovery ?? 0)}%)
              </span>
              {S?.energy_shift_pct != null && Math.abs(S.energy_shift_pct) >= 3 ? (
                <>
                  {" "}— and on recovered days your music ran{" "}
                  <span className="font-bold text-cyan-300">
                    {Math.abs(S.energy_shift_pct)}% {S.energy_shift_pct > 0 ? "more" : "less"} energetic
                  </span>
                </>
              ) : null}
              .
            </p>
          )}
        </>
      ),
    },

    /* 8 — outro recap */
    {
      bg: "linear-gradient(135deg, #1e1b4b, #0c4a6e, #4a044e, #1e1b4b)",
      el: (
        <>
          <Sparkles n={18} color="#93c5fd" />
          <Kicker>{fmtRange(data?.range)}</Kicker>
          <div className="pop-in rounded-3xl border border-white/12 bg-black/40 backdrop-blur-md px-8 py-7 max-w-sm w-full text-left space-y-3.5" style={{ animationDelay: "150ms" }}>
            <p className="text-center text-sm font-bold tracking-[0.3em] uppercase bg-clip-text text-transparent bg-gradient-to-r from-rose-400 via-amber-300 to-violet-400 mb-2">
              Vitune Wrapped
            </p>
            {[
              { k: "Mostly",        v: dom?.label ?? "—",                                  c: domColor },
              { k: "Songs",         v: `${L?.plays ?? 0} plays · ${L?.minutes ?? 0} min`,  c: "#34d399" },
              { k: "Song of week",  v: L?.top_tracks[0]?.name ?? "—",                      c: "#fcd34d" },
              { k: "Artist",        v: L?.top_artist?.name ?? "—",                         c: "#4ade80" },
              { k: "Sounded",       v: S?.vibe ?? "—",                                     c: "#a78bfa" },
              { k: "Avg recovery",  v: B?.avg.recovery != null ? `${Math.round(B.avg.recovery)}%` : "—", c: "#fb7185" },
            ].map(({ k, v, c }, i) => (
              <div key={k} className="rise-in flex items-baseline justify-between gap-4" style={{ animationDelay: `${400 + i * 150}ms` }}>
                <span className="text-[10px] uppercase tracking-widest text-white/35 shrink-0">{k}</span>
                <span className="text-sm font-semibold text-right truncate" style={{ color: c }}>{v}</span>
              </div>
            ))}
          </div>
          <p className="rise-in text-white/35 text-xs mt-8" style={{ animationDelay: "1500ms" }}>
            same time next week — your model got smarter all week 🎧
          </p>
        </>
      ),
    },
  ];

  const next = useCallback(() => setIdx((i) => Math.min(i + 1, slides.length - 1)), [slides.length]);
  const prev = useCallback(() => setIdx((i) => Math.max(i - 1, 0)), []);

  // auto-advance
  useEffect(() => {
    if (!data?.has_data || idx >= slides.length - 1) return;
    const t = setTimeout(next, SLIDE_MS);
    return () => clearTimeout(t);
  }, [idx, data, next, slides.length]);

  // keyboard navigation
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight" || e.key === " ") next();
      if (e.key === "ArrowLeft") prev();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [next, prev]);

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center text-white/30 text-sm">Wrapping your week…</div>;
  }

  if (!data?.has_data) {
    return (
      <div className="min-h-screen flex items-center justify-center text-center px-8">
        <div>
          <p className="text-white/40 text-sm">Not enough data this week yet.</p>
          <p className="text-white/20 text-xs mt-2">Wear your Whoop, play some music, come back in a few days.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 top-16 overflow-hidden select-none">
      {/* story progress segments */}
      <div className="absolute top-3 left-4 right-4 z-30 flex gap-1.5">
        {slides.map((_, i) => (
          <div key={i} className="flex-1 h-[3px] rounded-full bg-white/15 overflow-hidden">
            {i < idx && <div className="h-full w-full bg-white/80" />}
            {i === idx && (
              <div
                key={`p-${idx}`}
                className="h-full bg-white/80"
                style={{ animation: `wrapped-progress ${SLIDE_MS}ms linear both` }}
              />
            )}
          </div>
        ))}
      </div>

      {/* active slide — key remounts so entrance animations replay */}
      <div key={idx} className="absolute inset-0">
        <Slide bg={slides[idx].bg}>{slides[idx].el}</Slide>
      </div>

      {/* tap zones */}
      <button aria-label="previous" onClick={prev} className="absolute inset-y-0 left-0 w-1/4 z-20 cursor-w-resize" />
      <button aria-label="next" onClick={next} className="absolute inset-y-0 right-0 w-3/4 z-20 cursor-e-resize" />

      {/* hint */}
      <p className="absolute bottom-4 left-1/2 -translate-x-1/2 z-30 text-[10px] text-white/25 uppercase tracking-widest">
        tap to continue · {idx + 1}/{slides.length}
      </p>
    </div>
  );
}
