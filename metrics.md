Health × Music State Framework
States to Track
State	Whoop Signals	Spotify Audio Feature Signals
Focus	Stable HR (low variance), moderate HRV, low strain	Mid tempo (80–120 BPM), low valence, low speechiness, high instrumentalness, low danceability
Energized	Rising HR, high strain, high recovery going in	High energy, high tempo (120–160 BPM), high danceability, high loudness, high valence
Recovery	High HRV, low resting HR, high recovery score	Low energy, low tempo (<80 BPM), high acousticness, high instrumentalness, low loudness
Sleep	Sleep onset detected, low HR, high HRV at night	Very low energy, very low tempo (<60 BPM), high acousticness, low valence, low speechiness
Calm Down	HR descending trend, HRV rising, low strain	Low-mid tempo, high acousticness, moderate valence, low danceability, low loudness
Additional Parameters to Add
Track-Level
BPM / resting HR ratio — entrainment proximity (1:1 is strongest calming effect)
HR Delta over song duration — did HR rise, fall, or stay flat?
HRV delta — post-song HRV vs pre-song HRV (best focus/calm proxy)
Skip rate — incomplete plays signal mismatch with current state
Replay rate — loops signal strong positive state match
Listening streak — same song/artist for 3+ plays = strong state lock-in
Genre-Level (aggregate across tracks)
Genre → state affinity score — e.g. lo-fi hip hop scores highest for focus, classical for sleep, EDM for energized
Genre consistency per session — mixing genres vs staying in one genre correlates differently with HRV stability
Genre × time-of-day matrix — your personal genre preferences shift by time of day
Session-Level
Session duration — longer uninterrupted listening correlates with deeper focus or sleep
Playlist vs shuffle — curated playlist may correlate better with recovery/sleep than shuffle
Listening before vs during vs after activity — pre-workout energize vs post-workout recovery differ
Transition analysis — what genre/tempo shift happens when your HR starts dropping naturally
Contextual Add-ons (beyond Whoop)
Day of week — weekday focus sessions vs weekend recovery patterns differ
Weather API (optional) — rainy days may shift genre preferences
Caffeine proxy — time since waking as a rough alertness signal
Revised State Detection Logic
Rather than binary states, model them as continuous scores per listening session:


focus_score     = f(HRV stability, HR variance, strain level, time of day)
energy_score    = f(HR trend, strain, recovery score entering session)
recovery_score  = f(post-activity HR drop rate, HRV rise, strain delta)
sleep_score     = f(sleep onset proximity, sleep stage quality, next-day recovery)
calm_score      = f(HR descent rate, HRV rise rate, respiratory rate drop)
Each song/genre accumulates a weighted average of these scores across all sessions it appears in — that becomes its state affinity profile.

Genre Tagging Strategy
Spotify's genre data lives at the artist level, not track level. Plan:

Pull artist.genres[] for every tracked track
Map raw Spotify genres (there are ~6000) to your 5 macro-states using a lookup or embeddings
Build a personal genre × state matrix from your actual listening data — yours will differ from averages