#!/usr/bin/env python3
"""
Live EEG viewer - shows every Muse reading in the browser as scrolling time histories.

Connects to every LSL stream it finds (BlueMuse / muselsl: EEG, and PPG, accelerometer and gyroscope if
they are switched on), and pushes the samples to http://localhost:8766 as they arrive (Server-Sent
Events, about 25 updates a second). The page draws each channel against the sample timestamps, so the
right edge of every plot is "now". It also shows the band powers (delta to gamma) and contact noise per
EEG channel, updated twice a second, with a few minutes of history, and the heart rate from the PPG.

    python live_view.py            # real headset: start BlueMuse streaming first
    python live_view.py --fake     # no headset: synthetic EEG, PPG, accelerometer and gyroscope

The page can save a picture of the plots (PNG, to the browser's downloads), and save the raw data to
live_recordings/ in this folder: Record writes every stream until Stop, "Save last 30 s" writes what is
on hand right now. Files use recorder.py's EEG format (unix `timestamps`, then one column per channel).

It only reads the streams, so it can run alongside recorder.py or eeg_session_runner.py (LSL lets
several programs read the same stream). Stop it with Ctrl+C; a recording in progress is closed first.

Recorded data can be played back through the same page, with play/pause, speed, a position slider and
the session's events (baseline, eyes closed, blocks) marked on the plots:

    python live_view.py --replay                 # newest recording; pick others in the page
    python live_view.py --replay recordings/session_20261030_1642_eeg.csv

It reads session recordings (recordings/ and web_session/recordings/: <id>_eeg.csv plus <id>_events.csv)
and this viewer's own saves (live_recordings/: EEG, PPG, accelerometer and gyroscope files).
"""
import argparse
import csv
import json
import math
import os
import queue
import random
import re
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import numpy as np
from scipy.integrate import simpson
from scipy.signal import butter, find_peaks, sosfiltfilt, welch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(HERE, "web", "live.html")
OUTDIR = os.path.join(HERE, "live_recordings")
PUSH_SEC = 0.04          # how often new samples go to the page
BAND_SEC = 0.5           # how often band powers are computed
BAND_WIN = 2.0           # seconds of EEG per band-power estimate
CORR_WIN = 4.0           # seconds of EEG per channel-correlation estimate
PULSE_WIN = 10.0         # seconds of PPG per heart-rate estimate
PULSE_BAND = (0.7, 3.5)  # Hz: 42-210 beats per minute
BACKLOG_SEC = 30         # samples a newly opened page gets straight away
STALE_SEC = 2.0          # no samples for this long = stream lost
RAIL_UV = 990            # |EEG| at or above this = sensor clipped at the Muse's ±1000 µV limit
BANDS = [("delta", 1, 4), ("theta", 4, 8), ("alpha", 8, 13), ("beta", 13, 30), ("gamma", 30, 44)]
# the finer split used in the chess-puzzle EEG study (arXiv:2505.07592; HAL hal-04091074), integrated with Simpson's rule
FINE_BANDS = [("theta", 4, 8), ("alpha1", 8, 11), ("alpha2", 11, 14), ("beta1", 14, 25), ("beta2", 25, 35),
              ("gamma1", 35, 40), ("gamma2", 40, 45)]
UNITS = {"EEG": "µV", "PPG": "", "Accelerometer": "g", "Gyroscope": "°/s"}
MUSE_LABELS = {"EEG": ["TP9", "AF7", "AF8", "TP10", "Right AUX"], "PPG": ["PPG1", "PPG2", "PPG3"],
               "Accelerometer": ["X", "Y", "Z"], "Gyroscope": ["X", "Y", "Z"]}
PAIRS = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]     # the six pairs of TP9, AF7, AF8, TP10
KINDS = ["EEG", "PPG", "Accelerometer", "Gyroscope"]
NOMINAL_FS = {"EEG": 256, "PPG": 64, "Accelerometer": 52, "Gyroscope": 52}
TRAPZ = getattr(np, "trapezoid", None) or np.trapz      # numpy 2 renamed trapz


