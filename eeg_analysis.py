#!/usr/bin/env python3
"""
Junction Dispatch EEG analysis (Muse: TP9, AF7, AF8, TP10 @ 256 Hz).

Usage:
    python eeg_analysis.py --session session_20261029_2210 --data-dir ./data --out-dir ./out

Expects in data-dir:
    <session>_eeg.csv, <session>_events.csv, <session>_game.csv

Works for both condition sets (see SCHEMES): autopilot/easy/medium/hard (game up to v2.3; primary test
easy < medium < hard) and mode1-mode4 (v2.4 and v2.5; primary test m1 < m3 < m4, plus contrasts in
contrasts_<tag>.csv). The set is picked from the session's blocks and the game named in its events file.

Produces in out-dir (suffix = session date, e.g. _1029):
    summary_<tag>.png                     chunk-size θ/α, band power by channel, classifiers
    frontal_ta_by_round_chunk_<tag>.png   per-round bars+dots, AF7/AF8 θ/α
    temporal_ta_by_round_chunk_<tag>.png  per-round bars+dots, TP9/TP10 θ/α
    ta_by_condition_by_chunk_<tag>.png    box/strip by condition per chunk size
    ta_chunk_metrics_<tag>.png            effect size / η² / noise vs chunk size
    ta_timeline_by_chunk_<tag>.png        θ/α across session per chunk size
    chunk_size_metrics_<tag>.csv
    block_means_<tag>.csv, classifiers_<tag>.csv, behavior_<tag>.csv, page_tests_<tag>.csv
    contrasts_<tag>.csv                   modes only: per-round sign tests (switching, memory, mode 2 vs 1)
"""
import argparse, io, os, re, sys, warnings
for _s in (sys.stdout, sys.stderr):   # print θ/α even when output goes to a file or pipe on Windows
    try: _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError): pass
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy import stats
from scipy.signal import iirnotch, butter, filtfilt, welch
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import GaussianNB
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedKFold
warnings.filterwarnings("ignore")

# ------------------------------------------------------------------ config
FS = 256
CH = ["TP9", "AF7", "AF8", "TP10"]
# Condition sets. Up to v2.3 the game has autopilot + easy/medium/hard ("levels"). v2.4 (game_design/)
# has modes 1-4 ("modes"): mode 3 mixes the rules of modes 1 and 2, mode 4 adds holding a color.
# v2.5 ("modes_v25") replaces the cargo-only mode 2 with a 34%-cargo mix of the mode 3 rules.
# use_scheme() picks the set from a session's blocks and changes the globals below in place,
# so modules that imported them (eeg_analysis-frontal.py) see the change.
#   orders     Page's tests, (name, conditions in predicted increasing order); the first is the primary test
#   base, top  the pair compared by Cohen's d in the chunk-size metrics
#   tasks      classifier tasks: ("binary", positive conds, pos label, neg label), ("all",), ("subset", conds)
#   contrasts  per-round sign tests: (name, conds averaged as +, conds averaged as -, sided)
SCHEMES = {
    "levels": dict(
        ord=["autopilot", "easy", "medium", "hard"], lv=[0, 1, 2, 3],
        col=["#9e9e9e", "#6ab04c", "#f0a050", "#d0605e"], ticks=["auto", "easy", "med", "hard"],
        orders=[("easy<med<hard", ["easy", "medium", "hard"]),
                ("auto<easy<med<hard", ["autopilot", "easy", "medium", "hard"])],
        base="autopilot", top="hard",
        tasks={"drive vs autopilot": ("binary", ["easy", "medium", "hard"], "drive", "auto"),
               "4-class": ("all",), "easy/med/hard": ("subset", ["easy", "medium", "hard"])},
        contrasts=[]),
    "modes": dict(
        ord=["mode1", "mode2", "mode3", "mode4"], lv=[0, 0, 1, 2],
        col=["#6ab04c", "#4a9fb5", "#f0a050", "#d0605e"], ticks=["m1", "m2", "m3", "m4"],
        orders=[("m1<m3<m4", ["mode1", "mode3", "mode4"]), ("m2<m3<m4", ["mode2", "mode3", "mode4"])],
        base="mode1", top="mode4",
        tasks={"switch vs single rule": ("binary", ["mode3", "mode4"], "switch", "single"),
               "4-class": ("all",), "m1/m3/m4": ("subset", ["mode1", "mode3", "mode4"])},
        contrasts=[("switching: m3 > mean(m1, m2)", ["mode3"], ["mode1", "mode2"], "greater"),
                   ("memory: m4 > m3", ["mode4"], ["mode3"], "greater"),
                   ("rule: m2 vs m1", ["mode2"], ["mode1"], "two-sided")]),
    # v2.5: same rules in every mode, Mode 2 mixed with 34% cargo; the kind changes on ~0 / 45 / 67 / 67% of
    # trains in Modes 1-4, and Mode 4 adds holding a color, so all four are ordered
    "modes_v25": dict(
        ord=["mode1", "mode2", "mode3", "mode4"], lv=[0, 1, 2, 3],
        col=["#6ab04c", "#4a9fb5", "#f0a050", "#d0605e"], ticks=["m1", "m2", "m3", "m4"],
        orders=[("m1<m3<m4", ["mode1", "mode3", "mode4"]), ("m1<m2<m3<m4", ["mode1", "mode2", "mode3", "mode4"])],
        base="mode1", top="mode4",
        tasks={"frequent vs rare switching": ("binary", ["mode3", "mode4"], "frequent", "rare"),
               "4-class": ("all",), "m1/m3/m4": ("subset", ["mode1", "mode3", "mode4"])},
        contrasts=[("mixing: m2 > m1", ["mode2"], ["mode1"], "greater"),
                   ("switch rate: m3 > m2", ["mode3"], ["mode2"], "greater"),
                   ("memory: m4 > m3", ["mode4"], ["mode3"], "greater")]),
}
# v2.5.5 and later: Mode 2 has Mode 3's run structure and 40% cargo, so m3 > m2 is about cargo share
SCHEMES["modes_v255"] = dict(SCHEMES["modes_v25"], contrasts=[
    ("mixing: m2 > m1", ["mode2"], ["mode1"], "greater"),
    ("cargo share: m3 > m2", ["mode3"], ["mode2"], "greater"),
    ("memory: m4 > m3", ["mode4"], ["mode3"], "greater")])
