#!/usr/bin/env python3
"""
Web session recorder - the Python half of the browser-based session runner.

Reads the Muse EEG stream (BlueMuse / muselsl over LSL), writes it to disk, and serves the session page
(web/session.html) on http://localhost:8765. The page runs the whole session - game, spoken cues,
countdown, signal checks, check-ins - and sends every event here, where it is stamped on the same
clock as the EEG and written to recordings/<session>_{eeg,events,checkins,trials,game}.csv.

    python recorder.py            # real headset: start BlueMuse streaming first
    python recorder.py --fake     # no headset: synthetic EEG, for trying the page out

The EEG keeps recording to disk even if the browser page is closed; stop with Ctrl+C or the page's
end-of-session step. Every file is flushed continuously, so nothing is lost on a crash.
"""
import argparse
import csv
import json
import math
import mimetypes
import os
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
from scipy.signal import butter, sosfiltfilt

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
OUTDIR = os.path.join(HERE, "recordings")
FS = 256
CH = ["TP9", "AF7", "AF8", "TP10", "Right AUX"]
DROPOUT_SEC = 2.0        # no samples for this long = EEG lost
CONTACT_OK = 30          # noise level (uV) counted as good contact
BERGER_DB = 1.0          # eyes-closed alpha must exceed eyes-open by this much (dB)
RATINGS = ["focus", "frustration", "effort", "fatigue"]
SOS = butter(4, [1, 40], btype="band", fs=FS, output="sos")


# ------------------------------------------------------------------ EEG sources
class LslSource:
    """The Muse LSL stream; reconnects by itself if BlueMuse is restarted."""
    name = "lsl"

    def __init__(self):
        from pylsl import StreamInlet, local_clock, resolve_byprop
        self._resolve, self._Inlet, self._clock = resolve_byprop, StreamInlet, local_clock
        self.inlet, self.tc, self.tc_next, self.n = None, 0.0, 0.0, 0

    def connected(self):
        return self.inlet is not None

    def connect(self):
        streams = self._resolve("type", "EEG", timeout=3)
        if not streams:
            return False
        self.inlet = self._Inlet(streams[0], max_chunklen=12)
        self.n = self.inlet.info().channel_count()
        self.offset = time.time() - self._clock()
        return True

    def pull(self):
        """Samples since the last call: (rows, unix timestamps)."""
        if time.monotonic() > self.tc_next:
            try:
                self.tc = self.inlet.time_correction(timeout=1)
            except Exception:
                pass
            self.tc_next = time.monotonic() + 10
        try:
            data, ts = self.inlet.pull_chunk(timeout=0.5, max_samples=256)
        except Exception:
            data, ts = [], []
        # muselsl already stamps samples in Unix time; only convert if they're LSL clock (as the runner does)
        return data, [t if t > 1e9 else t + self.tc + self.offset for t in ts]


class FakeSource:
    """Synthetic 4-channel EEG (10 Hz alpha plus noise) for trying the page without a headset.
    POST /api/fake {"drop": seconds} stops the samples for that long, to test the dropout handling."""
    name = "fake"

    def __init__(self):
        self.n, self.t_next, self.mute_until, self.bad_until = 5, None, 0.0, 0.0

    def connected(self):
        return True

    def connect(self):
        return True

    def pull(self):
        time.sleep(0.05)
        now = time.time()
        if self.t_next is None:
            self.t_next = now
        if now < self.mute_until:
            self.t_next = now
            return [], []
        k = int((now - self.t_next) * FS)
        rows, ts = [], []
        for i in range(k):
            t = self.t_next + i / FS
            a = 12 * math.sin(2 * math.pi * 10 * t)
            amp = 60 if t < self.bad_until else 6
            rows.append([a + random.gauss(0, amp) for _ in range(4)] + [random.gauss(0, 2)])
            ts.append(t)
        self.t_next += k / FS
        return rows, ts


# ------------------------------------------------------------------ recorder
class Recorder:
    def __init__(self, source):
        self.src = source
        self.lock = threading.Lock()
        self.buf = deque(maxlen=FS * 4)
        self.last = time.monotonic()
        self.total = 0               # samples written to the session file
        self.seen = 0                # samples received since the recorder started
        self.dropouts = 0
        self.dropped = False
        self.f = self.w = None
        threading.Thread(target=self._run, daemon=True).start()

    def open(self, path):
        with self.lock:
            self.f = open(path, "w", newline="")
            self.w = csv.writer(self.f)
            self.w.writerow(["timestamps"] + CH[:self.src.n])
            self.f.flush()
            self.total, self.dropouts = 0, 0

    def close(self):
        with self.lock:
            if self.f:
                self.f.close()
            self.f = self.w = None

    def _run(self):
        while True:
            if not self.src.connected():
                if not self.src.connect():
                    time.sleep(2)
                    continue
                print(f"EEG stream found ({self.src.n} channels).", flush=True)
            data, ts = self.src.pull()
            if ts:
                with self.lock:
                    for row, t in zip(data, ts):
                        if self.w:
                            self.w.writerow([f"{t:.4f}"] + [f"{v:.3f}" for v in row])
                        self.buf.append(row[:4])
                    if self.w:
                        self.f.flush()
                        self.total += len(ts)
                    self.seen += len(ts)
                self.last = time.monotonic()
                if self.dropped:
                    self.dropped = False
                    session.ev("eeg_recovered")
            elif time.monotonic() - self.last > DROPOUT_SEC and not self.dropped and self.seen:
                self.dropped = True
                self.dropouts += 1
                with self.lock:
                    self.buf.clear()     # a re-check only ever judges post-reconnect EEG
                session.ev("eeg_dropout")

    def healthy(self):
        return self.seen > 0 and not self.dropped and time.monotonic() - self.last < DROPOUT_SEC

    def noise(self):
        with self.lock:
            a = np.array(self.buf, dtype=float)
        if len(a) < FS * 3:
            return None
        return sosfiltfilt(SOS, a, axis=0)[-FS * 2:].std(axis=0)


