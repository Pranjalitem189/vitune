# Vitune - Spotify Wrapped for Your Nervous System

> *What if your playlist knew how your body actually felt?*

Most music recommendation systems know your taste. This one knows your **physiology**. Vitune correlates biometric data from wearables (Whoop, Oura, Fitbit) with real-time music listening data (Spotify) to understand - at a biological level - how specific songs, genres, tempo, and sound texture affect your heart rate, HRV, sleep quality, focus, and recovery. Then it uses that understanding to recommend the right music for what your body needs right now.

---

## The Core Idea

Your nervous system responds to music whether you're aware of it or not. A song can drop your heart rate by 8 BPM in two minutes, spike your HRV before sleep, or pull your brain into a focus state that lasts an hour. Most people sense this intuitively - but no tool has ever *measured* it for you personally, and used those measurements to make smarter recommendations.

Vitune does exactly that. It connects two data streams that have never been connected before at a personal level:

- **Your health data** - heart rate, HRV, sleep stages, recovery score, strain, respiratory rate
- **Your music data** - what you're playing, when, and what that music's acoustic fingerprint looks like

Over time, it builds a deeply personal model: *your* nervous system's relationship with music.

---

## What It Tracks

### Health Signals (via Whoop / Oura / Fitbit)

| Signal | Why It Matters |
|---|---|
| Heart Rate (real-time) | Direct measure of arousal, excitement, or rest |
| HRV (Heart Rate Variability) | The gold standard for stress and recovery state |
| Recovery Score | How ready your body is for load vs. rest |
| Strain Score | Cumulative physiological stress in a day |
| Sleep Stages + Score | Quality of deep/REM sleep correlated with pre-sleep listening |
| Respiratory Rate | Drops with relaxation; rises with anxiety |
| SpO2 | Baseline oxygen - useful as a background health signal |

### Music Signals (via Spotify API + optional deep audio analysis)

**Tier 1 - Spotify provides these for free:**

| Feature | What It Captures |
|---|---|
| Tempo (BPM) | Speed - the most direct nervous system lever |
| Energy | Perceptual intensity and activity level |
| Valence | Musical positivity (0 = dark/melancholic → 1 = euphoric) |
| Danceability | Rhythmic regularity and beat strength |
| Acousticness | Organic vs. synthetic sound profile |
| Instrumentalness | Absence of vocals - key for focus and sleep |
| Loudness (dB) | Average volume - correlates with physiological arousal |
| Speechiness | Spoken word presence - disrupts flow states |
| Mode | Minor (darker) vs. major (brighter) feel |
| Key | Musical key - subtle harmonic mood signal |

**Tier 2 - Deeper audio features (via audio processing):**

| Feature | What It Captures |
|---|---|
| Spectral Centroid | "Brightness" of sound - high = sharp/stimulating, low = warm/mellow |
| MFCCs (Mel-frequency cepstral coefficients) | Timbre - the texture and color of the sound |
| Beat Regularity | Predictable beats calm; erratic beats stimulate |
| Dynamic Range | Emotional variability within a track |
| Harmonic Complexity | Simple chords reduce cognitive load; complex chords engage |
| Dissonance Level | Physiological tension correlates with dissonant intervals |
| Repetitiveness | High repetition (lo-fi, ambient) lowers cognitive overhead |

**Tier 3 - Psychoacoustic layer (tagging/labeling):**

- Binaural beats and isochronic tones (delta/theta/alpha/beta wave entrainment)
- Nature sound content (rain, forest, ocean - activates parasympathetic response)
- BPM proximity to 60 BPM (cardiac entrainment toward resting heart rate)

---

## The Five States

Every song, genre, and listening session gets scored against five physiological states derived from your actual biometric data:

| State | What Your Body Is Doing | What Music Tends to Help |
|---|---|---|
| **Focus** | Stable HR, moderate HRV, low strain | 80–120 BPM, instrumental, low valence, highly repetitive |
| **Energized** | Rising HR, high strain, strong recovery baseline | 120–160 BPM, high energy, high danceability, high valence |
| **Recovery** | High HRV, low resting HR, post-activity | <80 BPM, acoustic, instrumental, low loudness |
| **Sleep** | Sleep onset, low HR, high nighttime HRV | <60 BPM, high acousticness, no vocals, low energy |
| **Calm** | HR descending, HRV rising, low strain | Low-mid tempo, acoustic, moderate valence, soft dynamics |

