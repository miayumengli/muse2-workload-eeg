# Project log: Muse 2 EEG train-sim workload study

**Period covered:** Oct 25 – Nov 2, 2026
**Written:** Nov 30, 2026, from the study's recordings, event logs, analysis reports, change summaries and design notes. Most of those files are not in this repository (see section 11).

---

## Contents

1. [Project at a glance](#1-project-at-a-glance)
2. [Milestone timeline](#2-milestone-timeline)
3. [Session register (every recording)](#3-session-register-every-recording)
4. [Phase-by-phase log: what changed and why](#4-phase-by-phase-log-what-changed-and-why)
5. [Game version history](#5-game-version-history)
6. [Analysis pipeline history](#6-analysis-pipeline-history)
7. [Results analysis across sessions](#7-results-analysis-across-sessions)
8. [Decisions and the reasons behind them](#8-decisions-and-the-reasons-behind-them)
9. [Lessons learned](#9-lessons-learned)
10. [Open issues and next steps](#10-open-issues-and-next-steps)
11. [Where things are](#11-where-things-are)

---

## 1. Project at a glance

**Question.** Can a consumer Muse 2 headband (4 dry channels: TP9, AF7, AF8, TP10; reference at Fpz; 256 Hz) detect changes in mental workload while someone plays a train game at graded difficulty?

**Design.** Each session has a 2-min eyes-open baseline, an optional 30-s eyes-closed (Berger) check, then 4 rounds × 4 blocks of 2.5 min (autopilot, easy, medium, hard) in a balanced 4×4 Williams-square order, with a check-in questionnaire after each round.

**Primary measure (fixed after Oct 29).** Temporal θ/α, (θ_TP9 + θ_TP10) / (α_TP9 + α_TP10), on block means, tested for easy < medium < hard with Page's L across rounds, one-sided.

**Where it stands (Nov 2).**
- The primary effect passed in 6 of 7 full-length (2.5-min block) study sessions, including 4 of 4 confirmatory tests for the first participant (Oct 30 – Oct 31).
- For the tester recorded as **Tester B** (Nov 1 – Nov 2), it passed in 1 of 2 full sessions (p = 0.007 and p = 0.11). The four-level order (autopilot < easy < medium < hard) was significant in all three of Tester B's sessions.
- Frontal θ/α is not a reliable workload marker on this headset: when it moves, eye movements explain it.
- The game is frozen at Junction Dispatcher v3 / v3.1, and sessions now run from a browser-based session runner with a Python recorder.

### Tools built

| Tool | Purpose |
|---|---|
| `eeg_session_runner.py` | Terminal session runner (BlueMuse/muselsl, spoken cues, contact checks, dropout handling) |
| `check_session.py` | Post-session integrity check |
| `analyze_sessions.py` | First analysis (block medians, Spearman, Mann–Whitney, AUC) |
| `eeg_analysis.py` | Main analysis from Oct 29 (Page's L, chunking, classifiers, contrasts) |
| `eeg_analysis-frontal.py` | Eye-movement and reference checks (eye events, bipolar TP9−TP10, regressions) |
| `game_design/*.py` | Cross-version game-design evaluation |
| `web_session/` | Browser session runner, recorder, single-mode summary, live viewer, extra analyses |
| Game HTML files | Cab v1/v2, Junction Dispatcher v1 → v3.1 |
| `docs/` | Block Design Notes (LaTeX), Protocol PDFs v2–v4, Change Summary PDFs |

---

## 2. Milestone timeline

| Date | Milestone |
|---|---|
| **Oct 25** | Original Mac project ported to Windows/BlueMuse. Block design decision (2.5 min × 4 rounds, Williams square) documented in *Block Design Notes*. Cab game fixed (v1), Cab v2 created. Protocol v2. First full EEG sessions (Cab). `analyze_sessions.py` written. |
| **Oct 27** | Switched from driving (Cab) to a routing task: Junction Dispatcher v1. Protocol v3. One session recorded; later discarded. |
| **Oct 29** | Junction Dispatcher v2 (gentler). First fully analyzed session. `eeg_analysis.py` written and then revised (bugs fixed, Page's L added). Temporal θ/α ordering found (p = 0.007, chosen after seeing the data). Primary analysis fixed for all later sessions. |
| **Oct 30 AM** | v2.1 (hard = previous cargo's color). First confirmatory test passes (p = 0.007). Protocol v4. Change Summary updated. |
| **Oct 30 PM** | v2.2 (harder hard, 4 s pace). Second confirmatory test passes with the maximum possible L (p = 0.0008), including in the eye-free bipolar measure. Hard at 62% accuracy: overload. |
| **Oct 30 evening** | Rapid game-design screening: v2.4 → v2.5.6 across five 1-minute-block sessions. `game_design/` analysis built. |
| **Oct 31 AM** | v3 (modes from v2.5.6 become easy/medium/hard). Third confirmatory test passes (p = 0.007). Mixing vs memory contrasts introduced. |
| **Oct 31 PM** | Web session runner built and used for the first time with v3.1 (gray passenger trains). Fourth confirmatory test passes (p = 0.007), but the recording is noisy. |
| **Nov 1** | `tester` field added. Two sessions with tester **Tester B**. Extra analyses (`web_session/extras/`). Live viewer (`live_view.py`) built. |
| **Nov 2** | Third Tester B session (5 dropouts). Tester B sessions compared. Live viewer gains replay, band sets, correlations, heart rate. `LIVE_VIEW_GUIDE.md` written. |

---

## 3. Session register (every recording)

"Primary p" is Page's L for temporal θ/α, easy < medium < hard, block means, one-sided (4 rounds: the smallest possible p is 0.0008 at L = 56; L = 55 gives 0.007).

### 3.1 Terminal runner (`recordings/`)

| Session | Game | Design | Status | Primary p | Notes |
|---|---|---|---|---|---|
| `DRY02` | Cab | dry run | test | — | Game-log test only |
| `20261025_1638` | Cab | — | aborted | — | Events header only |
| `20261025_1818`, `_1820`, `_1824`, `_1826` | Cab | 2.5 × 4 | aborted | — | 1–4 min each: runner shake-down |
| `20261025_1831` | Cab v1 | 2.5 × 4 | complete (19 block attempts) | not analyzed | Berger PASS. Crashes: 0 easy, 1 medium, 13 hard |
| `20261025_2030` | Cab v2 | 3.5 × 3 | complete | not analyzed | Berger FAIL, then refit and PASS. Crashes: 0 / 1 / 5 |
| `20261027_2224` | Junction v1 | 2.5 × 4 | complete, discarded | — | 5 blocks aborted for dropouts; all ratings 6 in every round; hard 91% |
| `20261029_2210` | Junction v2 | 2.5 × 4 | analyzed | 0.007 (exploratory) | 1 block redone |
| `20261030_0917` | Junction v2.1 | 2.5 × 4 | analyzed | 0.007 (confirmatory 1) | Berger failed twice; TP9 contact poor; 3 blocks redone |
| `20261030_1642` | Junction v2.2 | 2.5 × 4 | analyzed | 0.0008 (confirmatory 2) | Best recording to that point; no dropouts |
| `20261030_1933` | v2.4 (modes 1–4) | 1 × 4 | game pilot | 0.007 (m1<m3<m4) | Berger failed twice |
| `20261030_2053` | v2.5 | 1 × 4 | game pilot | 0.026 (m1<m3<m4) | Berger FAIL |
| `20261030_2145` | v2.5.2 | 1 × 4 | stopped after 1 block | — | 10 of 11 Mode 2 arrows pointed up (led to v2.5.3) |
| `20261030_2156` | v2.5.3 | 1 × 4 | game pilot | 0.007 (TP10 only) | TP9 failed in rounds 3–4 |
| `20261030_2315` | v2.5.6 | 1 × 4 | game pilot | weak | Cleanest pilot; 3 dropouts handled by restart |
| `20261031_1002` | Junction v3 | 2.5 × 4 | analyzed | 0.007 (confirmatory 3) | No dropouts |

### 3.2 Web session runner (`web_session/recordings/`)

| Session | Tester | Game | Design | Status | Primary p | Notes |
|---|---|---|---|---|---|---|
| `20261031_1353` | (not recorded) | v3.1 | 2.5 × 4 | aborted after 6 blocks | — | Berger FAIL, 1 dropout |
| `20261031_1428` | (not recorded) | v3.1 | 2.5 × 4 | analyzed | 0.007 (confirmatory 4) | 38% epochs rejected; 2 blocks redone |
| `20261101_0009` | Tester B | v3.1 | 1 × 4 | analyzed | 0.11 | 4-level p = 0.034 |
| `20261101_1142` | Tester B | v3.1 | 2.5 × 4 | analyzed | 0.007 | 1 block redone |
| `20261102_2111` | Tester B | v3.1 | 2.5 × 4 | analyzed | 0.11 | 5 blocks aborted for dropouts; 4-level p = 0.004 |

Live-viewer test captures are in `web_session/live_recordings/` (Nov 1).

---

## 4. Phase-by-phase log: what changed and why

### Phase 1: Setup and block design (Oct 25)

**Changes**
- **Runner ported to Windows.** BlueMuse for streaming, a PowerShell voice for cues, Windows beeps. *Why:* the study moved from a Mac to a Windows PC.
- **Session safety.** Session IDs are validated, with an overwrite prompt. If EEG is lost, the block stops, its data is discarded, the signal is re-checked live (5 s with all four channels OK) and the block is redone. *Why:* early runs lost data silently or kept bad blocks.
- **Bugs fixed:** clock offset added twice to timestamps, dropouts detected too late, Ctrl+C hang, and a signal re-check that used samples from before the loss. `check_session.py` repairs files hit by the timestamp bug.
- **Block design: 3.5 min × 3 rounds became 2.5 min × 4 rounds.** *Why (Block Design Notes):*
  - The block, not the epoch, is the unit of analysis. Epochs overlap and share fit and state, so counting them is pseudoreplication.
  - With 3 blocks per condition, even a perfect hard/easy split gives at best p = 0.10 in one session. With 4 it can reach p = 0.029.
  - The three original round orders were the first three rows of a 4×4 Williams square; adding a fourth round completes it, balancing position and first-order carry-over. Five rounds can't be balanced this way.
  - Estimate: one tester needs about 4 sessions for a realistic effect (Cliff's δ ≈ 0.5) to reach p < 0.05 when sessions are combined.
- **Cab v1 fixed:** keys set a fixed state instead of toggling; the game pauses on focus loss (the cause of "game does not load" and "3 still shows easy"); row spacing follows speed; CSV escaping fixed; 3-minute practice mode added.
- **Cab v2 created:** forced track switches, more blocked rows and coin patterns scale with difficulty (track switches per minute ≈ 7.5 / 17 / 31). *Why:* make difficulty depend on decisions, not just speed.
- **`analyze_sessions.py` written:** block medians after baseline subtraction, Spearman dose–response (primary), Mann–Whitney with Cliff's δ, leave-one-block-out AUC with a permutation null.

**Results.** Two complete Cab sessions (Oct 25 18:31 and 20:30). Behaviour scaled with level (crashes 0 / 1 / 13 and 0 / 1 / 5). Hard was picked as hardest at every check-in. The EEG was not formally analyzed in a saved report.

### Phase 2: From driving to routing (Oct 27)

**Change.** Cab was replaced by Junction Dispatcher v1: a train arrives every 4 s and the tester routes it with one key press. Only the routing rule changes between conditions.

**Why.** In a driving game, harder levels mean faster scanning and more steering, so eye movements, hand movements and muscle activity rise with difficulty. Those artifacts appear in exactly the bands workload is measured in (δ/θ at AF7/AF8, EMG at TP9/TP10). A routing task keeps the screen, trains and number of presses the same in every condition, so EEG differences come from thinking, not moving.

**Result.** One session (Oct 27). The tester rated focus, frustration, effort and fatigue at 6 in every round, 5 blocks were lost to dropouts, and the session was discarded. The Change Summary records that v1 was too hard.

### Phase 3: First real dataset and analysis rigour (Oct 29)

**Changes**
- **Junction v2:** gentler at every level (5 s pace, neutral feedback, hands-off autopilot, a large PASSENGER/CARGO label).
- **`eeg_analysis.py`** written, then revised after review (`out/changes_1029.md`):

| Problem found | Fix | Why it mattered |
|---|---|---|
| Leftover 30 s of each block counted as an extra "1-min" chunk (43 chunks instead of 32) | Only full-length chunks kept | Changed every 1-min result. 4-class decoding fell from 0.55 to 0.34 |
| Spearman across all 16 blocks only | Exact **Page's L** with rounds as blocks | Right test for ordered conditions within rounds; absorbs drift between rounds |
| "No AF8" used as the eye control, but AF7 is just as close to the eye | **TP-only** feature set added | A real ocular control |
| Easy/medium/hard permutation shuffled autopilot blocks into the null | Shuffle only among the task's blocks | Valid null distribution |
| Reported p = 0.003 with 200 permutations (impossible: minimum 0.005) | Minimum p printed | Original numbers came from an earlier code version |

**Results (Oct 29, v2)**
- Behaviour: RT 0.85 → 1.46 → 1.54 s, accuracy 100 → 98 → 94%. Medium and hard were close.
- **Temporal θ/α: easy < medium < hard within rounds, Page p = 0.007**, with TP9 and TP10 agreeing. Easy was lowest in all 4 rounds.
- Frontal θ/α: no trend (p = 0.89).
- The first draft's classifier results did not survive the fixes. TP-only decoding was at chance. Drive vs autopilot (0.77) was nearly matched by amplitude alone (0.75).
- `analyze_sessions.py` on the same session: θ/α ratio ρ = +0.18 (p = 0.58), engagement index moved the "wrong way". Its averaging across the whole session hid the within-round pattern.

**Key decision.** The temporal measure and ordering were picked *after* seeing the data (p = 0.007 narrowly misses Bonferroni over 5 measures × 2 orderings). So it was pre-registered as the single primary test for every later session: temporal θ/α, easy < medium < hard, block means, Page's L, one-sided. Everything else is exploratory.

### Phase 4: Confirmatory tests and tuning "hard" (Oct 30, daytime)

**Junction v2.1 (Oct 30, 09:17).** *Change:* hard = route cargo to the previous cargo train's color (hold one color across intervening passenger trains). Autopilot now shows the same trains as easy. *Why:* in v2, hard was barely harder than medium.
- **Confirmatory test 1 passes:** L = 55, p = 0.007. Pooled with Oct 29: p = 0.00008. Easy lowest in all 8 rounds.
- Caveats: noise confounded with condition (rejection 31% autopilot vs 7% hard). Regressing out rejection and amplitude weakens it to p = 0.11. TP9 contact was poor all session. The effect came from θ rising on Oct 29 but α falling on Oct 30.
- Behaviour: hard was more accurate-demanding but not slower (RT 1.38 s vs medium 1.51 s).

**Junction v2.2 (Oct 30, 16:42).** *Change:* hard = previous train of the same kind, never its own color; pace 4 s. *Why:* v2.1 hard was still not slower than medium.
- **Confirmatory test 2 passes:** L = 56 (maximum), p = 0.0008, all 4 rounds ordered.
- Survives eye-event exclusion, eye-signal regression, blink/saccade-rate regression, noise regression, a 5–8 Hz θ band, and the Fpz-free bipolar TP9 − TP10 (p = 0.0008). Strongest evidence of a neural effect so far.
- Frontal θ/α was significant for the first time (p = 0.007), but it did not survive the eye-movement checks: saccades nearly tripled in hard (27/min vs 10–13).
- **Hard overloaded the player:** 62% accuracy. On trials needing a color from 2+ trains back, accuracy was 43–50%, at the 50% guessing level. Frustration and fatigue reached 4.

### Phase 5: Rapid game-design screening (Oct 30, evening)

**Why.** Three sessions, three different "hard" rules. The effect replicated, but sessions couldn't be pooled, and v2.2 showed two new problems: overload and an eye-movement confound. Five 1-minute × 4-round pilot sessions were run to choose a final design quickly. Simulation (`one_minute_blocks.py`) showed 1-minute blocks detect a large contrast like v2.2's (> 99% power) but miss a weak one like v2.1's (about 32%), so these were screening tests, not confirmatory ones.

| Version | Change | Why | Result |
|---|---|---|---|
| **v2.4** (19:33) | Four modes, no autopilot: arrow only, cargo only, mixed, mixed + memory | Separate rule switching from memory | Main test p = 0.007, but cargo-only (Mode 2) was as high as mixed. The Mode 1 vs Mode 2 difference was a slow 1–3 Hz rise at Fpz, not a θ rhythm |
| **v2.5** (20:53) | Mode 2 = mixed rules at 34% cargo | Build a ladder by how often the rule changes | Graded ladder: 4-mode p = 0.004; mixing 4/4 rounds. Mode 2 drew only 21% cargo by chance |
| v2.5.1 | Mode 2 dealt from a fixed deck (5 cargo in 15); pace 3.5 s | Fix the random cargo share | Not recorded on its own |
| v2.5.2 (21:45) | Mode 4: one track right of the previous cargo's color | Hard at 91–93% was too easy | Stopped after 1 block: 10 of 11 arrows pointed up by chance |
| **v2.5.3** (21:56) | Passenger arrows balanced per block | Fix the chance arrow run | Mode 4 at 87% (target). First memory effect at the ears (TP10: Mode 4 > Mode 3 in 4/4, p = 0.02). But Mode 4 brought back saccades (24–27/min early) and TP9 failed late |
| v2.5.4 | Balanced cargo colors | 40% of blocks had uneven colors | Simulated only |
| v2.5.5 | Mode 2 = Mode 3 with fewer cargo | Make Modes 2 and 3 differ only in cargo share | Simulated only |
| **v2.5.6** (23:15) | Modes 3 and 4 from a deck; same-key restart; signal check every round | Identical switching statistics in Modes 2–4; clean redo after a dropout | Best pilot recording; game worked exactly as designed. EEG effects much weaker (late night, 6th session of the day) |

A correction was added to the v2.5 report after the v2.5.3 session: the frontal "memory" effect did not survive eye-event exclusion, and frontal θ/α tracked saccade rate in every session (`frontal_check.py`).

### Phase 6: Final game (Oct 31 AM)

**Junction v3.** Three of v2.5.6's modes became the study levels:
- Easy = arrow only (Mode 1)
- Medium = mixed rules, 6 cargo in 15 (Mode 2)
- Hard = mixed + "one track right of the previous cargo" (Mode 4)
- Autopilot = Mode 1, hands off

The first hard cargo accepts any answer (it was wrong 5 of 5 times in v2.5.3–v2.5.6). The pace is 3.5 s.

*Why:* this combination hit the targets: hard effortful but not overloaded, levels separated by rule complexity rather than speed, and fixed decks so every block has the same load.

**Result (confirmatory test 3):** p = 0.007; easy < medium < hard in rounds 1, 2 and 4. Behaviour easy 99% / medium 97% / hard 93%.
- **Most of the rise comes from rule mixing** (easy → medium: 4 of 4 rounds, +0.28). Memory (medium → hard) adds a little: 3 of 4 rounds, +0.08, n.s.
- The eye-free bipolar measure was not significant (p = 0.11–0.20), though pooled across sessions it was (p = 1.8 × 10⁻⁴).
- Frontal θ/α null (p = 0.69). Saccades did not differ between levels.

### Phase 7: Web session runner and v3.1 (Oct 31 PM)

**Changes**
- **`web_session/`:** the whole session runs in one browser page (game, cues, countdown, checks, check-ins). `recorder.py` reads LSL and stamps every event on the EEG clock. New `<id>_trials.csv` with a recorder timestamp for every train onset and response.
  - *Why:* in the terminal runner the participant pressed the rule key after a spoken cue, the game kept running between blocks, and the game log had to be downloaded and moved by hand. The web page sets the rule at "Go", holds trains between blocks, starts each block with fresh decks, re-checks the signal if it drops during the countdown, and saves the log automatically.
  - Tested with synthetic EEG and a fake LSL stream: dropout → abort → re-check → redo, operator abort, and the analysis reading the files unchanged.
- **v3.1:** passenger trains are gray on autopilot, easy and medium. *Why:* in v3, 2 of 4 medium passenger errors went to the train's own color; with gray passengers only the arrow matters. Hard is unchanged, so hard − medium now also includes color conflict.
- `single_summary.py` for single-mode (one long block) tests.

**Result (confirmatory test 4):** temporal θ/α 1.39 → 1.81 → 2.02, p = 0.007.
- The recording was noisy: 38% of epochs rejected (49% in hard). The result held at 75–200 µV thresholds but not with no rejection (p = 0.11), and fell to p = 0.056 after regressing out noise.
- Extra analyses (Nov 1): the rise is a θ increase at both ears (TP9 +3.4 dB, TP10 +3.2 dB in hard vs baseline), not an α drop. It survives burst masking (p = 0.007).
- Hard accuracy dropped to 75%; fatigue was rated 4–5 (third session of the day).

### Phase 8: Tester field, second tester, live viewer (Nov 1 – Nov 2)

**Changes**
- **Tester field** on the setup screen (saved as a `tester` event). *Why:* sessions must be grouped by person to combine them correctly (Block Design Notes, section 5).
- **Extra analyses** (`web_session/extras/`): timeline, per-condition and per-round plots, frontal vs temporal vs bipolar, burst-masked rerun, standard band-power measures, and a 4-model ML comparison with permutation tests.
- **Live viewer** (`live_view.py`, `web/live.html`): every Muse stream (EEG, PPG, accelerometer, gyroscope) live in the browser, with filters, band waves, band power, two band sets (5 standard bands or the 7-band split from a chess-puzzle EEG study), channel correlations, heart rate from PPG, recording, "save last 30 s", picture export, and replay of any past session with event markers.
  - *Why:* to see signal quality and artifacts (blinks, jaw, contact loss) as they happen, and to review past sessions visually.
  - A NaN from BlueMuse used to crash a page update; this was fixed. `LIVE_VIEW_GUIDE.md` documents the build step by step from a 140-line minimal version.

**Results: Tester B's sessions (v3.1)**

| | Nov 1 00:09 (1-min blocks) | Nov 1 11:42 | Nov 2 21:11 |
|---|---|---|---|
| Temporal θ/α, auto / easy / med / hard | 1.06 / 1.11 / 1.23 / 1.21 | 1.09 / 1.03 / 1.08 / 1.43 | 1.15 / 1.23 / 1.35 / 1.40 |
| **Primary p** (easy < med < hard) | 0.11 | 0.007 | 0.11 |
| 4-level p | 0.034 | 0.022 | 0.004 |
| Hard > medium (rounds) | 3/4 | 4/4 (t p = 0.003) | 3/4 |
| Frontal θ/α easy < med < hard | 0.80 | 0.007 | 0.056 |
| Frontal θ/α vs saccade rate | r = 0.73 (p = 0.001) | r = 0.53 (p = 0.04) | — |
| Primary with eye events excluded | 0.025 | 0.007 | — |
| Behaviour easy / med / hard (accuracy; block-median RT) | 100 / 99 / 97%; 0.66 / 1.10 / 1.36 s | 100 / 97 / 93%; 0.63 / 1.27 / 1.55 s | 99 / 99 / 96%; 0.71 / 1.17 / 1.56 s |
| Blocks aborted for dropouts | 1 | 1 | 5 |

- The behavioural ladder is clean in every Tester B session, and hard is never overloaded (93–97%).
- On Nov 1 11:42 the medium → hard step carried most of the θ/α rise (+0.35, 4 of 4 rounds, t p = 0.003), the opposite of the first participant on v3/v3.1, where easy → medium carried it. In Tester B's other two sessions easy → medium was the larger step (+0.12 to +0.13, not significant).
- Frontal θ/α again follows saccades.
- Window-level ML on Nov 1 11:42: ears-only easy/medium/hard 60% (chance 33%, p = 0.01) and 4-class 53% with all sensors (p = 0.005). On Nov 1 00:09, the above-chance results came from the forehead channels (eye movement).

---

## 5. Game version history

| Version | Date | Hard rule (or main change) | Pace | Recorded | Outcome |
|---|---|---|---|---|---|
| Cab v1 | Oct 25 | Faster driving | — | 1 session | Fixed toggling keys and focus bugs |
| Cab v2 | Oct 25 | Forced switches, more blocked rows | — | 1 session | Dropped: motor and eye artifacts scale with difficulty |
| Junction v1 | Oct 27 | Cargo → previous train's color | 4.0 s | 1 session | Too hard; discarded |
| v2 | Oct 29 | Same rule, every level gentler | 5.0 s | 1 session | Hard ≈ medium |
| v2.1 | Oct 30 | Cargo → previous cargo's color | 5.0 s | 1 session | Harder but not slower |
| v2.2 | Oct 30 | Previous train of same kind, never own color | 4.0 s | 1 session | Overload (62%), saccades ×3 |
| v2.3 | Oct 30 | One remembered cargo color, no own-color shortcut, 4 s | 4.0 s | never | Superseded by the mode series |
| v2.4 | Oct 30 | 4 modes (arrow / cargo / mixed / mixed + memory) | 4.0 s | 1 pilot | Mode 2 confound at Fpz |
| v2.5 | Oct 30 | Mode 2 = mixed at 34% cargo | 4.0 s | 1 pilot | Graded ladder |
| v2.5.1 | Oct 30 | Mode 2 from a fixed deck | 3.5 s | — | |
| v2.5.2 | Oct 30 | Mode 4: one track right of previous cargo | 3.5 s | stopped | Arrow imbalance by chance |
| v2.5.3 | Oct 30 | Balanced arrows | 3.5 s | 1 pilot | 87% hard; first memory effect at the ears |
| v2.5.4 | Oct 30 | Balanced cargo colors | 3.5 s | — | |
| v2.5.5 | Oct 30 | Mode 2 = Mode 3 with fewer cargo | 3.5 s | — | |
| v2.5.6 | Oct 30 | Decks for Modes 3/4, same-key restart | 3.5 s | 1 pilot | Mechanics final |
| **v3** | Oct 31 | Modes 1 / 2 / 4 → easy / medium / hard | 3.5 s | 1 session | Frozen design |
| **v3.1** | Oct 31 | v3 with gray passengers below hard | 3.5 s | 5 sessions (web) | Current |

---

## 6. Analysis pipeline history

| Date | Script | Change | Reason |
|---|---|---|---|
| Oct 25 | `analyze_sessions.py` | Block medians after baseline subtraction; Spearman, Mann–Whitney, AUC with permutation null; limitations text | First analysis; block as unit of inference |
| Oct 27 | `analyze_sessions.py` | Reads Junction logs (accuracy, misses, RT); warns if hard < 80% | New game |
| Oct 29 | `eeg_analysis.py` (new) | Chunk-size study (2 s – 2.5 min), per-round plots, 3 CV schemes, classifiers | Explore where the signal is |
| Oct 29 | `eeg_analysis.py` (revised) | Full chunks only; Page's L; TP-only control; corrected permutation null | Bugs and wrong controls (section 4, phase 3) |
| Oct 30 | `eeg_analysis-frontal.py` (new) | Eye-event detection, eye-signal regression, bipolar TP9−TP10, noise regression | Separate brain from eyes and from the Fpz reference |
| Oct 30 | both | `--tag` option | Two sessions on one date overwrote each other |
| Oct 30 | `game_design/` | Cross-version factors: manipulation, trial factors, ocular confound, within-block, graded load, time-on-task, ratings | Choose a game on evidence |
| Oct 30 | `eeg_analysis.py` | Mode schemes (v2.4, v2.5) and per-round contrasts with sign and t-tests; 30 s chunks for 1-min blocks | Mode pilots |
| Oct 31 | `eeg_analysis.py` | `levels_v3` scheme: mixing (medium > easy), memory (hard > medium), easy vs autopilot | Separate the two kinds of load |
| Oct 31 | `single_summary.py` | Minute-by-minute summary of one long block | Single-mode tests |
| Nov 1 | `web_session/extras/` | Timeline, bands, round compare, frontal vs temporal, burst masking, standard band power, ML with permutations | Deeper checks per session |
| Nov 2 | — | Tester B session comparison (`compare_sessions_testerB.csv/png`) | Within-tester consistency |

**Known issue, never fixed:** `bandpower()` integrates with the trapezoid rule over the bins inside each band, so θ spans 3 Hz (4–7) and α spans 4 Hz (8–12). This does not affect within-session ordering, but it must be fixed before comparing absolute values across sessions or people.

**Console note:** the scripts print θ and α; on this Windows console set `PYTHONIOENCODING=utf-8` or use `python -X utf8`.

---

## 7. Results analysis across sessions

### 7.1 Primary measure: temporal θ/α, easy < medium < hard

| # | Session | Tester | Game | Role | L | p | Rounds fully ordered |
|---|---|---|---|---|---|---|---|
| 1 | Oct 29 | first | v2 | exploratory (defined the test) | 55 | 0.007 | 3/4 |
| 2 | Oct 30 AM | first | v2.1 | confirmatory 1 | 55 | 0.007 | 3/4 |
| 3 | Oct 30 PM | first | v2.2 | confirmatory 2 | 56 | 0.0008 | 4/4 |
| 4 | Oct 31 AM | first | v3 | confirmatory 3 | 55 | 0.007 | 3/4 |
| 5 | Oct 31 PM | first | v3.1 | confirmatory 4 | 55 | 0.007 | 3/4 |
| 6 | Nov 1 11:42 | Tester B | v3.1 | confirmatory | 55 | 0.007 | — |
| 7 | Nov 2 21:11 | Tester B | v3.1 | confirmatory | 52 | 0.11 | — |
| (8) | Nov 1 00:09 | Tester B | v3.1 | 1-min screening | 52 | 0.11 | — |

"First" = the sessions before the tester field existed. The reports through Oct 31 describe them as one participant.

**Reading.**
- For the first participant, the effect replicated in every session and across four different "hard" rules. Easy was the lowest driving level in all 16 rounds of the Oct 29 – Oct 31 AM sessions, and the full order held in 13 of 16.
- Each session alone has only 4 rounds, so p = 0.007 (L = 55, one round out of order) is what a mostly-ordered session gives. The strength of the evidence comes from repetition, not from any one session.
- For Tester B, the full three-level order passed once in two full sessions. The four-level order including autopilot passed in all three (p = 0.004–0.034), and hard > medium was positive in 3–4 of 4 rounds each time.

### 7.2 Is it brain, eyes, or noise?

| Check | What it tests | Result |
|---|---|---|
| Bipolar TP9 − TP10 (removes the Fpz reference) | Is the effect at the ears, not at Fpz above the eyes? | Significant on Oct 30 AM (0.025) and PM (0.001). Not significant on its own on Oct 29 (0.31) or Oct 31 AM/PM. Pooled across sessions p = 1.8 × 10⁻⁴ |
| Exclude eye-event windows | Blinks and saccades | Survived on Oct 30 PM, Oct 31 PM, Nov 1 (both); weakened to 0.056 on Oct 31 AM |
| Regress out rejection rate and amplitude | Noise confounded with condition | Weakened on Oct 30 AM (0.11) and Oct 31 PM (0.056); survived on Oct 30 PM |
| θ vs α component | Is it a θ rise or an α drop? | Varies: θ rose (Oct 29, Oct 31 PM: both ears +3 dB in hard), α fell (Oct 30 AM) |
| Spectrum shape (v2.4) | Real θ rhythm or 1/f slow drift? | Mode 1 vs Mode 2 difference peaked at 1–3 Hz with no θ peak: partly a slow-wave signal at Fpz |

**Conclusion.** The temporal effect is most likely partly neural. It survives the eye controls in most sessions and is present in the Fpz-free derivation in the best recordings. Part of it, however, sits in the signal both ears share relative to Fpz, which the Muse cannot fully separate from slow eye or frontal activity. An EOG channel (the Right AUX input) or a different reference would be needed to settle this.

### 7.3 Frontal θ/α

Null in most sessions (Oct 29 p = 0.89, Oct 31 AM 0.69, Nov 1 00:09 0.80). It was significant only when eye movements differed between levels (Oct 30 PM: saccades ×3 in hard; Nov 1 11:42: r = 0.53 with saccades), and in v2.5 it disappeared once eye events were excluded. AF7/AF8 sit just above the eyes, so frontal θ/α on the Muse is mainly an eye-movement measure in this task.

### 7.4 Autopilot is not a zero-load baseline

Easy (follow the arrow) was below autopilot (watching) in 10 of 12 rounds across Oct 29 – Oct 30. Autopilot also had the most rejected epochs (idle movement, drowsiness). From Oct 31 the analysis treats easy as the low-load anchor and autopilot as a separate control.

### 7.5 What drives θ/α: rule complexity, not speed

- Within a level, block-to-block RT doesn't predict θ/α (|ρ| ≤ 0.39). Across levels, block RT and temporal θ/α correlate strongly (ρ = 0.71–0.96).
- The medium → hard EEG step tracked how much harder hard really was: smallest in v2.1 (hard not slower), largest in v2.2.
- θ/α drifts down over a session about as much as the easy → medium step, which is why within-round counterbalancing and the round-wise Page test are essential. There was no carry-over from the previous block.
- The hard − easy gap is present from the first 30 s of a block, so 2.5-min blocks are long enough.

### 7.6 Classifiers

Chunk-level and window-level decoding was unreliable throughout:
- Random k-fold CV is always inflated, because neighbouring windows from one block land on both sides of the split. Only leave-one-round-out is honest.
- Results swung by 0.1–0.2 with small data changes on 24–32 chunks.
- When decoding was above chance it often came from the forehead (eyes) or matched amplitude-only models.
- Ears-only decoding of easy/medium/hard repeated at about 0.67–0.71 across three of the first participant's sessions and reached 0.60 (p = 0.01) for Tester B on Nov 1 11:42.

**Block means with Page's test remain the right unit for this headset.**

### 7.7 Data quality

Quality varied far more than any effect: epoch rejection ran from a few percent (Oct 30 23:15) to 38% (Oct 31 PM), the Berger check failed at least once in 6 sessions, and TP9 contact the most common problem. The cleanest sessions (Oct 30 PM, Oct 30 23:15, Oct 31 AM) all had contact < 12–23 µV on every channel and a first-try Berger pass. The noisiest had sensors at the 30 µV limit after a dropout. Late-evening and third-of-the-day sessions had more noise and higher fatigue.

---

## 8. Decisions and the reasons behind them

| Decision | When | Reason |
|---|---|---|
| Block, not epoch, is the unit of inference | Oct 25 | Epochs overlap and share state; counting them is pseudoreplication |
| 2.5 min × 4 rounds, Williams square | Oct 25 | 4 blocks per condition allow p < 0.05 in one session; fully balanced order and carry-over |
| Replace driving with routing | Oct 27 | Same screen, trains and presses in every condition; difficulty by rule only |
| Pre-register one primary test | Oct 29 | The first result was found after looking at many measures; it had to be confirmed on new data |
| Page's L on block means | Oct 29 | Ordered alternative, rounds as blocks, absorbs session drift |
| TP-only and bipolar controls | Oct 29–30 | AF7/AF8 are eye channels; the common reference (Fpz) is near the eyes |
| Change hard each session (v2 → v2.2) | Oct 29–30 | Hard was not harder than medium, then overloaded; found the 80–90% accuracy target |
| Rapid 1-min screening of game modes | Oct 30 | Choose a design quickly; accepted as low-power screening only |
| Freeze at v3 | Oct 31 | First version meeting all targets: separated levels, hard not overloaded, matched eye movements, fixed decks |
| Easy as low anchor, autopilot as control | Oct 30–31 | Easy < autopilot in 10/12 rounds |
| Web session runner | Oct 31 | Rule set by the page, no trains between blocks, automatic logging, exact event timing |
| Record the tester | Nov 1 | Sessions must be combined per person |
| Live viewer | Nov 1–2 | Monitor contact and artifacts in real time; replay sessions |

---

## 9. Lessons learned

1. **Fix the analysis before you look.** The first session produced a dozen plausible "results". Only the pre-registered test held up consistently.
2. **Check the code, not just the numbers.** A chunking bug and an impossible p-value reversed most of the first draft's classifier claims.
3. **Design the task against artifacts.** On a 4-channel forehead/ear headset, any difference in eye movement between conditions shows up as "workload". The game went through 17 versions largely to remove such differences.
4. **Target 80–90% accuracy on hard.** Above it the load step is weak; below it (v2.2, 62%) the player guesses and the EEG mixes effort with giving up.
5. **One remembered item, not two.** Two-item updating fell to chance.
6. **Contact quality dominates.** Most weak sessions trace back to TP9 contact, a failed Berger check, or late-night fatigue.
7. **Freeze the task before pooling.** Each version change made sessions non-poolable.

---

## 10. Open issues and next steps

**Analysis**
- [ ] Fix the band-power integration width (θ 3 Hz vs α 4 Hz).
- [ ] Add a proper combined test across sessions (stratified within tester; one value per tester across people). Block Design Notes, methods B and C.
- [ ] Keep game versions apart when pooling (Cab, Junction v1, v2.x, v3, v3.1).
- [ ] Update the limitations text in `analyze_sessions.py`, which still describes Cab.
- [ ] Report a pre-specified noise check (Page's test on residuals after regressing out rejection rate) in every session.
- [ ] Try a 1/f-corrected (aperiodic-removed) θ/α to test whether the effect is a θ rhythm or a slope change.

**Design and data collection**
- [ ] Choose v3 or v3.1 and keep it fixed. v3.1 changes what medium and hard − medium mean.
- [ ] Confirm whether the pre-Nov 1 sessions and the Tester B sessions are the same person or two people, and record the tester in every session. Combine per person.
- [ ] Run more rested, daytime sessions per tester (about 4 for a realistic effect), then add testers.
- [ ] Tighten the contact limit to 20 µV, especially after a dropout; re-seat TP9 at the mid-session check.
- [ ] Add an EOG electrode on Right AUX to separate eye activity from Fpz.
- [ ] Ask for stillness in low-demand blocks, or add a light task during autopilot.

**Tools and docs**
- [ ] Protocol v2 still names Cab v1; Protocols v3/v4 predate v3 and the web runner. Write a v5 protocol for the web session.
- [ ] Test the web runner's browser voice over a full-length session (not yet tested at the time of the README).
- [ ] PDF build scripts need Windows fonts.
- [ ] `INSTALL.md` lists only the original game files.
- [ ] Copy the updated files back to the Mac (open since Oct 30).

---

## 11. Where things are

These files are in the study's private working folder. Only `web_session/` (without its recordings and outputs) is published here.

| What | Where |
|---|---|
| Block design rationale | `docs/block_design/main.pdf` (source in `docs/block_design/*.tex`) |
| Change summaries | `Change Summary — Muse Train-Sim Study.pdf` (Oct 30); `docs/Change Summary … (Oct 25).pdf`, `(Oct 27).pdf` |
| Protocols | `EEG Train-Sim Session Protocol … .pdf` (v1, v2, v3, v4) |
| First analysis output | `results/report.txt` (Oct 29, `analyze_sessions.py`) |
| Per-session reports | `out/report_1029.md`, `report_1030.md`, `report_1030b.md`, `report_1031.md`, `report_1031b.md` |
| Oct 29 analysis changes | `out/changes_1029.md` |
| Game-design findings | `game_design/README.md`, `game_design/report_v24_1030c.md`, `report_v25_1030d.md`, `report_v253_1030e.md`, `report_v256_1030f.md` |
| Web runner, live viewer | `web_session/README.md`, `web_session/LIVE_VIEW_GUIDE.md`, `web_session/extras/README.md` |
| Tester B session outputs | `web_session/out/*_1101*`, `*_1102*`, `compare_sessions_testerB.*` |
| Recordings | `recordings/` (terminal runner), `web_session/recordings/` (web runner) |
