#!/usr/bin/env python3
"""Sandbox-only 40s smoke test for the fixed assembly pipeline in
render_shots.py.

This environment does not have the original assets/clips/*.mp4 or the
voiceover audio (they are gitignored and were never part of this repo
checkout). The only real media file present is
output/verstehwerk_video_compressed.mp4 (the previous, buggy full render).
To validate the *mechanism* of the fix (normalization, exact frame counts,
concat/xfade single-pass assembly) without generating any new imagery, this
script cuts a handful of real sub-segments and real still frames out of
that one existing file and feeds them through the exact same assemble()
function real production shots will go through. No audio is muxed here -
this is a video-only technical check, not a preview of the real edit.
"""
import os
import subprocess

from render_shots import assemble

ROOT = "/home/user/Verstehwerk"
os.chdir(ROOT)

SRC = "output/verstehwerk_video_compressed.mp4"
TMP = "build/test_src"
os.makedirs(TMP, exist_ok=True)

# Pull two real ~7s sub-clips out of the existing render for the "clip" shots.
sub_clips = [("clipA.mp4", 40.0), ("clipB.mp4", 300.0)]
for name, at in sub_clips:
    out = f"{TMP}/{name}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "warning", "-ss", str(at), "-i", SRC,
         "-t", "7.0", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         out],
        check=True,
    )

SHOT_DUR = 40.0 / 6.0  # 6 shots covering exactly 40s
shots = [
    {"type": "clip", "src": f"{TMP}/clipA.mp4", "dur": round(SHOT_DUR, 3)},
    {"type": "still", "src": SRC, "at": 120.0, "dur": round(SHOT_DUR, 3), "motion": "zoom_in"},
    {"type": "still", "src": SRC, "at": 200.0, "dur": round(SHOT_DUR, 3), "motion": "zoom_out"},
    {"type": "clip", "src": f"{TMP}/clipB.mp4", "dur": round(SHOT_DUR, 3)},
    {"type": "still", "src": SRC, "at": 400.0, "dur": round(SHOT_DUR, 3), "motion": "pan_h"},
    {"type": "still", "src": SRC, "at": 480.0, "dur": round(SHOT_DUR, 3), "motion": "pan_v"},
]
# force the last (still->still) boundary to be the crossfade one, matching
# "roughly every 3rd" for this short 5-boundary sample
assert abs(sum(s["dur"] for s in shots) - 40.0) < 0.01

os.makedirs("output", exist_ok=True)
cmd = assemble(shots, audio_path=None, out_path="output/transition_test.mp4", mux_audio=False)
print("ffmpeg command:", " ".join(cmd))
