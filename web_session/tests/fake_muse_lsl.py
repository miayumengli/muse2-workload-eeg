#!/usr/bin/env python3
"""A stand-in for BlueMuse: publishes a Muse-like LSL stream (type EEG, 5 channels, 256 Hz, LSL clock),
so recorder.py can be tested over its real LSL path without a headset.

    python tests/fake_muse_lsl.py               # stream until Ctrl+C
    python tests/fake_muse_lsl.py --gap 60 3    # also go silent for 3 s, 60 s after starting
"""
import argparse
import math
import random
import time

from pylsl import StreamInfo, StreamOutlet, local_clock

FS = 256
ap = argparse.ArgumentParser()
ap.add_argument("--gap", nargs=2, type=float, metavar=("AT_S", "LEN_S"), help="stop sending for LEN_S seconds at AT_S")
a = ap.parse_args()

info = StreamInfo("Muse-FAKE", "EEG", 5, FS, "float32", "fake-muse-0001")
ch = info.desc().append_child("channels")
for name in ["TP9", "AF7", "AF8", "TP10", "Right AUX"]:
    ch.append_child("channel").append_child_value("label", name)
out = StreamOutlet(info, chunk_size=12)
print("Streaming fake Muse EEG over LSL. Ctrl+C stops.", flush=True)
t0 = local_clock()
n = 0
try:
    while True:
        now = local_clock()
        due = int((now - t0) * FS)
        if a.gap and a.gap[0] <= now - t0 < a.gap[0] + a.gap[1]:
            n = due                     # silent: skip these samples
        while n < due:
            t = t0 + n / FS
            alpha = 12 * math.sin(2 * math.pi * 10 * t)
            out.push_sample([alpha + random.gauss(0, 6) for _ in range(4)] + [random.gauss(0, 2)], t)
            n += 1
        time.sleep(0.02)
except KeyboardInterrupt:
    pass