# v3: autopilot/easy/medium/hard again, built from v2.5.6's modes 1, 2 and 4 (hard also has more cargo: 50% vs 40%)
SCHEMES["levels_v3"] = dict(SCHEMES["levels"], contrasts=[
    ("mixing: medium > easy", ["medium"], ["easy"], "greater"),
    ("memory: hard > medium", ["hard"], ["medium"], "greater"),
    ("watch: easy vs autopilot", ["easy"], ["autopilot"], "two-sided")])
ORD, LV, COL, TICKS, ORDERS, MAIN, TASKS, CONTRASTS = [], {}, {}, [], [], [], {}, []
MAIN_NAME = BASE = TOP = ""


def session_game(events_path):
    """The game named in a session's events file ('' if none)."""
    ev = pd.read_csv(events_path)
    g = ev[ev.event == "game"].note
    return str(g.iloc[0]) if len(g) else ""


def use_scheme(conds, game=""):
    """Set the condition globals from the conditions a session's blocks used (and, for mode sessions,
    the game version: v2.4 has a cargo-only Mode 2, v2.5 and later a 34%-cargo Mode 2); returns the scheme name."""
    global MAIN_NAME, BASE, TOP
    m = re.search(r"v(\d+(?:\.\d+)*)", game)                # the game's own version, e.g. "v2.5.5"
    ver = tuple(int(x) for x in m.group(1).split(".")) if m else None
    if any(str(c).startswith("mode") for c in conds):
        ver = ver or (99,)
        name = "modes" if ver < (2, 5) else "modes_v25" if ver < (2, 5, 5) else "modes_v255"
    else:
        name = "levels_v3" if ver and ver >= (3,) else "levels"
    s = SCHEMES[name]
    ORD[:] = s["ord"]; TICKS[:] = s["ticks"]; ORDERS[:] = s["orders"]; CONTRASTS[:] = s["contrasts"]
    MAIN[:] = s["orders"][0][1]; MAIN_NAME = s["orders"][0][0]
    LV.clear(); LV.update(zip(s["ord"], s["lv"]))
    COL.clear(); COL.update(zip(s["ord"], s["col"]))
    TASKS.clear(); TASKS.update(s["tasks"])
    BASE, TOP = s["base"], s["top"]
    return name


use_scheme(["autopilot"])
BANDS = {"de": (1, 4), "th": (4, 8), "al": (8, 13), "be": (13, 30), "amp": (1, 40)}
EPOCH_S, STEP_S = 2, 1          # 2 s epochs, 50 % overlap
REJECT_UV = 100                 # peak-to-peak rejection threshold
MAX_NAN_FRAC = 0.05
MIN_CLEAN_FRAC = 0.30           # chunk kept if >= 30 % of its epochs are clean
CHUNK_SIZES = [2, 5, 10, 15, 30, 60, 150]   # sizes longer than the session's blocks are skipped
ROUND_CHUNKS = [(30, "30 s"), (60, "1 min"), (150, "2.5 min (full block)")]
CLF_CHUNK = 60                  # 30 s when blocks are shorter than 2 x 60 s, so each block gives >= 2 chunks
N_PERM = 200


