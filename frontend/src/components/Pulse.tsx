"use client";

import { useEffect, useRef } from "react";

/**
 * The Pulse — Vitune's signature visualization.
 *
 * One continuous line: an ECG heartbeat on the left morphs into an audio
 * waveform on the right. Every part is driven by live data:
 *   beat spacing   ← resting heart rate
 *   beat jitter    ← HRV
 *   beat amplitude ← recovery score
 *   wave height    ← track energy
 *   wave density   ← track tempo
 *   wave roughness ← track valence (inverted — happier = smoother)
 *   color at center← current health state
 */

export interface PulseProps {
  stateColor: string;
  rhr: number;      // resting heart rate, bpm
  hrv: number;      // ms
  recovery: number; // 0–100
  tempo: number;    // bpm
  energy: number;   // 0–1
  valence: number;  // 0–1
}

const SPEED = 130; // px per second the signal scrolls

function hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [
    parseInt(h.slice(0, 2), 16),
    parseInt(h.slice(2, 4), 16),
    parseInt(h.slice(4, 6), 16),
  ];
}

/** Sample the rainbow at position p ∈ [0,1]. */
function colorAt(stops: [number, string][], p: number): string {
  for (let i = 0; i < stops.length - 1; i++) {
    const [pa, ca] = stops[i];
    const [pb, cb] = stops[i + 1];
    if (p >= pa && p <= pb) {
      const t = (p - pa) / (pb - pa);
      const [r1, g1, b1] = hexToRgb(ca);
      const [r2, g2, b2] = hexToRgb(cb);
      return `rgb(${Math.round(r1 + (r2 - r1) * t)},${Math.round(g1 + (g2 - g1) * t)},${Math.round(b1 + (b2 - b1) * t)})`;
    }
  }
  return stops[stops.length - 1][1];
}

// Deterministic pseudo-random per beat index — same beat always jitters the
// same way, so the trace doesn't flicker between frames.
function noise(k: number): number {
  const x = Math.sin(k * 127.1) * 43758.5453;
  return (x - Math.floor(x)) * 2 - 1;
}

function gauss(u: number, c: number, w: number, a: number): number {
  const d = (u - c) / w;
  return a * Math.exp(-d * d);
}

interface Particle {
  p: number;     // 0–1 position along the line
  speed: number; // fraction of width per second
  size: number;
}