# ------------------------------------------------------------------ session files
class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.sid = None
        self.files = {}

    def start(self, sid, overwrite=False):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid or ""):
            return 400, "Use only letters, digits, _ and - in the session ID (e.g. P02_S01)."
        if self.sid:
            return 409, f"Session {self.sid} is still open."
        os.makedirs(OUTDIR, exist_ok=True)
        base = os.path.join(OUTDIR, sid)
        if not overwrite and any(os.path.exists(f"{base}_{k}.csv") for k in ("eeg", "events", "checkins")):
            return 409, f"Files for {sid} already exist. Choose a new ID (e.g. {sid}b) or tick overwrite."
        if not rec.healthy():
            return 503, "No EEG data. Start streaming in BlueMuse, wait until the page shows the stream, and try again."
        heads = {"events": ["unix_time", "iso_time", "event", "round", "block", "condition", "note"],
                 "checkins": ["unix_time", "round", *RATINGS, "hardest_condition", "comment"],
                 "trials": ["unix_time", "client_unix_time", "phase", "trial", "condition", "mode", "train_color",
                            "train_kind", "signal", "correct_track", "response", "rt_s", "outcome", "warmup"]}
        with self.lock:
            for k, h in heads.items():
                f = open(f"{base}_{k}.csv", "w", newline="")
                w = csv.writer(f)
                w.writerow(h)
                f.flush()
                self.files[k] = (f, w)
            self.sid, self.base, self.t0 = sid, base, time.time()
        rec.open(f"{base}_eeg.csv")
        print(f"Session {sid}: recording to {base}_*.csv", flush=True)
        return 200, ""

    def row(self, kind, values):
        with self.lock:
            if kind in self.files:
                f, w = self.files[kind]
                w.writerow(values)
                f.flush()

    def ev(self, event, rnd="", blk="", cond="", note=""):
        t = time.time()
        self.row("events", [f"{t:.3f}", datetime.fromtimestamp(t).isoformat(timespec="milliseconds"),
                            event, rnd, blk, cond, note])
        return t

    def save_game(self, text):
        if not self.sid:
            return
        path = f"{self.base}_game.csv"
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + "\n")
        os.replace(tmp, path)       # a crash mid-write never leaves half a file

    def stop(self):
        if not self.sid:
            return {}
        rec.close()
        with self.lock:
            for f, _ in self.files.values():
                f.close()
            self.files = {}
        out = dict(sid=self.sid, eeg_min=round(rec.total / FS / 60, 1), session_min=round((time.time() - self.t0) / 60, 1),
                   dropouts=rec.dropouts, folder=OUTDIR)
        print(f"Session {self.sid} closed: {out['eeg_min']} min of EEG over {out['session_min']} min, "
              f"{rec.dropouts} dropout(s).", flush=True)
        self.sid = None
        return out


# ------------------------------------------------------------------ checks (as in eeg_session_runner.py)
def read_eeg(t0, t1):
    import pandas as pd
    df = pd.read_csv(f"{session.base}_eeg.csv")
    return df[(df.timestamps >= t0) & (df.timestamps <= t1)]


def block_qc(t0, t1):
    """This block's EEG read back from disk: coverage, longest gap, per-channel noise and bad epochs."""
    d = read_eeg(t0, t1)
    dur = t1 - t0
    got = len(d) / FS
    out = dict(seconds=round(got), of=round(dur), pct=round(100 * got / max(dur, 1)), channels=[])
    if len(d) < FS * 10:
        out.update(ok=False, note="Almost no EEG for this block.")
        return out
    gaps = np.diff(d.timestamps.values)
    out["longest_gap"] = round(float(gaps.max()), 2)
    ok = got / dur > 0.95 and gaps.max() < 1.0
    for ch in CH[:4]:
        y = sosfiltfilt(SOS, d[ch].values.astype(float))
        n = len(y) // (2 * FS)
        ep = y[: n * 2 * FS].reshape(n, 2 * FS)
        noise = float(np.median(ep.std(axis=1)))
        rej = float(100 * (np.abs(ep).max(axis=1) > 100).mean())
        good = noise < CONTACT_OK and rej < 20
        ok &= good
        out["channels"].append(dict(ch=ch, noise=round(noise, 1), bad_pct=round(rej), ok=bool(good)))
    out["ok"] = bool(ok)
    return out


