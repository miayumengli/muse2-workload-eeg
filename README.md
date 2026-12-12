# muse2-workload-eeg

Can a consumer Muse 2 headband pick up changes in mental workload? This repository holds the tools for a small study that tests it. The participant plays a train-routing game at four difficulty levels while the Muse records EEG, and the analysis checks whether the EEG follows the difficulty.

## How a session works

- **Headset:** Muse 2, four dry channels (TP9, AF7, AF8, TP10) at 256 Hz, streamed over LSL by BlueMuse (Windows) or muselsl (macOS, Linux).
- **Task:** Junction Dispatcher v3.1. A train arrives every few seconds and the participant routes it with the arrow keys. Only the routing rule changes between levels: autopilot (no input), easy, medium and hard.
- **Design:** a 2-minute eyes-open baseline, an optional eyes-closed (Berger) check, then 4 rounds of 4 blocks (2.5 min each by default), ordered by a balanced 4×4 Williams square, with a short questionnaire after each round.
- **Main measure:** temporal theta/alpha, (θ at TP9 + TP10) / (α at TP9 + TP10), averaged per block and tested for easy < medium < hard with Page's L test across rounds.

The whole session runs in one browser page. A small Python recorder reads the Muse stream, writes the EEG to disk, and timestamps every game and session event on the same clock as the EEG.

## What's in the repository

| Path | What it is |
|---|---|
| `web_session/recorder.py` | Reads the Muse stream, writes the EEG and event files, and serves the session page on http://localhost:8765 |
| `web_session/web/session.html` | The session page: setup, spoken cues, countdowns, signal checks, rest segments, check-ins |
| `web_session/web/game.html` | The Junction Dispatcher game (also playable on its own for practice) |
| `web_session/live_view.py`, `web/live.html` | Live signal viewer: raw EEG, contact quality, band power, heart rate; can replay recordings |
| `eeg_analysis.py` | Main analysis of a full session: block means, Page's L, classifiers, figures |
| `web_session/single_summary.py` | Summary for single-mode sessions (one long block of one level) |
| `web_session/tests/fake_muse_lsl.py` | Fake Muse stream for testing without a headset |
| `web_session/examples/mini_live_view.py` | A 140-line starting version of the live viewer |
| `docs/PROJECT_LOG.md` | Study history: game versions, sessions, results and decisions |

## Quick start

Requires Python 3.10+ (3.12 recommended), Chrome or Edge, and for real sessions a Muse 2 with BlueMuse. [INSTALL.md](INSTALL.md) has the full Windows setup.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd web_session
python recorder.py --fake
```

This opens the session page with synthetic EEG. Add `?dry` to the address for 12-second blocks. For a real session, start streaming in BlueMuse and run `python recorder.py` without `--fake`.

Recordings are saved to `web_session/recordings/`. To analyze one, from the repository root:

```powershell
python eeg_analysis.py --session <session_id> --data-dir web_session/recordings --out-dir web_session/out
```

## Documentation

- [INSTALL.md](INSTALL.md): setting up a new Windows PC
- [web_session/README.md](web_session/README.md): running a session, the setup options, keys and output files
- [web_session/LIVE_VIEW_GUIDE.md](web_session/LIVE_VIEW_GUIDE.md): how the live viewer is built, step by step
- [web_session/REBUILD_GUIDE.md](web_session/REBUILD_GUIDE.md): setup on Windows, macOS or Linux, plus the full design specification
- [docs/PROJECT_LOG.md](docs/PROJECT_LOG.md): what was tried, what changed and why

## Results so far

As of Nov 2, 2026, the primary test (temporal theta/alpha rising from easy to medium to hard) passed in 6 of 7 full-length sessions, including all 4 confirmatory tests for the first participant. For a second tester it passed in 1 of 2 full sessions, while the four-level order including autopilot was significant in all three of their sessions. Frontal theta/alpha did not work as a workload marker on this headset: where it changed, eye movements explained it. These are single-participant, within-session results; [docs/PROJECT_LOG.md](docs/PROJECT_LOG.md) has the details and the open issues.

## Data

No EEG recordings or participant data are included. Session files (`*_eeg.csv`, `*_events.csv`, `*_checkins.csv`, `*_trials.csv`, `*_game.csv`) are written locally and kept out of git by `.gitignore`. Tester names for the setup screen can be listed in `web_session/web/testers.json`, which is also ignored.

## License

MIT. See [LICENSE](LICENSE).