# ------------------------------------------------------------------ loading
def load_blocks(path):
    """Clean blocks = block_start followed by block_end with no block_aborted between."""
    ev = pd.read_csv(path)
    blocks, cur = [], None
    for _, r in ev.iterrows():
        if r.event == "block_start":
            cur = r
        elif r.event == "block_aborted":
            cur = None
        elif r.event == "block_end" and cur is not None:
            blocks.append(dict(round=int(r["round"]), block=int(r.block), cond=r.condition,
                               t0=cur.unix_time, t1=r.unix_time))
            cur = None
    n_abort = (ev.event == "block_aborted").sum()
    return pd.DataFrame(blocks), int(n_abort)


def preprocess(path):
    e = pd.read_csv(path)
    t = e.timestamps.values
    raw = e[CH].values
    X = e[CH].interpolate(limit_direction="both").values.T
    b, a = iirnotch(60, 30, FS); X = filtfilt(b, a, X, axis=1)
    b, a = butter(4, [1, 40], btype="band", fs=FS); X = filtfilt(b, a, X, axis=1)
    return t, X, raw


def epoch(t, X, raw, B):
    """2 s epochs, Welch PSD per channel, artifact flag."""
    rows, L, step = [], EPOCH_S * FS, STEP_S * FS
    f = None
    for bi, bk in B.iterrows():
        i0, i1 = np.searchsorted(t, [bk.t0, bk.t1])
        seg, rseg = X[:, i0:i1], raw[i0:i1]
        for s in range(0, seg.shape[1] - L + 1, step):
            ep = seg[:, s:s + L]
            bad = (np.ptp(ep, axis=1) > REJECT_UV).any() or np.isnan(rseg[s:s + L]).mean() > MAX_NAN_FRAC
            f, P = welch(ep, fs=FS, nperseg=FS)
            rows.append(dict(bi=bi, round=bk["round"], block=bk.block, cond=bk.cond,
                             t=s / FS, tabs=bk.t0 + s / FS, dur=bk.t1 - bk.t0, bad=bool(bad),
                             **{"P" + c: P[j] for j, c in enumerate(CH)}))
    return pd.DataFrame(rows), f


def load_behavior(path, B):
    """Per-block accuracy and median RT for driving blocks, restricted to clean block windows."""
    sections = open(path).read().split("\n\n")
    T = pd.read_csv(io.StringIO(sections[1].strip()))
    T["u"] = pd.to_datetime(T.onset_iso).map(lambda x: x.timestamp())
    T = T[(T.condition != "autopilot") & (T.warmup == 0)].copy()
    def which(u):
        m = B[(B.t0 <= u) & (B.t1 >= u)]
        return m.index[0] if len(m) else -1
    T["bi"] = T.u.map(which)
    T = T[T.bi >= 0]
    T["rt_s"] = pd.to_numeric(T.rt_s, errors="coerce")
    return T.groupby(["bi", "condition"]).agg(
        acc=("outcome", lambda s: (s == "correct").mean()),
        rt=("rt_s", "median"), n=("outcome", "size")).reset_index()


# ------------------------------------------------------------------ features
def bandpower(P, f, lo, hi):
    m = (f >= lo) & (f < hi)
    return np.trapezoid(P[..., m], f[m], axis=-1)