def alpha_db(d, chans):
    from scipy.signal import welch
    y = sosfiltfilt(SOS, d[chans].values.astype(float), axis=0)
    n = len(y) // (2 * FS)
    ep = y[: n * 2 * FS].reshape(n, 2 * FS, len(chans))
    ep = ep[np.abs(ep).max(axis=(1, 2)) <= 100]
    if not len(ep):
        return float("nan")
    f, p = welch(ep, fs=FS, nperseg=FS, axis=1)
    a = p[:, (f >= 8) & (f < 13), :].mean(axis=1).mean(axis=1)
    return float(np.median(10 * np.log10(a)))


def berger_check(open_win, closed_win):
    """Eyes-closed alpha should beat eyes-open alpha at the ears: PASS, FAIL or NO DATA."""
    seg = [read_eeg(a, b) for a, b in (open_win, closed_win)]
    if min(len(s) for s in seg) < FS * 10:
        return dict(verdict="NO DATA", rows=[])
    rows, verdict = [], "NO DATA"
    for name, chans in (("ears TP9/TP10", ["TP9", "TP10"]), ("forehead AF7/AF8", ["AF7", "AF8"])):
        o, c = (alpha_db(s, chans) for s in seg)
        rows.append(dict(name=name, open=round(o, 1), closed=round(c, 1), diff=round(c - o, 1)))
        if chans[0] == "TP9" and np.isfinite(c - o):
            verdict = "PASS" if c - o >= BERGER_DB else "FAIL"
    return dict(verdict=verdict, rows=rows)


# ------------------------------------------------------------------ web server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/status":
            nz = rec.noise() if rec.healthy() else None
            return self.send(200, dict(
                now=time.time(), source=rec.src.name, stream=rec.seen > 0, healthy=rec.healthy(),
                noise=None if nz is None else [round(float(v), 1) for v in nz], contact_ok=CONTACT_OK,
                dropouts=rec.dropouts, eeg_s=round(rec.total / FS, 1), session=session.sid))
        if path == "/":
            path = "/session.html"
        f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
        if not f.startswith(WEB + os.sep) or not os.path.isfile(f):
            return self.send(404, {"error": "not found"})
        with open(f, "rb") as fh:
            self.send(200, fh.read(), (mimetypes.guess_type(f)[0] or "application/octet-stream") + "; charset=utf-8")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad JSON"})
        try:
            if path == "/api/start":
                code, msg = session.start(d.get("sid", ""), bool(d.get("overwrite")))
                return self.send(code, {"error": msg} if msg else {"ok": True})
            if path == "/api/event":
                t = session.ev(d.get("event", ""), d.get("round", ""), d.get("block", ""), d.get("condition", ""),
                               d.get("note", ""))
                return self.send(200, {"t": t})
            if path == "/api/checkin":
                session.row("checkins", [f"{time.time():.3f}", d["round"], *[d[r] for r in RATINGS], d["hardest"],
                                         d.get("comment", "")])
                return self.send(200, {"ok": True})
            if path == "/api/trial":
                session.row("trials", [f"{time.time():.3f}", f"{d.get('client_t', 0):.3f}", d.get("phase", "")]
                            + [d.get(k, "") for k in ("trial", "condition", "mode", "color", "kind", "signal",
                                                      "correct", "resp", "rt", "outcome", "warm")])
                return self.send(200, {"ok": True})
            if path == "/api/game":
                session.save_game(d.get("csv", ""))
                return self.send(200, {"ok": True})
            if path == "/api/qc":
                return self.send(200, block_qc(d["t0"], d["t1"]))
            if path == "/api/berger":
                return self.send(200, berger_check(d["open"], d["closed"]))
            if path == "/api/stop":
                return self.send(200, session.stop())
            if path == "/api/fake" and isinstance(rec.src, FakeSource):
                now = time.time()
                rec.src.mute_until = now + float(d.get("drop", 0))
                rec.src.bad_until = now + float(d.get("bad", 0))
                return self.send(200, {"ok": True})
        except Exception as e:      # report it to the page rather than killing the request thread silently
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        self.send(404, {"error": "unknown endpoint"})


def main():
    global rec, session
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--fake", action="store_true", help="synthetic EEG instead of the Muse stream")
    ap.add_argument("--no-browser", action="store_true", help="don't open the session page")
    a = ap.parse_args()
    session = Session()
    rec = Recorder(FakeSource() if a.fake else LslSource())
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}/"
    print(f"Session page: {url}  (Chrome or Edge)\n"
          + ("Using SYNTHETIC EEG (--fake).\n" if a.fake else "Waiting for the Muse stream (BlueMuse -> Start Streaming)...\n")
          + "Ctrl+C stops the recorder.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if session.sid:
            session.ev("session_aborted", note="recorder stopped")
            session.stop()


rec = session = None
if __name__ == "__main__":
    sys.exit(main())