# ------------------------------------------------------------------ sources
class LslStream:
    """One LSL inlet. Timestamps are returned in Unix time, as recorder.py does."""

    def __init__(self, info):
        from pylsl import StreamInlet, local_clock
        self.inlet = StreamInlet(info, max_chunklen=12)
        info = self.inlet.info()
        # muselsl (Mac, Linux) calls the motion streams ACC and GYRO; BlueMuse (Windows) spells them out
        self.type, self.name = {"ACC": "Accelerometer", "GYRO": "Gyroscope"}.get(info.type(), info.type()), info.name()
        self.fs = info.nominal_srate() or 0
        self.n = info.channel_count()
        self.labels = self._labels(info)
        self.offset = time.time() - local_clock()
        self.tc, self.tc_next = 0.0, 0.0

    def _labels(self, info):
        out, ch = [], info.desc().child("channels").child("channel")
        while not ch.empty() and len(out) < self.n:
            out.append(ch.child_value("label"))
            ch = ch.next_sibling()
        if len(out) == self.n and all(out):
            return out
        known = MUSE_LABELS.get(self.type, [])
        return [known[i] if i < len(known) else f"ch{i + 1}" for i in range(self.n)]

    def pull(self):
        if time.monotonic() > self.tc_next:
            try:
                self.tc = self.inlet.time_correction(timeout=1)
            except Exception:
                pass
            self.tc_next = time.monotonic() + 10
        try:
            data, ts = self.inlet.pull_chunk(timeout=0.2, max_samples=512)
        except Exception:
            time.sleep(0.2)
            return [], []
        return data, [t if t > 1e9 else t + self.tc + self.offset for t in ts]


class FakeStream:
    """Synthetic Muse-like stream: EEG with 10 Hz alpha and blinks, PPG pulse, head motion."""

    def __init__(self, kind):
        self.type, self.name = kind, f"Muse-FAKE {kind}"
        self.fs = {"EEG": 256, "PPG": 64, "Accelerometer": 52, "Gyroscope": 52}[kind]
        self.labels = MUSE_LABELS[kind]
        self.n = len(self.labels)
        self.t_next = None

    def sample(self, t):
        if self.type == "EEG":
            alpha = (14 if int(t / 10) % 2 else 5) * math.sin(2 * math.pi * 10 * t)
            theta = 6 * math.sin(2 * math.pi * 6 * t + 1)
            blink = 120 * math.exp(-((t % 4.0) - 2.0) ** 2 / 0.01)
            out = [alpha + theta + random.gauss(0, 6) + (blink if i in (1, 2) else 0) for i in range(4)] + [random.gauss(0, 2)]
            if random.random() < 0.003:         # BlueMuse now and then sends a NaN sample
                out[random.randrange(4)] = float("nan")
            return out
        if self.type == "PPG":
            beat = math.exp(-((t * 1.2) % 1.0 - 0.3) ** 2 / 0.004)
            return [5e5 + 3e3 * beat * (i + 1) + random.gauss(0, 50) for i in range(3)]
        if self.type == "Accelerometer":
            return [0.05 * math.sin(0.5 * t), -0.02 + 0.03 * math.sin(0.3 * t), 0.98 + random.gauss(0, 0.005)]
        return [3 * math.sin(0.5 * t + i) + random.gauss(0, 0.5) for i in range(3)]

    def pull(self):
        time.sleep(0.02)
        now = time.time()
        if self.t_next is None:
            self.t_next = now
        k = int((now - self.t_next) * self.fs)
        ts = [self.t_next + i / self.fs for i in range(k)]
        self.t_next += k / self.fs
        return [self.sample(t) for t in ts], ts


