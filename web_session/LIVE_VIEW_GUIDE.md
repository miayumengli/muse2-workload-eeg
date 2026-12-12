# Building a live EEG viewer, step by step

This guide shows how to build a web page that plots the Muse's readings live, from a 140-line first version up to the full viewer in this folder (`live_view.py` and `web/live.html`). Each step says what to add, why, and where it lives in the finished code. It also lists the mistakes we made along the way, so you can skip them.

The finished viewer, for reference:

```
python live_view.py            # BlueMuse streaming first
python live_view.py --fake     # no headset
```

---

## How it fits together

```
Muse ──Bluetooth──► BlueMuse ──LSL──► Python server ──Server-Sent Events──► browser page
                                       (live_view.py)                        (web/live.html)
                                       reads streams                         keeps the last 30 s
                                       keeps a buffer                        filters for display
                                       band powers                           draws on <canvas>
                                       saves CSV                             saves PNG
```

- **BlueMuse** connects to the headband and publishes each sensor as an LSL stream (Lab Streaming Layer, a standard way to share live signals between programs on one network). There are four: EEG (256 Hz), PPG (64 Hz), accelerometer and gyroscope (52 Hz).
- **The Python server** reads those streams and passes new samples to the page about 25 times a second.
- **The page** stores the recent samples and redraws the plots on every screen refresh (about 60 times a second).

Why split it this way? A browser can't read LSL itself. Python can, and it is also the right place for anything that must keep running when the page is closed, such as saving data. The browser is the right place for drawing.

---

## Step 0. Set up

1. Install BlueMuse and the project's Python environment as in `INSTALL.md`. You need `pylsl`, `numpy` and `scipy`; all three are in `requirements.txt`.
2. Turn on the Muse. In BlueMuse, click the headset, then **Start Streaming**.
3. Check that Python can see the streams:

   ```python
   from pylsl import resolve_streams
   for s in resolve_streams(wait_time=2):
       print(s.name(), s.type(), s.channel_count(), s.nominal_srate())
   ```

   You should see something like `Muse-1C36 (...) EEG  EEG  5  256.0`. If the list is empty, BlueMuse isn't streaming, or the Muse is connected to the phone app instead.

---

## Step 1. Build the smallest viewer that works

Run the example first, so you have something working to change:

```
python web_session/examples/mini_live_view.py --fake      # then without --fake, with BlueMuse streaming
```

It opens http://localhost:8770 and scrolls the four head channels. All of it is in one file, [examples/mini_live_view.py](examples/mini_live_view.py), in three parts.

### 1a. Read samples (Python)

```python
inlet = StreamInlet(resolve_byprop("type", "EEG", timeout=10)[0])
offset = time.time() - local_clock()                 # LSL clock -> Unix time
while True:
    data, ts = inlet.pull_chunk(timeout=0.2)         # all samples since the last call
    rows = [(t if t > 1e9 else t + offset, d[:4]) for d, t in zip(data, ts)]
    with lock:
        buf.extend(rows)                             # deque(maxlen=FS*10): the last 10 s
```

- `pull_chunk` returns every sample that has arrived since the last call, with a timestamp for each sample. Keep those timestamps: they record when each sample was measured, not when it reached you.
- LSL timestamps count seconds since the computer started. BlueMuse sends Unix time (seconds since 1970) instead. The `t > 1e9` test handles both, so every time in the program is Unix time.
- This loop runs in its own thread, so it keeps reading while the server answers the browser. The `lock` stops two threads from touching `buf` at the same moment.

### 1b. Send samples to the page (Python)

The page has to get new data without asking for it again and again. Server-Sent Events (SSE) do this: the page opens one request that never ends, and the server writes a short message down it whenever there is news.

```python
if self.path == "/events":
    self.send_header("Content-Type", "text/event-stream")
    ...
    while True:
        rows = [r for r in buf if r[0] > last]       # samples this page hasn't had
        if rows:
            last = rows[-1][0]
            self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
            self.wfile.flush()
        time.sleep(0.04)                             # 25 updates a second
```

