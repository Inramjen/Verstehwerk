#!/usr/bin/env python3
"""Render the full video from build/edl.json in a single ffmpeg pass.

Root cause of the ~8s boundary stutter in the old pipeline:
  1. Each shot used to be encoded to its own standalone mp4 (own PTS
     starting at 0, own keyframe) and joined afterwards with the concat
     demuxer. Segment lengths came from `-t <seconds>` on a fractional
     duration (e.g. 7.627s), which is not an integer number of frames at
     the target fps -> the encoder/demuxer had to silently drop or
     duplicate a frame at almost every cut.
  2. The still-image Ken Burns effect for "zoom out" jumped straight to
     zoom=1.15 on its very first frame (`if(eq(on,0),1.15,...)`) instead
     of easing into it - a hard visual pop at the start of every other
     still shot, landing right on the ~8s scene-change cadence.
  3. The zoom increment (0.0015/frame) saturated against the old 1.15 cap
     well before a shot's ~7-8s ran out, so the picture went motionless
     for the remainder of the shot ("wirkt zu statisch").

Fix: every shot (clip or still) is decoded as its own ffmpeg input, but
normalized (scale/pad to 1920x1080, fps=30, format=yuv420p, setsar=1,
setpts=PTS-STARTPTS) and frame-trimmed to an *exact* integer frame count
inside a single filter_complex graph, then joined with concat (clean cut)
or xfade (soft crossfade) into ONE continuous timeline with exactly one
final video encode. The original audio stream is only ever `-c:a copy`d
in, never re-encoded or re-timed.
"""
import json
import os
import subprocess

ROOT = "/home/user/Verstehwerk"
os.chdir(ROOT)

W, H, FPS = 1920, 1080, 30
ZMAX = 1.07  # per spec: max ~107% zoom
XFADE_DUR = 0.3  # 0.25-0.35s soft crossfade
XFADE_EVERY = 3  # roughly every 3rd eligible boundary gets a crossfade


def nframes(dur, fps=FPS):
    return max(1, round(dur * fps))


def extract_still_frame(src, at, out_jpg):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "warning", "-ss", str(at), "-i", src,
         "-frames:v", "1", "-update", "1", "-q:v", "2", out_jpg],
        check=True,
    )


def motion_filter(motion, n):
    """Continuous, full-duration Ken Burns expression: starts and ends
    exactly where the linear ramp says (no instantaneous jump), capped at
    ZMAX, spans the whole shot so it never freezes early."""
    d_last = max(n - 1, 1)
    if motion == "zoom_in":
        z = f"min(1+({ZMAX - 1})*on/{d_last},{ZMAX})"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out":
        z = f"max({ZMAX}-({ZMAX - 1})*on/{d_last},1.0)"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "pan_h":
        z = "1.04"
        shift = "iw*0.02"
        x = f"(iw/2-(iw/zoom/2))-({shift})/2+({shift})*on/{d_last}"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "pan_v":
        z = "1.04"
        shift = "ih*0.02"
        x = "iw/2-(iw/zoom/2)"
        y = f"(ih/2-(ih/zoom/2))-({shift})/2+({shift})*on/{d_last}"
    else:
        raise ValueError(motion)
    return z, x, y


def pick_crossfade_boundaries(shots):
    """A boundary i (between shots[i] and shots[i+1]) is eligible for a
    soft crossfade only if the outgoing shot is a still: stills are
    synthetic Ken Burns renders, so they can always supply XFADE_DUR of
    extra hold frames on their own tail without borrowing footage from
    anywhere else. Roughly every XFADE_EVERY-th eligible boundary gets one;
    the rest stay clean cuts, matching the "mostly clean cuts" spec."""
    eligible = [i for i in range(len(shots) - 1) if shots[i]["type"] == "still"]
    chosen = set(eligible[XFADE_EVERY - 1::XFADE_EVERY])
    return chosen


