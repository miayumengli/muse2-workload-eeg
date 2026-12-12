#!/usr/bin/env python3
"""
Summary of single-mode web sessions (one block of one mode, 2.5-20 min), which eeg_analysis.py can't
analyse because it compares conditions.

Usage (from the MUSE2EEG folder, with the analysis Python):
    python web_session/single_summary.py --session P02_S03
    python web_session/single_summary.py --session P02_S03 P02_S04 P02_S05     # one row per session

For each session:
    - EEG during the block, minute by minute: clean epochs, temporal theta/alpha (TP9+TP10), frontal theta/alpha (AF7+AF8),
      ear alpha power; the eyes-open baseline as reference
    - behaviour minute by minute: accuracy, misses, median RT (cargo and passenger trains apart)
    - time-on-task trend: slope of temporal theta/alpha per 10 min (descriptive: neighbouring minutes are not independent)
    - the check-in ratings
Writes to out-dir: single_<session>.csv (per minute), single_<session>.png, and with several sessions
single_sessions.csv (one row each). Uses eeg_analysis.py's loading, filtering and epoching unchanged.
"""
import argparse, io, os, sys
import numpy as np, pandas as pd
from scipy import stats

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import eeg_analysis as EA                       # noqa: E402  (preprocess, epoch, bandpower, settings)
import matplotlib.pyplot as plt                 # noqa: E402  (eeg_analysis has set the Agg backend)

HERE = os.path.dirname(os.path.abspath(__file__))


def segments(events):
    """Clean segments of each kind: <kind>_start followed by <kind>_end with no <kind>_aborted between."""
    out, cur = [], {}
    for _, r in events.iterrows():
        kind, _, what = str(r.event).rpartition("_")
        if what == "start":
            cur[kind] = r
        elif what == "aborted":
            cur.pop(kind, None)
        elif what == "end" and kind in cur:
            s = cur.pop(kind)
            out.append(dict(kind=kind, cond=s.condition if kind == "block" else kind, t0=s.unix_time, t1=r.unix_time))
    return pd.DataFrame(out)


def ratios(G, f):
    """θ/α and ear alpha from the clean epochs in G (PSDs averaged first, as in eeg_analysis)."""
    G = G[~G.bad]
    if not len(G):
        return dict(temporal_ta=np.nan, frontal_ta=np.nan, ear_alpha_db=np.nan)
    bp = {}
    for ch in EA.CH:
        P = np.mean(np.stack(G["P" + ch].values), 0)
        for b in ("th", "al"):
            bp[b, ch] = EA.bandpower(P, f, *EA.BANDS[b])
    return dict(temporal_ta=(bp["th", "TP9"] + bp["th", "TP10"]) / (bp["al", "TP9"] + bp["al", "TP10"]),
                frontal_ta=(bp["th", "AF7"] + bp["th", "AF8"]) / (bp["al", "AF7"] + bp["al", "AF8"]),
                ear_alpha_db=10 * np.log10((bp["al", "TP9"] + bp["al", "TP10"]) / 2))


def behaviour(path, t0, t1):
    """Responded trains (not autopilot, not warm-up) whose onset falls in [t0, t1]."""
    if not os.path.exists(path):
        return pd.DataFrame()
    sections = open(path).read().split("\n\n")
    if len(sections) < 2:
        return pd.DataFrame()
    T = pd.read_csv(io.StringIO(sections[1].strip()))
    T["u"] = pd.to_datetime(T.onset_iso).map(lambda x: x.timestamp())
    T = T[(T.u >= t0) & (T.u <= t1) & T.outcome.isin(["correct", "wrong", "miss"]) & (T.warmup == 0)].copy()
    T["rt_s"] = pd.to_numeric(T.rt_s, errors="coerce")
    return T


def beh_stats(T):
    if not len(T):
        return dict(trains=0, acc=np.nan, miss=np.nan, rt=np.nan)
    return dict(trains=len(T), acc=(T.outcome == "correct").mean(), miss=(T.outcome == "miss").mean(),
                rt=T.loc[T.outcome == "correct", "rt_s"].median())


