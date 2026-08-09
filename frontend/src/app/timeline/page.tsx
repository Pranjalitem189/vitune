"use client";

import { useEffect, useState } from "react";
import {
  ResponsiveContainer, ComposedChart, Area, Bar, XAxis, YAxis,
  Tooltip, CartesianGrid,
} from "recharts";
import { fetchDailySummaries } from "@/lib/api";
import type { DailySummary } from "@/lib/api";

const STATE_COLORS: Record<string, string> = {
  energized: "#10b981",
  focus:     "#6366f1",
  calm:      "#f59e0b",
  recovery:  "#0ea5e9",
  sleep:     "#8b5cf6",
  idle:      "#64748b",
};

const RANGES = [
  { days: 14,  label: "2W" },
  { days: 30,  label: "1M" },
  { days: 60,  label: "2M" },
  { days: 120, label: "All" },
];

interface DayRow extends DailySummary {
  label: string;
}

function CustomTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload as DayRow;
  const color = STATE_COLORS[d.state] ?? "#64748b";
  return (
    <div className="bg-[#0a0a14] border border-white/10 rounded-xl px-4 py-3 text-xs space-y-1 shadow-xl">
      <p className="font-semibold text-white/80">{d.date}</p>
      <p style={{ color }} className="capitalize font-medium">{d.state}</p>
      {d.recovery_score != null && <p className="text-white/50">Recovery: <span className="text-white">{Math.round(d.recovery_score)}%</span></p>}
      {d.strain_score   != null && <p className="text-white/50">Strain: <span className="text-white">{d.strain_score.toFixed(1)}</span></p>}
      {d.sleep_score    != null && <p className="text-white/50">Sleep: <span className="text-white">{Math.round(d.sleep_score)}%</span></p>}
      <p className="text-white/50">Songs played: <span className="text-white">{d.songs_played}</span></p>
    </div>
  );
}

function StateDot({ cx, cy, payload }: any) {
  const color = STATE_COLORS[payload?.state ?? "idle"] ?? "#64748b";
  return <circle cx={cx} cy={cy} r={3.5} fill={color} stroke="#000" strokeWidth={1} opacity={0.9} />;
}

