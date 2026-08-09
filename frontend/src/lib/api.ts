export interface Status {
  spotify_connected: boolean;
  whoop_connected: boolean;
  currently_playing: {
    track_name: string;
    artist_name: string;
    album_name: string;
    started_at: string;
    progress_ms: number;
    duration_ms: number;
    audio_features: {
      tempo: number | null;
      energy: number | null;
      valence: number | null;
      danceability: number | null;
    } | null;
  } | null;
  latest_health: {
    timestamp: string;
    heart_rate: number | null;
    hrv: number | null;
    respiratory_rate: number | null;
    recovery_score: number | null;
    strain_score: number | null;
    sleep_score: number | null;
  } | null;
  current_state: {
    state: string;
    score: number;
    scores: Record<string, number>;
  } | null;
  scheduler_running: boolean;
}

export interface PlaybackEvent {
  id: number;
  track_name: string;
  artist_name: string;
  album_name: string;
  started_at: string;
  ended_at: string | null;
  completed: boolean;
  context_type: string | null;
  audio_features: {
    tempo: number | null;
    energy: number | null;
    valence: number | null;
    danceability: number | null;
    acousticness: number | null;
    instrumentalness: number | null;
    loudness: number | null;
    speechiness: number | null;
  } | null;
}

export interface DailySummary {
  date: string;
  recovery_score: number | null;
  strain_score: number | null;
  sleep_score: number | null;
  sleep_duration_hours: number | null;
  rhr: number | null;
  hrv_avg: number | null;
  spo2: number | null;
  songs_played: number;
  state: string;
}

export interface InsightTrack {
  track_id: number;
  track_name: string;
  artist_name: string | null;
  tempo: number | null;
  energy: number | null;
  valence: number | null;
  danceability: number | null;
  acousticness: number | null;
  dominant_state: string | null;
  state_score: number | null;
  play_count: number;
}

export interface TopTrack {
  track_name: string;
  artist_name: string | null;
  combined_score: number;
  behavior_score: number;
  feature_score: number;
  play_count: number;
  audio_features: {
    tempo: number | null;
    energy: number | null;
    valence: number | null;
    danceability: number | null;
  } | null;
}

export async function fetchStatus(): Promise<Status> {
  const res = await fetch("/api/status");
  if (!res.ok) throw new Error("Failed to fetch status");
  return res.json();
}

export async function fetchRecentPlayback(limit = 20): Promise<PlaybackEvent[]> {
  const res = await fetch(`/api/playback/recent?limit=${limit}`);
  if (!res.ok) throw new Error("Failed to fetch playback");
  return res.json();
}

export async function fetchDailySummaries(days = 30): Promise<DailySummary[]> {
  const res = await fetch(`/api/health/daily?days=${days}`);
  if (!res.ok) throw new Error("Failed to fetch daily summaries");
  return res.json();
}

export async function fetchInsightTracks(): Promise<InsightTrack[]> {
  const res = await fetch("/api/insights/tracks");
  if (!res.ok) throw new Error("Failed to fetch insight tracks");
  return res.json();
}

export async function fetchTopTracks(state: string, limit = 10): Promise<TopTrack[]> {
  const res = await fetch(`/api/insights/top-tracks?state=${state}&limit=${limit}`);
  if (!res.ok) throw new Error("Failed to fetch top tracks");
  return res.json();
}

export interface Recommendation {
  track_id: number;
  track_name: string;
  artist_name: string | null;
  final_score: number;
  ml_score: number | null;
  rule_score: number;
  model_used: "ml_ensemble" | "rule_fallback";
  feedback: number; // 1 = liked, -1 = disliked, 0 = none (for current state)
  audio_features: {
    tempo: number | null;
    energy: number | null;
    valence: number | null;
    danceability: number | null;
  } | null;
}

export interface RecommendationResponse {
  state: string;
  model_used: "ml_ensemble" | "rule_fallback";
  model_ready: boolean;
  track_count: number;
  tracks: Recommendation[];
  training_info: {
    n_samples?: number;
    n_completed?: number;
    n_skipped?: number;
    temporal_auc?: number;
    cv_auc_mean?: number;
    cv_auc_std?: number;
  };
}

export interface MLStatus {
  model_ready: boolean;
  message?: string;
  metrics?: {
    n_samples: number;
    n_completed: number;
    n_skipped: number;
    trained_at?: string;
    feature_importances?: Record<string, number>;
    temporal_auc?: number;
    cv_auc_mean?: number;
    cv_auc_std?: number;
  };
}

export async function fetchRecommendations(state?: string, limit = 10): Promise<RecommendationResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (state) params.set("state", state);
  const res = await fetch(`/api/recommendations?${params}`);
  if (!res.ok) throw new Error("Failed to fetch recommendations");
  return res.json();
}

export async function fetchMLStatus(): Promise<MLStatus> {
  const res = await fetch("/api/ml/status");
  if (!res.ok) throw new Error("Failed to fetch ML status");
  return res.json();
}

export async function trainModel(): Promise<{ status: string; metrics: MLStatus["metrics"] }> {
  const res = await fetch("/api/ml/train", { method: "POST" });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Training failed");
  }
  return res.json();
}

export interface WrappedDay {
  date: string;
  weekday: string;
  state: string | null;
  recovery: number | null;
  plays: number;
  avg_energy: number | null;
}

export interface WeeklyWrapped {
  has_data: boolean;
  range?: { start: string; end: string };
  listening?: {
    plays: number;
    minutes: number;
    unique_tracks: number;
    unique_artists: number;
    new_tracks: number;
    completion_rate: number | null;
    completion_rate_prev: number | null;
    top_tracks: { name: string; artist: string | null; plays: number }[];
    top_artist: { name: string | null; plays: number } | null;
  };
  body?: {
    state_days: Record<string, number>;
    dominant_state: string | null;
    avg: { recovery: number | null; sleep: number | null; strain: number | null; hrv: number | null };
    prev_avg: { recovery: number | null; sleep: number | null; strain: number | null; hrv: number | null };
    best_day: WrappedDay | null;
  };
  sound?: {
    energy: number | null;
    valence: number | null;
    tempo: number | null;
    prev: { energy: number | null; valence: number | null; tempo: number | null };
    vibe: string | null;
    energy_shift_pct: number | null;
  };
  days?: WrappedDay[];
}

export async function fetchWeeklyWrapped(): Promise<WeeklyWrapped> {
  const res = await fetch("/api/wrapped/weekly");
  if (!res.ok) throw new Error("Failed to fetch wrapped");
  return res.json();
}

export async function sendFeedback(
  trackId: number,
  liked: boolean
): Promise<{ status: string; state: string; feedback: number }> {
  const res = await fetch("/api/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ track_id: trackId, liked }),
  });
  if (!res.ok) throw new Error("Failed to send feedback");
  return res.json();
}