# ------------------------------------------------------------------ saving
def safe(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")


def stem(label, kind):
    """live_recordings/<date_time>[_<label>]_<kind> - the start of every file name in one save."""
    os.makedirs(OUTDIR, exist_ok=True)
    name = datetime.now().strftime("%Y%m%d_%H%M%S") + (f"_{safe(label)}" if safe(label) else "") + f"_{kind}"
    return os.path.join(OUTDIR, name)


def band_header(m):
    cr = m["corr"]
    return (["timestamps"] + [f"{c}_{b}_dB" for c in m["channels"] for b in m["bands"]]
            + [f"{c}_noise_uV" for c in m["channels"]] + [f"{c}_no_contact" for c in m["channels"]]
            + [f"{c}_{b}_simpson_dB" for c in m["channels"] for b in m["fine"]["bands"]]
            + [f"{p}_r_1-40Hz" for p in cr["pairs"]]
            + [f"{p}_r_{b}" for b in m["bands"] for p in cr["pairs"]]
            + [f"{p}_r_{b}" for b in m["fine"]["bands"] if b not in m["bands"] for p in cr["pairs"]])


def band_row(m):
    cr, std = m["corr"], m["bands"]
    fine = [r for b, r in zip(m["fine"]["bands"], cr["fine"]) if b not in std]     # theta is in both sets
    rs = cr["broad"] + [v for b in cr["std"] + fine for v in b]
    return ([f"{m['t']:.3f}"] + [v for ch in m["db"] for v in ch] + m["noise"]
            + [int(r) for r in m["railed"]] + [v for ch in m["fine"]["db"] for v in ch]
            + ["" if v is None else v for v in rs])


HEART_HEADER = ["timestamps", "bpm", "spectral_bpm", "ppg_channel", "reliable", "beats_in_window"]


def heart_row(m):
    return [f"{m['t']:.3f}", "" if m["bpm"] is None else m["bpm"], "" if m["spec"] is None else m["spec"],
            m["ch"] or "", int(m["ok"]), len(m["beats"])]


class Saver:
    """Records every stream to CSV while switched on: one file per stream, in recorder.py's EEG format
    (unix `timestamps` column, then one column per channel), plus the band powers. Called under hub.lock."""

    def __init__(self):
        self.on, self.files, self.t0, self.base, self.n = False, {}, 0.0, "", 0

    def start(self, label=""):
        if not self.on:
            self.on, self.files, self.t0, self.n = True, {}, time.time(), 0
            self.base = stem(label, "rec")
            print(f"Recording to {self.base}_*.csv", flush=True)
        return self.status()

    def _writer(self, key, header):
        if key not in self.files:
            fh = open(f"{self.base}_{key}.csv", "w", newline="")
            w = csv.writer(fh)
            w.writerow(header)
            self.files[key] = (fh, w)
        return self.files[key][1]

    def write(self, meta, ts, rows):
        if not self.on:
            return
        w = self._writer(safe(meta["type"]), ["timestamps"] + meta["channels"])
        w.writerows([f"{t:.4f}"] + [f"{v:.3f}" for v in r] for t, r in zip(ts, rows))
        if meta["type"] == "EEG":
            self.n += len(ts)

    def write_bands(self, m):
        if self.on:
            self._writer("bands", band_header(m)).writerow(band_row(m))

    def write_pulse(self, m):
        if self.on:
            self._writer("heart", HEART_HEADER).writerow(heart_row(m))

    def flush(self):
        for fh, _ in self.files.values():
            fh.flush()

    def stop(self):
        st = self.status()
        for fh, _ in self.files.values():
            fh.close()
        self.on, self.files = False, {}
        if st["files"]:
            print(f"Recording stopped: {st['secs']:.0f} s, {', '.join(st['files'])}", flush=True)
        return st

    def status(self):
        return {"on": self.on, "secs": round(time.time() - self.t0, 1) if self.on else 0, "eeg_samples": self.n,
                "dir": OUTDIR, "files": [os.path.basename(f.name) for f, _ in self.files.values()]}


def clean(x):
    """NaN and infinity become null: json.dumps writes NaN, which the browser's JSON.parse rejects (whole message lost).
    numpy scalars become plain Python ones, which json.dumps can't write at all (np.bool_)."""
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


def fill_gaps(a):
    """Interpolate over missing (NaN) samples in each column; a column with none left stays NaN."""
    a = a.copy()
    idx = np.arange(len(a))
    for c in range(a.shape[1]):
        bad = ~np.isfinite(a[:, c])
        if bad.any() and not bad.all():
            a[bad, c] = np.interp(idx[bad], idx[~bad], a[~bad, c])
    return a


# ------------------------------------------------------------------ channel correlations
_SOS = {}


def band_sos(lo, hi, fs):
    """4th-order Butterworth band-pass, made once per band and rate."""
    key = (lo, hi, fs)
    if key not in _SOS:
        _SOS[key] = butter(4, [lo, min(hi, 0.45 * fs)], btype="band", fs=fs, output="sos")
    return _SOS[key]


def correlations(a, lo, hi, fs, railed):
    """Pearson r between each pair of channels after a zero-phase lo-hi Hz band-pass, as a list over PAIRS.
    None for a pair with a clipped (off-the-skin) or flat channel."""
    x = sosfiltfilt(band_sos(lo, hi, fs), a - a.mean(axis=0), axis=0)
    x = x[len(x) // 16: len(x) - len(x) // 16]          # drop the filter's edge transients
    x = x - x.mean(axis=0)
    sd = np.sqrt((x * x).sum(axis=0))
    out = []
    for i, j in PAIRS:
        ok = not (railed[i] or railed[j]) and sd[i] > 1e-9 and sd[j] > 1e-9
        out.append(round(float((x[:, i] * x[:, j]).sum() / (sd[i] * sd[j])), 3) if ok else None)
    return out


# ------------------------------------------------------------------ replay of recorded files
def rec_dirs():
    return [os.path.join(ROOT, "recordings"), os.path.join(HERE, "recordings"), OUTDIR]


def file_span(path):
    """First and last timestamp of a recording CSV, read from its first and last lines only."""
    with open(path, "rb") as fh:
        fh.readline()
        first = fh.readline()
        fh.seek(0, os.SEEK_END)
        fh.seek(max(0, fh.tell() - 4096))
        last = [ln for ln in fh.read().splitlines() if ln.strip()][-1]
    return float(first.split(b",")[0]), float(last.split(b",")[0])


def find_recordings():
    """Every recording on disk, newest first. A recording is an EEG file (<stem>_eeg.csv or <stem>_EEG.csv) plus
    whatever else shares its stem: PPG, accelerometer and gyroscope files, and the session's events."""
    out = []
    for d in rec_dirs():
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if not name.lower().endswith("_eeg.csv"):
                continue
            stem = os.path.join(d, name[:-8])
            files = {"EEG": os.path.join(d, name)}
            for k in KINDS[1:]:
                if os.path.exists(f"{stem}_{k}.csv"):
                    files[k] = f"{stem}_{k}.csv"
            try:
                t0, t1 = file_span(files["EEG"])
            except Exception:
                continue            # empty or unreadable file
            ev = f"{stem}_events.csv"
            out.append({"id": os.path.relpath(stem, ROOT).replace(os.sep, "/"), "name": name[:-8],
                        "folder": os.path.relpath(d, ROOT).replace(os.sep, "/"), "t0": t0, "t1": t1,
                        "kinds": list(files), "files": files, "events": ev if os.path.exists(ev) else None})
    return sorted(out, key=lambda r: -r["t0"])


class ReplayClock:
    """The playback position, in the recording's own (Unix) time. speed 1 = real time."""

    def __init__(self, t0, t1):
        self.t0, self.t1, self.speed, self.playing = t0, t1, 1.0, True
        self.v0, self.m0 = t0, time.monotonic()
        self.lock = threading.Lock()

    def now(self):
        with self.lock:
            v = self.v0 + ((time.monotonic() - self.m0) * self.speed if self.playing else 0)
            if v >= self.t1:            # the end: stop there
                self.v0, self.m0, self.playing, v = self.t1, time.monotonic(), False, self.t1
            return v

    def set(self, v=None, speed=None, playing=None):
        cur = self.now()
        with self.lock:
            self.v0 = cur if v is None else min(max(float(v), self.t0), self.t1)
            self.m0 = time.monotonic()
            if speed:
                self.speed = float(speed)
            if playing is not None:
                self.playing = bool(playing and self.v0 < self.t1)      # a plain bool: numpy's can't go into JSON


class ReplayStream:
    """One recorded file, handed out as the clock passes its timestamps, like a live LSL stream."""

    def __init__(self, kind, name, labels, t, data, clock):
        self.type, self.name, self.labels, self.n = kind, name, labels, len(labels)
        self.fs = NOMINAL_FS.get(kind) or round((len(t) - 1) / max(t[-1] - t[0], 1e-9))
        self.t, self.data, self.clock = t, data, clock
        self.i, self.gen, self.pull_gen, self.closed = 0, 0, 0, False
        self.lock = threading.Lock()

    def seek(self, v):
        with self.lock:
            self.i = int(np.searchsorted(self.t, v, side="left"))
            self.gen += 1

    def pull(self):
        time.sleep(0.02)
        with self.lock:        # pull_gen says which seek these samples belong to
            j = int(np.searchsorted(self.t, self.clock.now(), side="right"))
            self.pull_gen = self.gen
            if j <= self.i:
                return [], []
            i, self.i = self.i, j
        return self.data[i:j].tolist(), self.t[i:j].tolist()


class Replay:
    """A recording loaded for playback: its streams, clock and events."""

    def __init__(self, rec):
        import pandas as pd
        self.rec, self.sources = rec, []
        for kind, path in rec["files"].items():
            df = pd.read_csv(path)
            t = df.iloc[:, 0].to_numpy(dtype=float)
            if len(t) < 2:
                continue
            self.sources.append((kind, path, df.columns[1:].tolist(), t, df.iloc[:, 1:].to_numpy(dtype=float)))
        t0 = float(min(src[3][0] for src in self.sources))
        t1 = float(max(src[3][-1] for src in self.sources))
        self.clock = ReplayClock(t0, t1)
        self.streams = [ReplayStream(kind, f"{rec['name']} ({os.path.basename(path)})", labels, t, data, self.clock)
                        for kind, path, labels, t, data in self.sources]
        self.events = []
        if rec["events"]:
            with open(rec["events"], newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    try:
                        self.events.append({"t": float(r["unix_time"]), "event": r["event"], "round": r.get("round", ""),
                                            "block": r.get("block", ""), "condition": r.get("condition", ""),
                                            "note": r.get("note", "")})
                    except (KeyError, ValueError):
                        pass

    def info(self):
        c = self.clock
        return {"id": self.rec["id"], "name": self.rec["name"], "folder": self.rec["folder"], "t0": c.t0, "t1": c.t1,
                "events": self.events}

    def state(self):
        c = self.clock
        return {"pos": c.now(), "speed": c.speed, "playing": c.playing}


# ------------------------------------------------------------------ hub
class Hub:
    """Collects samples from every stream and fans them out to the open pages."""

    def __init__(self):
        self.lock = threading.Lock()
        self.streams = {}            # id -> dict(meta, recent deque, pending lists, last arrival)
        self.clients = set()
        self.bands_hist = deque(maxlen=int(600 / BAND_SEC))
        self.pulse_hist = deque(maxlen=int(600 / BAND_SEC))
        self.replay = None           # a Replay when playing back a recording
        self.gen = 0                 # goes up at every seek; pages drop messages from before it
        self.next_band = None        # sample time of the next band-power step

    def now(self):
        """The current time: the playback position when replaying, the clock otherwise."""
        return self.replay.clock.now() if self.replay else time.time()

    def meta_msg(self):
        return {"type": "meta", "streams": self.metas(), "gen": self.gen,
                "replay": self.replay.info() if self.replay else None}

    def add(self, sid, src):
        meta = dict(id=sid, name=src.name, type=src.type, fs=src.fs, channels=src.labels,
                    unit=UNITS.get(src.type, ""))
        keep = int((src.fs or 256) * BACKLOG_SEC)
        with self.lock:
            self.streams[sid] = dict(meta=meta, src=src, recent=deque(maxlen=keep), pt=[], pv=[], last=0.0)
        self.broadcast(self.meta_msg())
        threading.Thread(target=self._read, args=(sid, src), daemon=True).start()
        print(f"Stream: {src.name} ({src.type}, {src.n} ch, {src.fs:g} Hz)", flush=True)

    def metas(self):
        with self.lock:
            return [s["meta"] for s in self.streams.values()]

    def _read(self, sid, src):
        s = self.streams[sid]
        while not getattr(src, "closed", False):
            data, ts = src.pull()
            if not ts:
                continue
            rows = [[round(float(v), 3) for v in r] for r in data]
            with self.lock:
                if getattr(src, "pull_gen", 0) != getattr(src, "gen", 0):     # pulled before a seek: stale
                    continue
                s["recent"].extend(zip(ts, rows))
                s["pt"].extend(ts)
                s["pv"].extend(rows)
                s["last"] = time.time()
                saver.write(s["meta"], ts, rows)

    def _payload(self, items):
        out = {}
        for sid, ts, rows in items:
            if ts:
                out[sid] = {"t": [round(t, 4) for t in ts], "v": [list(c) for c in zip(*rows)]}
        return out

    def push_loop(self):
        while True:
            time.sleep(PUSH_SEC)
            with self.lock:
                items = [(sid, s["pt"], s["pv"]) for sid, s in self.streams.items()]
                for s in self.streams.values():
                    s["pt"], s["pv"] = [], []
                status = {sid: (time.time() - s["last"] < STALE_SEC) for sid, s in self.streams.items()}
                saver.flush()
                rec = saver.status()
                gen = self.gen
            rp = self.replay
            self.broadcast({"type": "data", "now": self.now(), "s": self._payload(items), "ok": status, "rec": rec, "gen": gen,
                            "speed": (rp.clock.speed if rp.clock.playing else 0) if rp else 1,
                            "replay": rp.state() if rp else None})

    def band_loop(self):
        """Band powers, correlations and heart rate every BAND_SEC of *sample* time. Live, that is every 0.5 s;
        in a fast replay it catches up with several steps at once, so the history has the same detail."""
        while True:
            time.sleep(BAND_SEC / 2)
            with self.lock:
                snap = {s["meta"]["type"]: (s["meta"], list(s["recent"])) for s in self.streams.values()
                        if s["meta"]["type"] in ("EEG", "PPG") and s["recent"]}
                gen, nb = self.gen, self.next_band       # a seek changes both; this pass keeps its own copy
            drive = snap.get("EEG") or snap.get("PPG")
            if not drive:
                continue
            arrays = {k: (meta, np.array([t for t, _ in rows]), rows) for k, (meta, rows) in snap.items()}
            latest = drive[1][-1][0]
            if nb is None or nb > latest + 5:
                nb = latest
            nb = max(nb, latest - BACKLOG_SEC + CORR_WIN)       # too far behind (fast replay): skip to data on hand
            while nb <= latest and self.gen == gen:
                for make, kind, hist, write in ((self.bands, "EEG", self.bands_hist, saver.write_bands),
                                                (self.pulse, "PPG", self.pulse_hist, saver.write_pulse)):
                    if kind not in arrays:
                        continue
                    try:
                        msg = make(arrays[kind], nb)
                    except Exception as e:      # keep the loop alive; say what went wrong once in a while
                        msg = None
                        if time.time() - getattr(self, "_err_t", 0) > 30:
                            self._err_t = time.time()
                            print(f"{make.__name__}: {type(e).__name__}: {e}", flush=True)
                    if msg:
                        msg["gen"] = gen
                        with self.lock:
                            if self.gen != gen:
                                break
                            write(msg)
                            hist.append(msg)
                        self.broadcast(msg)
                nb += BAND_SEC
            with self.lock:
                if self.gen == gen:
                    self.next_band = nb

    @staticmethod
    def window(arr, t_end, secs):
        """The samples of a band_loop snapshot with t_end - secs < t <= t_end."""
        meta, ts, rows = arr
        i0, i1 = np.searchsorted(ts, [t_end - secs, t_end], side="right")
        return rows[i0:i1]

    def pulse(self, arr, t_end):
        """Heart rate from the PULSE_WIN s of PPG up to t_end: band-pass to the heartbeat range, pick the channel with
        the clearest rhythm (the ambient-light channel has none), find its beats, and take 60 / median beat-to-beat
        time. `ok` when the beats are regular and agree with the spectrum's peak."""
        meta = arr[0]
        fs, labels = meta["fs"] or 64, meta["channels"]
        rows = self.window(arr, t_end, PULSE_WIN)
        if len(rows) < fs * PULSE_WIN * 0.6:        # not enough data (start, or a dropout)
            return None
        t = np.array([r[0] for r in rows])
        a = fill_gaps(np.array([r[1] for r in rows], dtype=float))
        sos = band_sos(*PULSE_BAND, fs)
        best = None
        for c in range(a.shape[1]):
            if not np.isfinite(a[:, c]).all() or np.ptp(a[:, c]) < 1e-6:
                continue
            y = sosfiltfilt(sos, a[:, c] - a[:, c].mean())
            f, p = welch(y, fs=fs, nperseg=len(y))
            m = (f >= PULSE_BAND[0]) & (f <= PULSE_BAND[1])
            sharp = p[m].max() / p[m].sum()         # share of the heartbeat band in its strongest frequency
            if best is None or sharp > best[0]:
                best = (sharp, c, y, 60 * f[m][p[m].argmax()])
        out = {"type": "pulse", "t": round(float(t_end), 3), "bpm": None, "spec": None, "ch": None, "ok": False, "beats": []}
        if best is None:
            return out
        _, c, y, spec = best
        lo, hi = np.percentile(y, [5, 95])
        peaks, _ = find_peaks(y, distance=max(1, int(fs * 60 / 210)), prominence=0.3 * (hi - lo))
        beats = t[peaks]
        ibi = np.diff(beats)
        ibi = ibi[(ibi > 60 / 210) & (ibi < 60 / 42)]
        out.update(ch=labels[c], spec=round(float(spec), 1), beats=[round(float(b), 3) for b in beats])
        if len(ibi) >= 3:
            bpm = 60 / float(np.median(ibi))
            out["bpm"] = round(bpm, 1)
            out["ok"] = bool(ibi.std() / ibi.mean() < 0.2 and abs(bpm - spec) < 12)
        return out

    def bands(self, arr, t_end):
        """Band powers and contact over the BAND_WIN s of EEG up to t_end, correlations over CORR_WIN s."""
        meta = arr[0]
        fs, labels = meta["fs"] or 256, meta["channels"]
        n = int(fs * BAND_WIN)
        rows = self.window(arr, t_end, CORR_WIN)
        if len(rows) < fs * CORR_WIN * 0.8 or len(rows) < n:      # not enough data (start, or a dropout)
            return None
        whole = fill_gaps(np.array([r for _, r in rows], dtype=float)[:, :4])     # BlueMuse sometimes sends NaN
        a, rows = whole[-n:], rows[-n:]
        noise = sosfiltfilt(band_sos(1, 40, fs), a, axis=0).std(axis=0)
        # a sensor off the skin sits at the amplifier limit (about ±1000 µV): flat, so its SD looks like good contact
        railed = (np.abs(a) >= RAIL_UV).mean(axis=0) > 0.1
        f, p = welch(a - a.mean(axis=0), fs=fs, nperseg=min(n, int(fs)), axis=0)
        bp = []
        for _, lo, hi in BANDS:
            m = (f >= lo) & (f < hi)
            bp.append(10 * np.log10(TRAPZ(p[m], f[m], axis=0) + 1e-12))
        bp = np.array(bp)           # bands x channels, dB
        fine = []                   # Simpson's rule over the closed band [lo, hi], as in the chess-puzzle study
        for _, lo, hi in FINE_BANDS:
            m = (f >= lo) & (f <= hi)
            fine.append(10 * np.log10(simpson(p[m], x=f[m], axis=0) + 1e-12))
        fine = np.array(fine)
        rail_c = (np.abs(whole) >= RAIL_UV).mean(axis=0) > 0.1
        corr = {"pairs": [f"{labels[i]}-{labels[j]}" for i, j in PAIRS], "win": CORR_WIN,
                "broad": correlations(whole, 1, 40, fs, rail_c),
                "std": [correlations(whole, lo, hi, fs, rail_c) for _, lo, hi in BANDS],
                "fine": [correlations(whole, lo, hi, fs, rail_c) for _, lo, hi in FINE_BANDS]}
        return {"type": "bands", "t": round(float(t_end), 3), "bands": [b[0] for b in BANDS],
                "channels": labels[:4], "db": np.round(bp.T, 2).tolist(), "noise": np.round(noise, 1).tolist(),
                "railed": railed.tolist(),
                "fine": {"bands": [b[0] for b in FINE_BANDS], "db": np.round(fine.T, 2).tolist()}, "corr": corr}

    def snapshot(self, label=""):
        """Write the last BACKLOG_SEC seconds of every stream to disk."""
        with self.lock:
            parts = [(s["meta"], list(s["recent"])) for s in self.streams.values()]
            now = self.now()
            bands = [m for m in self.bands_hist if now - BACKLOG_SEC <= m["t"] <= now]
            pulses = [m for m in self.pulse_hist if now - BACKLOG_SEC <= m["t"] <= now]
        base = stem(label, f"last{BACKLOG_SEC}s")
        files = []
        for meta, recent in parts:
            if not recent:
                continue
            path = f"{base}_{safe(meta['type'])}.csv"
            with open(path, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["timestamps"] + meta["channels"])
                w.writerows([f"{t:.4f}"] + [f"{v:.3f}" for v in r] for t, r in recent)
            files.append(path)
        if bands:
            path = f"{base}_bands.csv"
            with open(path, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(band_header(bands[0]))
                w.writerows(band_row(m) for m in bands)
            files.append(path)
        if pulses:
            path = f"{base}_heart.csv"
            with open(path, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(HEART_HEADER)
                w.writerows(heart_row(m) for m in pulses)
            files.append(path)
        return {"dir": OUTDIR, "files": [os.path.basename(f) for f in files]}

    def open_replay(self, rec):
        rp = Replay(rec)
        with self.lock:
            for s in self.streams.values():
                s["src"].closed = True
            self.streams = {}
            self.bands_hist.clear()
            self.pulse_hist.clear()
            self.gen += 1
            self.next_band = None
            self.replay = rp
        for src in rp.streams:
            self.add(f"r{self.gen}_{src.type[:3]}", src)
        self.seek(rp.clock.t0)
        span = rp.clock.t1 - rp.clock.t0
        print(f"Replaying {rec['id']}: {span / 60:.1f} min, {', '.join(s.type for s in rp.streams)}, "
              f"{len(rp.events)} events", flush=True)

    def seek(self, v):
        """Jump to playback time v: the plots get the BACKLOG_SEC before it straight away, then play on from v."""
        rp = self.replay
        with self.lock:
            rp.clock.set(v=v)
            v = rp.clock.now()
            for s in self.streams.values():
                s["recent"].clear()
                s["pt"], s["pv"] = [], []
                s["src"].seek(v - BACKLOG_SEC)
            self.bands_hist.clear()
            self.pulse_hist.clear()
            self.gen += 1
            self.next_band = max(v - BACKLOG_SEC, rp.clock.t0) + CORR_WIN
            gen = self.gen
        self.broadcast({"type": "reset", "gen": gen})

    def control(self, d):
        """POST /api/replay: {open: id} | {seek: unix time} | {speed: x} | {play: true/false}."""
        if "open" in d:
            rec = next((r for r in find_recordings() if r["id"] == d["open"]), None)
            if not rec:
                raise ValueError(f"no recording {d['open']}")
            self.open_replay(rec)
        elif not self.replay:
            raise ValueError("not replaying")
        elif "seek" in d:
            self.seek(float(d["seek"]))
        else:
            self.replay.clock.set(speed=d.get("speed"), playing=d.get("play"))
        return {"replay": self.replay.info(), "state": self.replay.state()}

    def subscribe(self):
        q = queue.Queue(maxsize=500)
        with self.lock:
            backlog = self._payload([(sid, [t for t, _ in s["recent"]], [r for _, r in s["recent"]])
                                     for sid, s in self.streams.items()])
            self.clients.add(q)
        q.put(self.meta_msg())
        q.put({"type": "data", "now": self.now(), "s": backlog, "ok": {}, "gen": self.gen})
        q.put({"type": "bands_backlog", "items": list(self.bands_hist)})
        q.put({"type": "pulse_backlog", "items": list(self.pulse_hist)})
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.clients.discard(q)

    def broadcast(self, msg):
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(msg)
            except queue.Full:      # a page that stopped reading: drop it, it reconnects by itself
                self.unsubscribe(q)


def discover_lsl(hub):
    """Look for LSL streams every few seconds and open any new one."""
    from pylsl import resolve_streams
    seen = set()
    first = True
    while True:
        try:
            infos = resolve_streams(wait_time=2)
        except Exception:
            infos = []
        for info in infos:
            key = (info.source_id() or info.name(), info.type())
            if key in seen or info.channel_format() == 3:      # skip string marker streams
                continue
            seen.add(key)
            try:
                hub.add(f"s{len(seen)}", LslStream(info))
            except Exception as e:
                print(f"Could not open {info.name()} ({info.type()}): {e}", flush=True)
        if first and not seen:
            print("No LSL stream yet. In BlueMuse click Start Streaming; this keeps looking.", flush=True)
        first = False
        time.sleep(3)


# ------------------------------------------------------------------ web server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/events":
            return self.events()
        if path == "/api/recordings":
            recs = [{k: r[k] for k in ("id", "name", "folder", "t0", "t1", "kinds")} | {"events": bool(r["events"])}
                    for r in find_recordings()]
            return self.reply(200, {"recordings": recs, "current": hub.replay.rec["id"] if hub.replay else None})
        if path in ("/", "/live.html"):
            with open(PAGE, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if path == "/api/record":
                with hub.lock:
                    out = saver.start(d.get("label", "")) if d.get("on") else saver.stop()
            elif path == "/api/snapshot":
                out = hub.snapshot(d.get("label", ""))
            elif path == "/api/replay":
                out = hub.control(d)
            else:
                return self.reply(404, {"error": "unknown endpoint"})
            self.reply(200, out)
        except Exception as e:      # tell the page rather than failing silently
            self.reply(500, {"error": f"{type(e).__name__}: {e}"})

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = hub.subscribe()
        try:
            while True:
                try:
                    msg = q.get(timeout=5)
                    self.wfile.write(b"data: " + json.dumps(clean(msg), separators=(",", ":")).encode() + b"\n\n")
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            hub.unsubscribe(q)


def main():
    global hub
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, help="default 8766 live, 8767 replay (so both can run at once)")
    ap.add_argument("--fake", action="store_true", help="synthetic streams instead of the Muse")
    ap.add_argument("--replay", nargs="?", const="", metavar="FILE",
                    help="play back a recording (any of its files, or its stem); alone: the newest one")
    ap.add_argument("--no-browser", action="store_true", help="don't open the page")
    a = ap.parse_args()
    a.port = a.port or (8767 if a.replay is not None else 8766)
    hub = Hub()
    if a.replay is not None:
        recs = find_recordings()
        if not recs:
            print(f"No recordings found in {', '.join(rec_dirs())}", flush=True)
            return 1
        rec = recs[0]
        if a.replay:
            want = os.path.abspath(a.replay).lower()
            match = [r for r in recs if want.startswith(os.path.join(ROOT, r["id"]).lower())]
            if not match:
                print(f"{a.replay} is not a recording this viewer knows. Recordings are *_eeg.csv files in: "
                      f"{', '.join(rec_dirs())}", flush=True)
                return 1
            rec = max(match, key=lambda r: len(r["id"]))
        hub.open_replay(rec)
    elif a.fake:
        for i, kind in enumerate(["EEG", "PPG", "Accelerometer", "Gyroscope"]):
            hub.add(f"s{i + 1}", FakeStream(kind))
    else:
        threading.Thread(target=discover_lsl, args=(hub,), daemon=True).start()
    threading.Thread(target=hub.push_loop, daemon=True).start()
    threading.Thread(target=hub.band_loop, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    # on Windows, address reuse lets a second copy bind the same port silently; fail loudly instead
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"Port {a.port} is in use: is the live view already running? Open http://localhost:{a.port}/ "
              f"or stop the other copy (or use --port).", flush=True)
        return 1
    url = f"http://localhost:{a.port}/"
    print(f"{'Replay' if a.replay is not None else 'Live view'}: {url}  (Chrome or Edge)\n"
          + ("Using SYNTHETIC streams (--fake).\n" if a.fake else "")
          + "Ctrl+C stops it.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with hub.lock:
            saver.stop()


hub = None
saver = Saver()
if __name__ == "__main__":
    sys.exit(main())
