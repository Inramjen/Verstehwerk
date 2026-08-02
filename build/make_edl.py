#!/usr/bin/env python3
"""Build an Edit-Decision-List (EDL) mapping the German voiceover script to
available Higgsfield clips + fallback stills, with scene changes every <=~9s."""
import json

TOTAL_AUDIO = 633.993243  # seconds, from ffprobe on verstehwerk1_1.m4a
CLIP_DUR = 8.041667       # each Higgsfield clip's native duration
MAX_SHOT = 9.0            # no single static shot may exceed this (scene change >= every 8s)
MIN_SHOT = 3.0            # avoid absurdly short flashes

with open("/home/user/Verstehwerk/build/script.txt", encoding="utf-8") as f:
    paragraphs = [line.strip() for line in f if line.strip()]

assert len(paragraphs) == 15, len(paragraphs)

word_counts = [len(p.split()) for p in paragraphs]
total_words = sum(word_counts)
raw_durations = [TOTAL_AUDIO * wc / total_words for wc in word_counts]

# clip mapping: paragraph index -> clip file (relative to assets/clips) or None
CLIPS_DIR = "assets/clips"
clip_map = {
    0: "01_intro_nachtbett.mp4",
    1: "02_kindheit_bezugsperson.mp4",
    2: None,   # "Lass uns eintauchen" - short transition
    3: "03_anzeichen1_fass_ohne_boden.mp4",
    4: None,   # Anzeichen 2 clip not available -> stills
    5: "05_anzeichen3_katastrophen_stress.mp4",
    6: None,   # Anzeichen 4 clip not available -> stills
    7: "08_anzeichen5_selbstwert_split.mp4",
    8: "09_anzeichen6_idealisierung.mp4",
    9: None,   # Anzeichen 7 clip not available -> stills
    10: None,  # Hoffnung / Bewusstheit
    11: None,  # Bowlby Zitat
    12: None,  # Dankbarkeit
    13: None,  # Unbequeme Wahrheit
    14: "10_outro_wachstum_cta.mp4",
}

# For paragraphs without a dedicated clip, borrow still frames (by timestamp offset
# in seconds) from the thematically closest available clip, cycling through a couple
# of offsets to get scene variation (different crop/zoom counts as a "scene change").
STILL_SOURCE = {
    2:  [("01_intro_nachtbett.mp4", 2.0), ("01_intro_nachtbett.mp4", 6.0)],
    4:  [("01_intro_nachtbett.mp4", 6.0), ("03_anzeichen1_fass_ohne_boden.mp4", 2.0), ("03_anzeichen1_fass_ohne_boden.mp4", 6.0)],
    6:  [("03_anzeichen1_fass_ohne_boden.mp4", 6.0), ("05_anzeichen3_katastrophen_stress.mp4", 2.0), ("05_anzeichen3_katastrophen_stress.mp4", 6.0)],
    9:  [("02_kindheit_bezugsperson.mp4", 2.0), ("01_intro_nachtbett.mp4", 4.0)],
    10: [("10_outro_wachstum_cta.mp4", 1.0), ("08_anzeichen5_selbstwert_split.mp4", 1.0)],
    11: [("02_kindheit_bezugsperson.mp4", 6.0), ("01_intro_nachtbett.mp4", 1.0)],
    12: [("10_outro_wachstum_cta.mp4", 4.0), ("10_outro_wachstum_cta.mp4", 7.0)],
    13: [("09_anzeichen6_idealisierung.mp4", 6.0), ("08_anzeichen5_selbstwert_split.mp4", 6.0)],
}

def split_into_shots(duration, n_hint=None):
    """Split a duration into a list of shot lengths, each <= MAX_SHOT, each >= MIN_SHOT."""
    if duration <= MAX_SHOT:
        return [duration]
    n = max(2, round(duration / (MAX_SHOT - 1.0))) if n_hint is None else n_hint
    base = duration / n
    return [base] * n

MOTIONS = ["zoom_in", "zoom_out", "pan_h", "pan_v"]

edl = []
motion_toggle = 0
for i, para in enumerate(paragraphs):
    dur = raw_durations[i]
    clip = clip_map[i]
    shots = []
    if clip:
        remainder = dur - CLIP_DUR
        shots.append({"type": "clip", "src": f"{CLIPS_DIR}/{clip}", "dur": round(CLIP_DUR, 3)})
        if remainder > 0.5:
            still_lens = split_into_shots(remainder)
            # freeze on the LAST frame of the clip itself for continuity
            for sl in still_lens:
                motion = MOTIONS[motion_toggle % len(MOTIONS)]
                motion_toggle += 1
                shots.append({
                    "type": "still", "src": f"{CLIPS_DIR}/{clip}", "at": CLIP_DUR - 0.1,
                    "dur": round(sl, 3), "motion": motion
                })
        elif remainder < -0.2:
            # paragraph shorter than the clip itself (rare) -> trim clip to paragraph length
            shots = [{"type": "clip_trim", "src": f"{CLIPS_DIR}/{clip}", "dur": round(dur, 3)}]
    else:
        sources = STILL_SOURCE[i]
        still_lens = split_into_shots(dur)
        # cycle through sources (and vary motion) so framing changes each shot
        for j, sl in enumerate(still_lens):
            src, at = sources[j % len(sources)]
            motion = MOTIONS[motion_toggle % len(MOTIONS)]
            motion_toggle += 1
            shots.append({
                "type": "still", "src": f"{CLIPS_DIR}/{src}", "at": at,
                "dur": round(sl, 3), "motion": motion
            })

    edl.append({
        "index": i,
        "text": para,
        "target_duration": round(dur, 3),
        "shots": shots,
    })

# sanity: total duration should match TOTAL_AUDIO closely
computed_total = sum(s["dur"] for p in edl for s in p["shots"])
print(f"Target total: {TOTAL_AUDIO:.3f}s, computed total: {computed_total:.3f}s, diff: {TOTAL_AUDIO-computed_total:.3f}s")

with open("/home/user/Verstehwerk/build/edl.json", "w", encoding="utf-8") as f:
    json.dump(edl, f, ensure_ascii=False, indent=2)

print(f"Wrote {len(edl)} paragraphs, {sum(len(p['shots']) for p in edl)} total shots.")