export default function Pulse(props: PulseProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef   = useRef<HTMLDivElement>(null);
  const propsRef  = useRef(props);
  propsRef.current = props;

  const particlesRef = useRef<Particle[]>([]);

  useEffect(() => {
    if (particlesRef.current.length === 0) {
      particlesRef.current = Array.from({ length: 14 }, () => ({
        p: Math.random(),
        speed: 0.03 + Math.random() * 0.05,
        size: 1.2 + Math.random() * 1.8,
      }));
    }

    let raf = 0;
    let lastT = performance.now();
    let sizedW = 0;

    const frame = (nowMs: number) => {
      const canvas = canvasRef.current;
      const wrap = wrapRef.current;
      if (!canvas || !wrap) { raf = requestAnimationFrame(frame); return; }

      const { stateColor, rhr, hrv, recovery, tempo, energy, valence } = propsRef.current;

      const dpr = window.devicePixelRatio || 1;
      const w = wrap.clientWidth;
      const h = Math.max(220, Math.min(320, Math.round(w * 0.26)));
      if (w !== sizedW || canvas.height !== h * dpr) {
        canvas.width = w * dpr;
        canvas.height = h * dpr;
        canvas.style.width = `${w}px`;
        canvas.style.height = `${h}px`;
        sizedW = w;
      }

      const ctx = canvas.getContext("2d");
      if (!ctx) { raf = requestAnimationFrame(frame); return; }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const t = nowMs / 1000;
      const dt = Math.min(0.05, (nowMs - lastT) / 1000);
      lastT = nowMs;

      const base  = h * 0.52;
      const scale = h * 0.30;

      // ---- signal definitions -------------------------------------------
      const T = 60 / Math.max(rhr, 35);              // seconds per heartbeat
      const jitter = Math.min(0.16, hrv / 600);      // HRV → beat irregularity
      const ecgAmp = 0.45 + (recovery / 100) * 0.55; // recovery → spike height

      const beatStart = (k: number) => k * T + jitter * T * noise(k);
      const beatPhase = (s: number): number => {
        const k0 = Math.floor(s / T);
        for (let k = k0 - 2; k <= k0 + 2; k++) {
          const a = beatStart(k), b = beatStart(k + 1);
          if (s >= a && s < b) return (s - a) / (b - a);
        }
        return (((s % T) + T) % T) / T;
      };

      const ecg = (s: number): number => {
        const u = beatPhase(s);
        return ecgAmp * (
          gauss(u, 0.16, 0.035, 0.13) +   // P wave
          gauss(u, 0.27, 0.012, -0.12) +  // Q
          gauss(u, 0.30, 0.014, 1.00) +   // R spike
          gauss(u, 0.335, 0.015, -0.22) + // S
          gauss(u, 0.52, 0.060, 0.22)     // T wave
        );
      };

      const f = Math.max(tempo, 40) / 60;         // track beats per second
      const rough = 1 - valence;                  // darker mood = more jagged
      const musAmp = 0.25 + energy * 0.75;
      const music = (s: number): number => {
        const env = 0.55 + 0.45 * Math.abs(Math.sin(Math.PI * s * f));
        const sig =
          (Math.sin(2 * Math.PI * s * f * 2) +
            rough * (0.5 * Math.sin(2 * Math.PI * s * f * 4.3 + 1.3) +
                     0.3 * Math.sin(2 * Math.PI * s * f * 8.9 + 4.1))) /
          (1 + rough * 0.8);
        return sig * env * musAmp;
      };

      // heart→music blend across the middle of the canvas
      const blend = (x: number): number => {
        const p = Math.max(0, Math.min(1, (x / w - 0.40) / 0.20));
        return p * p * (3 - 2 * p); // smoothstep
      };

      // ---- the rainbow ---------------------------------------------------
      // Warm biological left → state color at the merge → cool electronic right
      const stops: [number, string][] = [
        [0.00, "#f43f5e"], // rose — the heart
        [0.20, "#fb923c"], // orange
        [0.35, "#facc15"], // gold
        [0.50, stateColor], // your state, where body meets music
        [0.66, "#06b6d4"], // cyan
        [0.82, "#8b5cf6"], // violet
        [1.00, "#ec4899"], // magenta
      ];
      const grad = ctx.createLinearGradient(0, 0, w, 0);
      for (const [p, c] of stops) grad.addColorStop(p, c);

      // faint baseline
      ctx.strokeStyle = "rgba(255,255,255,0.05)";
      ctx.setLineDash([2, 6]);
      ctx.beginPath();
      ctx.moveTo(0, base);
      ctx.lineTo(w, base);
      ctx.stroke();
      ctx.setLineDash([]);

      // ---- trace the line -------------------------------------------------
      const top: [number, number][] = [];
      const bot: [number, number][] = [];
      for (let x = 0; x <= w; x += 2) {
        const s = t - (w - x) / SPEED;
        const m = blend(x);
        const sig = ecg(s) * (1 - m) + music(s) * m;
        top.push([x, base - sig * scale]);
        bot.push([x, base + sig * scale * m]); // mirror grows in as it becomes music
      }

      // filled waveform body (right side)
      ctx.beginPath();
      ctx.moveTo(top[0][0], top[0][1]);
      for (const [x, y] of top) ctx.lineTo(x, y);
      for (let i = bot.length - 1; i >= 0; i--) ctx.lineTo(bot[i][0], bot[i][1]);
      ctx.closePath();
      ctx.globalAlpha = 0.14;
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.globalAlpha = 1;

      // glow pass then crisp pass
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      for (const [width, alpha] of [[7, 0.22], [2.2, 1]] as const) {
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = grad;
        ctx.lineWidth = width;
        ctx.beginPath();
        ctx.moveTo(top[0][0], top[0][1]);
        for (const [x, y] of top) ctx.lineTo(x, y);
        ctx.stroke();
      }
      // mirrored line, quieter
      ctx.globalAlpha = 0.5;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(bot[0][0], bot[0][1]);
      for (const [x, y] of bot) ctx.lineTo(x, y);
      ctx.stroke();
      ctx.globalAlpha = 1;

      // ---- merge node — flashes on each heartbeat -------------------------
      const u = beatPhase(t);
      const flash = gauss(u, 0.30, 0.09, 1);
      const nodeR = 3.5 + 4.5 * flash;
      ctx.globalCompositeOperation = "lighter";
      const node = ctx.createRadialGradient(w / 2, base, 0, w / 2, base, nodeR * 5);
      node.addColorStop(0, stateColor + "ee");
      node.addColorStop(0.4, stateColor + "55");
      node.addColorStop(1, stateColor + "00");
      ctx.fillStyle = node;
      ctx.beginPath();
      ctx.arc(w / 2, base, nodeR * 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(w / 2, base, 1.6 + flash, 0, Math.PI * 2);
      ctx.fill();

      // ---- spectrum particles drifting along the line ---------------------
      for (const pt of particlesRef.current) {
        pt.p += pt.speed * dt;
        if (pt.p > 1) pt.p -= 1;
        const px = pt.p * w;
        const s = t - (w - px) / SPEED;
        const m = blend(px);
        const sig = ecg(s) * (1 - m) + music(s) * m;
        const py = base - sig * scale;
        const c = colorAt(stops, pt.p);
        const g = ctx.createRadialGradient(px, py, 0, px, py, pt.size * 3.5);
        g.addColorStop(0, c);
        g.addColorStop(1, "rgba(0,0,0,0)");
        ctx.globalAlpha = 0.85;
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(px, py, pt.size * 3.5, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = "source-over";

      raf = requestAnimationFrame(frame);
    };

    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, []);

  return (
    <div ref={wrapRef} className="relative w-full select-none">
      <canvas ref={canvasRef} className="block w-full" />
      <span className="absolute bottom-1 left-1 text-[10px] uppercase tracking-[0.25em] text-rose-400/50">
        your body
      </span>
      <span className="absolute bottom-1 right-1 text-[10px] uppercase tracking-[0.25em] text-fuchsia-400/50">
        your music
      </span>
    </div>
  );
}