Each message is `data: <JSON>` followed by a blank line. It uses only Python's built-in `http.server` and needs nothing to install. The alternatives are polling (the page asks every 50 ms, which is wasteful) and WebSockets (two-way, but needs an extra library). SSE is the simplest choice that is fast enough.

### 1c. Draw (browser)

```js
new EventSource("/events").onmessage = e => {        // receive
  const m = JSON.parse(e.data);
  for (let i = 0; i < m.t.length; i++) { T.push(m.t[i]); V.push(m.v[i]); }
  while (T[0] < T[T.length - 1] - WIN) { T.shift(); V.shift(); }   // keep WIN seconds
};
function draw() {                                    // draw
  ...
  const x = (T[i] - t0) / WIN * w;                   // x position from the sample's own time
  ...
  requestAnimationFrame(draw);                       // again on the next screen refresh
}
```

- Receiving and drawing are separate. Messages arrive about 25 times a second, and `requestAnimationFrame` redraws about 60 times a second. This keeps the scrolling smooth.
- The x position comes from the sample timestamp, not from the sample's position in the list. A late or missing packet then shows as a gap in the right place, instead of squashing the trace.
- Each trace has its mean subtracted so it sits in the middle of its lane.

**Try it:** change `WIN` to 10, or the 100 in `scale = (lane / 2) / 100` to 50 for a bigger trace. Close your eyes with the real headset on: you should see TP9 and TP10 pick up a 10 Hz rhythm (alpha).

---

## Step 2. Read every stream, not only EEG

