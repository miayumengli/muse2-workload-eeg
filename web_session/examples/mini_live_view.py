#!/usr/bin/env python3
"""
The smallest useful live EEG viewer: step 1 of web_session/LIVE_VIEW_GUIDE.md.

Reads the Muse EEG stream over LSL, keeps the last 10 s in memory, and streams new samples to a page
at http://localhost:8770 that scrolls the four head channels. No band powers, no saving, no PPG: see
live_view.py for those.

    python mini_live_view.py           # BlueMuse streaming first
    python mini_live_view.py --fake    # synthetic 10 Hz alpha, no headset needed
"""
import json
import math
import random
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FS = 256
PORT = 8770
buf = deque(maxlen=FS * 10)      # (unix time, [TP9, AF7, AF8, TP10]) for the last 10 s
lock = threading.Lock()


# ---------------------------------------------------------------- step 1: get samples
def read_fake():
    t_next = time.time()
    while True:
        time.sleep(0.02)
        rows = []
        while t_next < time.time():
            rows.append((t_next, [10 * math.sin(2 * math.pi * 10 * t_next) + random.gauss(0, 5) for _ in range(4)]))
            t_next += 1 / FS
        with lock:
            buf.extend(rows)


def read_lsl():
    from pylsl import StreamInlet, local_clock, resolve_byprop
    print("Looking for an EEG stream...", flush=True)
    streams = resolve_byprop("type", "EEG", timeout=10)
    if not streams:
        print("No EEG stream found: in BlueMuse, click Start Streaming, then run this again.", flush=True)
        return
    inlet = StreamInlet(streams[0])
    offset = time.time() - local_clock()        # LSL clock -> unix time
    print(f"Reading {streams[0].name()}", flush=True)
    while True:
        data, ts = inlet.pull_chunk(timeout=0.2)
        rows = [(t if t > 1e9 else t + offset, d[:4]) for d, t in zip(data, ts)]
        with lock:
            buf.extend(rows)


# ---------------------------------------------------------------- step 3: the page
PAGE = """<!doctype html><meta charset="utf-8"><title>Mini EEG view</title>
<style>body{margin:0;font:14px system-ui;background:#fff;color:#222} canvas{display:block;width:100%;height:480px}</style>
<p id="st" style="margin:8px 12px">connecting...</p><canvas id="cv"></canvas>
<script>
const WIN = 5, NAMES = ["TP9", "AF7", "AF8", "TP10"], COL = ["#2f6fdb", "#d1495b", "#2a9d8f", "#8a5cd1"];
const T = [], V = [];                         // sample times and values in view
new EventSource("/events").onmessage = e => {
  const m = JSON.parse(e.data);
  for (let i = 0; i < m.t.length; i++) { T.push(m.t[i]); V.push(m.v[i]); }
  while (T.length && T[0] < T[T.length - 1] - WIN) { T.shift(); V.shift(); }     // keep WIN seconds
  document.getElementById("st").textContent =
    `${T.length} samples in view - newest is ${(Date.now() / 1000 - T[T.length - 1]).toFixed(2)} s old`;
};
function draw() {
  const cv = document.getElementById("cv"), dpr = devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;    // sharp on high-DPI screens; also clears the canvas
  const g = cv.getContext("2d"); g.scale(dpr, dpr);
  if (T.length > 1) {
    const t1 = T[T.length - 1], t0 = t1 - WIN, lane = h / 4;
    for (let c = 0; c < 4; c++) {
      let mean = 0; for (const v of V) mean += v[c]; mean /= V.length;   // centre each trace in its lane
      const mid = lane * c + lane / 2, scale = (lane / 2) / 100;          // +-100 uV fills the lane
      g.strokeStyle = COL[c]; g.beginPath();
      for (let i = 0; i < T.length; i++) {
        const x = (T[i] - t0) / WIN * w, y = mid - (V[i][c] - mean) * scale;    // x from the sample's time
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke(); g.fillStyle = "#222"; g.fillText(NAMES[c], 6, lane * c + 14);
    }
  }
  requestAnimationFrame(draw);                // redraw every screen refresh
}
draw();
</script>"""


# ---------------------------------------------------------------- step 2: the server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/events":                  # Server-Sent Events: one long response, a message per chunk
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = 0.0                               # newest sample this page already has
            try:
                while True:
                    with lock:
                        rows = [r for r in buf if r[0] > last]
                    if rows:
                        last = rows[-1][0]
                        msg = {"t": [round(r[0], 4) for r in rows], "v": [[round(x, 2) for x in r[1]] for r in rows]}
                        self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
                        self.wfile.flush()
                    time.sleep(0.04)                 # ~25 updates a second
            except OSError:                          # the page was closed
                return
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    fake = "--fake" in sys.argv
    threading.Thread(target=read_fake if fake else read_lsl, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Open http://localhost:{PORT}/  (Ctrl+C stops)", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://localhost:{PORT}/")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