def summarise(sid, data_dir, out_dir, chunk):
    p = lambda k: os.path.join(data_dir, f"{sid}_{k}.csv")
    ev = pd.read_csv(p("events"))
    design = ev[ev.event == "design"].note
    design = str(design.iloc[0]) if len(design) else ""
    tester = ev[ev.event == "tester"].note
    tester = str(tester.iloc[0]) if len(tester) else "?"         # sessions from before the tester option
    S = segments(ev)
    B = S[S.kind == "block"]
    if not len(B):
        raise SystemExit(f"{sid}: no completed block")
    if B.cond.nunique() > 1:
        print(f"note: {sid} has {B.cond.nunique()} conditions ({design}); eeg_analysis.py is the script for it. "
              "Summarising every block anyway.")
    t, X, raw = EA.preprocess(p("eeg"))
    E, f = EA.epoch(t, X, raw, S.assign(round=0, block=range(len(S))))     # E.bi = row of S
    E["kind"] = S.kind.values[E.bi.values]

    # reference: eyes-open baseline (and eyes closed, if recorded)
    ref = {k: ratios(E[E.kind == k], f) for k in ("baseline", "eyesclosed") if (E.kind == k).any()}

    # minute by minute through the block(s)
    rows = []
    for nb, bi in enumerate(np.flatnonzero(S.kind.values == "block"), 1):
        seg = S.iloc[bi]
        G = E[E.bi == bi]
        T = behaviour(p("game"), seg.t0, seg.t1)
        n = int(np.ceil((seg.t1 - seg.t0 - 1) / chunk))           # 1 s tolerance on block length
        for k in range(n):
            a, b = k * chunk, min((k + 1) * chunk, seg.t1 - seg.t0)
            g = G[(G.t >= a) & (G.t < b)]
            Tk = T[(T.u >= seg.t0 + a) & (T.u < seg.t0 + b)] if len(T) else T
            r = dict(session=sid, tester=tester, cond=seg.cond, block=nb, minute=round(a / 60, 2), epochs=len(g), clean=(~g.bad).mean() if len(g) else np.nan)
            r.update(ratios(g, f))
            r.update(beh_stats(Tk))
            if len(Tk) and "train_kind" in Tk:
                for kind in ("cargo", "passenger"):
                    tk = Tk[Tk.train_kind == kind]
                    r[f"acc_{kind}"] = (tk.outcome == "correct").mean() if len(tk) else np.nan
            rows.append(r)
    M = pd.DataFrame(rows)

    # whole block, and the trend over time (minutes with < 30 % clean epochs left out)
    blk = E[E.kind == "block"]
    whole = ratios(blk, f)
    whole.update(beh_stats(pd.concat([behaviour(p("game"), s.t0, s.t1) for _, s in B.iterrows()])))
    ok = M[(M.clean >= EA.MIN_CLEAN_FRAC) & M.temporal_ta.notna()]
    slope = sp = np.nan
    if len(B) == 1 and len(ok) >= 3:            # minutes of different blocks are not one time course
        lr = stats.linregress(ok.minute, ok.temporal_ta)
        slope, sp = lr.slope * 10, lr.pvalue
    ci = pd.read_csv(p("checkins")) if os.path.exists(p("checkins")) else pd.DataFrame()

    # ---- print
    print(f"\n== {sid} ({tester}): {design}")
    print(f"   {len(B)} clean block(s), {(ev.event == 'block_aborted').sum()} aborted; "
          f"{(~blk.bad).mean() * 100:.0f}% clean epochs in the block")
    for k, v in ref.items():
        print(f"   {k:10s} temporal theta/alpha {v['temporal_ta']:.2f}   frontal theta/alpha {v['frontal_ta']:.2f}   ear alpha {v['ear_alpha_db']:.1f} dB")
    base = ref.get("baseline", {}).get("temporal_ta", np.nan)
    print(f"   block      temporal theta/alpha {whole['temporal_ta']:.2f}   frontal theta/alpha {whole['frontal_ta']:.2f}   "
          f"ear alpha {whole['ear_alpha_db']:.1f} dB   (temporal / baseline = {whole['temporal_ta'] / base:.2f})")
    if whole["trains"]:
        print(f"   behaviour  {whole['trains']} trains, accuracy {whole['acc'] * 100:.0f}%, misses {whole['miss'] * 100:.0f}%, "
              f"median RT {whole['rt']:.2f} s")
    print(f"   time on task: temporal theta/alpha {slope:+.3f} per 10 min (p = {sp:.3f}, descriptive)" if np.isfinite(slope)
          else "   time on task: " + ("no trend (several blocks)" if len(B) > 1 else "too few clean minutes for a trend"))
    show = (["block", "cond"] if len(B) > 1 else []) + ["minute", "clean", "temporal_ta", "frontal_ta", "ear_alpha_db", "trains", "acc", "miss", "rt"] + \
           [c for c in ("acc_cargo", "acc_passenger") if c in M]
    print(M[show].round(2).to_string(index=False))
    if len(ci):
        print("   check-in: " + ", ".join(f"{c} {ci[c].iloc[-1]}" for c in ("focus", "frustration", "effort", "fatigue") if c in ci) +
              (f"; comment: {ci.comment.iloc[-1]}" if "comment" in ci and pd.notna(ci.comment.iloc[-1]) else ""))

    # ---- save
    os.makedirs(out_dir, exist_ok=True)
    M.to_csv(os.path.join(out_dir, f"single_{sid}.csv"), index=False)
    # several blocks: one point per chunk in session order, so blocks don't overlap on the x axis
    x = M.minute if len(B) == 1 else pd.Series(np.arange(len(M)), index=M.index)
    fig, ax = plt.subplots(2, 1, figsize=(9, 6.5), sharex=True)
    for col, c in (("temporal_ta", "#d0605e"), ("frontal_ta", "#4a9fb5")):
        ax[0].plot(x, M[col].where(M.clean >= EA.MIN_CLEAN_FRAC), "o-", color=c, label=col.replace("_ta", " θ/α"))
        if "baseline" in ref:
            ax[0].axhline(ref["baseline"][col], color=c, ls=":", lw=1)
    ax[0].set_ylabel("θ/α (dotted: eyes-open baseline)"); ax[0].legend(frameon=False)
    ax[0].set_title(f"{sid} ({tester}): {design}")
    if M.trains.sum():
        ax[1].plot(x, M.acc * 100, "o-", color="#6ab04c", label="accuracy %")
        ax[1].set_ylabel("accuracy %"); ax2 = ax[1].twinx()
        ax2.plot(x, M.rt, "s--", color="#888", label="median RT (s)"); ax2.set_ylabel("median RT (s)")
    else:
        ax[1].text(0.5, 0.5, "no responses (autopilot)", ha="center", va="center", transform=ax[1].transAxes)
    ax[1].set_xlabel(f"minute in block ({chunk:g} s chunks)" if len(B) == 1 else f"{chunk:g} s chunk, in session order ({len(B)} blocks)")
    fig.tight_layout(); fig.savefig(os.path.join(out_dir, f"single_{sid}.png"), dpi=110); plt.close(fig)

    row = dict(session=sid, tester=tester, design=design, cond=",".join(B.cond.unique()), block_min=round((B.t1 - B.t0).sum() / 60, 1),
               clean=(~blk.bad).mean(), baseline_temporal_ta=base,
               baseline_frontal_ta=ref.get("baseline", {}).get("frontal_ta", np.nan),
               temporal_ta=whole["temporal_ta"], frontal_ta=whole["frontal_ta"], temporal_vs_baseline=whole["temporal_ta"] / base,
               ear_alpha_db=whole["ear_alpha_db"], trains=whole["trains"], acc=whole["acc"], miss=whole["miss"], rt=whole["rt"],
               temporal_slope_per_10min=slope, slope_p=sp)
    if len(ci):
        row.update({c: ci[c].iloc[-1] for c in ("focus", "frustration", "effort", "fatigue") if c in ci})
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", nargs="+", required=True)
    ap.add_argument("--data-dir", default=os.path.join(HERE, "recordings"))
    ap.add_argument("--out-dir", default=os.path.join(HERE, "out"))
    ap.add_argument("--chunk", type=float, default=60, help="seconds per row of the time course (default 60)")
    a = ap.parse_args()
    rows = [summarise(s, a.data_dir, a.out_dir, a.chunk) for s in a.session]
    if len(rows) > 1:
        R = pd.DataFrame(rows)
        R.to_csv(os.path.join(a.out_dir, "single_sessions.csv"), index=False)
        print("\n== sessions")
        print(R[["session", "tester", "cond", "block_min", "clean", "baseline_temporal_ta", "temporal_ta", "temporal_vs_baseline",
                 "frontal_ta", "acc", "rt", "temporal_slope_per_10min"]].round(2).to_string(index=False))
        print("   Compare sessions on temporal_vs_baseline (theta/alpha relative to that session's own eyes-open baseline):\n"
              "   raw theta/alpha shifts with the headset fit from one session to the next.")
    print(f"\nSaved to {a.out_dir}")


if __name__ == "__main__":
    main()