def assemble(shots, audio_path, out_path, extra_ffmpeg_args=None, mux_audio=True):
    xfade_boundaries = pick_crossfade_boundaries(shots)
    pad_frames = nframes(XFADE_DUR)

    # shots needing an extended tail (their own render gets padded so the
    # crossfade "eats" exactly the padding back out -> total duration of
    # the pair is unchanged)
    padded_n = {}
    for i in range(len(shots)):
        n = nframes(shots[i]["dur"])
        if i in xfade_boundaries:
            n += pad_frames
        padded_n[i] = n

    inputs = []
    frags = []
    labels = []
    input_count = 0  # ffmpeg -i index, one per shot (not len(inputs)!)
    os.makedirs("build/frames", exist_ok=True)
    for i, s in enumerate(shots):
        n = padded_n[i]
        lbl = f"n{i}"
        idx = input_count
        if s["type"] in ("clip", "clip_trim"):
            inputs += ["-i", s["src"]]
            frags.append(
                f"[{idx}:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},setsar=1,fps={FPS},format=yuv420p,"
                f"trim=start_frame=0:end_frame={n},setpts=PTS-STARTPTS,settb=1/{FPS}[{lbl}]"
            )
        elif s["type"] == "still":
            frame = f"build/frames/f_{i:03d}.jpg"
            extract_still_frame(s["src"], s["at"], frame)
            dur_in = n / FPS + 1.0
            inputs += ["-loop", "1", "-t", f"{dur_in:.3f}", "-i", frame]
            z, x, y = motion_filter(s["motion"], n)
            frags.append(
                f"[{idx}:v]scale={int(W * 1.3)}:{int(H * 1.3)}:force_original_aspect_ratio=increase,"
                f"crop={int(W * 1.3)}:{int(H * 1.3)},setsar=1,"
                f"zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={W}x{H}:fps={FPS},"
                f"format=yuv420p,trim=start_frame=0:end_frame={n},"
                f"setpts=PTS-STARTPTS,settb=1/{FPS}[{lbl}]"
            )
        else:
            raise ValueError(s["type"])
        input_count += 1
        labels.append(lbl)

    chain = []
    acc = labels[0]
    acc_dur = padded_n[0] / FPS
    for i in range(1, len(shots)):
        this_dur = padded_n[i] / FPS
        nxt = labels[i]
        out_lbl = f"acc{i}"
        if (i - 1) in xfade_boundaries:
            offset = acc_dur - XFADE_DUR
            chain.append(
                f"[{acc}][{nxt}]xfade=transition=fade:duration={XFADE_DUR}:"
                f"offset={offset:.3f},settb=1/{FPS}[{out_lbl}]"
            )
            acc_dur = acc_dur + this_dur - XFADE_DUR
        else:
            chain.append(f"[{acc}][{nxt}]concat=n=2:v=1:a=0,settb=1/{FPS}[{out_lbl}]")
            acc_dur = acc_dur + this_dur
        acc = out_lbl

    filter_complex = ";".join(frags + chain)

    cmd = ["ffmpeg", "-y", "-loglevel", "warning"] + inputs
    if mux_audio:
        audio_idx = input_count
        cmd += ["-i", audio_path]
    cmd += ["-filter_complex", filter_complex, "-map", f"[{acc}]"]
    if mux_audio:
        cmd += ["-map", f"{audio_idx}:a", "-c:a", "copy"]
    cmd += ["-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p"]
    if extra_ffmpeg_args:
        cmd += extra_ffmpeg_args
    cmd += [out_path]

    subprocess.run(cmd, check=True)
    return cmd


if __name__ == "__main__":
    edl = json.load(open("build/edl.json", encoding="utf-8"))
    all_shots = [s for p in edl for s in p["shots"]]
    AUDIO_PATH = "assets/audio/verstehwerk1_1.m4a"
    OUT_PATH = "output/verstehwerk_video.mp4"
    if not os.path.exists(AUDIO_PATH):
        raise SystemExit(
            f"Missing source audio at {AUDIO_PATH} - this environment only "
            f"has the already-rendered output/verstehwerk_video_compressed.mp4, "
            f"not the original clips/audio. Run this script where assets/clips/*.mp4 "
            f"and {AUDIO_PATH} are actually present."
        )
    os.makedirs("output", exist_ok=True)
    assemble(all_shots, AUDIO_PATH, OUT_PATH)
    print(f"Done -> {OUT_PATH}")
