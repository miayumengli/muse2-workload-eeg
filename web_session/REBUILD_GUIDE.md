# Muse live view: rebuild it on another machine (Windows, macOS, Linux)

This guide covers two jobs:

- **Part A: set it up on a new machine** from this folder's files: install, get the Muse streaming, run, check. Use this if you have the files.
- **Part B: the design specification**: every part of the viewer with the exact numbers, message formats and file formats, so it can be rebuilt from scratch or ported to another language.

For the story of how it was built, step by step and with the reasons, read [LIVE_VIEW_GUIDE.md](LIVE_VIEW_GUIDE.md). For what each control does, read the "Live view" section of [README.md](README.md).

> **What has been tested.** The viewer was built and tested on Windows 11 with BlueMuse, a Muse headband, Python 3.12 and Microsoft Edge. The macOS and Linux steps follow the documentation of the libraries involved (pylsl, liblsl, muselsl, bleak). They haven't been run on those systems. Check them with `--fake` first, as in step A5.

---

# Part A: Set it up on a new machine

## A1. What you get

One Python program (`live_view.py`) serves one web page (`web/live.html`). Together they:

- plot every Muse stream live: EEG (256 Hz), PPG (64 Hz), accelerometer and gyroscope (52 Hz)
- filter the EEG for display (1–40 Hz, optional 50/60 Hz notch) and the PPG to the heartbeat range
- show band waves and band powers (δ θ α β γ, or the 7-band θ α₁ α₂ β₁ β₂ γ₁ γ₂ set), contact quality, channel correlations and heart rate
- record every stream to CSV, save the last 30 s, and save PNG pictures of the plots
- replay recorded sessions with play/pause, speed, a slider and the session's events marked

It needs **Python 3.10 or newer** and a **modern browser**. Development used Edge; Chrome is the same engine. Firefox and Safari should work, but they are untested.

## A2. Copy the files

The viewer needs only two files. Keep this layout, because the program finds its page and folders relative to itself:

```
<project>/                       any folder name
├── recordings/                  optional: session recordings to replay (terminal runner)
└── web_session/
    ├── live_view.py             the server            (required)
    ├── web/
    │   └── live.html            the page              (required)
    ├── recordings/              optional: session recordings to replay (web session)
    ├── live_recordings/         created on first save: Record / Save last 30 s
    ├── examples/
    │   └── mini_live_view.py    optional: the 140-line teaching version
    ├── LIVE_VIEW_GUIDE.md
    └── REBUILD_GUIDE.md         this file
```

Copy the whole `web_session` folder (and `recordings/` if you want to replay those sessions). Don't copy `.venv`: a virtual environment only works on the machine that made it.

## A3. Install Python and the packages

### 1. Python

| System | How |
|---|---|
| Windows | Install Python 3.12 from python.org. Tick **"Add python.exe to PATH"**. |
| macOS | `brew install python@3.12`, or the installer from python.org. |
| Linux (Debian/Ubuntu) | `sudo apt install python3 python3-venv python3-pip` |
| Linux (Fedora) | `sudo dnf install python3 python3-pip` |

### 2. A virtual environment in the project folder

Windows (PowerShell):

```bash
cd <project>
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
```

macOS and Linux:

```bash
cd <project>
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
```

From here on, **`PY`** means `.venv\Scripts\python.exe` on Windows and `.venv/bin/python` on macOS and Linux.

### 3. Packages

The viewer itself:

```bash
PY -m pip install pylsl numpy scipy pandas
```

- `pylsl`: reads LSL streams.
- `numpy` and `scipy`: filters, spectra, peak finding.
- `pandas`: loads recordings for replay. Live viewing works without it.

To stream the Muse with **muselsl** (needed on macOS and Linux, and optional on Windows):

```bash
PY -m pip install muselsl bleak "bitstring<4.2"
```

`bitstring` 4.2 and newer break muselsl's EEG decoding, hence the pin. The project's `requirements.txt` has the same pin.

Versions used during development: Python 3.12.10, pylsl 1.18.6, numpy 2.5.4, scipy 1.18.1, pandas 3.1.0, muselsl 2.5.3, bleak 3.0.2.

### 4. The LSL library (liblsl)

pylsl is a wrapper around a compiled library, liblsl. Check that pylsl can find it:

```bash
PY -c "import pylsl; print('liblsl', pylsl.library_version())"
```

