#!/usr/bin/env python3
"""
Split TTS-generated mp3 clips longer than a max duration into shorter chunks,
cutting on detected pauses (silence) so speech isn't cut mid-word.

Requires: pydub (pip install pydub) and ffmpeg (with mp3/libmp3lame support) on PATH.
"""

import argparse
import csv
import shutil
import sys
from pathlib import Path

from pydub import AudioSegment
from pydub.silence import detect_silence


def find_next_pause(silences, after_ms):
    """First (start, end) silence interval with start >= after_ms, or None."""
    for start, end in silences:
        if start >= after_ms:
            return start, end
    return None


def split_audio(audio, min_chunk_ms, max_chunk_ms, min_silence_len_ms, silence_thresh):
    """Yield (start_ms, end_ms, cut_reason) spans covering the whole clip."""
    total_ms = len(audio)

    if total_ms <= max_chunk_ms:
        yield 0, total_ms, "kept_whole"
        return

    silences = detect_silence(
        audio, min_silence_len=min_silence_len_ms, silence_thresh=silence_thresh
    )

    cursor = 0
    while total_ms - cursor > max_chunk_ms:
        window_start = cursor + min_chunk_ms
        pause = find_next_pause(silences, window_start)

        if pause is None:
            # No pause anywhere in the remainder: stop splitting, let the
            # remainder be exported as the final chunk (may exceed max).
            break

        pause_start, pause_end = pause
        cut_point = min((pause_start + pause_end) // 2, total_ms)
        yield cursor, cut_point, "pause_cut"
        cursor = cut_point

    yield cursor, total_ms, "final_remainder" if cursor > 0 else "no_pause_fallback"


def process_file(path, out_dir, min_chunk_ms, max_chunk_ms, min_silence_len_ms,
                  silence_thresh_offset):
    audio = AudioSegment.from_file(path)
    total_ms = len(audio)

    if total_ms <= max_chunk_ms:
        out_path = out_dir / path.name
        shutil.copy2(path, out_path)
        return [{
            "source_file": path.name,
            "output_file": out_path.name,
            "chunk_index": 0,
            "start_ms": 0,
            "end_ms": total_ms,
            "duration_ms": total_ms,
            "cut_reason": "kept_whole",
            "flagged_for_review": False,
            "dropped": False,
        }]

    silence_thresh = audio.dBFS + silence_thresh_offset
    rows = []
    for idx, (start_ms, end_ms, cut_reason) in enumerate(
        split_audio(audio, min_chunk_ms, max_chunk_ms, min_silence_len_ms, silence_thresh)
    ):
        duration_ms = end_ms - start_ms

        # A trailing remainder left over after at least one pause-cut is too
        # short to be a useful data point on its own; drop it rather than
        # writing an under-length chunk.
        if cut_reason == "final_remainder" and duration_ms < min_chunk_ms:
            rows.append({
                "source_file": path.name,
                "output_file": "",
                "chunk_index": idx,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": duration_ms,
                "cut_reason": cut_reason,
                "flagged_for_review": False,
                "dropped": True,
            })
            continue

        out_name = f"{path.stem}_chunk{idx:02d}.mp3"
        out_path = out_dir / out_name
        chunk = audio[start_ms:end_ms]
        chunk.export(out_path, format="mp3")

        flagged = cut_reason == "no_pause_fallback" or duration_ms > max_chunk_ms
        rows.append({
            "source_file": path.name,
            "output_file": out_name,
            "chunk_index": idx,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_ms": duration_ms,
            "cut_reason": cut_reason,
            "flagged_for_review": flagged,
            "dropped": False,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(
        description="Split long TTS mp3 clips into pause-aligned chunks for a "
                     "speech-detection dataset."
    )
    parser.add_argument("--input-dir", required=True, type=Path,
                         help="Folder containing source .mp3 files (flat, non-recursive).")
    parser.add_argument("--output-dir", required=True, type=Path,
                         help="Folder to write chunked/copied output files into.")
    parser.add_argument("--min-chunk-sec", type=float, default=3.0)
    parser.add_argument("--max-chunk-sec", type=float, default=6.0)
    parser.add_argument("--min-silence-len-ms", type=int, default=300,
                         help="Minimum gap duration to count as a pause.")
    parser.add_argument("--silence-thresh-offset", type=float, default=-16.0,
                         help="dBFS offset from each clip's average loudness used "
                              "as the silence threshold.")
    parser.add_argument("--manifest", type=Path, default=Path("manifest.csv"),
                         help="CSV manifest filename, written inside --output-dir.")
    args = parser.parse_args()

    if not args.input_dir.is_dir():
        print(f"error: input dir not found: {args.input_dir}", file=sys.stderr)
        sys.exit(1)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    min_chunk_ms = int(args.min_chunk_sec * 1000)
    max_chunk_ms = int(args.max_chunk_sec * 1000)

    mp3_files = sorted(args.input_dir.glob("*.mp3"))
    if not mp3_files:
        print(f"no .mp3 files found in {args.input_dir}", file=sys.stderr)
        sys.exit(1)

    all_rows = []
    files_split = 0
    for path in mp3_files:
        rows = process_file(
            path, args.output_dir, min_chunk_ms, max_chunk_ms,
            args.min_silence_len_ms, args.silence_thresh_offset,
        )
        if len(rows) > 1 or rows[0]["cut_reason"] != "kept_whole":
            files_split += 1
        all_rows.extend(rows)

    manifest_path = args.output_dir / args.manifest
    with open(manifest_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "source_file", "output_file", "chunk_index", "start_ms", "end_ms",
            "duration_ms", "cut_reason", "flagged_for_review", "dropped",
        ])
        writer.writeheader()
        writer.writerows(all_rows)

    flagged = sum(1 for r in all_rows if r["flagged_for_review"])
    dropped = sum(1 for r in all_rows if r["dropped"])
    written = len(all_rows) - dropped
    print(f"processed {len(mp3_files)} files -> {written} chunks written, "
          f"{dropped} dropped (under {args.min_chunk_sec}s) "
          f"({files_split} files split, {flagged} flagged for review)")
    print(f"manifest written to {manifest_path}")


if __name__ == "__main__":
    main()
