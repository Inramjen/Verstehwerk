#!/usr/bin/env python3
"""Render every shot in edl.json into an individual normalized mp4 segment
(1280x720, 24fps, yuv420p, no audio) under build/shots/, then write a
concat list file for ffmpeg's concat demuxer."""
import json
import subprocess
import os

ROOT = "/home/user/Verstehwerk"
os.chdir(ROOT)
os.makedirs("build/frames", exist_ok=True)
os.makedirs("build/shots", exist_ok=True)

edl = json.load(open("build/edl.json", encoding="utf-8"))

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"CMD FAILED: {' '.join(cmd)}\n{r.stderr[-2000:]}")

concat_lines = []
shot_no = 0
for p in edl:
    for s in p["shots"]:
        out = f"build/shots/shot_{shot_no:03d}.mp4"
        if s["type"] in ("clip", "clip_trim"):
            run([
                "ffmpeg", "-y", "-i", s["src"], "-t", str(s["dur"]),
                "-vf", "scale=1280:720,fps=24,format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                out, "-loglevel", "error",
            ])
        elif s["type"] == "still":
            frame = f"build/frames/f_{shot_no:03d}.jpg"
            run([
                "ffmpeg", "-y", "-ss", str(s["at"]), "-i", s["src"],
                "-frames:v", "1", "-q:v", "2", frame, "-loglevel", "error",
            ])
            if s["zoom"] == "in":
                zexpr = "min(zoom+0.0015,1.15)"
            else:
                zexpr = "if(eq(on,0),1.15,max(zoom-0.0015,1.0))"
            run([
                "ffmpeg", "-y", "-loop", "1", "-i", frame,
                "-vf", f"scale=-2:1440,zoompan=z='{zexpr}':d=1:"
                       f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1280x720:fps=24,format=yuv420p",
                "-t", str(s["dur"]), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", out, "-loglevel", "error",
            ])
        else:
            raise ValueError(s["type"])
        concat_lines.append(f"file '{os.path.abspath(out)}'")
        shot_no += 1
        print(f"rendered shot {shot_no}/80: {s['type']} {s['dur']:.2f}s -> {out}")

with open("build/concat_list.txt", "w") as f:
    f.write("\n".join(concat_lines) + "\n")

print(f"Done. {shot_no} shots rendered.")
