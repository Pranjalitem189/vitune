# Health × Music State Framework

> This describes the framework as actually implemented in `backend/services/correlator.py` and `backend/services/ml_recommender.py`. The original pre-build design notes (5 states including a separate genre-tagging pipeline, HR-delta-during-song signals) evolved into this simpler, ML-backed version once real data was flowing — see the bottom of this doc for what changed and why.

## The Five States

Every day is scored against all five states (scores are independent, not mutually exclusive — a day can be both Calm and Focus). `classify_health_state()` derives each from that day's Whoop recovery, sleep, strain, and HRV:

| State | Formula (0–1 inputs) | Reads as |
|---|---|---|
| **Energized** | `0.55·recovery + 0.30·sleep + 0.15·strain` | high recovery, well-slept, some strain already — ready to push |
| **Focus** | `0.45·recovery + 0.35·sleep + 0.20·hrv` | recovered and rested, high HRV — clear-headed |
| **Calm** | `0.60·(1 − |recovery − 0.50|·2) + 0.40·sleep` | mid-range recovery, well-slept — steady, not wired |
| **Recovery** | `0.60·(1 − recovery) + 0.40·(1 − sleep)` | low recovery or poor sleep — body needs rest |
| **Sleep** | `0.60·(1 − sleep) + 0.40·(1 − recovery)` | poor sleep dominant — winding down |

The active state shown in the app is simply the highest-scoring one for today.

## Track Scoring

Each track gets a **combined score per state**, blended from two independent signals:

```
combined_score = 0.55 × behavior_score + 0.45 × feature_score
```

- **`behavior_score`** — how often you actually played this track on days matching that state, normalized against your top track for that state. Completed plays are weighted 1.5× over skips.
- **`feature_score`** — Gaussian similarity between the track's audio features (tempo, energy, valence, danceability, acousticness, speechiness, instrumentalness) and each state's ideal profile (below). A perfect match scores 1.0, decaying with distance.

This runs nightly in `compute_track_state_scores()` and populates `track_health_scores` — the rule-based prior still used today as 30% of the final ML-ensemble ranking.

### Ideal Feature Profiles (mean, std)

| Feature | Energized | Focus | Calm | Recovery | Sleep |
|---|---|---|---|---|---|
| Tempo (BPM) | 140 ± 25 | 105 ± 20 | 85 ± 20 | 75 ± 20 | 65 ± 18 |
| Energy | 0.85 ± 0.15 | 0.50 ± 0.20 | 0.35 ± 0.20 | 0.25 ± 0.20 | 0.15 ± 0.15 |
| Valence | 0.75 ± 0.20 | 0.50 ± 0.25 | 0.50 ± 0.25 | 0.40 ± 0.25 | 0.30 ± 0.20 |
| Danceability | 0.80 ± 0.15 | 0.45 ± 0.20 | 0.35 ± 0.20 | 0.25 ± 0.20 | 0.15 ± 0.15 |
| Acousticness | 0.15 ± 0.15 | 0.55 ± 0.25 | 0.70 ± 0.20 | 0.75 ± 0.20 | 0.85 ± 0.15 |
| Speechiness | 0.10 ± 0.10 | 0.05 ± 0.07 | 0.05 ± 0.07 | 0.05 ± 0.07 | 0.03 ± 0.05 |
| Instrumentalness | 0.30 ± 0.30 | 0.70 ± 0.25 | 0.50 ± 0.30 | 0.60 ± 0.25 | 0.75 ± 0.20 |

## ML Layer (the part rules can't do)

The rule-based scoring above is a sensible prior, but it can't learn *your* actual taste — that only a trained model can do. `ml_recommender.py` trains a `GradientBoostingClassifier` on 21 features per (play, health-day) pair:

- **8 audio features** — tempo, energy, valence, danceability, acousticness, instrumentalness, speechiness, mode
- **4 health features** — recovery, strain, sleep, HRV (that day's actual Whoop numbers, not the derived state)
- **5 interaction terms** — e.g. `energy × recovery`, `acousticness × (1 − recovery)` — do you like high-energy tracks specifically on high-recovery days?
- **4 behavior features** — leave-one-out track completion rate, track familiarity, hour-of-day (cyclical)

Target: **P(you finish this track | today's health context)**. Final recommendation score blends `0.70 × ML prediction + 0.30 × rule-based combined_score`. The model retrains nightly on all data to date, plus any thumbs up/down feedback (weighted 5× a normal play, since it's a deliberate signal).

## What Changed From the Original Design

- **Genre-based tagging was dropped.** Spotify's genre data lives at the artist level with ~6,000 raw genres — mapping that cleanly turned out to be far more effort than just using the track's own audio features directly, which iTunes' API + `librosa` extraction provide per-track.
- **Intraday HR-delta-during-song signals never shipped.** Whoop's public API only exposes day-level recovery/strain/sleep — no live streaming heart rate. This remains a real future upgrade if a BLE-based heart rate source is ever added (see main README's future scope).
- **"Calm Down" became "Calm".** Same concept, renamed for consistency with the other four one-word state labels used throughout the UI.
- **Continuous per-session scores became per-day scores.** Whoop's data granularity is daily, not per-session, so `focus_score`/`energy_score`/etc. are computed once per day rather than per listening session as originally sketched.
- **The ML layer was added entirely on top of this framework**, not in place of it — the rule-based `combined_score` never disappeared, it became the interpretable fallback and 30% ensemble component instead of the whole system.
