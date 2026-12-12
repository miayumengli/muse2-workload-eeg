# Fresh install on a new Windows PC

How to set up the Muse workload study on a Windows machine from scratch: the browser-based session (`web_session/`) and the analysis script (`eeg_analysis.py`).
For macOS or Linux, and for a deeper walkthrough, see [web_session/REBUILD_GUIDE.md](web_session/REBUILD_GUIDE.md).

## 1. Install the software

- **Python 3.12** from [python.org](https://www.python.org/downloads/windows/).
  In the installer, tick **"Add python.exe to PATH"**.
- **BlueMuse** from [github.com/kowalej/BlueMuse](https://github.com/kowalej/BlueMuse) (Releases page). It connects to the Muse and streams it over LSL on Windows.
  Follow its install instructions (usually: unzip, right-click the `.ps1` script, "Run with PowerShell"). Make sure Bluetooth is on.
- **Chrome or Edge** for the session page.

## 2. Get the project

Clone the repository, or download it as a ZIP and unzip it.

> **Avoid OneDrive for the working copy.** OneDrive syncing can lock the CSV files while a session is recording. Use a local folder such as `C:\MUSE2EEG`, or pause OneDrive syncing during sessions.

## 3. Create a virtual environment and install packages

Open PowerShell in the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1`, allow local scripts once, then activate again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

`requirements.txt` pins `bitstring<4.2`. Leave that pin in: muselsl can't decode EEG packets with newer versions.

Check that everything imports:

```powershell
python -c "import pylsl, muselsl, numpy, scipy, pandas, sklearn, matplotlib; print('ok')"
```

## 4. Try it without a headset

```powershell
cd web_session
python recorder.py --fake
```

The session page opens at http://localhost:8765 with synthetic EEG. Add `?dry` to the address (http://localhost:8765/?dry) for 12 s blocks. Stop the recorder with Ctrl+C.

## 5. Run a real session

1. Turn on the Muse. Open **BlueMuse**, click the headset, then click **Start Streaming**.
2. In PowerShell, with the venv activated:

   ```powershell
   cd web_session
   python recorder.py
   ```

3. Fill in the setup screen in the browser and click **Start session**, then follow the screen.

Everything is saved to `web_session\recordings\<session_id>_{eeg,events,checkins,trials,game}.csv`.
[web_session/README.md](web_session/README.md) explains the setup fields, the keys and the files.

Optional: to show your own tester names in the setup screen, create `web_session\web\testers.json` with a JSON list, e.g. `["Tester A", "Tester B"]`. It is ignored by git.

## 6. Analyze

From the project folder:

```powershell
python eeg_analysis.py --session <session_id> --data-dir web_session/recordings --out-dir web_session/out
```

For single-mode sessions (one block of one mode), use `python web_session/single_summary.py --session <session_id>` instead.

To watch the signal live during a session, run `python web_session/live_view.py` (see [web_session/LIVE_VIEW_GUIDE.md](web_session/LIVE_VIEW_GUIDE.md)).

## Common problems

| Problem | Fix |
|---|---|
| "No EEG stream found" | BlueMuse isn't streaming yet, or the Muse is connected to the phone app. Close the Muse app on the phone and click Start Streaming. |
| `pylsl` can't find liblsl | `pip install --force-reinstall pylsl`. Recent wheels include the library. |
| EEG packets fail to decode | Check `pip show bitstring`: it must be below 4.2. |
| `python` not recognized | Python wasn't added to PATH. Reinstall with the PATH box ticked, or use `py` instead of `python`. |
| Port 8765 already in use | Another recorder is still running. Close it, or start with `python recorder.py --port 8770`. |
