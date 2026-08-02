# TTS Dataset Auto-Chunker

Splits TTS-generated `.mp3` clips longer than 6 seconds into shorter chunks,
cutting at detected pauses (silence) instead of mid-word, for building a
speech-detection dataset.

## Rules

- Clips **≤ 6s**: left untouched, copied as-is (one data point).
- Clips **> 6s**: split at the first detected pause found at least 3s into the
  remaining audio.
  - If no pause exists before the 6s mark, the max bound is relaxed (keeps
    scanning forward) so the minimum 3s per chunk is never violated by a
    forced mid-word cut.
  - If a chunk ends up over 6s because of that, or if a clip has no pauses at
    all, it's still written out but flagged in the manifest for manual review.
- The final leftover tail after the last pause-cut is dropped if it's under
  3s (too short to be a useful data point). A whole clip that was never split
  (≤ 6s from the start) is never dropped, no matter how short.

## Setup

Requires Python 3 and `ffmpeg` on your system `PATH`.

### Linux

```bash
# ffmpeg is a system binary, not a Python package — install it system-wide
sudo apt install ffmpeg   # macOS: brew install ffmpeg

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Windows

Install `ffmpeg` first (PowerShell, run as your normal user):

```powershell
winget install ffmpeg
```

If you don't have `winget`, download a build from
[ffmpeg.org](https://ffmpeg.org/download.html#build-windows), unzip it
somewhere permanent (e.g. `C:\ffmpeg`), and add its `bin` folder to your
`PATH` (Settings → System → About → Advanced system settings → Environment
Variables → edit `Path` → add `C:\ffmpeg\bin`). Open a **new** terminal
afterwards so the updated `PATH` takes effect.

Verify it worked:

```powershell
ffmpeg -version
```

Then set up the venv (Command Prompt or PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

> If `python`/`py` isn't recognized, install Python from
> [python.org](https://www.python.org/downloads/) and make sure "Add
> python.exe to PATH" is checked during install.

> Note: on Python 3.13+, `pydub` needs the `audioop` module, which was
> removed from the standard library. `requirements.txt` already pulls in the
> `audioop-lts` backport to cover this — no extra steps needed.

## Usage

```bash
source .venv/bin/activate    # Windows: .venv\Scripts\activate
python split_tts_dataset.py --input-dir ./documents --output-dir ./chunks
```

`--input-dir` is a flat folder of `.mp3` files (not searched recursively).
`--output-dir` is created if it doesn't exist; the source folder is never
modified.

### Options

| Flag | Default | Meaning |
|---|---|---|
| `--min-chunk-sec` | `3.0` | Minimum chunk length in seconds |
| `--max-chunk-sec` | `6.0` | Maximum chunk length in seconds |
| `--min-silence-len-ms` | `300` | Minimum gap duration to count as a pause |
| `--silence-thresh-offset` | `-16.0` | dBFS offset from each clip's average loudness used as the silence threshold |
| `--manifest` | `manifest.csv` | Manifest filename, written inside `--output-dir` |

## Output

- One `.mp3` per chunk (or a copy of the original for untouched clips) in
  `--output-dir`, named `{original_stem}_chunk{NN}.mp3`.
- `manifest.csv` in `--output-dir` with one row per chunk (including dropped
  ones), columns:

  | Column | Meaning |
  |---|---|
  | `source_file` | original filename in `--input-dir` |
  | `output_file` | filename written to `--output-dir` (empty if dropped) |
  | `chunk_index` | 0-based chunk number within the source file |
  | `start_ms` / `end_ms` | chunk boundaries in the source audio |
  | `duration_ms` | chunk length |
  | `cut_reason` | `kept_whole`, `pause_cut`, `final_remainder`, or `no_pause_fallback` |
  | `flagged_for_review` | `True` if the chunk exceeds 6s (no pause found in time) |
  | `dropped` | `True` if a leftover tail was under 3s and excluded from the output |

## After running

Check the manifest for `flagged_for_review=True` rows and listen to those
chunks — it means no pause was found within the normal window, so the cut
landed later than intended (or not at all). If that happens on real speech
that clearly has a pause the script missed, try loosening detection:

```bash
python split_tts_dataset.py --input-dir ./documents --output-dir ./chunks \
  --silence-thresh-offset -12 --min-silence-len-ms 200
```