def chunk_features(G, f, L, min_frac=MIN_CLEAN_FRAC, full_only=True):
    """Average epoch PSDs within L-second chunks of each block, then compute features.
    full_only drops the partial chunk at the end of a block (e.g. the last 30 s of a
    150 s block when L = 60), so every chunk covers the same length of data."""
    G = G.copy(); G["ck"] = (G.t // L).astype(int)
    rows = []
    for (bi, rd, c, ck), g in G.groupby(["bi", "round", "cond", "ck"]):
        if full_only and (ck + 1) * L > g.dur.iloc[0] + 1:   # 1 s tolerance on block length
            continue
        if len(g) < max(1, min_frac * L / STEP_S):
            continue
        r = dict(bi=bi, round=rd, cond=c, lv=LV[c], tabs=g.tabs.mean())
        bp = {}
        for ch in CH:
            P = np.mean(np.stack(g["P" + ch].values), 0)
            for b, (lo, hi) in BANDS.items():
                bp[b, ch] = bandpower(P, f, lo, hi)
                r[f"{b}_{ch}"] = np.log(bp[b, ch])
        r["frontal_ta"] = (bp["th", "AF7"] + bp["th", "AF8"]) / (bp["al", "AF7"] + bp["al", "AF8"])
        r["temporal_ta"] = (bp["th", "TP9"] + bp["th", "TP10"]) / (bp["al", "TP9"] + bp["al", "TP10"])
        r["ratio"] = np.log((bp["th", "AF7"] + bp["th", "AF8"]) / (bp["al", "TP9"] + bp["al", "TP10"]))
        r["ratio_af7"] = np.log(2 * bp["th", "AF7"] / (bp["al", "TP9"] + bp["al", "TP10"]))
        rows.append(r)
    return pd.DataFrame(rows).sort_values("tabs").reset_index(drop=True)


def block_means(G, f):
    """One row per block: PSD averaged over all clean epochs of the block."""
    return chunk_features(G, f, 10_000, min_frac=0, full_only=False)


def page_test(BM, col, conds):
    """Page's L trend test: rounds are blocks, conds in predicted increasing order.
    Exact one-sided p from the null distribution of L (all rank orders equally likely
    within each round). Rounds missing any of conds are skipped."""
    k = len(conds); w = np.arange(1, k + 1)
    L_obs, n = 0, 0
    for _, g in BM.groupby("round"):
        v = g.set_index("cond")[col].reindex(conds)
        if v.isna().any():
            continue
        L_obs += int(w @ stats.rankdata(v.values)); n += 1
    # per-round null distribution of sum(w * perm(w)), convolved across rounds
    from itertools import permutations
    one = pd.Series([int(w @ np.array(p)) for p in permutations(w)]).value_counts(normalize=True)
    dist = {0: 1.0}
    for _ in range(n):
        nxt = {}
        for a, pa in dist.items():
            for b, pb in one.items():
                nxt[a + b] = nxt.get(a + b, 0) + pa * pb
        dist = nxt
    p = sum(pv for Lv, pv in dist.items() if Lv >= L_obs)
    return L_obs, n, p


def contrast_test(BM, col, pos, neg, sided):
    """Per round: mean of pos conds minus mean of neg conds; exact sign test over rounds, plus a
    one-sample t-test on the differences. With 4 rounds the sign test can't go below p = 0.0625
    (one-sided), so the t-test is the one that can reach 0.05; it assumes roughly normal differences.
    Rounds missing any of the conds are skipped. Returns (rounds positive, rounds, mean difference, sign p, t p)."""
    d = []
    for _, g in BM.groupby("round"):
        v = g.set_index("cond")[col]
        if all(c in v.index for c in pos + neg):
            d.append(v[pos].mean() - v[neg].mean())
    d = np.array(d)
    if not len(d):
        return 0, 0, np.nan, np.nan, np.nan
    k = int((d > 0).sum())
    p = stats.binomtest(k, len(d), alternative=sided).pvalue
    p_t = stats.ttest_1samp(d, 0, alternative=sided).pvalue if len(d) > 1 else np.nan
    return k, len(d), d.mean(), p, p_t


# ------------------------------------------------------------------ figures
def fig_per_round(CR, ycol, title, ylabel, path):
    rc = [(L, lab) for L, lab in ROUND_CHUNKS if L in CR]
    rounds = sorted(CR[rc[0][0]]["round"].unique())
    fig, axs = plt.subplots(len(rc), len(rounds), figsize=(5 * len(rounds), 13 / 3 * len(rc)), sharey=True, squeeze=False)
    rhos = {}
    for r, (L, lab) in enumerate(rc):
        C = CR[L]
        for k, rd in enumerate(rounds):
            ax, means = axs[r, k], []
            for i, c in enumerate(ORD):
                vals = C[(C["round"] == rd) & (C.cond == c)][ycol].values
                if len(vals) == 0:
                    ax.text(i, ax.get_ylim()[0], "excluded\n(too few clean\nepochs)", ha="center", fontsize=8, color="gray")
                    means.append(np.nan); continue
                means.append(vals.mean())
                ax.bar(i, vals.mean(), 0.7, color=COL[c], alpha=.75)
                x = i + (np.linspace(-.18, .18, len(vals)) if len(vals) > 1 else np.array([0.]))
                ax.scatter(x, vals, color=COL[c], edgecolor="k", s=40, zorder=3)
            ok = ~np.isnan(means)
            rho = stats.spearmanr(np.arange(4)[ok], np.array(means)[ok])[0]
            rhos[(L, rd)] = rho
            ax.set_title(f"{lab} chunks — Round {rd}   (ρ={rho:+.2f})", fontsize=11)
            ax.set_xticks(range(4)); ax.set_xticklabels(ORD); ax.grid(axis="y", alpha=.3)
        axs[r, 0].set_ylabel(ylabel)
    lo = min(CR[L][ycol].min() for L, _ in rc)
    axs[0, 0].set_ylim(max(0, np.floor(lo * 5) / 5 - 0.2), None)
    fig.suptitle(title, fontsize=14); plt.tight_layout(); plt.savefig(path, dpi=110); plt.close()
    return rhos


def chunk_metrics(CR):
    vers = {"ratio": "AF7+AF8 θ / TP α", "ratio_af7": "AF7-only θ / TP α"}
    out = []
    for L, C in CR.items():
        for v in vers:
            ss_b = sum(len(C[C.cond == c]) * (C[C.cond == c][v].mean() - C[v].mean()) ** 2 for c in ORD)
            eta2 = ss_b / ((C[v] - C[v].mean()) ** 2).sum()
            bl = C.groupby(["bi", "lv", "cond"])[v].mean().reset_index()
            rho_b, p_b = stats.spearmanr(bl.lv, bl[v])
            a, h = C[C.cond == BASE][v], C[C.cond == TOP][v]
            d = (h.mean() - a.mean()) / np.sqrt((a.var() + h.var()) / 2)
            out.append(dict(L=L, ver=v, n=len(C), eta2=eta2, rho_chunk=stats.spearmanr(C.lv, C[v])[0],
                            rho_block=rho_b, p_block=p_b, **{f"d_{TOP}_vs_{BASE}": d},
                            within_sd=C.groupby("bi")[v].std().mean(),
                            between_block_sd=bl.groupby("cond")[v].std().mean()))
    return pd.DataFrame(out), vers


def fig_chunks(CR, M, vers, B, tag, out):
    T0 = B.t0.min()
    lab = lambda L: f"{L} s" if L < 60 else f"{L/60:g} min"
    # timeline
    fig, axs = plt.subplots(len(CR), 1, figsize=(13, 13), sharex=True)
    for ax, (L, C) in zip(axs, CR.items()):
        for c in ORD:
            s = C[C.cond == c]
            ax.plot((s.tabs - T0) / 60, s.ratio, "o", ms=2 if L < 15 else 5, alpha=.45 if L < 15 else .9, color=COL[c], label=c)
        for _, b in B.iterrows():
            ax.axvspan((b.t0 - T0) / 60, (b.t1 - T0) / 60, color=COL[b.cond], alpha=.07)
        ax.set_ylabel(lab(L), rotation=0, labelpad=25)
    axs[0].legend(ncol=4, fontsize=8, loc="upper right")
    axs[0].set_title("log frontal θ / posterior α across the session, by chunk size (shaded = block)")
    axs[-1].set_xlabel("minutes from first block")
    plt.tight_layout(); plt.savefig(f"{out}/ta_timeline_by_chunk_{tag}.png", dpi=120); plt.close()
    # by condition
    rng = np.random.default_rng(0)
    fig, axs = plt.subplots(2, len(CR), figsize=(18, 7), sharey="row")
    for r, v in enumerate(vers):
        for k, (L, C) in enumerate(CR.items()):
            ax = axs[r, k]; data = [C[C.cond == c][v] for c in ORD]
            bx = ax.boxplot(data, widths=.6, showfliers=False, patch_artist=True)
            for p, c in zip(bx["boxes"], ORD): p.set_facecolor(COL[c]); p.set_alpha(.35)
            for i, c in enumerate(ORD):
                ax.plot(i + 1 + rng.uniform(-.18, .18, len(data[i])), data[i], ".", color=COL[c], ms=2 if L < 15 else 5, alpha=.5)
            ax.set_xticks(range(1, 5)); ax.set_xticklabels(TICKS, fontsize=8)
            m = M[(M.L == L) & (M.ver == v)].iloc[0]
            ax.set_title(f"{lab(L)}  (n={m.n})\nρ_block={m.rho_block:+.2f}, p={m.p_block:.2f}", fontsize=9)
        axs[r, 0].set_ylabel(vers[v])
    plt.suptitle("θ/α by condition at each chunk size (ρ_block = Spearman trend on block means)")
    plt.tight_layout(); plt.savefig(f"{out}/ta_by_condition_by_chunk_{tag}.png", dpi=120); plt.close()
    # metrics
    fig, axs = plt.subplots(1, 3, figsize=(15, 4))
    for v, ls in zip(vers, ["-o", "--s"]):
        m = M[M.ver == v]
        axs[0].plot(m.L, m[f"d_{TOP}_vs_{BASE}"], ls, label=vers[v]); axs[1].plot(m.L, m.eta2, ls, label=vers[v])
        axs[2].plot(m.L, m.within_sd, ls, color="C2", label=f"within-block SD ({v})")
        axs[2].plot(m.L, m.between_block_sd, ls, color="C3", label=f"between-block SD ({v})")
    for ax, t in zip(axs, [f"Effect size: {TOP} vs {BASE} (Cohen's d)", "η² (variance explained by condition)",
                           "Noise: within-block vs between-block SD"]):
        ax.set_xscale("log"); ax.set_xticks(list(CR))
        ax.set_xticklabels([lab(L) for L in CR]); ax.set_title(t, fontsize=10); ax.legend(fontsize=7)
    plt.tight_layout(); plt.savefig(f"{out}/ta_chunk_metrics_{tag}.png", dpi=120); plt.close()


# ------------------------------------------------------------------ classifiers
FEATS = {
    "band power + θ/α": [f"{b}_{c}" for b in ["th", "al", "be"] for c in CH] + ["ratio"],
    "band power, no AF8": [f"{b}_{c}" for b in ["th", "al", "be"] for c in ["TP9", "AF7", "TP10"]],
    "band power, TP only": [f"{b}_{c}" for b in ["th", "al", "be"] for c in ["TP9", "TP10"]],   # no frontal / ocular channels
    "amplitude control": [f"amp_{c}" for c in CH],
}
MODELS = {
    "LogReg": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
    "NaiveBayes": lambda: make_pipeline(StandardScaler(), GaussianNB()),
}
CVS = ["random 5-fold", "blocked 5-fold", "leave-one-round-out"]


def task_data(C, task):
    kind = TASKS[task]
    if kind[0] == "subset":
        C = C[C.cond.isin(kind[1])].reset_index(drop=True)
    y = np.where(C.cond.isin(kind[1]), kind[2], kind[3]) if kind[0] == "binary" else C.cond.values
    return C, np.asarray(y)


def splits(C, y, scheme):
    n = len(C)
    if scheme == "random 5-fold":
        return list(StratifiedKFold(5, shuffle=True, random_state=0).split(np.zeros(n), y))
    if scheme == "blocked 5-fold":   # contiguous in time (C is sorted by time)
        return [(np.setdiff1d(np.arange(n), te), te) for te in np.array_split(np.arange(n), 5)]
    return [(np.where(C["round"] != r)[0], np.where(C["round"] == r)[0]) for r in sorted(C["round"].unique())]


def cv_score(C, y, cols, model, scheme):
    X, pred = C[cols].values, np.empty(len(y), dtype=object)
    for tr, te in splits(C, y, scheme):
        pred[te] = MODELS[model]().fit(X[tr], y[tr]).predict(X[te])
    return balanced_accuracy_score(y, pred)


def classify(C):
    rows = []
    for task in TASKS:
        Ct, y = task_data(C, task)
        for fs, cols in FEATS.items():
            for m in MODELS:
                for cv in CVS:
                    rows.append(dict(task=task, features=fs, model=m, cv=cv,
                                     bacc=cv_score(Ct, y, cols, m, cv), chance=1 / len(set(y)), n=len(y)))
    return pd.DataFrame(rows)


def permutation(C, task, cols, n=N_PERM, seed=0):
    """Shuffle condition labels across the task's blocks within each round; LogReg leave-one-round-out.
    Shuffling happens after task_data, so for a subset task (easy/med/hard) only its blocks swap labels
    and the null is computed on the same chunks as the observed score.
    Smallest possible p is 1 / (n + 1)."""
    rng = np.random.default_rng(seed)
    Ct, y = task_data(C, task)
    obs = cv_score(Ct, y, cols, "LogReg", "leave-one-round-out")
    null = []
    for _ in range(n):
        mp = {}
        for _, g in Ct.groupby("round"):
            bis = g.bi.unique(); conds = [g[g.bi == b].cond.iloc[0] for b in bis]
            rng.shuffle(conds); mp.update(zip(bis, conds))
        Cp = Ct.copy(); Cp["cond"] = Cp.bi.map(mp)
        _, yp = task_data(Cp, task)
        null.append(cv_score(Cp, yp, cols, "LogReg", "leave-one-round-out"))
    return obs, (np.sum(np.array(null) >= obs) + 1) / (n + 1)


def fig_summary(CR, BM, R, tag, out, clf_L=CLF_CHUNK):
    col = [COL[c] for c in ORD]
    fig, ax = plt.subplots(1, 3, figsize=(16, 4.6))
    sizes = [L for L in (2, 15, 30, 60, 150) if L in CR]
    for i, L in enumerate(sizes):
        C = CR[L]
        for j, c in enumerate(ORD):
            v = C[C.cond == c].ratio
            ax[0].errorbar(i + (j - 1.5) * .15, v.mean(), v.sem(), fmt="o", color=col[j], capsize=3, label=c if i == 0 else None)
    ax[0].set_xticks(range(len(sizes))); ax[0].set_xticklabels([f"{L} s" if L < 60 else f"{L / 60:g} min" for L in sizes])
    ax[0].set_ylabel("log frontal θ / posterior α"); ax[0].set_title("θ/α by chunk size (mean ± SEM)"); ax[0].legend(fontsize=8)
    bands = [("δ", "de"), ("θ", "th"), ("α", "al")]
    for k, ch in enumerate(CH):
        for j, c in enumerate(ORD):
            v = BM[BM.cond == c][[f"{b}_{ch}" for _, b in bands]].values
            ax[1].errorbar(np.arange(3) + k * 3.6 + (j - 1.5) * .18, v.mean(0), v.std(0) / np.sqrt(len(v)), fmt="o", color=col[j], capsize=2, ms=4)
    ax[1].set_xticks([k * 3.6 + i for k in range(4) for i in range(3)])
    ax[1].set_xticklabels([f"{ch}\n{b}" for ch in CH for b, _ in bands], fontsize=7)
    ax[1].set_ylabel("log band power"); ax[1].set_title("δ/θ/α by channel (block means ± SEM)")
    Rs = R[(R.model == "LogReg") & (R.features == "band power + θ/α")]
    tasks = list(TASKS); cc = ["#bbb", "#7fa7d6", "#2b5d9b"]
    for i, t in enumerate(tasks):
        for j, cv in enumerate(CVS):
            ax[2].bar(i + (j - 1) * .27, Rs[(Rs.task == t) & (Rs.cv == cv)].bacc.iloc[0], .27, color=cc[j], label=cv if i == 0 else None)
        ax[2].hlines(Rs[Rs.task == t].chance.iloc[0], i - .42, i + .42, colors="k", linestyles="--")
    ax[2].set_xticks(range(3)); ax[2].set_xticklabels(tasks); ax[2].set_ylim(0, 1)
    ax[2].set_ylabel("balanced accuracy"); ax[2].set_title(f"LogReg, {clf_L}-s chunks (dashed = chance)"); ax[2].legend(fontsize=8)
    plt.suptitle(f"Junction Dispatch — {tag}"); plt.tight_layout(); plt.savefig(f"{out}/summary_{tag}.png", dpi=130); plt.close()


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True, help="e.g. session_20261029_2210")
    ap.add_argument("--data-dir", default=".")
    ap.add_argument("--out-dir", default="./out")
    ap.add_argument("--tag", help="output file suffix (default: session date MMDD; set it when one day has two sessions)")
    ap.add_argument("--no-perm", action="store_true", help="skip permutation tests (faster)")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    pre = os.path.join(a.data_dir, a.session + "_")
    tag = a.tag or a.session.split("_")[1][4:8]   # e.g. 1029
    out = a.out_dir

    # 1. load + preprocess + epoch
    B, n_abort = load_blocks(pre + "events.csv")
    scheme = use_scheme(B.cond.unique(), session_game(pre + "events.csv"))
    t, X, raw = preprocess(pre + "eeg.csv")
    D, f = epoch(t, X, raw, B)
    G = D[~D.bad]
    print(f"\n== {a.session}: {len(B)} clean blocks ({n_abort} aborted), {len(D)} epochs, conditions: {scheme} {ORD}")
    print("Blocks per condition:", B.cond.value_counts().reindex(ORD).to_dict())
    print("\nEpoch rejection rate (round x condition):")
    print(D.groupby(["round", "cond"]).bad.mean().unstack()[ORD].round(2))

    # 2. behavior
    beh = load_behavior(pre + "game.csv", B)
    beh.to_csv(f"{out}/behavior_{tag}.csv", index=False)
    print("\nBehavior (block means):")
    print(beh.groupby("condition")[["acc", "rt"]].mean().reindex([c for c in ORD if c != "autopilot"]).round(3))

    # 3. block-level θ/α
    BM = block_means(G, f)
    BM.to_csv(f"{out}/block_means_{tag}.csv", index=False)
    bin_name, (_, bin_pos, bin_a, bin_b) = next((k, v) for k, v in TASKS.items() if v[0] == "binary")
    print(f"\nBlock-level θ/α (means {ORD}, Spearman vs load level {[LV[c] for c in ORD]}):")
    for col in ["frontal_ta", "temporal_ta", "ratio"]:
        rho, p = stats.spearmanr(BM.lv, BM[col])
        pd_ = stats.mannwhitneyu(BM[BM.cond.isin(bin_pos)][col], BM[~BM.cond.isin(bin_pos)][col]).pvalue
        print(f"  {col:12s}", BM.groupby("cond")[col].mean().reindex(ORD).round(2).values,
              f"rho={rho:+.2f} p={p:.2f}  {bin_a}-vs-{bin_b} p={pd_:.2f}")

    print("\nPage's L trend test on block means (rounds = blocks, exact one-sided p):")
    PG = []
    for col in ["frontal_ta", "temporal_ta", "ratio"]:
        for name, conds in ORDERS:
            L_, n_, p_ = page_test(BM, col, conds)
            PG.append(dict(measure=col, order=name, L=L_, rounds=n_, p=p_))
            print(f"  {col:12s} {name:20s} L={L_:3d}  rounds={n_}  p={p_:.4f}")
    pd.DataFrame(PG).to_csv(f"{out}/page_tests_{tag}.csv", index=False)
    if CONTRASTS:
        print("\nContrasts (per round: + conds minus - conds; exact sign test and t-test over rounds):")
        CT = []
        for col in ["frontal_ta", "temporal_ta", "ratio"]:
            for name, pos, neg, sided in CONTRASTS:
                k, n_, md, p_, pt = contrast_test(BM, col, pos, neg, sided)
                CT.append(dict(measure=col, contrast=name, sided=sided, rounds_positive=k, rounds=n_, mean_diff=md,
                               p_sign=p_, p_t=pt))
                print(f"  {col:12s} {name:30s} {k}/{n_} rounds > 0  mean diff {md:+.3f}  "
                      f"sign p={p_:.4f}  t p={pt:.4f} ({sided})")
        pd.DataFrame(CT).to_csv(f"{out}/contrasts_{tag}.csv", index=False)

    # 4. chunk-size investigation
    block_s = (B.t1 - B.t0).min()
    CR = {L: chunk_features(G, f, L) for L in CHUNK_SIZES if L <= block_s + 1}   # 1 s tolerance, as in chunk_features
    M, vers = chunk_metrics(CR)
    M.to_csv(f"{out}/chunk_size_metrics_{tag}.csv", index=False)
    print("\nChunk-size metrics:"); print(M.round(3).to_string(index=False))
    fig_chunks(CR, M, vers, B, tag, out)

    # 5. per-round graphs
    date = a.session.split("_")[1]
    fig_per_round(CR, "frontal_ta", f"Frontal theta/alpha (AF7/AF8) by chunk length — bars = mean, dots = individual chunks   ({date})",
                  "frontal θ/α", f"{out}/frontal_ta_by_round_chunk_{tag}.png")
    fig_per_round(CR, "temporal_ta", f"Temporal theta/alpha (TP9/TP10) by chunk length — bars = mean, dots = individual chunks   ({date})",
                  "temporal θ/α", f"{out}/temporal_ta_by_round_chunk_{tag}.png")

    # 6. classifiers
    clf_L = CLF_CHUNK if block_s >= 2 * CLF_CHUNK else 30
    C = CR[clf_L]
    R = classify(C)
    R.to_csv(f"{out}/classifiers_{tag}.csv", index=False)
    print(f"\nClassifiers (balanced accuracy, {clf_L}-s chunks):")
    print(R.pivot_table(index=["task", "features", "model"], columns="cv", values="bacc")[CVS].round(2).to_string())
    if not a.no_perm:
        print(f"\nPermutation tests (LogReg, leave-one-round-out, {N_PERM} perms, min p = {1 / (N_PERM + 1):.3f}):")
        for task in TASKS:
            for fs in ["band power + θ/α", "band power, no AF8", "band power, TP only"]:
                obs, p = permutation(C, task, FEATS[fs])
                print(f"  {task:20s} {fs:20s} {obs:.2f}  p={p:.3f}")

    fig_summary(CR, BM, R, tag, out, clf_L)
    print(f"\nFigures and tables written to {out}/")


if __name__ == "__main__":
    main()
