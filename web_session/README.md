# Web session runner

The whole EEG session runs in one browser page: the Junction Dispatcher game, spoken cues, countdown, signal checks, rest segments and check-ins. A small Python recorder reads the Muse stream from BlueMuse, writes the EEG to disk, and stamps every event on the same clock as the EEG.

It replaces an earlier terminal-based runner (`eeg_session_runner.py`), which is not part of this repository. The differences are listed below.

## Run a session

1. In BlueMuse, start streaming the Muse.
2. Start the recorder. It opens the page at http://localhost:8765 in your browser (Chrome or Edge):
   ```
   python recorder.py
   ```
3. Fill in the setup screen and click **Start session**. The fields are: session ID, tester (required, saved as a `tester` event; the names come from `web/testers.json`, a local JSON list such as `["Tester A", "Tester B"]`, or default to Tester A and Tester B), test, block design, game (v3.1 or v3), time per train, Berger check, and first session / practice.
   - **Test:** "All four modes" runs the chosen block design. "Single mode: Autopilot / Easy / Medium / Hard only" runs one block of that mode, 2.5, 5, 10 or 20 min long. It keeps the same contact checks, baseline, Berger check, data check and check-in (without the "hardest block" question). The events file records it as `design: single mode: hard, 10 min x 1 block`.
   - A single-mode recording has only one condition, so `eeg_analysis.py` (which compares conditions) stops on it. Summarise it with `single_summary.py` instead (see [Single-mode summary](#single-mode-summary)).
   - If the EEG drops in a single long block, the whole block is discarded and redone, as in the block design. On a 20 min block that is a lot to lose. If you abort it yourself (Esc, Y), choose **N** to keep what was recorded.
4. Follow the screen.
   - **Participant:** uses only the arrow keys (or A S D), plus **Enter** or **Space** to start each block.
   - **Operator:** during a block, **Esc** then **Y** aborts it. At any Enter prompt, **Q** stops the session. The **Note** button adds a timestamped note between segments.
5. At the end, the page shows where the files are. Close the recorder with Ctrl+C.

To try it without a headset, run `recorder.py --fake` (synthetic EEG). Add `?dry` to the page address for 12 s blocks and rest segments, e.g. http://localhost:8765/?dry.

## What differs from the terminal runner

| | Terminal runner | Web session |
|---|---|---|
| Setting the rule | The participant presses 1/2/3/M after the cue | The page sets it at "Go". Rule keys are disabled in the game |
| Trains between blocks | The game keeps running during cues and checks | No trains: the game holds between blocks, and every block starts with fresh decks |
| Cues | "Easy rule. Press 1. Follow the arrow." | "Easy rule. Follow the arrow." (no key to press) |
| Speech | Windows voice via PowerShell. Each line cuts off the previous one | Browser voice (Microsoft David on Windows). Lines wait for the previous one; "Go", EEG-lost and "One minute left" cut in |
| EEG lost during the countdown | Not checked until the block starts | Signal re-check, then the countdown starts again |
| Game log | Download it from the game (L), then the runner moves the file | Saved by the page after every block and at the end |
| Train timing | Game CSV only (browser clock) | Also `<id>_trials.csv`: every onset and response, stamped by the recorder |
| Contact checks, re-check after a dropout (5 s hold), Berger check, first-block data check, check-ins | Terminal | Same rules, on screen |

Everything else is the same: the five block designs, the Williams-square order, 4.5 s countdown, round-start contact checks and the 30 µV contact threshold.

## Files

The recorder writes everything to `recordings/` in this folder:

- `<id>_eeg.csv`, `<id>_events.csv`, `<id>_checkins.csv`, `<id>_game.csv`: the same formats as the terminal runner.
- `<id>_trials.csv` (new): one row per train onset and one per outcome. `unix_time` is stamped by the recorder; `client_unix_time` is the browser clock at the event (the more precise of the two, about 0.1 s earlier).

The analysis scripts read these unchanged:

```
python ../eeg_analysis.py --session <id> --data-dir web_session/recordings --out-dir web_session/out
```

(Run that from the MUSE2EEG folder.) The game name in the events file starts with "Junction Dispatcher v3.1" (or v3), so the analysis picks the v3 scheme.

## Single-mode summary

For single-mode tests, run this from the MUSE2EEG folder, with the same Python as `eeg_analysis.py`:

```
python web_session/single_summary.py --session P02_S03
python web_session/single_summary.py --session P02_S03 P02_S04 P02_S05
```

For each session it prints, and saves to `web_session/out/single_<id>.csv` and `.png`:

- **Baseline:** temporal θ/α (TP9+TP10), frontal θ/α (AF7+AF8) and ear alpha for the eyes-open baseline (and eyes closed, if recorded).
- **Block:** the same three numbers for the whole block, and temporal θ/α as a ratio to the baseline.
- **Minute by minute:** clean epochs, the same EEG measures, and behaviour (trains, accuracy, misses, median RT, and accuracy for cargo and passenger trains separately).
- **Time-on-task trend:** slope of temporal θ/α per 10 min. It's only a description: neighbouring minutes aren't independent, so the p value isn't a real test.
- **Check-in:** the ratings.

The tester is shown with each session and is a column in every table ("?" for sessions recorded before the tester option). With several sessions it adds `single_sessions.csv`, one row per session. Compare sessions on `temporal_vs_baseline`, because raw θ/α shifts with headset fit from day to day.

It uses `eeg_analysis.py`'s loading, filtering, epoching and rejection unchanged (2 s epochs, 100 µV rejection). Minutes with under 30% clean epochs are left out of the plot and the trend. `--chunk 30` gives 30 s rows. It also runs on a full-design session, one row per minute of each block, but `eeg_analysis.py` is the script for those.

## Live view

`live_view.py` shows every Muse reading live in the browser, at http://localhost:8766:

```
python live_view.py            # BlueMuse streaming first
python live_view.py --fake     # synthetic EEG, PPG, accelerometer and gyroscope
```

- **Streams:** it opens every LSL stream it finds, so PPG, accelerometer and gyroscope appear too if they're switched on in BlueMuse. It keeps looking, so it can start before BlueMuse.
- **Time histories:** each EEG and PPG channel has its own lane; accelerometer and gyroscope axes share one plot. Everything is plotted against the sample timestamps. Each panel shows how far behind real time its data is: about 0.2–0.3 s with a real headset, mostly Bluetooth. The right edge trails "now" by that much so it stays filled.
- **Controls:** window 2–30 s, EEG scale (auto or fixed µV), display filter (raw, 1–40 Hz, plus a 50 or 60 Hz notch), and Pause (or Space). The filter only changes the display.
- **Band power:** delta to gamma in dB, per channel or the mean of the four, every 0.5 s from 2 s windows, with up to 10 min of history. The table shows each band's share of power, θ/α, and contact noise (green under 30 µV, as in the session checks). A channel clipped at ±1000 µV (sensor off the skin) shows "no contact" and is left out of the mean.

- **Band plots** ("waves, plot per channel" by default; the page remembers your choice, and `?bands=chan`, `?bands=wave` or `?bands=power` in the address opens with one):
  - *waves, plot per channel*: one plot per channel (TP9, AF7, AF8, TP10), with the gamma, beta, alpha, theta and delta waves stacked top to bottom, each on its own scale.
  - *waves, plot per band*: one plot per band, with the four channels on one shared scale so their amplitudes compare directly.
  - *power, plot per band*: each band's power (dB) per channel over the band history window.
  The waves are 4th-order Butterworth band-pass filters, run in the page as samples arrive. They're causal, so each wave lags the raw EEG by a few samples.
- **Band set** chooses the bands for the band plots, the band-power plot and the table (also `?set=fine` in the address; the page remembers it):
  - *δ θ α β γ (5 bands)*: delta 1–4, theta 4–8, alpha 8–13, beta 13–30, gamma 30–44 Hz.
  - *θ α₁ α₂ β₁ β₂ γ₁ γ₂ (7 bands)*: the finer split from the chess-puzzle EEG study (arXiv:2505.07592; HAL hal-04091074): theta 4–8, alpha₁ 8–11, alpha₂ 11–14, beta₁ 14–25, beta₂ 25–35, gamma₁ 35–40, gamma₂ 40–45 Hz. Band power is integrated over each band with Simpson's rule, as in that study. The 5-band powers use the trapezoid rule.
  The table's θ/α is always 4–8 over 8–13 Hz, so it means the same in both sets. Both sets are computed all the time, so switching keeps the history. The band CSV holds both: `<channel>_<band>_dB` for the 5 bands and `<channel>_<band>_simpson_dB` for the 7.
- **Channel correlations:** how closely each pair of the four head channels moves together, as Pearson r (+1 = in step, −1 = mirror images, 0 = unrelated). There is one card for 1–40 Hz and one for each band of the current band set (each channel band-pass filtered first), all side by side. It is computed every 0.5 s from 4 s windows. In each card, the 4×4 matrix shows the mean of the last 5 s (red positive, blue negative), and the plot beside it shows the six pairs over the band history window. A pair with a clipped sensor is left blank. A single short event (a blink, a swallow) shows as a flat block about 4 s wide, because it dominates every window that contains it. Read it with care:
  - All four sensors share the forehead reference (Fpz), so some correlation is always there.
  - Blinks and eye movements drive AF7–AF8 towards +1; jaw clenching and head movement push every pair up. A broadband r near 1 is usually an artifact, not the brain.
  - The band CSV holds every r: `<pair>_r_1-40Hz`, then `<pair>_r_<band>` for each band of both sets (theta once).
- **Heart rate:** from the PPG, every 0.5 s over the last 10 s. The **PPG filter** (0.7–3.5 Hz, the heartbeat range, by default; or raw) removes the slow drift so the pulse shows. The server takes the PPG channel with the clearest rhythm (the ambient-light channel has none), finds its beats, and uses 60 ÷ the median time between beats. The rate is shown in the PPG title and in a Heart rate panel with its history, and the beats it counted are marked ▼ on that channel. It shows only when the beats are regular and agree with the signal's strongest rhythm; otherwise it says "no clear pulse", which usually means the sensor isn't pressed firmly enough. Recordings add `_heart.csv`: `bpm`, `spectral_bpm`, `ppg_channel`, `reliable` (1/0) and `beats_in_window`.
- **Missing samples:** BlueMuse now and then sends NaN. The plots show it as a short gap, and the filters and band powers carry on across it (before this fix, a NaN dropped the whole update with a "Page error … NaN … is not valid JSON"). The CSV files keep NaN as it arrived.
- **Save pictures:** each plot has a Save picture button in its title bar that downloads a PNG of that plot alone. **Save all pictures** in the top bar downloads every plot shown, each as its own PNG, all from the same moment and with the same time in their names (`muse_live_<date_time>[_label]_<plot>.png`, e.g. `_TP9.png`, `_EEG.png`). Each picture's header gives the time, window and filter. The first time, the browser may ask whether the page can download multiple files: choose Allow. Pause first to freeze a moment.
- **Record / Stop:** writes every stream to `live_recordings/<date_time>[_label]_rec_<stream>.csv` until Stop, plus `_rec_bands.csv` (band powers, noise and no-contact flags every 0.5 s). The EEG file has the same columns as `recorder.py`'s (`timestamps` in Unix time, then TP9, AF7, AF8, TP10, Right AUX).
- **Save last 30 s:** writes the last 30 s of every stream the same way (`_last30s_`), so you can save something interesting after it happened.

Everything is computed and saved from the stream, not from the page. Recording therefore carries on if the page is closed, and only Stop or Ctrl+C ends it. A page in a background tab lets go of its connection after 10 s and catches up when shown again. Browsers allow only 6 connections per site, so this keeps a new copy of the page from waiting behind old ones.

### Replay a recording

The same page plays back recorded data, with every plot above: band waves, band power, correlations and heart rate.

```
python live_view.py --replay                                          # the newest recording
python live_view.py --replay recordings/session_20261030_1642_eeg.csv  # a particular one (any of its files)
```

- **Which recordings:** session recordings in `../recordings/` (terminal runner) and `recordings/` (web session), and this viewer's own saves in `live_recordings/`. The menu at the left of the replay bar lists them all, newest first, so you can switch without restarting. Session recordings have EEG only; the viewer's saves also have PPG, accelerometer and gyroscope.
- **Controls:** Play/Pause (or Space), speed ½× to 30×, and a slider for the position. The bar shows the time into the recording, the time of day it was recorded, and what the session was doing then (baseline, eyes closed, "round 2, block 3: hard", EEG dropout).
- **Jump to…** lists the session's events (baseline, eyes closed, each block's start and end, aborted blocks, dropouts). It jumps so the event sits 5 s from the right edge, with the 30 s before it already drawn. The same events are marked as dashed lines on every plot.
- **Band history** is computed again from the recording as it plays. After a jump it starts 30 s before the new position. At 30× it may skip a little while catching up.
- **Save pictures** and **Save last 30 s** work as in the live view, with the recording's own times in the file names and picture headers. Record is hidden.
- It uses port 8767, so it can run next to the live view (8766).

[REBUILD_GUIDE.md](REBUILD_GUIDE.md) sets the viewer up on another machine (Windows, macOS or Linux; muselsl instead of BlueMuse on macOS and Linux), and gives the full design specification: constants, algorithms, messages and file formats. [LIVE_VIEW_GUIDE.md](LIVE_VIEW_GUIDE.md) explains how it's built, step by step, starting from a 140-line version in `examples/mini_live_view.py`.

It only reads the streams, so it can run next to `recorder.py` during a session. Start only one copy: a second one now stops with "Port 8766 is in use".

## Layout

- `recorder.py`: the LSL reader, EEG writer and local web server. It uses only the Python standard library plus pylsl, numpy, scipy and pandas, all already in the muse-study environment.
- `web/session.html`: the session page.
- `web/game.html`: a copy of Junction Dispatcher v3.1 with a small control bridge (`window.gameApi`). It plays v3 or v3.1, as chosen at setup. Opened on its own (the "open the game for practice" link), it works like the normal game: start screen, practice, pilot.
- `single_summary.py`: the summary for single-mode tests (above).
- `tests/fake_muse_lsl.py`: publishes a fake Muse LSL stream, to test the real LSL path without a headset. `--gap 60 3` adds a 3 s gap.

## Tested (2026-10-31)

- **Synthetic EEG, dry run, 3 rounds:**
  - 12 blocks completed.
  - A dropout injected mid-block led to: block aborted, data discarded, signal re-check, block repeated.
  - An operator abort (Esc, Y) led to: block redone.
  - The check-ins were saved.
  - `eeg_analysis.py` loaded the files: 12 clean blocks, 2 aborts excluded, v3 scheme chosen, behaviour matched to blocks.
- **Fake LSL stream:**
  - Samples arrived at 256 Hz, in order, in Unix time.
  - A 4 s gap was logged as `eeg_dropout` and `eeg_recovered`.
  - Q stopped the session with every file saved.
- **Dropout during a countdown:** the signal was re-checked and the countdown restarted. No block was recorded until the signal was good.
- **Not yet tested:** a real Muse headset, and the browser voice on a full-length session.