If this prints a version number (for example `liblsl 118`), go to A4. If it fails with *"LSL binary library file was not found"*, install liblsl:

| System | How |
|---|---|
| Windows | The pylsl package includes `lsl.dll`, so this shouldn't happen. Reinstall pylsl. |
| macOS | `brew install labstreaminglayer/tap/lsl`. pylsl looks in Homebrew's folders by itself. |
| Linux | Download the `.deb` (or `.rpm`) for your distribution from the liblsl releases on GitHub (`sccn/liblsl`), then `sudo apt install ./liblsl-*.deb`. |
| Any (with conda) | `conda install -c conda-forge liblsl` |

If liblsl is somewhere unusual, point pylsl at it with the `PYLSL_LIB` environment variable, for example `export PYLSL_LIB=/opt/lsl/lib/liblsl.so`.

## A4. Get the Muse streaming

The viewer doesn't talk to the headband itself. A separate program connects to the Muse over Bluetooth and publishes each sensor as an LSL stream; the viewer reads those streams. First close the Muse phone app, or turn off the phone's Bluetooth, because the headband connects to one device at a time.

### Windows: BlueMuse (as used so far)

1. Install BlueMuse (from its GitHub releases page; see the project's `INSTALL.md`).
2. Turn on the Muse, click it in BlueMuse, then **Start Streaming**.
3. To get PPG, accelerometer and gyroscope too, switch them on in BlueMuse's settings.

### macOS, Linux (and Windows without BlueMuse): muselsl

In a terminal you keep open:

```bash
PY -m muselsl list                         # finds headbands; note the name, e.g. Muse-1C36
PY -m muselsl stream --ppg --acc --gyro    # EEG plus PPG, accelerometer, gyroscope
PY -m muselsl stream -n Muse-1C36 --ppg --acc --gyro   # if there is more than one Muse around
```

System-specific notes:

- **macOS:** the first time, macOS asks whether Terminal (or iTerm, or VS Code) may use Bluetooth. Allow it. If you said no, turn it on in **System Settings → Privacy & Security → Bluetooth**, then restart the terminal. macOS hides Bluetooth MAC addresses, so connect by name (`-n`), not by address.
- **Linux:** muselsl uses BlueZ through bleak. Bluetooth must be on (`bluetoothctl show` says `Powered: yes`; if not, run `bluetoothctl power on`). If scanning fails with a permission error, add yourself to the `bluetooth` group (`sudo usermod -aG bluetooth $USER`) and log in again.
- **Muse S Athena (Gen 3):** muselsl sends 4 EEG channels (no Right AUX) and a 16-channel optical stream of type PPG. The viewer handles both: it plots one lane per channel and picks the clearest channel for heart rate.

muselsl names the motion streams `ACC` and `GYRO`, while BlueMuse names them `Accelerometer` and `Gyroscope`. The viewer accepts both spellings.

### Check that the streams are there

```bash
PY -c "from pylsl import resolve_streams; [print(s.name(), s.type(), s.channel_count(), s.nominal_srate()) for s in resolve_streams(wait_time=3)]"
```

You should see a line like `Muse EEG 5 256.0`, plus PPG, accelerometer and gyroscope lines if they are switched on. If nothing appears:

- the streaming program isn't running, or isn't connected yet;
- the headband is connected to the phone;
- a firewall is blocking LSL's discovery messages. The streamer and the viewer run on the same computer, so allow Python through the firewall for local networks. On Windows, accept the firewall prompt the first time.

## A5. Run it

Run these from the `web_session` folder, or give the full path to `live_view.py`.

| What | Command | Page |
|---|---|---|
| Test without a headset (do this first) | `PY live_view.py --fake` | http://localhost:8766 |
| Live, with the Muse streaming | `PY live_view.py` | http://localhost:8766 |
| Replay the newest recording | `PY live_view.py --replay` | http://localhost:8767 |
| Replay a particular recording | `PY live_view.py --replay ../recordings/session_20261030_1642_eeg.csv` | http://localhost:8767 |
| Other options | `--port 9000`, `--no-browser` | |

The page opens by itself. On a machine without a desktop browser (a headless Linux box), use `--no-browser` and open the address from another machine. The server listens only on `127.0.0.1`, so to reach it from another computer, use an SSH tunnel: `ssh -L 8766:localhost:8766 user@box`. Stop the server with Ctrl+C; a recording in progress is closed properly first.

On Windows, `PY` in the table means `..\.venv\Scripts\python.exe` when you're in `web_session`. On macOS and Linux it means `../.venv/bin/python`.

## A6. Check that it works

With `--fake`:

- [ ] The page shows "connected", and EEG, PPG, Accelerometer and Gyroscope panels that scroll smoothly.
- [ ] Every 10 s the fake alpha (10 Hz) gets stronger: the Alpha share in the band table goes up, and the alpha wave in each channel's band plot grows.
- [ ] AF7 and AF8 show a blink spike every 4 s, and the AF7–AF8 correlation is about 0.9 or more at 1–40 Hz.
- [ ] Heart rate shows about 72 bpm, with ▼ marks on the PPG channel it used.
- [ ] **Save last 30 s** writes files to `web_session/live_recordings/`, and the message line names them.
- [ ] **Save all pictures** downloads one PNG per plot. Allow multiple downloads if the browser asks.

With the headset: the EEG panel says "live · about 200–300 ms behind", and the noise column in the band table turns green (under 30 µV) once the sensors sit well. Then try `--replay` and open a recording from the menu.

## A7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Port 8766 is in use" | Another copy is running. Use it, stop it, or start this one with `--port`. |
| Page stuck on "connecting…" | The server isn't running, or the browser already has 6 connections open to this site (old tabs). Close old copies of the page. |
| "No LSL stream yet…" in the terminal | The streamer isn't running or connected (see A4). The viewer keeps looking, so start the streamer and wait. |
| `LSL binary library file was not found` | Install liblsl (A3, step 4). |
| muselsl: "No Muses found" | The headband is off, connected to the phone, or not in range. On macOS, check Bluetooth permission. On Linux, check `bluetoothctl show`. |
| muselsl connects, but the EEG is flat or the decoding errors | `bitstring` is 4.2 or newer: `PY -m pip install "bitstring<4.2"`. |
| A channel says "no contact" | That sensor is off the skin, and its reading sits at the ±1000 µV limit. Wet the sensors, move hair aside, and press the band on. |
| Fine zigzag bursts at the same moments in every band plot | Timestamp jitter from the Bluetooth packets: a few samples are stamped about 13 ms earlier than the previous ones. Only the drawing is affected, not the data. |
| "Page error: … is not valid JSON" | An old copy of `live_view.py` that sends NaN. Use the current one, which sends `null` instead. |

---

# Part B: Design specification

Everything below describes the current `live_view.py` and `web/live.html`. Numbers are the ones in the code.

## B1. Architecture

```
Muse ─BLE─► BlueMuse / muselsl ─LSL─► live_view.py ───────────── HTTP + Server-Sent Events ─────► live.html
                                       │ one reader thread per stream (or a replay stream)         │ ring buffers (32 s per stream)
                                       │ Hub: 30 s buffer per stream, pending samples              │ display filters, band filters
                                       │ push loop: every 40 ms → "data"                           │ canvas drawing at screen rate
                                       │ band loop: every 0.5 s of sample time → "bands", "pulse"  │ PNG saving
                                       │ Saver: CSV while recording                                │ replay controls
                                       └ HTTP server: page, /events, /api/*
```

- **Server:** Python standard library only for the web part (`http.server.ThreadingHTTPServer`, Server-Sent Events). numpy and scipy do the signal processing. No web framework, no build step.
- **Page:** one HTML file with inline CSS and JavaScript. No libraries; drawing is plain `<canvas>` 2D.
- **Why split it:** a browser can't read LSL, and saving must go on when the page is closed. The page does only display work: display filters, drawing and pictures. Anything that must be identical for every open page, or gets saved, is computed on the server: band power, contact, correlations and heart rate.

### Threads (server)

| Thread | Does |
|---|---|
| discovery (live only) | `resolve_streams(wait_time=2)` every 3 s; opens each new stream once (key: source id or name, plus type); skips string-format marker streams |
| reader, one per stream | `pull_chunk(timeout=0.2, max_samples=512)` in a loop; appends to the stream's buffers under the hub lock; writes to CSV if recording |
| push loop | every `PUSH_SEC` = 0.04 s, sends the samples gathered since the last push to every page |
| band loop | every 0.25 s, computes band power, contact, correlations and heart rate for each new 0.5 s step of **sample time** |
| HTTP | one thread per request; `/events` holds its thread open per page |

One `threading.Lock` protects the stream buffers, the client list and the saver.

## B2. Server constants

| Name | Value | Meaning |
|---|---|---|
| `PUSH_SEC` | 0.04 s | push interval (25 updates/s) |
| `BAND_SEC` | 0.5 s | band/correlation/heart-rate step |
| `BAND_WIN` | 2.0 s | EEG window for band power and noise |
| `CORR_WIN` | 4.0 s | EEG window for correlations |
| `PULSE_WIN` | 10.0 s | PPG window for heart rate |
| `PULSE_BAND` | 0.7–3.5 Hz | heartbeat range (42–210 bpm) |
| `BACKLOG_SEC` | 30 s | samples kept per stream and sent to a newly opened page |
| `STALE_SEC` | 2.0 s | no samples for this long = stream shown as lost |
| `RAIL_UV` | 990 µV | \|EEG\| at or above this = clipped (Muse limit ±1000 µV) |
| standard bands | δ 1–4, θ 4–8, α 8–13, β 13–30, γ 30–44 Hz | integrated with the trapezoid rule over [lo, hi) |
| fine bands | θ 4–8, α₁ 8–11, α₂ 11–14, β₁ 14–25, β₂ 25–35, γ₁ 35–40, γ₂ 40–45 Hz | integrated with Simpson's rule over [lo, hi] (chess-puzzle study, arXiv:2505.07592) |
| pairs | TP9–AF7, TP9–AF8, TP9–TP10, AF7–AF8, AF7–TP10, AF8–TP10 | in this order everywhere |
| units | EEG µV, PPG none, Accelerometer g, Gyroscope °/s | |
| nominal rates | EEG 256, PPG 64, Accelerometer 52, Gyroscope 52 Hz | used for replay files |
| ports | 8766 live, 8767 replay | `--port` overrides |

## B3. Reading streams

- **Types:** use the LSL stream type, mapping `ACC` → `Accelerometer` and `GYRO` → `Gyroscope`.
- **Channel labels:** read them from the stream description (`desc/channels/channel/label`). If they are missing, use the Muse defaults: EEG `TP9 AF7 AF8 TP10 Right AUX`, PPG `PPG1 PPG2 PPG3`, motion `X Y Z`.
- **Timestamps:** everything works in **Unix time**. For each sample time `t`: if `t > 1e9`, it already is Unix time (BlueMuse, and muselsl by default); otherwise `t + time_correction + offset`. Here `offset = time.time() − local_clock()` is taken once when the stream opens, and `time_correction` is refreshed every 10 s with a 1 s timeout.
- **Values** are rounded to 3 decimals. NaN is kept: BlueMuse sometimes sends it.
- **The fake source** (`--fake`), at 256 Hz EEG, 64 Hz PPG and 52 Hz motion:
  - **EEG** on each of the 4 head channels: 10 Hz alpha of 14 µV (5 µV during alternate 10 s periods), plus 6 Hz theta of 6 µV, plus Gaussian noise (SD 6). AF7 and AF8 also get a 120 µV Gaussian blink every 4 s. Right AUX is noise with SD 2. About 0.3% of samples on one head channel are NaN.
  - **PPG:** a pulse at 1.2 Hz (72 bpm).
  - **Motion:** slow sine waves.

## B4. The hub

Per stream: `recent` (a deque of the last `BACKLOG_SEC × fs` samples as `(t, row)` pairs), `pt` and `pv` (samples not yet pushed), `last` (the wall-clock time of the last arrival), and `meta` (`{id, name, type, fs, channels, unit}`).

- **Push loop:** takes `pt` and `pv` from every stream, empties them, and broadcasts one `data` message. Each page has its own queue of up to 500 messages. A page whose queue fills up is dropped, and it reconnects by itself.
- **Band loop (on sample time):**
  - Each pass copies the EEG and PPG buffers, takes `latest` (the newest EEG timestamp, or PPG if there is no EEG), and computes every 0.5 s step up to `latest`.
  - If it falls more than `BACKLOG_SEC − CORR_WIN` behind (a fast replay), it skips ahead.
  - A step is skipped when its window has fewer than 80% of the expected samples (EEG), or 60% (PPG). This happens at the start and in dropouts.
  - Each pass keeps its own copy of the step position and the seek generation. It writes the position back only if no seek happened meanwhile.
- **NaN:**
  - Before any computation, NaN samples are interpolated linearly per channel (`fill_gaps`).
  - Before JSON encoding, every message goes through `clean()`: NaN and ±∞ become `null`, and numpy scalars become plain Python numbers. A browser's `JSON.parse` rejects `NaN`, and `json.dumps` can't write `numpy.bool_`.

## B5. Algorithms (server)

All filters are 4th-order Butterworth band-pass (`scipy.signal.butter(4, [lo, min(hi, 0.45·fs)], btype="band", output="sos")`), made once per (lo, hi, fs) and applied zero-phase with `sosfiltfilt`.

### Contact and clipping (per head channel, last 2 s)

- **Noise:** the standard deviation of the 1–40 Hz filtered signal. Under 30 µV is good, 30–60 µV fair, over 60 µV poor.
- **Clipped:** more than 10% of the raw samples have |v| ≥ 990 µV. The sensor is off the skin. It shows as "no contact" and is left out of the means.

### Band power (per head channel, last 2 s)

1. Remove the mean. `welch(x, fs, nperseg=min(n, fs))`: 1 s segments, so 1 Hz resolution, with the default Hann window and 50% overlap.
2. Standard bands: `trapezoid(p[f in [lo, hi)], f)`. Fine bands: `simpson(p[f in [lo, hi]], x=f)`.
3. dB = `10·log10(power + 1e-12)`.

The page's table shows each band's share of the set's total power, θ/α as `10^((θdB − αdB)/10)` from the **standard** θ and α in both sets, and the noise.

### Channel correlations (head channels, last 4 s)

For 1–40 Hz and for each band of both sets:

1. Remove the mean and band-pass with `sosfiltfilt`.
2. Drop the first and last 1/16 of the window (filter edge effects) and remove the mean again.
3. Pearson r for the six pairs, rounded to 3 decimals. `null` if either channel is clipped or flat.

### Heart rate (PPG, last 10 s)

1. For each PPG channel that isn't flat: band-pass 0.7–3.5 Hz, then `welch(nperseg = window length)`. **Sharpness** = the largest power in 0.7–3.5 Hz ÷ the total power in that range. Use the sharpest channel. The ambient-light channel has no rhythm, so it loses.
2. Beats: `find_peaks(y, distance = fs·60/210, prominence = 0.3·(P95 − P5))`.
3. Beat intervals kept if between 60/210 and 60/42 s. With at least 3 intervals, bpm = 60 ÷ the median interval.
4. **Reliable** if the intervals' coefficient of variation is under 0.2 *and* the bpm is within 12 of the spectral peak × 60. The page shows the rate only when it's reliable; otherwise it says "no clear pulse".

## B6. HTTP API

| Method and path | Body | Reply |
|---|---|---|
| `GET /` | | the page, `Cache-Control: no-store` |
| `GET /events` | | Server-Sent Events stream (below); `: ping` every 5 s when idle |
| `GET /api/recordings` | | `{recordings: [{id, name, folder, t0, t1, kinds, events}], current}` |
| `POST /api/record` | `{on: true, label}` / `{on: false}` | recording status `{on, secs, eeg_samples, dir, files}` |
| `POST /api/snapshot` | `{label}` | `{dir, files}`: the last 30 s of every stream, plus bands and heart rate |
| `POST /api/replay` | `{open: id}` / `{seek: unix_time}` / `{speed: x}` / `{play: bool}` | `{replay: info, state}` |

Errors come back as HTTP 500 with `{error: "Type: message"}`, and the page shows them in its message line.

## B7. Messages (Server-Sent Events, one JSON object per `data:` line)

**On connect**, a page receives, in order: `meta`; one `data` holding the 30 s backlog; `bands_backlog` (up to 10 min of band messages); and `pulse_backlog`. After that it gets live messages.

```text
meta   {type:"meta", gen, streams:[{id, name, type, fs, channels:[…], unit}], replay: null | info}
         info = {id, name, folder, t0, t1, events:[{t, event, round, block, condition, note}]}
data   {type:"data", now, gen, speed, s:{<id>:{t:[…], v:[[ch0…],[ch1…],…]}}, ok:{<id>:bool},
        rec:{on, secs, eeg_samples, dir, files}, replay: null | {pos, speed, playing}}
bands  {type:"bands", t, gen, bands:[5 names], channels:[4], db:[4][5], noise:[4], railed:[4],
        fine:{bands:[7 names], db:[4][7]},
        corr:{pairs:[6], win:4, broad:[6], std:[5][6], fine:[7][6]}}
pulse  {type:"pulse", t, gen, bpm|null, spec|null, ch|null, ok, beats:[unix times]}
reset  {type:"reset", gen}                         (replay: after a seek)
bands_backlog {type:"bands_backlog", items:[bands…]}   pulse_backlog {type:"pulse_backlog", items:[pulse…]}
```

- **`now`** is the server's current time: wall-clock time live, the playback position in a replay.
- **`speed`** is 1 live, the replay speed, or 0 when a replay is paused.
- **`gen`** goes up at every seek. The page drops any message whose `gen` differs from the newest one it has seen.
- Samples are sent column-wise (`v[channel][k]`), which is smaller than rows.

## B8. Replay

- **Discovery:** looks in `<project>/recordings`, `web_session/recordings` and `web_session/live_recordings`.
  - A recording is any `*_eeg.csv` file (case-insensitive) plus whatever shares its stem: `_PPG.csv`, `_Accelerometer.csv`, `_Gyroscope.csv`, and `_events.csv`.
  - Its time span is read from the first and last lines only, so listing is fast. Recordings are listed newest first.
- **Clock:**
  - The clock holds a position (Unix time), a speed and play/pause: `pos = v0 + (monotonic() − m0) · speed` while playing.
  - It stops at the end of the recording.
  - Changing the speed or play/pause re-anchors `v0` and `m0` at the current position.
- **Streams:** each file's samples are handed out as the clock passes their timestamps, through the same `pull()` interface as a live stream.
- **Seek:**
  1. Under the lock: move the clock, clear every buffer and both histories, rewind every stream to `pos − 30 s`, increase `gen`, and set the next band step to `pos − 30 + 4`.
  2. Broadcast `reset`.
  3. Each stream records which `gen` each pull belongs to (under its own lock), and the reader discards any pull made before the latest seek.
- **Opening another recording:** close the old streams, clear everything, add the new streams with new ids, and seek to the start. The page reloads when its `meta` names a different recording.

## B9. The page

### Layout

- A sticky header holds the status dot and the controls, then a "save" row, a replay bar (replay only), and a message line.
- Below it, the panels, in this order (`data-order`):

| Order | Panel |
|---|---|
| 0 | EEG |
| 1 | Band power |
| 1.01–1.07 | Band panels |
| 1.6x | Channel band-wave panels |
| 1.9 | Channel correlations |
| 2 | PPG |
| 2.5 | Heart rate |
| 3 | Accelerometer |
| 4 | Gyroscope |

### Controls

| Control (id) | Options (default **bold**) | Notes |
|---|---|---|
| Window (`win`) | 2, **5**, 10, 20, 30 s | time span of the raw and wave plots |
| EEG scale (`scale`) | **auto**, 25, 50, 100, 200, 500, 1000 µV | ± half-range per lane |
| EEG filter (`filt`) | raw, **1–40 Hz**, 1–40 Hz + 60 Hz notch, 1–40 Hz + 50 Hz notch | display only |
| PPG filter (`pfilt`) | **0.7–3.5 Hz (pulse)**, raw | display only |
| Band plots (`bmode`) | off, **waves, plot per channel**, waves, plot per band, power, plot per band | saved in `localStorage.bmode`; `?bands=` |
| Band set (`bset`) | **δ θ α β γ (5 bands)**, θ α₁ α₂ β₁ β₂ γ₁ γ₂ (7 bands) | saved in `localStorage.bset`; `?set=std\|fine` |
| Band history (`bwin`) | 1, **2**, 5, 10 min | history plots: band power, correlations, heart rate |
| Pause | | freezes the view (live); Space |
| Label, Record, Save last 30 s, Save all pictures | | server-side CSV; page-side PNG |
| Replay bar | recording menu, Play/Pause (Space), speed ½–30×, Jump to…, slider, time and phase | replay only |

### Data in the page

- **Streams:** each stream is a ring buffer of `ceil(fs·32) + 64` samples, holding:
  - `t`: timestamps, Float64Array
  - `v[ch]`: raw values, Float32Array
  - `f[ch]`: display-filtered values
  - `bw[set][band][ch]`: band waves for the 4 head channels, kept for both sets
- **Repeated samples:** samples with `t ≤ last` are skipped, because a reconnect resends the backlog.
- **NaN:** a NaN sample is stored as NaN in `v`, so it plots as a gap. The filters get the last good value instead, because one NaN would stay in an IIR filter's state forever.
- **PPG:** the first value is subtracted before filtering, so the high-pass filter doesn't start with a 100,000-unit step.
- **Histories:** `bandHist` and `pulseHist` hold the last 1300 messages each, about 10 min.

### Display filters (biquads, RBJ cookbook)

A biquad with `w = 2π·f0/fs` and `α = sin(w)/(2Q)`:

- **high-pass:** `b = [(1+cos w)/2, −(1+cos w), (1+cos w)/2]`
- **low-pass:** `b = [(1−cos w)/2, 1−cos w, (1−cos w)/2]`
- **notch:** `b = [1, −2cos w, 1]`
- **all three:** `a = [1+α, −2cos w, 1−α]`, everything divided by `a0 = 1+α`

The chains:

- **EEG 1–40 Hz:** two high-pass at 1 Hz and two low-pass at 40 Hz, Q = 1/√2. Optionally a notch at 60 Hz (if fs > 130) or 50 Hz (if fs > 110), Q = 5.
- **Band waves:** two high-pass at the band's low edge and two low-pass at its high edge. These are causal, so each wave lags the raw EEG a little.
- **PPG pulse:** two high-pass at 0.7 Hz and two low-pass at 3.5 Hz.

Changing a filter re-runs it over the whole buffer.

### Drawing

- **Canvas size:**
  - Each canvas has a CSS height (kept in `dataset.h`), and its pixel size is set to CSS size × `devicePixelRatio`.
  - The pixel size changes only when the CSS size changes. Rewriting the `height` attribute every frame makes the canvas grow.
- **Min/max per pixel column:** for each column, keep the minimum and maximum sample, then draw a vertical line between them. Every sample shows, however many there are.
- **Gap bridging:** columns with no samples are bridged for up to 0.3 s, so slow streams (52 Hz) still draw a line; longer gaps break it.
- **Auto scale:** uses the 1st to 99th percentile of the column min/max values, × 1.1.
  - Filtered EEG: centred on 0, with at least ±5 µV.
  - Raw EEG and PPG: centred on the middle of the range.
- **Layout:** EEG and PPG get one lane per channel (70 px each); accelerometer and gyroscope share one plot. A 64 px left margin holds the labels.
- **Band plots:**
  - *Waves, plot per channel:* bands stacked with the fastest at the top, 64 px per band, each band on its own scale.
  - *Waves, plot per band:* the 4 channels on one shared scale.
  - *Power, plot per band:* dB lines over the band history.
- **Correlation cards:** one card per signal: 1–40 Hz, then each band of the current set.
  - Each card has a 4×4 matrix: the mean r over the last 5 s, red for positive and blue for negative, with opacity = |r|. Beside it, the six pairs over the band history, from −1 to 1.
  - Cards sit two to a row on wide screens; below 500 px they stack.
- **Heart-rate plot:** a line of the reliable bpm values. Beat marks (▼) go on the PPG lane that was used.
- **Event markers (replay):** dashed vertical lines with short labels on every time axis.
  - Marked events: `baseline_start`/`_end`, `eyesclosed_start`/`_end`, `block_start` (shown as "▶ R1 B2 easy"), `block_end`, `block_aborted`, `eeg_dropout`, `eeg_recovered`.
- **Colours:** CSS variables, with a dark-mode set under `prefers-color-scheme: dark`.

### Timing

- **Clock offset:**
  - For each `data` message, `off = Date.now()/1000 · speed − now`.
  - The page keeps `clockOff = min(off, clockOff + 0.002·max(speed, 1))`: the minimum tracks the fastest delivery, and it may drift up slowly.
  - Server time is then `Date.now()/1000 · speed − clockOff`.
  - A change of speed resets the offset. At speed 0 (replay paused) the picture stands still.
- **Right edge:** the plots end at server time − `delay`, not at "now", so the newest part is never empty.
  - Each stream has a lag, `serverNow − last sample time`, smoothed as a moving average with weight 0.02.
  - `delay` moves 5% per frame towards `max(0.12, worst smoothed lag + 0.06)`.
  - With the headset, the lag is about 0.2–0.3 s, mostly Bluetooth.

### Connection

- One `EventSource("/events")` per page.
- A page hidden for more than 10 s closes it and reconnects when shown again. Browsers allow only 6 open connections per site, so this stops old tabs from blocking a new one.
- A global error handler writes "Page error: …" into the message line.

### Pictures

- Each panel has a **Save picture** button.
- To make a picture: compose a new canvas with a header (recording or "Muse live view", label, time at the right edge, window, filter, scale), the plot copied with `drawImage`, its legend, and any text lines (band table, correlations, heart rate). Then `toBlob("image/png")` and download it.
- Downloads are queued 300 ms apart, because browsers drop downloads clicked in a burst.
- Name: `muse_live_<YYYYmmdd_HHMMSS>[_label][_<plot title>].png`.

## B10. File formats

**Stream files** (`live_recordings/<YYYYmmdd_HHMMSS>[_<label>]_rec_<Type>.csv`, and `_last30s_` for snapshots):

```text
timestamps,TP9,AF7,AF8,TP10,Right AUX          ← channel labels from the stream
1793671903.2681,-179.688,-288.086,191.895,-164.062,-51.758
```

- Timestamps are Unix time with 4 decimals; values have 3 decimals; NaN is written as `nan`.
- The EEG files have the same format as `recorder.py`'s, so `eeg_analysis.py` can read them.

**Band file** (`…_bands.csv`), one row per 0.5 s step:

```text
timestamps,
<ch>_<band>_dB          × 4 channels × 5 standard bands
<ch>_noise_uV           × 4
<ch>_no_contact         × 4       (1 = clipped)
<ch>_<band>_simpson_dB  × 4 × 7 fine bands
<pair>_r_1-40Hz         × 6       (pair like TP9-AF7)
<pair>_r_<band>         × 6 × 5 standard bands, then × 6 × the fine bands except theta
```

The correlation columns are empty where a sensor was clipped.

**Heart-rate file** (`…_heart.csv`): `timestamps, bpm, spectral_bpm, ppg_channel, reliable (1/0), beats_in_window`.

**Session events** (read by replay, written by the session runners): `unix_time, iso_time, event, round, block, condition, note`.

## B11. Lessons that apply on any system

| Problem | Cause | Fix |
|---|---|---|
| Canvas grows every frame | Setting the `height` attribute changes the CSS height too | Keep the CSS height in `dataset.h` |
| Slow streams draw no line | Fewer samples than pixel columns | Bridge empty columns for up to 0.3 s |
| A sensor off the skin looks like perfect contact | It sits flat at −1000 µV, so its SD is tiny | Clipping check at \|v\| ≥ 990 µV |
| Newest 0.2 s of the plot is empty | Bluetooth delivers late | Right edge trails "now" by the measured lag |
| A new copy of the page never loads | 6 connections per site | Hidden pages disconnect after 10 s |
| A second server starts "fine" but gets no traffic (Windows) | Address reuse lets two servers bind one port | `allow_reuse_address` off on Windows; on macOS and Linux it stays on so a restart can reuse the port at once |
| Whole updates lost | `NaN` or numpy types in JSON | `clean()` before sending |
| Band history sparse at fast replay | Steps were on wall-clock time | Steps on sample time |
| Backlog lost after a seek | Stale-generation check raced the pull | Each pull records its generation under the stream's lock |
| Zigzag bursts in every band at once | BLE packets stamped ~13 ms early | Display-only issue; the data are fine |
| Headless browser screenshots are empty | `--virtual-time-budget` freezes page time | Test with a real-time browser over the DevTools protocol |

## B12. Porting notes

- **Another server language** (Node, Go, …): you need an LSL binding (liblsl has C, C++, C#, Java, MATLAB and Rust bindings), a Butterworth filter and Welch spectrum, and Server-Sent Events. Keep the message formats in B7 and the page works unchanged.
- **Another page:** anything that can open an `EventSource` and draw fast enough at ~60 fps. Keep the min/max-per-column drawing; drawing every sample doesn't keep up at 256 Hz × 5 channels × 30 s.
- **Another headset:** any LSL stream works. Channel labels come from the stream; only the band, correlation and contact logic assume the first 4 EEG channels are TP9, AF7, AF8, TP10.