These aren't binary labels - each song accumulates a **weighted affinity score** across all sessions it appears in. A song that consistently precedes HRV rises scores high on Calm. One that appears before your best sleep nights scores high on Sleep. Your data builds the model.

---

## Derived Signals (Beyond Raw Data)

These are computed from the two data streams combined:

- **HR Delta over song duration** - did your heart rate rise, fall, or stay flat?
- **HRV Delta pre/post session** - best proxy for whether a session calmed or stimulated you
- **BPM / Resting HR ratio** - measures cardiac entrainment proximity (1:1 is the strongest effect)
- **Skip rate per state** - incomplete plays signal mismatch between song and health state
- **Replay rate** - songs you loop signal strong positive state alignment
- **Pre-sleep window analysis** - 60-min listening window before Whoop detects sleep onset, correlated with next-day sleep score
- **Genre × time-of-day matrix** - your personal genre preferences shift by hour; the model captures this
- **Playlist vs. shuffle** - curated listening correlates differently with recovery than shuffle mode
- **Session continuity** - uninterrupted listening duration correlates with depth of focus or sleep

---

## Important Design Considerations

**Causality is bidirectional.** Music affects your health state, but your health state also determines what you reach for. The system handles both:
- *Analysis mode*: what music correlates with better outcomes (regardless of cause)
- *Recommendation mode*: given your current health state, what music is likely to improve it

**Time lag matters.** A song's calming effect may show up 2–5 minutes after it starts, or after it ends. Correlation windows account for lag offsets, not just instant co-occurrence.

**Normalize against your baseline.** Raw HR values mean less than delta from your personal rolling average. A resting HR of 58 means something different after bad sleep than after a strong recovery day.

**Genre is a cluster, not a label.** Spotify's genre tags live at the artist level, not the track level. The system clusters tracks by their audio features to build *functional* genres - categories that reflect what the music actually does, not what it's marketed as.

---

## Architecture

```
┌─────────────────┐     ┌─────────────────┐
│   Whoop API     │     │   Spotify API   │
│  (biometrics)   │     │  (music + audio)│
└────────┬────────┘     └────────┬────────┘
         │                       │
         ▼                       ▼
┌─────────────────────────────────────────┐
│         Data Collection Layer           │
│  • Polling daemon (every 30s)           │
│  • Nightly health sync                  │
│  • Timestamp-aligned join               │
└─────────────────────┬───────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────┐
│           PostgreSQL / SQLite           │
│  tracks | sessions | health_snapshots   │
└─────────────────────┬───────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────┐
│           Analysis Engine               │
│  • State scoring per song/genre         │
│  • Correlation + lag analysis           │
│  • Personal genre × state matrix        │
│  • Clustering (scikit-learn)            │
└─────────────────────┬───────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────┐
│         Recommendation Engine           │
│  • Rule-based (fast, interpretable)     │
│  • ML clustering (pattern-based)        │
│  • Feedback loop (thumbs up/down)       │
└─────────────────────┬───────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────┐
│            Next.js Web App              │
│  • Health × music timeline dashboard    │
│  • State-aware recommendation UI        │
│  • Embedded Spotify player              │
│  • "Nervous System Wrapped" report      │
└─────────────────────────────────────────┘
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python (FastAPI) |
| Polling daemon | APScheduler |
| Data analysis | pandas, scipy, scikit-learn |
| Audio processing | Librosa (Tier 2 features) |
| Database | PostgreSQL (or Supabase for hosted) |
| Frontend | Next.js + React |
| Charts | Recharts / Plotly |
| Music playback | Spotify Web Playback SDK |

---

## Build Phases

| Phase | Goal |
|---|---|
| **1 - Data Collection** | OAuth for both APIs, polling daemon, database schema, initial data logging |
| **2 - Historical Backfill** | Pull past listening history and health data, timestamp-align, validate joins |
| **3 - Analysis Dashboard** | Visualize HR × music timelines, pre-sleep windows, state-tagged sessions |
| **4 - Recommendation Engine** | Rule-based recommender + state detection from live health signals |
| **5 - ML Layer** | Clustering sessions by health state, affinity scoring per song/genre |
| **6 - Nervous System Wrapped** | Periodic personal report: your body's relationship with music over time |

---

## The Vision

> Your recovery is 61% today. Your HRV is below your 7-day average.
> The last 4 times this happened, you listened to Nils Frahm - and your HR normalized within 18 minutes.
>
> *Here's your playlist.*

That's the end state: a recommendation system that doesn't guess what you might like - it knows what your body actually responds to.