export default function TimelinePage() {
  const [rows, setRows]       = useState<DayRow[]>([]);
  const [days, setDays]       = useState(30);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchDailySummaries(days)
      .then((d) =>
        setRows([...d].reverse().map((s) => ({ ...s, label: s.date.slice(5) })))
      )
      .finally(() => setLoading(false));
  }, [days]);

  // Days each state occurred, for the summary chips
  const stateCounts = rows.reduce<Record<string, number>>((acc, r) => {
    acc[r.state] = (acc[r.state] ?? 0) + 1;
    return acc;
  }, {});

  const totalSongs = rows.reduce((a, r) => a + r.songs_played, 0);

  if (loading && rows.length === 0) {
    return <div className="min-h-screen flex items-center justify-center text-white/30 text-sm">Loading...</div>;
  }

  if (rows.length === 0) {
    return (
      <div className="min-h-screen flex items-center justify-center text-white/30 text-sm">
        No health data yet — connect Whoop to see your timeline
      </div>
    );
  }

  return (
    <div className="min-h-screen px-6 py-10 max-w-5xl mx-auto space-y-8">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-2xl font-bold">Timeline River</h1>
          <p className="text-white/40 text-sm mt-1">
            {rows.length} days of body data · {totalSongs.toLocaleString()} songs played
          </p>
        </div>
        {/* Range selector */}
        <div className="flex gap-1 rounded-full border border-white/10 p-1">
          {RANGES.map(({ days: d, label }) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              className={`px-3 py-1 rounded-full text-xs font-medium transition-all ${
                days === d ? "bg-white/10 text-white" : "text-white/35 hover:text-white/60"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* State summary chips */}
      <div className="flex flex-wrap gap-2">
        {Object.entries(STATE_COLORS)
          .filter(([s]) => stateCounts[s])
          .map(([state, color]) => (
            <div
              key={state}
              className="flex items-center gap-2 px-3 py-1.5 rounded-full border"
              style={{ borderColor: `${color}30`, background: `${color}0a` }}
            >
              <span className="h-2 w-2 rounded-full" style={{ background: color }} />
              <span className="text-xs capitalize" style={{ color }}>{state}</span>
              <span className="text-xs text-white/30">{stateCounts[state]}d</span>
            </div>
          ))}
      </div>

      {/* Recovery river + songs */}
      <div className="rounded-2xl border border-white/8 bg-white/[0.02] p-6">
        <p className="text-xs text-white/30 uppercase tracking-widest mb-6">
          Recovery & listening volume
        </p>
        <ResponsiveContainer width="100%" height={320}>
          <ComposedChart data={rows} margin={{ top: 4, right: 16, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="recGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#10b981" stopOpacity={0.35} />
                <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="sleepGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#8b5cf6" stopOpacity={0.25} />
                <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#ffffff08" />
            <XAxis
              dataKey="label"
              tick={{ fill: "#ffffff30", fontSize: 10 }}
              axisLine={false}
              tickLine={false}
              interval={Math.max(0, Math.floor(rows.length / 12) - 1)}
            />
            <YAxis yAxisId="left"  domain={[0, 100]} tick={{ fill: "#ffffff30", fontSize: 11 }} axisLine={false} tickLine={false} width={32} />
            <YAxis yAxisId="right" orientation="right" domain={[0, "auto"]} tick={{ fill: "#ffffff30", fontSize: 11 }} axisLine={false} tickLine={false} width={34} />
            <Tooltip content={<CustomTooltip />} />
            <Bar  yAxisId="right" dataKey="songs_played" fill="#6366f138" radius={[3, 3, 0, 0]} maxBarSize={14} />
            <Area yAxisId="left"  dataKey="sleep_score"    fill="url(#sleepGrad)" stroke="#8b5cf680" strokeWidth={1.5} dot={false} />
            <Area
              yAxisId="left"
              dataKey="recovery_score"
              fill="url(#recGrad)"
              stroke="#10b981"
              strokeWidth={2}
              dot={rows.length <= 45 ? <StateDot /> : false}
            />
          </ComposedChart>
        </ResponsiveContainer>
        <div className="flex gap-6 mt-4 text-xs text-white/30">
          <span><span className="inline-block h-1.5 w-4 bg-[#10b981] rounded mr-1.5 align-middle" />Recovery %</span>
          <span><span className="inline-block h-1.5 w-4 bg-[#8b5cf6] rounded mr-1.5 align-middle" />Sleep %</span>
          <span><span className="inline-block h-2.5 w-3 bg-[#6366f1] rounded mr-1.5 align-middle opacity-60" />Songs played</span>
          {rows.length <= 45 && <span className="text-white/20">· dots colored by state</span>}
        </div>
      </div>

      {/* Day-by-day state strip */}
      <div className="rounded-2xl border border-white/8 bg-white/[0.02] p-6">
        <p className="text-xs text-white/30 uppercase tracking-widest mb-1">Daily state</p>
        <p className="text-[11px] text-white/20 mb-4">Bar height = recovery · color = state</p>
        <div className="flex gap-px items-end" style={{ height: 64 }}>
          {rows.map((d) => (
            <div key={d.date} className="flex-1 group relative h-full flex items-end">
              <div
                className="w-full rounded-sm transition-all group-hover:opacity-100"
                style={{
                  height: `${Math.max(10, Math.round(((d.recovery_score ?? 50) / 100) * 100))}%`,
                  background: STATE_COLORS[d.state] ?? "#64748b",
                  opacity: 0.65,
                }}
              />
              <div className="absolute bottom-full mb-2 left-1/2 -translate-x-1/2 bg-[#0a0a14] border border-white/10 rounded-lg px-2.5 py-1.5 text-[10px] text-white/70 whitespace-nowrap opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-10">
                {d.date} · <span className="capitalize" style={{ color: STATE_COLORS[d.state] }}>{d.state}</span> · {d.songs_played} songs
              </div>
            </div>
          ))}
        </div>
        <div className="flex justify-between mt-2 text-[9px] text-white/20">
          <span>{rows[0]?.date}</span>
          <span>{rows[rows.length - 1]?.date}</span>
        </div>
      </div>
    </div>
  );
}