*Full viewer: `discover_lsl` and `LslStream` in [live_view.py](live_view.py#L348).*

1. Replace `resolve_byprop("type", "EEG")` with `resolve_streams()` to get every stream.
2. Open one `StreamInlet` per stream, with one reading thread each. The streams run at different rates, and a slow one must not hold up the others.
3. Read the channel names from the stream's description (`info.desc().child("channels")`), so the plots are labelled TP9, AF7 and so on, and PPG1 to PPG3.
4. Search again every few seconds, so the viewer can start before BlueMuse and picks up a stream switched on later. Remember which streams you already have (by `source_id` and type), so you don't open the same one twice.
5. Give each stream an id and send a `meta` message (name, type, rate, channels, unit), so the page knows what panels to build.

---

## Step 3. A hub between the readers and the pages

*Full viewer: `class Hub` in [live_view.py](live_view.py#L207).*

With several streams and possibly several open pages, put one object in the middle:

- **Reader threads** add samples to each stream's buffer (`recent`, the last 30 s) and to a "not sent yet" list.
- **One push thread** wakes every 40 ms, takes everything not yet sent from every stream, and puts one `data` message on each page's queue. Messages are column-wise to keep them small: `{"t": [...], "v": [[TP9 values], [AF7 values], ...]}`.
- **Each page** has its own `queue.Queue`. Its server thread waits on the queue and writes whatever arrives.
- **When a page connects**, it first gets the `meta` message and then the last 30 s (the backlog), so its plots are full straight away instead of filling up from empty.
- If a page stops reading (its queue fills up), drop it. The browser's `EventSource` reconnects by itself.

The message types are `meta` (the stream list), `data` (new samples plus per-stream status), `bands` (band power, step 6) and `bands_backlog` (band-power history for a new page).

---

## Step 4. Draw properly: ring buffers, min/max, high-DPI

*Full viewer: `addSamples`, `columnsMinMax`, `drawTrace`, `drawStream` in [web/live.html](web/live.html#L177).*

The first version uses JavaScript arrays and `shift()`. That's fine for 5 s of EEG, but slow at 30 s across four streams. Instead:

1. **Ring buffers.** Use one fixed-size `Float64Array` for times and one `Float32Array` per channel, with a `head` index that wraps around. Adding a sample overwrites the oldest one: no copying and no new memory.
2. **One min/max per pixel column.** 30 s of EEG is 7,680 samples, but the plot is only about 1,200 pixels wide. For each pixel column, find the smallest and largest sample, then draw a vertical line between them. Every spike still shows, and drawing costs the same however long the window is.
3. **Lanes and scaling.** Give each EEG channel its own lane. "Auto" scaling sets each lane from the 1st–99th percentile of what's visible, so one blink doesn't flatten everything; a fixed ±µV scale is also offered. Accelerometer and gyroscope axes share one plot. PPG gets lanes too, because its three channels differ about 10× in size.
4. **Sharp on high-DPI screens.** Set the canvas's pixel size to its displayed size × `devicePixelRatio`.

> **Pitfall: the canvas that grew every frame.** We read the canvas height from its `height` attribute and then set that attribute to height × devicePixelRatio. The next frame read the bigger number, so the canvas grew without limit. Keep the intended display height separately (we use `canvas.dataset.h`). See `fitCanvas`.

> **Pitfall: slow streams drew nothing.** At 52 Hz over 5 s, most pixel columns have no sample. The first version broke the line at every empty column, which left only dots. Bridge short gaps and break only on a real dropout (more than 0.3 s). See `maxGap` in `drawTrace`.

---

## Step 5. Get the timing right

*Full viewer: `frame()` in [web/live.html](web/live.html#L539).*

1. **Clock offset.** Each `data` message includes the server's `now`. The page works out `browser clock − server clock` from this and keeps the smallest value seen, since the smallest includes the least network delay. From then on, `serverNow()` is the server's time as seen from the page.
2. **Lag.** Lag is `serverNow() − newest sample time`, shown at the top right of each panel. With a real Muse it is about 0.2–0.3 s, almost all of it Bluetooth. With `--fake` it is under 0.05 s.
3. **Where the right edge sits.** If the right edge is exactly "now", the newest 0.2 s is always empty, because that data hasn't arrived yet. If the right edge is the newest sample, the plot jumps every time a packet lands. The full viewer averages each stream's lag and sets the right edge that much behind "now" (`delay`), so the plot scrolls smoothly and stays filled.
4. **Pause** freezes the right edge at the current time.

---

## Step 6. Filters, band waves and band power

### Display filter (page)

*`biquad`, `makeChain`, `refilter` in [web/live.html](web/live.html#L102).*

Raw Muse EEG has slow drift, and sometimes mains hum. A biquad is a small second-order filter that updates one sample at a time, which is ideal for live data. Chain two high-pass (1 Hz) and two low-pass (40 Hz) for a 4th-order 1–40 Hz band-pass, plus an optional 50 or 60 Hz notch. Keep the raw values too, so changing the filter can re-filter what's on screen. This filter only affects the display; the saved data stays raw.

### Band waves (page)

*`bandChain`, `drawChanWave`, `drawBandWave`.*

For each band (delta 1–4, theta 4–8, alpha 8–13, beta 13–30 and gamma 30–44 Hz), run a band-pass chain on each head channel as samples arrive, and store each result in its own ring buffer. Then draw them either:

- **one plot per channel**, with the five bands stacked and each on its own scale (delta is usually far bigger than gamma), or
- **one plot per band**, with the four channels on one shared scale, so you can compare channels.

These filters are causal (they only use past samples), so each wave lags the raw signal by a few milliseconds.

**A second band set.** The viewer also offers the finer seven-band split from the chess-puzzle study: θ 4–8, α₁ 8–11, α₂ 11–14, β₁ 14–25, β₂ 25–35, γ₁ 35–40 and γ₂ 40–45 Hz. A band set is just a list of `[name, low Hz, high Hz, colour]` (`BAND_SETS` in the page, `FINE_BANDS` on the server). The page filters both sets all the time, so the Band set switch only rebuilds the panels and the history is already there. To add your own set, add a list to both places.

### Band power and contact (server)

*`Hub.bands` in [live_view.py](live_view.py#L273).*

Every 0.5 s, take the last 2 s of EEG and:

1. Estimate the power spectrum with `scipy.signal.welch`, integrate each band, and convert to dB (`10·log10`). The 5 standard bands use the trapezoid rule over [low, high). The 7-band set uses Simpson's rule (`scipy.integrate.simpson`) over [low, high], as the chess-puzzle study did.
2. Measure contact noise: the standard deviation of the 1–40 Hz filtered signal. Under 30 µV is good contact, the same threshold as the session checks.
3. Check for clipping: if over 10% of samples are at ±1000 µV (the Muse's limit), that sensor is off the skin.

> **Pitfall: a sensor off the skin looked like perfect contact.** When a sensor is off the skin, the Muse holds it at −1000 µV, a flat line. A flat line has almost no variation, so the noise measure called it excellent. The clipping check catches this, and the page shows "no contact" and leaves that channel out of the averages. (`recorder.py`'s contact check still has this blind spot.)

This runs on the server, so it is computed once for all pages and can be saved with the recording.

### Channel correlations (server, drawn by the page)

*`correlations` in [live_view.py](live_view.py), `drawCorr` in [web/live.html](web/live.html).*

In the same 0.5 s step, take the last 4 s of EEG and, for 1–40 Hz and for every band of both sets:

1. Band-pass each channel with a zero-phase Butterworth filter (`sosfiltfilt`; the filters are made once and cached).
2. Drop the first and last 1/16 of the window, where the filter has edge transients.
3. Compute Pearson r for the six pairs. A pair with a clipped sensor gets `null` (not NaN: JSON can't carry NaN).

The page draws one card per signal (1–40 Hz and every band of the current set), each with a 4×4 matrix of the last 5 s and the six pairs over time. Correlation needs a longer window than band power: with 2 s of a slow band such as delta there are only a few cycles, and r jumps around.

> **Pitfall: correlated isn't the same as connected.** The Muse's sensors share one reference electrode, so anything at the reference appears in every channel. Blinks and muscle activity also reach several sensors at once. High broadband r is usually artifact; a band's r means more when the channels are clean.

---

## Step 7. Save raw data

*`class Saver` and `Hub.snapshot` in [live_view.py](live_view.py#L154).*

Saving happens on the server, not in the page. A recording then keeps going if the page is closed or reloaded, and it gets every sample even when the page is busy or in the background.

- **Record / Stop** (`POST /api/record`): while recording is on, each reader thread also writes its rows to `live_recordings/<time>_rec_<stream>.csv`. The files are flushed every 40 ms, so a crash loses almost nothing. Band powers go to `_rec_bands.csv`. The EEG columns match `recorder.py` (`timestamps`, TP9, AF7, AF8, TP10, Right AUX), so the analysis scripts can read the files.
- **Save last 30 s** (`POST /api/snapshot`): writes the buffer that's already in memory, so you can keep something after it happened.
- The page sends a small JSON request and shows the file names the server sends back. Every `data` message also carries the recording status, so the button shows "■ Stop 1:23" on every open page.

---

## Step 8. Save pictures

*`savePicture` and `download` in [web/live.html](web/live.html#L620).*

A plot is already a `<canvas>`, so saving it is all done in the page:

1. Make a new canvas, fill the background, and write a header (time at the right edge, window and filter).
2. Copy the plot onto it with `drawImage`, and draw its legend and any table lines as text.
3. Turn it into a PNG with `canvas.toBlob`, then download it through a temporary `<a download>` link.

**Save all pictures** does this once per plot, from the same moment, with matching file names. Downloads go out one at a time, 300 ms apart, because browsers drop downloads clicked in a burst. They also ask once whether a site may download multiple files.

---

## Step 9. Handle failures

Most of these are real problems we hit. The last two are precautions:

| Problem | Cause | Fix |
|---|---|---|
| A new copy of the page loads very slowly or never | Browsers allow 6 open connections per site, and every open copy of the page holds one for its live data | A page in a background tab closes its connection after 10 s and reconnects (with the backlog) when shown again; repeated samples are skipped |
| A second copy of the server started "fine" but nothing worked | On Windows, Python's server can bind a port that's already in use, without any error | `allow_reuse_address = False` on Windows, and a clear "Port 8766 is in use" message |
| The headset dropped out for a moment | Bluetooth | `pylsl` reconnects to the same stream by itself. The panel shows "no data" until samples flow again |
| A page error left the plots frozen with no explanation | A JavaScript exception | A global error handler writes "Page error: …" into the page's message line |
| "Page error: Unexpected token 'N' … NaN … is not valid JSON" | BlueMuse sometimes sends a NaN sample, and Python's `json.dumps` writes `NaN`, which a browser's `JSON.parse` rejects, so the whole message is lost | `clean()` turns NaN into `null` before sending. The server interpolates over NaN before band power, correlation and heart rate (`fill_gaps`). The page plots a gap but feeds the filters the last good value, because a single NaN would stay in an IIR filter's state for good. `--fake` now sends a few NaN samples to keep this tested |
| (Precaution) `np.trapezoid` missing on older numpy | numpy 2 renamed `trapz` to `trapezoid` | `TRAPZ = getattr(np, "trapezoid", None) or np.trapz` works on both |

---

## Step 10. Test without a headset

- `python live_view.py --fake` makes synthetic streams inside the viewer: alpha that switches on and off every 10 s, blinks on AF7 and AF8, a PPG pulse, and slow head movement.
- `python tests/fake_muse_lsl.py` publishes a fake Muse over LSL. This tests the real reading path. Stop it before using the headset, or the viewer will show both.
- **Checking the page from a script:** headless Edge's `--screenshot` mode freezes the page's clock, so live data never arrives and the plots look empty. Start Edge with `--remote-debugging-port`, open the page, wait a few seconds in real time, then read values or take a screenshot through the DevTools protocol. That's how the band plots and Save pictures were checked.
- **Checking the data:** load a saved `_rec_EEG.csv` with pandas. The sample rate should be about 256 Hz, the largest gap between timestamps well under 0.1 s, and the timestamps should always increase. (BlueMuse occasionally repeats a timestamp; the files keep these as they arrived.)

---

## Step 11. Replay recordings through the same page

*`Replay`, `ReplayClock`, `ReplayStream`, `Hub.seek` in [live_view.py](live_view.py); the replay section of [web/live.html](web/live.html).*

The cheapest way to view a recording is to make it look like a live stream: everything after the reader threads (the hub, band powers, correlations, heart rate, the page) stays the same.

1. **A clock in the recording's time.** `ReplayClock` holds a position (Unix time from the file), a speed, and play/pause. A `ReplayStream` per file hands out the samples whose timestamps the clock has passed, through the same `pull()` an LSL inlet has.
2. **Compute on sample time, not wall time.** Band power used to run every 0.5 s of real time. In a 10× replay that would give one estimate per 5 s of recording. `band_loop` now steps through the *sample* timestamps in 0.5 s steps and catches up with several steps at once. Live, that's the same as before.
3. **The page's clock runs at the replay speed.** Each data message carries the position and the speed, and the page's "now" is `speed × browser clock − offset`. Paused, the speed is 0, so the picture stands still.
4. **Seeking.** The server clears its buffers, rewinds every stream to 30 s before the new position, and sends a `reset` with a new generation number. The page drops its buffers and filter states, and ignores any message from an older generation still in flight. Then the 30 s backlog arrives at once, so the plots fill straight away.
5. **Events.** The session's `_events.csv` goes to the page with the recording's info. `timeAxis` draws them on every time plot, and the replay bar shows the phase (baseline, eyes closed, block) at the current position.

> **Pitfalls we hit.** A seek's backlog was thrown away, because the reader thread had captured the generation number *before* pulling, and the seek bumped it in between. Each stream now records which generation each pull belongs to, under its own lock. And a numpy `bool_` in the replay state made `json.dumps` fail, which silently ended the live connection. `clean()` now turns any numpy scalar into a plain Python value.

---

## Where to go next

Ideas, roughly from easiest to hardest:

1. Show θ/α over time as its own plot. It's computed already; `drawDbLines` can draw it.
2. (Done: `Hub.pulse` band-passes the PPG to 0.7–3.5 Hz, picks the channel with the sharpest spectral peak, finds beats with `scipy.signal.find_peaks`, and uses 60 ÷ the median beat interval. It only reports a rate when the intervals are regular and agree with the spectral peak.) Next: heart-rate variability from the beat times.
3. A blink and head-movement indicator from AF7/AF8 spikes and the accelerometer, to explain artefacts as they happen.
4. Mark events on the plots (for example "eyes closed"), sent with a key press and saved with the recording.
5. Show the live view during a real session by having `recorder.py` publish its events, so the plots show block starts and ends.
