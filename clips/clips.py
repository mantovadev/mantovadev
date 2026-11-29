#!/usr/bin/env python3
"""clips.py: clipping pipeline for talk recordings, one command-line tool.

Standard library only. Runs on Python 3.9. Needs ffmpeg (with libass) and
whisper-cli on PATH. See clips/README.md for the overview and the SKILL.md files
in clips/skills/ for how and when to run each step. Everything a run produces goes
in clips/work/<event>/ (gitignored).

Subcommands:
  ingest      link or remux the recording to source.mp4, extract audio.wav
  transcribe  run whisper.cpp and derive transcript.json
  render      print the transcript as numbered, mm:ss-stamped lines
  preview     place the cut of new candidates and render a review file
  choose      mark candidates chosen and move their cut edges
  status      print each candidate: range, edges, preview, text
  cut         cut a chosen clip and align its words for the captions
  tighten     shorten long pauses and drop stretches inside a cut clip
  edit        write a timeline to fine-tune the cut in a video editor (optional)
  burn        render the final vertical clip with captions
  cover       draw a cover still for a finished clip
  join        join finished clips (any events) into a montage, optionally with an end card

Run `clips.py <subcommand> --help` for each subcommand's options.
"""

import argparse
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import textwrap
from pathlib import Path
from urllib.parse import unquote, urlparse
from typing import NoReturn, Optional

# ---------------------------------------------------------------- tuning

# transcribe: end-time clamp. Whisper word end times absorb the silence that
# follows the word, so a raw end can lie far past the spoken word. Each
# word's end is clamped to the earliest of: its own raw end, the next word's
# start, and its own start + 1.5s.
WORD_END_CLAMP_MS = 1500.0
# transcribe / render / status: a sentence repeated this many times in a row is flagged as
# likely invented (whisper loops over noise, applause or a pause).
SUSPECT_REPEAT = 3

# preview: candidate duration limits (status warns outside them), and edge placement.
TOO_SHORT_S = 15.0      # shorter works only as a piece of a montage
TOO_LONG_S = 60.0       # the finished clip
RAW_TOO_LONG_S = 120.0  # the cut itself may run longer, if tighten then drops stretches from it
MAX_LEAD = 0.35
MAX_TAIL = 0.45
# What counts as a pause (ffmpeg silencedetect). The right noise floor depends on the
# room: raise it (e.g. -30dB) for a noisy room, lower it for a quiet one.
SILENCE_NOISE_DB = -35
SILENCE_NOISE = f"{SILENCE_NOISE_DB}dB"
SILENCE_MIN_S = 0.4
PREVIEW_PAD = 5.0
PHRASE_SEARCH_S = 30.0  # --start-at / --end-after look this far around the current cut
PREVIEW_CAPTION_WORDS = 10
# preview / choose: each cut edge is checked against a fresh alignment of the audio around
# it (the same whisper DTW run cut uses): word times in the full transcript are off by
# up to a second, more where whisper split the talk into even one-second segments.
EDGE_PAD = 5.0      # seconds of audio aligned on each side of an edge's rough time
EDGE_NEAR = 3.0     # the edge's words must be found this close to the rough time
EDGE_MATCH = 3      # words matched at that end of the quote (fewer if they are not found)
EDGE_GUARD = 0.05   # with no pause at an edge, the cut sits this far from the next word

# cut: word timing for the captions. DTW token times tend to land a little after the
# audible word onset, so they are pulled earlier by DTW_LEAD. The first word
# of each whisper segment uses the segment start instead, which sits right on
# the speech onset after a pause.
DTW_LEAD = 0.12
MIN_WORD = 0.08          # minimum spacing between consecutive word starts
LAST_WORD_HOLD = 0.6     # how long the final word of a chunk stays if nothing follows

# burn: chunking. A chunk is what is on screen at once.
CAPTION_LINE_H = 1.0    # line height, as a share of the font size (libass: about the font size)
GAP_BREAK = 0.45        # a pause this long always starts a new chunk
BREAK_AFTER = ".?!;:"   # punctuation that ends a chunk
STRIP_PUNCT = ".,;:"    # punctuation not shown on screen ("?" and "!" stay)

# tighten: pauses inside a cut clip are shortened, never removed whole. A pause is a
# quiet run found by silencedetect on the clip itself. Its floor is louder than preview's:
# a room rarely gets down to SILENCE_NOISE between words, and a run this quiet for
# --min-pause seconds is still no word. Drops keep looking for their edges from
# SILENCE_NOISE up, like preview.
TIGHT_FLOOR_DB = -25
TIGHT_DETECT_S = 0.15       # shortest quiet run silencedetect reports for tighten
TIGHT_MERGE_S = 0.03        # quiet runs split by a click shorter than this count as one
# A clip should move: a pause keeps about a third of a second, a little more after a
# sentence. The shortest pauses are speech rhythm and stay as they are. Defaults of
# tighten --min-pause and --keep.
TIGHT_MIN_PAUSE = 0.4       # shorter pauses are speech rhythm and stay as they are
TIGHT_GAP = 0.28            # what a pause is shortened to inside a sentence
TIGHT_SENTENCE_EXTRA = 0.10 # ... plus this after a word ending in . ? !
TIGHT_HEAD = 0.6            # share of the kept gap left right after the previous word
                            # (consonant release, room tail); the rest leads into the next word
TIGHT_MIN_CUT = 0.10        # do not bother splicing for less than this
TIGHT_FADE = 0.025          # audio fade on each side of a splice: hides clicks, softens the room tone jump
# tighten --drop: each edge of a dropped stretch moves onto the pause nearest to the start
# of the word after that edge, searched this far before and after it.
DROP_BACK = 0.6
DROP_AHEAD = 0.3
# Where the room is noisy (Q&A, audience) a pause does not get below the floor. A drop
# edge that finds no pause tries again at these louder floors.
DROP_NOISE_LADDER = (-30, -25)
DROP_SEP = " ... "          # --drop "ID=first words ... last words"
# A-B in seconds: --drop "ID=12.4-14.5" (clip seconds), burn --mute and --tone (final clip seconds)
STRETCH_RE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")
# Sound between two words that no word covers: a hesitation whisper left out, or speech
# past the last word. Reported, never cut on its own.
UNTRANSCRIBED_MIN_S = 0.7   # less is often a long word (numbers: "494") whose end is estimated short
FILLER_KEEP = 0.05          # left before the next word

# burn: loudness, in LUFS (the loudness unit the platforms normalize to; -14 is what
# YouTube plays at). Every clip is brought to it, so clips and montage pieces match.
LOUDNESS_TARGET = -14
LOUDNESS_PEAK = -1.5     # true peak ceiling, dBTP

CANVAS_W, CANVAS_H = 1080, 1920   # output is always vertical
# Safe zone: TikTok and YouTube Shorts cover y < ~230 and y > ~1575 of the canvas with
# their UI, the action buttons x > ~905 from y ~1010 down, and crop ~56 px off each
# side on tall phones (measured on an iPhone). Everything a preset's layout places
# should stay inside.

# join: montage frame rate and audio fades at each join.
MONTAGE_FPS = 30
JOIN_FADE_IN = 0.08
JOIN_FADE_OUT = 0.12

# The built-in look, layout and language. A preset, presets/<name>/preset.json, overrides
# any of these keys ("style" and "layout" key by key; lists, like "images", whole), and can
# start from another preset with "extends". File names (glossary, logo, "file", "noise")
# are relative to the preset folder that names them. Fonts must be installed on the machine
# or be in clips/fonts/. Layout values are pixels on the 1080x1920 canvas, as in the design.
# Safe zone: everything placed should stay inside y 230..1575, and clear of x > 905 from
# y 1010 down (see CANVAS_W above).
BLOCKS = {                       # the animated background (see random_density_map and below)
    "on": False,
    "color": "2EC5B8",           # the blocks; the canvas is style.background
    "grain": 0,                  # specks on the blocks (stream/overlay/backgrounds.js "grain")
    "noise": None,               # grain image over the background, 1920x1080 (turned upright)
    "noise_opacity": 0.2,        # in overlay blend
    "grid": [20, 32],            # cells across and down
    "margin": 40,                # kept clear around the captions, the picture and cover labels
    "round_margin": [130, 160],  # images and texts: an ellipse this much wider and taller is kept clear
    "safe": None,                # [x, y, rx, ry]: an ellipse (e.g. the middle of a cover) kept clear
    "anchors": "edges",          # where dense spots go: "edges" (corners and sides) or "corners"
    "period": 4,                 # rows from one stripe to the next
    "wave": 0.4,                 # how far the stripes bend, in rows
    "phase": 0.8,                # where the stripes sit at offset 0, in rows
    "reach": [80, 50],           # how far the stripes can slide (x, % of a period) and bend (y, % of a wave)
    "ease": [0.19847, 0, 0.29771, 1],   # each move: a quick start, a long settle
    "gaps": [60],                # frames from one move to the next (one picked at random)
    "step": [60, 40],            # how far one move can go along x and y
    "map": [6, 10],              # the random density map: columns, rows
    "spots": [2, 3],             # how many dense spots
    "peak": [4, 8],              # their thickness, in tenths
    "radius": [0.6, 1.1],        # how far they spread (1: half the canvas)
}
PRESET = {
    "language": "en",            # whisper language of the talks
    "label": "",                 # what a finished clip of this look is called next to the main
                                 # look's: "Reel (Stack).mp4"; "" for the main look
    # tighten --fillers: whisper leaves out hesitations unless its prompt is full of them.
    # That second pass only locates them (words matching the pattern, lower case); the
    # captions keep the words file.
    "filler_prompt": "Um, uh, so, um, like, you know, uh, er, hmm, um.",
    "filler_pattern": r"^(u+h*m*|h*m+|e+r+m*)$",
    "glossary": None,            # names whisper keeps getting wrong, see load_glossary
    "logo": None,                # the end card's logo
    # the voice before the loudness target: brought to level (a gain), cleaned and evened
    # out (voice, an ffmpeg audio filter chain), its peaks held under peak dBFS by a clean
    # limiter, so the last step is one plain gain. Without it a quiet recording (a stream)
    # needs so much gain that loudnorm squashes the peaks itself, and they crackle.
    "audio": {
        "level": -16,
        "voice": "highpass=f=80,acompressor=threshold=-24dB:ratio=3:attack=5:release=150:makeup=2",
        "peak": -2.0,
    },
    # the camera's colour: a cast (a yellow room) is measured and taken out, this share of
    # it (0: never), when it is larger than threshold; slides and screens are left alone
    "picture": {"white_balance": 0.5, "threshold": 0.04, "max": 0.12},
    # the finished clip: encoded at crf with the colour converted sharply, the video
    # bitrate held so the file stays under max_mb
    "output": {"crf": 14, "max_mb": 20},
    "style": {                   # colours are RRGGBB
        "background": "111111",  # the canvas
        "font": "Arial",         # the font family: captions and labels in its Bold, texts in
                                 # their weight; the CLIPS_FONT environment variable overrides it
        "text": "FFFFFF",        # caption words
        "accent": "FFD23F",      # the box under the spoken word, cover labels
        "accent_text": "111111", # the word on the box, the cover subtitle
        "title_text": "111111",  # the cover title
        "uppercase": True,
    },
    "layout": {
        "clip": {                # burn
            "video": [0, 547, 1080, 704],   # the picture box: x, y, w, h
            # a second box for the screen (slides) next to the camera, or None:
            # {"box": [x, y, w, h], "colour": "RRGGBB"}, the screen whole inside it on that colour
            "screen": None,
            # a border inside the picture and screen boxes, or None: {"width": px, "colour": "RRGGBB"}
            "frame": None,
            # the camera brightened so the middle of the shot (the speaker) reaches target
            # (mean luma, 0..1), at most gamma max, or None. For a look whose slides are
            # elsewhere: a projection behind the speaker may burn out.
            "exposure": None,
            # [{"file", "x", "y", "align": left|center|right, "w" (default: the image's own),
            #   "anchor": top|bottom (follows that edge of a picture shorter than the box)}]
            "images": [],
            # [{"text" ({event}: YYYY-MM-DD), "weight" of the font (default Medium), "size",
            #   "colour", "x", "y" (top of the line box), "align", "line_height", "anchor"}]
            "texts": [],
            "captions": {
                "y": 1328,           # top of the line (and of the box); follows the picture's bottom
                "height": 61,        # the box
                "size": 48,          # em size, as in the design
                "center": 540,
                "max_width": 730,    # x 175..905: clear of the action buttons
                "gap": 10,           # between words
                "pad": 6,            # box past each side of the word
                "move": 0.2,         # seconds the box takes to slide to the next word
                "lead": 0.05,        # ... starting this much before the word
                "ease": [0.19847, 0, 0.29771, 1],
            },
            "blocks": dict(BLOCKS),
            "zoom_move": 0,          # --zoom: seconds to push in and out (0: a straight cut)
        },
        # A still for the platforms' cover picker. Profile grids crop a 9:16 cover to 3:4
        # and the Instagram feed to 4:5 (third-party figures, unverified): keep labels and
        # images inside y 300..1600.
        "cover": {
            "images": [],
            "title": {"x": 132, "y": 359, "size": 64, "line_height": 1.2, "pad": [32, 16],
                      "max_right": 948, "max_lines": 3},
            "subtitle": {"gap": 30, "size": 48, "line_height": 1.3, "pad": [32, 16]},
            # the frame box is kept clear; with a --photo, the safe ellipse keeps the middle clear
            "blocks": dict(BLOCKS, period=3, wave=0.2, spots=[3, 4], peak=[8, 12], radius=[0.45, 0.7],
                           anchors="corners", round_margin=[60, 90], safe=[540, 960, 480, 700]),
            # applied to a frame of the clip (not to --photo): lifts the shadows, keeps the
            # highlights, a little less orange, a little sharper
            "frame_filter": "curves=all='0/0 0.2/0.32 0.5/0.62 1/1',colortemperature=temperature=5800,"
                            "eq=saturation=1.08,unsharp=5:5:0.5",
            # where a frame of the clip goes (a --photo fills the canvas): [x, y, w, h], on the
            # canvas colour, its top and bottom fading into it over fade [top, bottom] px.
            # None: the frame fills the canvas too.
            "frame": {"box": [0, 600, 1080, 810], "fade": [180, 240]},
        },
        "card": {                # join's optional end card
            "duration": 3.0,     # seconds
            "fade": 0.3,         # fade in, seconds
            "logo_w": 760,
            "logo_y": 560,
            "lines_y": 865,      # first line; each next one line_step lower
            "line_size": 100,
            "line_step": 110,
            "sub_gap": 80,       # subtitle, this far below the last line's step
            "sub_size": 60,
            "link_y": 1450,
            "link_size": 76,
        },
    },
}


# ---------------------------------------------------------------- shared helpers

def fail(msg: str) -> NoReturn:
    print(f"clips.py: error: {msg}", file=sys.stderr)
    sys.exit(1)


def repo_root() -> Path:
    """The folder of this file: work/, models/ and presets/ live in it."""
    return Path(__file__).resolve().parent


def preset_folder(root: Path, name: str) -> Path:
    """A bare name is a folder in presets/, anything else a path."""
    folder = root / "presets" / name if not any(c in name for c in "/\\") else Path(name).resolve()
    if not (folder / "preset.json").is_file():
        fail(f"no preset.json in {folder}")
    return folder


def preset_dir(args, root: Path, work_dir: Optional[Path]) -> Optional[Path]:
    """--preset, else the one ingest recorded for the event (for join, the first piece's
    event)."""
    name = args.preset
    if not name:
        if work_dir is None:
            first = load_json(root / "work" / args.montage / "montage.json")["pieces"][0]
            work_dir = work_dir_for(root, first.partition(":")[0])
        info = work_dir / "ingest.json"
        name = info.is_file() and load_json(info).get("preset")
    if not name:
        return None
    return preset_folder(root, name)


def overlay(base: dict, given: dict, path: str = "") -> list:
    """Overlay given on base, key by key into nested objects. Returns the unknown keys."""
    unknown = []
    for key, value in given.items():
        if key not in base:
            unknown.append(path + key)
        elif isinstance(base[key], dict):
            if not isinstance(value, dict):
                unknown.append(f"{path}{key} (not an object)")
            else:
                unknown += overlay(base[key], value, f"{path}{key}.")
        else:
            base[key] = value
    return unknown


FILE_KEYS = ("glossary", "logo", "file", "noise")


def resolve_files(value, folder: Path):
    """The preset's file names made absolute, relative to the folder of its preset.json."""
    if isinstance(value, dict):
        return {k: (folder / v if k in FILE_KEYS and isinstance(v, str) else resolve_files(v, folder))
                for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_files(v, folder) for v in value]
    return value


def load_preset(folder: Path, seen=()):
    """Overlay folder/preset.json on PRESET, after the preset it extends."""
    given = load_json(folder / "preset.json")
    base = given.pop("extends", None)
    if base:
        parent = preset_folder(repo_root(), base)
        if parent in seen or parent == folder:
            fail(f"{folder / 'preset.json'}: \"extends\" goes round in a circle")
        load_preset(parent, seen + (folder,))
    unknown = overlay(PRESET, resolve_files(given, folder))
    if unknown:
        fail(f"{folder / 'preset.json'}: unknown keys: {', '.join(sorted(unknown))}")


def logo_input():
    """ffmpeg input arguments for the preset's logo; without one, a transparent pixel, so
    the filter graphs stay the same."""
    if PRESET["logo"]:
        return ["-i", str(PRESET["logo"])]
    return ["-f", "lavfi", "-i", "color=c=black@0:s=2x2:d=0.04,format=rgba"]


# ---------------------------------------------------------------- fonts
# burn and cover place each caption word and box themselves, so they need the width of
# the text libass will draw. This reads it from the font file: advance widths, no kerning
# (a few px off at most on a word, inside the box padding).

def fonts_dir() -> Optional[Path]:
    """clips/fonts/, if present: static copies of fonts that are not installed as such
    (e.g. a variable font libass cannot split into weights). Searched first, and passed to
    the ass filter as fontsdir."""
    folder = repo_root() / "fonts"
    return folder if folder.is_dir() else None


def font_search_dirs():
    own = fonts_dir()
    dirs = [own] if own else []
    home = Path.home()
    if sys.platform == "win32":
        dirs += [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
                 Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft" / "Windows" / "Fonts"]
    elif sys.platform == "darwin":
        dirs += [home / "Library" / "Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    else:
        dirs += [home / ".local" / "share" / "fonts", home / ".fonts", Path("/usr/share/fonts"),
                 Path("/usr/local/share/fonts")]
    return [d for d in dirs if d.is_dir()]


def _sfnt_tables(data: bytes, offset: int = 0) -> dict:
    count = struct.unpack(">H", data[offset + 4:offset + 6])[0]
    tables = {}
    for i in range(count):
        tag, _, start, length = struct.unpack(">4sIII", data[offset + 12 + 16 * i:offset + 28 + 16 * i])
        tables[tag.decode("latin-1")] = (start, length)
    return tables


def _sfnt_names(data: bytes, tables: dict) -> dict:
    """{name id: {lowercase texts}} from the name table, in every language (Arial Bold
    lists its Catalan name, "Arial Negreta", first): the Unicode records, and the Mac
    Roman ones, where older Apple fonts (Helvetica) keep their names."""
    start, _ = tables["name"]
    _, count, strings = struct.unpack(">HHH", data[start:start + 6])
    names = {}
    for i in range(count):
        pid, eid, _, nid, length, off = struct.unpack(">6H", data[start + 6 + 12 * i:start + 18 + 12 * i])
        raw = data[start + strings + off:start + strings + off + length]
        if pid == 0 or (pid == 3 and eid in (0, 1, 10)):
            names.setdefault(nid, set()).add(raw.decode("utf-16-be", "replace").lower())
        elif pid == 1 and eid == 0:
            names.setdefault(nid, set()).add(raw.decode("mac_roman", "replace").lower())
    return names


def look_font(weight: str = "") -> str:
    """The look's font family (the preset's style.font, or CLIPS_FONT to use another
    installed font without touching the presets), in a weight: "Satoshi Bold"."""
    family = os.environ.get("CLIPS_FONT") or PRESET["style"]["font"]
    return f"{family} {weight}".strip()


FONT_CACHE = {}


def find_font(name: str):
    """(path, data, table offset) of the installed font whose full name is name (e.g.
    "Satoshi Bold"), or whose typographic family plus subfamily is. Variable fonts are
    skipped: libass draws only their default weight."""
    if name in FONT_CACHE:
        return FONT_CACHE[name]
    want = name.lower()
    for folder in font_search_dirs():
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                data = path.read_bytes()
                offsets = [0]
                if data[:4] == b"ttcf":
                    n = struct.unpack(">I", data[8:12])[0]
                    offsets = list(struct.unpack(f">{n}I", data[12:12 + 4 * n]))
                for off in offsets:
                    tables = _sfnt_tables(data, off)
                    if "fvar" in tables:
                        continue
                    names = _sfnt_names(data, tables)
                    typo = {f"{family} {sub}" for family in names.get(16) or names.get(1, ())
                            for sub in names.get(17) or names.get(2, ())}
                    if want in names.get(4, set()) | typo | {t.removesuffix(" regular") for t in typo}:
                        FONT_CACHE[name] = (path, data, off)
                        return FONT_CACHE[name]
            except (struct.error, KeyError, OSError):
                continue
    fail(f"font \"{name}\" is not installed (or only as a variable font). Install it, put a static "
         f"copy in {repo_root() / 'fonts'}, or set CLIPS_FONT to another installed family.")


FONT_METRICS = {}


def font_metrics(name: str) -> dict:
    """upem, the libass size factor and per-character advances of an installed font."""
    if name in FONT_METRICS:
        return FONT_METRICS[name]
    _, data, off = find_font(name)
    t = _sfnt_tables(data, off)
    upem = struct.unpack(">H", data[t["head"][0] + 18:t["head"][0] + 20])[0]
    hhea = t["hhea"][0]
    ascent, descent = struct.unpack(">hh", data[hhea + 4:hhea + 8])
    metrics_count = struct.unpack(">H", data[hhea + 34:hhea + 36])[0]
    win = None
    if "OS/2" in t:
        win = struct.unpack(">HH", data[t["OS/2"][0] + 74:t["OS/2"][0] + 78])
    # libass scales a font so that its height (OS/2 winAscent + winDescent, else hhea)
    # equals the ASS font size; CSS and Figma sizes are the em size instead.
    height = sum(win) if win and sum(win) else ascent - descent
    hmtx = t["hmtx"][0]
    advances = struct.unpack(f">{metrics_count * 2}H", data[hmtx:hmtx + 4 * metrics_count])[0::2]
    cmap = {}
    cstart = t["cmap"][0]
    count = struct.unpack(">H", data[cstart + 2:cstart + 4])[0]
    subtables = [struct.unpack(">HHI", data[cstart + 4 + 8 * i:cstart + 12 + 8 * i]) for i in range(count)]
    for _, _, sub in sorted(subtables, key=lambda s: (s[0], s[1]) != (3, 10)):
        base = cstart + sub
        fmt = struct.unpack(">H", data[base:base + 2])[0]
        if fmt == 12:
            groups = struct.unpack(">I", data[base + 12:base + 16])[0]
            for g in range(groups):
                first, last, glyph = struct.unpack(">III", data[base + 16 + 12 * g:base + 28 + 12 * g])
                for code in range(first, min(last, 0x2FFFF) + 1):
                    cmap.setdefault(code, glyph + code - first)
        elif fmt == 4:
            segs = struct.unpack(">H", data[base + 6:base + 8])[0] // 2
            ends = struct.unpack(f">{segs}H", data[base + 14:base + 14 + 2 * segs])
            p = base + 16 + 2 * segs
            starts = struct.unpack(f">{segs}H", data[p:p + 2 * segs])
            deltas = struct.unpack(f">{segs}h", data[p + 2 * segs:p + 4 * segs])
            ro_at = p + 4 * segs
            offsets = struct.unpack(f">{segs}H", data[ro_at:ro_at + 2 * segs])
            for s in range(segs):
                for code in range(starts[s], ends[s] + 1):
                    if code == 0xFFFF:
                        continue
                    if offsets[s]:
                        at = ro_at + 2 * s + offsets[s] + 2 * (code - starts[s])
                        glyph = struct.unpack(">H", data[at:at + 2])[0]
                        glyph = (glyph + deltas[s]) & 0xFFFF if glyph else 0
                    else:
                        glyph = (code + deltas[s]) & 0xFFFF
                    cmap.setdefault(code, glyph)
    FONT_METRICS[name] = {"upem": upem, "height": height, "cmap": cmap, "advances": advances}
    return FONT_METRICS[name]


def ass_size(font: str, px: float) -> float:
    """The ASS font size that draws font at an em size of px (the size Figma and CSS use)."""
    m = font_metrics(font)
    return px * m["height"] / m["upem"]


def text_width(text: str, font: str, px: float) -> float:
    """Advance width in pixels of text in font at an em size of px."""
    m = font_metrics(font)
    adv = m["advances"]
    units = sum(adv[min(m["cmap"].get(ord(ch), 0), len(adv) - 1)] for ch in text)
    return units * px / m["upem"]


def run(cmd, **kwargs):
    """Print the command, then run it."""
    print("Running: " + " ".join(str(c) for c in cmd), file=sys.stderr)
    return subprocess.run(cmd, **kwargs)


def work_dir_for(root: Path, event: str, override: Optional[str] = None) -> Path:
    return Path(override).resolve() if override else root / "work" / event


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ffprobe(path: Path, entries: str, streams: Optional[str] = "v:0") -> str:
    """ffprobe's csv output for these entries, of these streams (None: the file)."""
    select = ["-select_streams", streams] if streams else []
    return subprocess.run(["ffprobe", "-v", "error", *select, "-show_entries", entries, "-of", "csv=p=0",
                           str(path)], capture_output=True, text=True).stdout.strip()


def ffprobe_duration(path: Path) -> float:
    return float(ffprobe(path, "format=duration", None))


def ffprobe_size(path: Path):
    width, height = ffprobe(path, "stream=width,height").split(",")[:2]
    return int(width), int(height)


def ffprobe_fps(path: Path) -> str:
    """Frame rate of the first video stream as ffmpeg prints it, e.g. "30/1" or "30000/1001"."""
    return ffprobe(path, "stream=r_frame_rate").split(",")[0]


def ffprobe_video(path: Path):
    """(fps, start time, frame count) of the first video stream. The start time matters:
    a cut clip's first frame often sits one frame after the audio start."""
    rate, start, frames = ffprobe(path, "stream=r_frame_rate,start_time,nb_frames").split(",")[:3]
    num, den = (int(x) for x in rate.split("/"))
    return num / den, float(start), int(frames)


def mmss(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def clock(seconds: float) -> str:
    """M:SS.s, used for times read off the preview player."""
    seconds = max(0.0, seconds)
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def parse_clock(text: str) -> float:
    """Plain seconds ("63.5") or M:SS(.s) ("1:03.5")."""
    minutes, _, seconds = text.strip().rpartition(":")
    return int(minutes or 0) * 60 + float(seconds)


def srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def ass_time(seconds: float) -> str:
    cs = int(round(max(0.0, seconds) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# ==================================================================
# ingest
# ==================================================================

def cmd_ingest(args, root: Path, work_dir: Path):
    """source.mp4 (a symlink to an .mp4 source, else a stream-copy remux) and audio.wav
    (one audio track, 16 kHz mono), plus ingest.json saying where they came from."""
    source = Path(args.source).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4, out_wav = work_dir / "source.mp4", work_dir / "audio.wav"
    out_mp4.unlink(missing_ok=True)
    linked = False
    if source.suffix.lower() == ".mp4":
        # Windows allows symlinks only with Developer Mode or admin rights: then a hard link
        # (same drive), else the remux below
        for link in (out_mp4.symlink_to, lambda s: os.link(s, out_mp4)):
            try:
                link(source)
                linked = True
                break
            except OSError:
                continue
    if not linked and run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
                           "-c", "copy", "-map", "0", "-movflags", "+faststart", str(out_mp4)]).returncode:
        fail("remux to mp4 failed")

    print("Audio streams in source (pick a mic-only one with --audio-track):")
    print(ffprobe(source, "stream=index,codec_name,channels:stream_tags=title", "a"))
    if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source), "-map",
            f"0:a:{args.audio_track}", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav)]).returncode:
        fail(f"audio extraction failed for track a:{args.audio_track}")

    # A recording can hold an audio track shorter than the video: transcribing it silently
    # loses the rest of the talk.
    duration, source_duration = ffprobe_duration(out_wav), ffprobe_duration(source)
    if abs(duration - source_duration) > 1.0:
        fail(f"audio.wav lasts {duration:.1f}s, the source {source_duration:.1f}s: try another --audio-track")
    save_json(work_dir / "ingest.json", {"source": str(source), "audio_track": args.audio_track,
                                         "duration": round(duration, 2), "preset": args.preset})
    print(f"Wrote {out_mp4} and {out_wav} ({duration:.1f}s)")


# ==================================================================
# transcribe (whisper-cli, then the compact transcript)
# ==================================================================

def ms_to_s(value_ms) -> float:
    return round(value_ms / 1000.0, 2)


SPECIAL_TOKEN_RE = re.compile(r"^\[_.*\]$")


def seg_shift(seg) -> float:
    """VAD timeline fix: with --vad, whisper-cli (as of 1.9.4) reports segment offsets on
    the original audio timeline but token offsets on the VAD-compressed timeline (silence
    removed), so token times fall behind by all the silence removed before them. Shift
    each segment's tokens so its first real token lands on the segment start. Silence
    removed INSIDE a segment is not recovered, so words after an internal pause can be
    early by the length of that pause."""
    t0 = None
    for tok in seg.get("tokens", []) or []:
        if SPECIAL_TOKEN_RE.match(tok.get("text", "")):
            continue
        t0 = tok["offsets"]["from"]
        break
    if t0 is None:
        return 0.0
    return seg["offsets"]["from"] - t0


def merge_segment_tokens(tokens, segidx, shift):
    """Word merge: within each segment, walk tokens in order. Special tokens (text
    matching ^\\[_.*\\]$, e.g. "[_BEG_]", "[_TT_123]") are skipped. A token whose
    text starts with a space begins a new word; otherwise it is appended to the
    current word (this is how sub-word pieces and punctuation like "," or "'"
    reattach, e.g. "dell" + "'" + "amb" + "iente" -> "dell'ambiente"). A word's
    start is its first token's offset; its end is its last token's offset."""
    words = []
    cur = None
    for tok in tokens:
        text = tok.get("text", "")
        if SPECIAL_TOKEN_RE.match(text):
            continue
        if cur is None:
            cur = {"text": text, "s": tok["offsets"]["from"], "e": tok["offsets"]["to"]}
        elif text.startswith(" "):
            words.append(cur)
            cur = {"text": text, "s": tok["offsets"]["from"], "e": tok["offsets"]["to"]}
        else:
            cur["text"] += text
            cur["e"] = tok["offsets"]["to"]
    if cur is not None:
        words.append(cur)

    out = []
    for w in words:
        text = w["text"].strip()
        if not text:
            continue
        out.append({"w": text, "s": w["s"] + shift, "e": w["e"] + shift, "seg": segidx})
    return out


def build_compact(raw: dict):
    segs = raw.get("transcription") or []

    raw_words = []
    for segidx, seg in enumerate(segs):
        shift = seg_shift(seg)
        raw_words.extend(merge_segment_tokens(seg.get("tokens") or [], segidx, shift))

    n = len(raw_words)
    words = []
    for idx in range(n):
        w = raw_words[idx]
        next_s = raw_words[idx + 1]["s"] if idx + 1 < n else w["e"]
        e_clamped = min(w["e"], next_s, w["s"] + WORD_END_CLAMP_MS)
        words.append({
            "w": w["w"],
            "s": ms_to_s(w["s"]),
            "e": ms_to_s(e_clamped),
            "seg": w["seg"],
        })

    segments = []
    for segidx, seg in enumerate(segs):
        segments.append({
            "i": segidx,
            "s": ms_to_s(seg["offsets"]["from"]),
            "e": ms_to_s(seg["offsets"]["to"]),
            "text": seg["text"].strip(),
        })

    return {"segments": segments, "words": words}


def cmd_transcribe(args, root: Path, work_dir: Path):
    """whisper-cli with VAD on audio.wav, then the compact transcript.json. Without VAD,
    whisper fragments the segments, loses punctuation and invents text over silence."""
    raw_json = work_dir / "transcript.raw.json"
    if not args.compact_only:
        vad_model = root / "models" / "ggml-silero-v5.1.2.bin"
        if run(["whisper-cli", "-m", str(default_model(root)), "-l", PRESET["language"], "-ojf",
                "-of", str(work_dir / "transcript.raw"), "-f", str(work_dir / "audio.wav"),
                "--vad", "--vad-model", str(vad_model)]).returncode:
            fail("whisper-cli failed")
    compact = build_compact(load_json(raw_json))
    save_json(work_dir / "transcript.json", compact)
    print(f"Wrote {work_dir / 'transcript.json'} ({len(compact['segments'])} segments)")
    suspect = suspect_ranges(compact["segments"])
    starts = {seg["i"]: seg["s"] for seg in compact["segments"]}
    print(f"Likely invented text (render marks it with ~): {len(suspect)} stretch(es)")
    for first, last, why in suspect:
        print(f"  [{first}] to [{last}] from {mmss(starts[first])}: {why}")
    print("Also read the first and last minutes: whisper can invent text over silence or applause.")


def suspect_ranges(segments):
    """[(first i, last i, why)] for stretches of the transcript that are likely invented:
    the same sentence over and over, or a run of back-to-back segments lasting whole
    seconds (whisper's filler timing when it hears no words, e.g. over applause or noise)."""
    segs = sorted(segments, key=lambda g: g["i"])
    out = []

    def runs(test, min_len, why):
        start = None
        for n in range(len(segs) + 1):
            if n < len(segs) and test(n):
                start = n if start is None else start
                continue
            if start is not None and n - start >= min_len:
                out.append((segs[start]["i"], segs[n - 1]["i"], why))
            start = None

    runs(lambda n: n > 0 and normalize(segs[n]["text"]) == normalize(segs[n - 1]["text"])
         or n + 1 < len(segs) and normalize(segs[n]["text"]) == normalize(segs[n + 1]["text"]),
         SUSPECT_REPEAT, "the same sentence repeated")
    return sorted(out)


# ==================================================================
# render
# ==================================================================

def cmd_render(args, root: Path, work_dir: Path):
    """One line per segment, `[i] mm:ss text`; `[i]~` marks likely invented text."""
    segs = load_json(work_dir / "transcript.json")["segments"]
    suspect = {i for first, last, _ in suspect_ranges(segs) for i in range(first, last + 1)}
    for seg in segs:
        print(f"[{seg['i']}]{'~' if seg['i'] in suspect else ''} {mmss(math.floor(seg['s']))} {seg['text']}")


# ==================================================================
# highlight-selection (preview / choose / status)
# ==================================================================

def segments_by_index(transcript):
    return {seg["i"]: seg for seg in transcript["segments"]}


def words_for_segment(transcript, seg_i):
    return [w for w in transcript["words"] if w["seg"] == seg_i]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def norm_word(word: str) -> str:
    """A word for matching: lower case, punctuation stripped (apostrophes stay)."""
    return re.sub(r"[^\w']+", "", word.lower())


SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


def noise_floors(floor: int = SILENCE_NOISE_DB) -> list:
    """silencedetect noise floors to look for pauses at: floor, then each louder rung of
    DROP_NOISE_LADDER."""
    return [f"{n}dB" for n in [floor] + [n for n in DROP_NOISE_LADDER if n > floor]]


def detect_silences(audio_path: Path, min_s: float = SILENCE_MIN_S, noise: str = SILENCE_NOISE):
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-vn", "-i", str(audio_path),
             "-af", f"silencedetect=noise={noise}:d={min_s}", "-f", "null", "-"],
            capture_output=True, text=True,
        )
    except FileNotFoundError:
        fail("ffmpeg not found on PATH. Install with: brew install ffmpeg-full")
    intervals = []
    pending_start = None
    for line in proc.stderr.splitlines():
        m = SILENCE_START_RE.search(line)
        if m:
            pending_start = float(m.group(1))
            continue
        m = SILENCE_END_RE.search(line)
        if m and pending_start is not None:
            intervals.append({"start": pending_start, "end": float(m.group(1))})
            pending_start = None
    return sorted(intervals, key=lambda iv: iv["start"])


def silences(work_dir: Path):
    """Pauses in audio.wav at SILENCE_NOISE, cached in silences.json (a full scan takes a while)."""
    cache = work_dir / "silences.json"
    if not cache.is_file():
        save_json(cache, {"intervals": detect_silences(work_dir / "audio.wav")})
    return load_json(cache)["intervals"]


def set_edge(cut, edge: str, time: float, kind: str):
    cut[edge] = round(max(0.0, time), 2)
    cut["edges"][edge] = kind
    cut["duration"] = round(cut["end"] - cut["start"], 2)


def compute_cut(cand, transcript, work_dir: Path, model: Path):
    """The cut for a candidate: each edge placed on its quote's words, in a fresh alignment
    of the audio around it (see refine_edge); where the words are not found, just outside
    the segment ("rough")."""
    segs = segments_by_index(transcript)
    first, last = segs[cand["start_seg"]], segs[cand["end_seg"]]
    if (normalize(cand["start_quote"]) != normalize(first["text"])
            or normalize(cand["end_quote"]) != normalize(last["text"])):
        fail(f"candidate {cand['id']}: start_quote and end_quote must be the exact text of segments "
             f"{cand['start_seg']} and {cand['end_seg']}")
    last_words = words_for_segment(transcript, cand["end_seg"])
    cut = {"segs": [cand["start_seg"], cand["end_seg"]], "start": 0.0, "end": 0.0, "edges": {}}
    for edge, rough, fallback, quote in (
            ("start", first["s"], first["s"] - 0.2, cand["start_quote"]),
            ("end", last_words[-1]["s"] if last_words else last["e"], last["e"] + 0.2, cand["end_quote"])):
        set_edge(cut, edge, *(refine_edge(work_dir, rough, quote, edge, model) or (fallback, "rough")))
    return cut


def duration_note(duration: float) -> str:
    if duration < TOO_SHORT_S:
        return f", under {TOO_SHORT_S:.0f}s: works only as a piece of a montage"
    if duration > RAW_TOO_LONG_S:
        return f", over {RAW_TOO_LONG_S:.0f}s: too long, narrow the span"
    if duration > TOO_LONG_S:
        return f", over {TOO_LONG_S:.0f}s: needs tighten --drop"
    return ""


def build_preview_srt(cut, transcript, origin: float, total: float) -> str:
    """Sentence captions (segment timing) plus OUTSIDE CUT labels, in preview time."""
    events = []
    clip_in = cut["start"] - origin
    clip_out = cut["end"] - origin
    if clip_in > 0.05:
        events.append((0.0, clip_in, "{\\an8}OUTSIDE CUT (clip starts at %s)" % clock(clip_in)))
    if total - clip_out > 0.05:
        events.append((clip_out, total, "{\\an8}OUTSIDE CUT (clip ended at %s)" % clock(clip_out)))

    segs = sorted(transcript["segments"], key=lambda g: g["s"])
    for idx, seg in enumerate(segs):
        seg_s = seg["s"]
        seg_e = seg["e"]
        if idx + 1 < len(segs):
            seg_e = min(seg_e, segs[idx + 1]["s"])
        if seg_e <= origin or seg_s >= origin + total or seg_e <= seg_s:
            continue
        words = seg["text"].split()
        if not words:
            continue
        chunks = [words[i:i + PREVIEW_CAPTION_WORDS] for i in range(0, len(words), PREVIEW_CAPTION_WORDS)]
        t = seg_s
        for chunk in chunks:
            span = (seg_e - seg_s) * len(chunk) / len(words)
            a, b = t - origin, t + span - origin
            t += span
            a, b = max(0.0, a), min(total, b)
            if b - a > 0.05:
                events.append((a, b, " ".join(chunk)))

    events.sort(key=lambda ev: ev[0])
    blocks = [f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n" for n, (a, b, text) in enumerate(events, 1)]
    return "\n".join(blocks)


def render_preview(cand, transcript, work_dir: Path, pad: float):
    cut = cand["cut"]
    origin = max(0.0, cut["start"] - pad)
    total = round(cut["end"] + pad - origin, 2)
    previews_dir = work_dir / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    name = f"candidate_{cand['id']}"
    (previews_dir / f"{name}.srt").write_text(build_preview_srt(cut, transcript, origin, total), encoding="utf-8")
    # Run inside previews_dir so the subtitles filter gets a bare file name (no escaping).
    if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{origin:.2f}", "-t", f"{total:.2f}", "-i", str((work_dir / "source.mp4").resolve()),
            "-vf", f"scale=-2:480,subtitles={name}.srt:force_style='FontSize=20,Outline=2,MarginV=24'",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", f"{name}.mp4"], cwd=previews_dir).returncode:
        fail(f"ffmpeg failed rendering the preview of candidate {cand['id']}")
    cut["preview"] = {"file": f"previews/{name}.mp4", "origin": round(origin, 2)}


def candidate_segments(cand, transcript):
    """[(label, segment)] for the segments inside the candidate's cut (its segment span
    if there is no cut yet), plus one segment of context before and after."""
    segs = sorted(transcript["segments"], key=lambda g: g["i"])
    cut = cand.get("cut")
    inside = []
    for n, seg in enumerate(segs):
        if cut:
            seg_end = segs[n + 1]["s"] if n + 1 < len(segs) else seg["e"]
            if seg["s"] < cut["end"] - 0.3 and seg_end > cut["start"] + 0.3:
                inside.append(n)
        elif cand["start_seg"] <= seg["i"] <= cand["end_seg"]:
            inside.append(n)
    if not inside:
        return []
    out = []
    if inside[0] > 0:
        out.append(("(before)", segs[inside[0] - 1]))
    out.extend(("", segs[n]) for n in inside)
    if inside[-1] + 1 < len(segs):
        out.append(("(after)", segs[inside[-1] + 1]))
    return out


def phrase_edge(work_dir: Path, transcript, cut, phrase: str, edge: str, model: Path):
    """(time, kind) for an edge given by words quoted from the transcript: the start of
    the phrase or the end of it, searched around the current cut."""
    words = [w for w in transcript["words"]
             if cut["start"] - PHRASE_SEARCH_S <= w["s"] <= cut["end"] + PHRASE_SEARCH_S]
    hits, n = find_words(words, phrase)
    if not hits:
        fail(f"\"{phrase}\" not found near this clip: copy the words exactly from the transcript")
    w = words[hits[0]] if edge == "start" else words[hits[0] + n - 1]
    fallback = w["s"] - 0.15 if edge == "start" else w["e"] + 0.15
    return refine_edge(work_dir, w["s"], phrase, edge, model) or (fallback, "rough")


EDGE_KINDS = {
    "hand": "set by hand",
    "pause": "on a pause",
    "tight": "on the words, no pause there (check the preview)",
    "rough": "NOT checked against the words (check the preview)",
}


def default_model(root: Path) -> Path:
    return root / "models" / "ggml-large-v3-turbo.bin"


def edge_window(work_dir: Path, t0: float, t1: float, model: Path):
    """Words (DTW start times) and quiet runs of the source audio between t0 and t1, in
    source seconds. Quiet runs come at each of noise_floors(), like tighten --drop uses them. Cached in edges/, so re-running preview or choose does not run
    whisper again."""
    t0, t1 = max(0.0, round(t0, 1)), round(t1, 1)
    cache_dir = work_dir / "edges"
    name = f"{t0:.1f}-{t1:.1f}"
    cache = cache_dir / f"{name}.json"
    if cache.is_file():
        return load_json(cache)
    cache_dir.mkdir(parents=True, exist_ok=True)
    wav = cache_dir / f"{name}.wav"
    proc = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.2f}",
                "-t", f"{t1 - t0:.2f}", "-i", str(work_dir / "audio.wav"), "-c:a", "pcm_s16le", str(wav)])
    if proc.returncode != 0:
        fail(f"ffmpeg failed extracting {name} from audio.wav")
    raw_prefix = cache_dir / f"{name}.raw"
    quiet = [[{"start": r["start"] + t0, "end": r["end"] + t0}
              for r in merge_quiet_runs(detect_silences(wav, TIGHT_DETECT_S, noise), TIGHT_MERGE_S)]
             for noise in noise_floors()]
    words = []
    for w in dtw_words(model, wav, raw_prefix):
        word = {"w": w["w"], "s": w["s"] + t0, "e": w["e"] + t0}
        # The first word of a whisper segment starts at the segment start, which often
        # sits at the start of the pause before the word; its DTW time runs late. When a
        # pause starts right at the segment start, the word starts where that pause ends.
        if "dtw" in w:
            dtw = w["dtw"] + t0
            gaps = [r for runs in quiet for r in runs
                    if abs(r["start"] - word["s"]) <= 0.2 and r["end"] <= dtw + 0.3]
            if gaps:
                word["s"] = min(max(r["end"] for r in gaps), dtw)
        words.append(word)
    data = {"words": words, "quiet": quiet}
    save_json(cache, data)
    wav.unlink()
    Path(str(raw_prefix) + ".json").unlink(missing_ok=True)
    return data


def locate_words(words, phrase: str, edge: str, near: float):
    """Index in words of the first (edge "start") or last (edge "end") word of phrase.
    Matches up to EDGE_MATCH words at that end of the phrase, then fewer, down to one word
    if it is long enough not to be a filler ("e", "di", "che"), taking the hit nearest to
    near. The two transcriptions often differ by a word, hence the fallback. None if not
    found."""
    target = [norm_word(w) for w in phrase.split() if norm_word(w)]
    normed = [norm_word(w["w"]) for w in words]
    for k in range(min(EDGE_MATCH, len(target)), 0, -1):
        part = target[:k] if edge == "start" else target[-k:]
        if k == 1 and len(target) > 1 and len(part[0]) < 4:
            break
        hits = [i for i in range(len(normed) - k + 1) if normed[i:i + k] == part]
        if edge == "end":
            hits = [i + k - 1 for i in hits]
        hits = [i for i in hits if abs(words[i]["s"] - near) <= EDGE_NEAR]
        if hits:
            return min(hits, key=lambda i: abs(words[i]["s"] - near))
    return None


def place_edge(data, i: int, edge: str):
    """(source time, "pause" or "tight") for a cut edge at words[i]: the start of that word
    or the end of it. On a pause between it and its neighbour when there is one, at the
    quietest floor that shows one; otherwise tight against the neighbouring word."""
    words = data["words"]
    if edge == "start":
        t = words[i]["s"]
        lo = words[i - 1]["s"] + 0.15 if i > 0 else t - EDGE_PAD
        for runs in data["quiet"]:
            near = [r for r in runs if r["end"] > lo and t - 0.5 <= r["end"] and r["start"] < t + 0.1]
            if near:
                r = max(near, key=lambda r: r["end"] - max(r["start"], lo))
                return r["end"] - min(MAX_LEAD, (r["end"] - max(r["start"], lo)) / 2), "pause"
        return max(0.0, t - EDGE_GUARD), "tight"
    s = words[i]["s"]
    nxt = words[i + 1]["s"] if i + 1 < len(words) else None
    hi = nxt if nxt is not None else s + EDGE_PAD
    # A next word that starts before this one can be over has a DTW time that ran early:
    # look for the pause up to the word after it.
    if nxt is not None and nxt < s + 0.3 + 0.07 * len(words[i]["w"]) and i + 2 < len(words):
        hi = words[i + 2]["s"]
    for runs in data["quiet"]:
        near = [r for r in runs if s + 0.15 <= r["start"] < hi]
        if near:
            r = max(near, key=lambda r: min(r["end"], hi) - r["start"])
            return r["start"] + min(MAX_TAIL, (min(r["end"], hi) - r["start"]) / 2), "pause"
    if nxt is not None:
        return nxt - EDGE_GUARD, "tight"
    return None


def refine_edge(work_dir: Path, rough: float, phrase: str, edge: str, model: Path):
    """(source time, "pause" or "tight") for an edge at the start or end of phrase, whose
    rough time comes from the full transcript; None when the words are not found."""
    # The window starts and ends on a pause when there is one near: whisper aligns a
    # stretch that starts mid-sentence much worse.
    t0, t1 = rough - EDGE_PAD, rough + EDGE_PAD
    intervals = silences(work_dir)
    before = [iv["end"] for iv in intervals if rough - EDGE_PAD - 3 <= iv["end"] <= rough - 2]
    after = [iv["start"] for iv in intervals if rough + 2 <= iv["start"] <= rough + EDGE_PAD + 3]
    if before:
        t0 = max(before) - 0.2
    if after:
        t1 = min(after) + 0.2
    data = edge_window(work_dir, t0, t1, model)
    i = locate_words(data["words"], phrase, edge, rough)
    return None if i is None else place_edge(data, i, edge)


def print_status(highlights, event, transcript, ids=None):
    """One block per candidate (only those in ids, when given): id, chosen or not, note,
    segment range, duration, how each cut edge was placed, where the clip sits in its
    preview, and the text inside the cut plus one sentence either side."""
    print(f"Highlight candidates: {event}")
    print()
    suspect = suspect_ranges(transcript["segments"])
    for cand in sorted(highlights["candidates"], key=lambda c: c["id"]):
        if ids is not None and cand["id"] not in ids:
            continue
        cut = cand.get("cut")
        print(f"Candidate {cand['id']}{' [CHOSEN]' if cand.get('chosen') else ''}")
        if cand.get("note"):
            print(f"  note: {cand['note']}")
        print(f"  segments: {cand['start_seg']} to {cand['end_seg']}")
        for first, last, why in suspect:
            if first <= cand["end_seg"] and cand["start_seg"] <= last:
                print(f"  warning: segments {first} to {last} look invented ({why}): check the preview")
        if cut:
            print(f"  range: {mmss(cut['start'])} to {mmss(cut['end'])} ({cut['duration']}s{duration_note(cut['duration'])})")
            print(f"  cut edges: start {EDGE_KINDS[cut['edges']['start']]}, end {EDGE_KINDS[cut['edges']['end']]}")
            if cut.get("preview"):
                origin = cut["preview"]["origin"]
                print(f"  preview: {cut['preview']['file']}, the clip runs from "
                      f"{clock(cut['start'] - origin)} to {clock(cut['end'] - origin)} in the player")
        print("  transcript (what is inside the cut, plus one sentence of context either side):")
        for label, seg in candidate_segments(cand, transcript):
            print(f"    {label:9}[{seg['i']}] {seg['text']}")
        print()


def load_selection(work_dir: Path):
    return load_json(work_dir / "highlights.json"), load_json(work_dir / "transcript.json")


def parse_ids(text) -> set:
    return {int(x) for x in (text or "").split(",") if x.strip()}


def id_pairs(values):
    """["2=mila euro", ...] -> [(2, "mila euro"), ...]"""
    return [(int(cid), value.strip()) for cid, _, value in (v.partition("=") for v in values or [])]


def cmd_preview(args, root: Path, work_dir: Path):
    """Compute the cut of every new or re-spanned candidate and render its preview (and
    the preview of the --ids candidates)."""
    highlights, transcript = load_selection(work_dir)
    wanted = parse_ids(args.ids)
    for cand in highlights["candidates"]:
        if cand.get("cut", {}).get("segs") != [cand["start_seg"], cand["end_seg"]]:
            cand["cut"] = compute_cut(cand, transcript, work_dir, default_model(root))
            wanted.add(cand["id"])
    for cand in highlights["candidates"]:
        if cand["id"] in wanted:
            render_preview(cand, transcript, work_dir, args.pad)
    save_json(work_dir / "highlights.json", highlights)
    print_status(highlights, args.event, transcript, wanted)


def cmd_choose(args, root: Path, work_dir: Path):
    """Mark candidates chosen or not, and move cut edges: to a time read off the preview
    player, or onto words quoted from the transcript. Moved edges re-render the preview."""
    highlights, transcript = load_selection(work_dir)
    cands = {c["id"]: c for c in highlights["candidates"]}
    model = default_model(root)
    touched, moved = parse_ids(args.ids) | parse_ids(args.unchoose), set()
    for cid in touched:
        cands[cid]["chosen"] = cid in parse_ids(args.ids)
    for cid in parse_ids(args.reset):
        cands[cid]["cut"] = compute_cut(cands[cid], transcript, work_dir, model)
        moved.add(cid)
    for edge, times, phrases in (("start", args.start, args.start_at), ("end", args.end, args.end_after)):
        for cid, value in id_pairs(times):
            cut = cands[cid]["cut"]
            set_edge(cut, edge, cut["preview"]["origin"] + parse_clock(value), "hand")
            moved.add(cid)
        for cid, phrase in id_pairs(phrases):
            cut = cands[cid]["cut"]
            set_edge(cut, edge, *phrase_edge(work_dir, transcript, cut, phrase, edge, model))
            moved.add(cid)
    for cid in moved:
        render_preview(cands[cid], transcript, work_dir, PREVIEW_PAD)
    save_json(work_dir / "highlights.json", highlights)
    print_status(highlights, args.event, transcript, touched | moved)


def cmd_status(args, root: Path, work_dir: Path):
    highlights, transcript = load_selection(work_dir)
    print_status(highlights, args.event, transcript, parse_ids(args.ids) or None)


# ==================================================================
# cut
# ==================================================================

def cmd_cut(args, root: Path, work_dir: Path):
    """Cut each clip from source.mp4 and align its words for the captions (glossary applied)."""
    cands = {c["id"]: c for c in load_json(work_dir / "highlights.json")["candidates"]}
    glossary = load_glossary()
    for cid in clip_ids(args, work_dir):
        final, base = clip_paths(work_dir, cid)
        final.mkdir(parents=True, exist_ok=True)
        out = base.with_suffix(".mp4")
        if out.exists() and not args.force:
            fail(f"{out} already exists: --force overwrites it and its words file (hand edits included)")
        cut = cands[cid]["cut"]
        # -ss before -i plus a re-encode gives a frame-accurate cut. Never stream-copy here.
        if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
                "-ss", str(cut["start"]), "-t", str(cut["duration"]), "-i", str(work_dir / "source.mp4"),
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]).returncode:
            fail(f"ffmpeg failed cutting candidate {cid}")
        print(f"Wrote {out}")
        align_clip(base, default_model(root), glossary)
        words = read_words(Path(str(base) + ".words.tsv"))
        quiet = merge_quiet_runs(detect_silences(out, TIGHT_DETECT_S), TIGHT_MERGE_S)
        for gap in untranscribed(words, quiet, ffprobe_duration(out)):
            if gap["after"] in (None, len(words) - 1):
                print(f"  warning: {describe_untranscribed(gap, words)}: probably the previous or next "
                      "sentence. Listen, then move that edge with choose and cut --force.")


# ==================================================================
# produce-clip (cut is above; word alignment, tighten, burn)
# ==================================================================

def dtw_preset(model_path: Path) -> str:
    """ggml-large-v3-turbo.bin -> large.v3.turbo (the name whisper-cli --dtw expects)."""
    name = model_path.name
    name = re.sub(r"^ggml-", "", name)
    name = re.sub(r"\.bin$", "", name)
    name = re.sub(r"-q\d.*$", "", name)
    return name.replace("-", ".")


def words_from_raw(raw: dict):
    """Merge whisper tokens into words. Returns [{w, s, e}] in clip seconds."""
    words = []
    for seg in raw.get("transcription", []):
        seg_start = seg["offsets"]["from"] / 1000.0
        first_in_seg = True
        cur = None
        for tok in seg.get("tokens", []):
            text = tok.get("text", "")
            if re.match(r"^\[_.*\]$", text):
                continue
            t_dtw = tok.get("t_dtw", -1)
            if t_dtw is not None and t_dtw >= 0:
                start = max(0.0, t_dtw / 100.0 - DTW_LEAD)
            else:
                start = tok["offsets"]["from"] / 1000.0
            if cur is None or text.startswith(" "):
                if cur is not None:
                    words.append(cur)
                dtw_start = start
                if first_in_seg:
                    start = seg_start
                    first_in_seg = False
                cur = {"w": text, "s": start}
                if start != dtw_start:
                    cur["dtw"] = dtw_start  # kept for edge_window, which checks it against the pauses
            else:
                cur["w"] += text
        if cur is not None:
            words.append(cur)

    cleaned = []
    for word in words:
        word["w"] = word["w"].strip()
        if not word["w"]:
            continue
        # punctuation-only tokens attach to the previous word
        if cleaned and re.match(r"^[^\w]+$", word["w"]):
            cleaned[-1]["w"] += word["w"]
            continue
        cleaned.append(word)

    # monotonic starts, ends clamped to the next start
    for i, word in enumerate(cleaned):
        if i > 0 and word["s"] < cleaned[i - 1]["s"] + MIN_WORD:
            word["s"] = cleaned[i - 1]["s"] + MIN_WORD
    # Token end times come from a different clock than the DTW starts, so they are not
    # used. A word lasts until the next word starts, capped at a length-based estimate
    # so that a real pause still shows up as a gap between words.
    for i, word in enumerate(cleaned):
        word["e"] = word["s"] + 0.2 + 0.07 * len(word["w"])
        if i + 1 < len(cleaned):
            word["e"] = max(word["s"] + MIN_WORD, min(word["e"], cleaned[i + 1]["s"]))
    return cleaned


def dtw_words(model: Path, wav: Path, raw_prefix: Path, prompt: str = ""):
    """Words with DTW start times for a 16 kHz mono wav, in seconds from its start.
    No VAD on purpose: with VAD, token times lose the removed silence. DTW needs flash
    attention off. Writes <raw_prefix>.json."""
    proc = run(["whisper-cli", "-m", str(model), "-l", PRESET["language"], "-ojf",
                "-dtw", dtw_preset(model), "-nfa", "-of", str(raw_prefix), "-f", str(wav)]
               + (["--prompt", prompt] if prompt else []),
               capture_output=True, text=True)
    if proc.returncode:
        fail(f"whisper-cli failed: {proc.stderr.strip()[-400:]}")
    return words_from_raw(load_json(Path(str(raw_prefix) + ".json")))


def clip_paths(work_dir: Path, clip_id: int):
    """(folder, base) of a clip's working files: the cut, the words, the tightened clip,
    captions, graphs. They live in edit/; final/ holds only what gets posted."""
    edit = work_dir / "edit"
    base = edit / f"clip_{clip_id}"
    return edit, base


def clip_folder(work_dir: Path, clip_id: int, name: str = None) -> Path:
    """final/<NN> - <name>/: one folder per clip, numbered by its id, named after it
    (--name on burn or cover, stored), renamed when the name changes."""
    final = work_dir / "final"
    final.mkdir(parents=True, exist_ok=True)
    highlights = load_json(work_dir / "highlights.json")
    cand = next(c for c in highlights["candidates"] if c["id"] == clip_id)
    if name is not None:
        cand["name"] = name.strip()
        save_json(work_dir / "highlights.json", highlights)
    clean = re.sub(r'[<>:"/\\|?*]', "", cand.get("name", "")).strip(" .")   # not allowed in Windows names
    want = f"{clip_id:02d}" + (f" - {clean}" if clean else "")
    for d in final.iterdir():
        if d.is_dir() and re.match(rf"^{clip_id:02d}( - |$)", d.name) and d.name != want:
            d.rename(final / want)
            break
    (final / want).mkdir(exist_ok=True)
    return final / want


def finished_path(work_dir: Path, clip_id: int, kind: str = "mp4", tag: str = "") -> Path:
    """final/<NN> - <name>/Reel (<label>).mp4 or Cover (<label>).png, named for a person:
    the preset's label in brackets (none for the main look), so a clip in several looks
    keeps them all; --tag adds a number ("Cover 2") or a word ("Reel (zoom fluido)")."""
    base = {"mp4": "Reel", "png": "Cover"}[kind]
    number = tag if tag.isdigit() else ""
    words = [w for w in (PRESET["label"], "" if number else tag.replace("-", " ")) if w]
    name = base + (f" {number}" if number else "") + (f" ({', '.join(words)})" if words else "")
    return clip_folder(work_dir, clip_id) / f"{name}.{kind}"


def load_glossary():
    """[(wrong words, right text)] from the preset's glossary, longest first: names
    whisper keeps getting wrong, fixed in every words file cut writes."""
    if not PRESET["glossary"]:
        return []
    lines = PRESET["glossary"].read_text(encoding="utf-8").splitlines()
    entries = [(wrong.split(), right) for wrong, _, right in
               (line.partition("\t") for line in lines if line.strip() and not line.startswith("#"))]
    return [([norm_word(w) for w in wrong], right) for wrong, right in sorted(entries, key=lambda e: -len(e[0]))]


def apply_glossary(words, glossary):
    """Each glossary match becomes one entry spanning the words it replaces (it may hold a
    space, e.g. "Mantova Dev"), keeping their trailing punctuation."""
    normed = [norm_word(w["w"]) for w in words]
    out, i = [], 0
    while i < len(words):
        hit = next(((len(wrong), right) for wrong, right in glossary if normed[i:i + len(wrong)] == wrong), None)
        if hit is None:
            out.append(words[i])
            i += 1
            continue
        k, right = hit
        tail = re.search(r"[^\w']*$", words[i + k - 1]["w"]).group()
        out.append({"w": right + tail, "s": words[i]["s"], "e": words[i + k - 1]["e"]})
        i += k
    return out


def align_clip(base: Path, model: Path, glossary):
    """Transcribe the cut clip on its own (DTW word starts) into <base>.words.tsv."""
    wav = Path(str(base) + ".align.wav")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(base.with_suffix(".mp4")),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    words = apply_glossary(dtw_words(model, wav, Path(str(base) + ".align")), glossary)
    wav.unlink()
    words_path = Path(str(base) + ".words.tsv")
    words_path.write_text("".join(f"{w['s']:.2f}\t{w['e']:.2f}\t{w['w']}\n" for w in words), encoding="utf-8")
    print(f"Wrote {words_path}")


def clip_ids(args, work_dir):
    """--ids, else every chosen candidate."""
    cands = load_json(work_dir / "highlights.json")["candidates"]
    if not args.ids:
        return sorted(c["id"] for c in cands if c.get("chosen"))
    ids = parse_ids(args.ids)
    unknown = ids - {c["id"] for c in cands}
    if unknown:
        fail(f"no candidate {', '.join(map(str, sorted(unknown)))} in highlights.json")
    return sorted(ids)


def read_words(path: Path):
    """The words file: start<TAB>end<TAB>word per line."""
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{"s": float(start), "e": float(end), "w": word.strip()} for start, end, word in rows]


# ------------------------------------------------------------------ tighten

def merge_quiet_runs(intervals, max_blip: float):
    """Join quiet runs that only a click (shorter than max_blip) keeps apart."""
    merged = []
    for iv in intervals:
        if merged and iv["start"] - merged[-1]["end"] <= max_blip:
            merged[-1]["end"] = max(merged[-1]["end"], iv["end"])
        else:
            merged.append(dict(iv))
    return merged


def untranscribed(words, quiet_runs, duration, cuts=()):
    """Stretches before, between and after the words where there is sound but no word, and
    nothing cut. after: the index of the word before, None before the first word."""
    found = []
    edges = [(None, 0.0, words[0]["s"])] if words else []
    edges += [(i, words[i]["e"], words[i + 1]["s"]) for i in range(len(words) - 1)]
    if words:
        edges.append((len(words) - 1, words[-1]["e"], duration))
    for after, start, end in edges:
        covered = sorted((max(start, r["start"]), min(end, r["end"])) for r in list(quiet_runs) + list(cuts)
                         if r["end"] > start and r["start"] < end)
        sound, pos = end - start, start
        for a, b in covered:
            sound -= max(0.0, b - max(a, pos))
            pos = max(pos, b)
        if sound >= UNTRANSCRIBED_MIN_S:
            found.append({"start": start, "end": end, "sound": sound, "after": after})
    return found


def describe_untranscribed(gap, words) -> str:
    if gap["after"] is None:
        where = f"before \"{words[0]['w']}\", the first word"
    elif gap["after"] == len(words) - 1:
        where = f"after \"{words[-1]['w']}\", the last word"
    else:
        where = f"between \"{words[gap['after']]['w']}\" and \"{words[gap['after'] + 1]['w']}\""
    return f"{gap['sound']:.1f} s of sound with no words {where} ({gap['start']:.2f}-{gap['end']:.2f})"


def pause_keep(word, keep: float) -> float:
    """How much of a pause after word is kept: keep, a little more after a sentence end."""
    return keep + TIGHT_SENTENCE_EXTRA if word is not None and word["w"][-1:] in ".?!" else keep


def plan_pauses(words, quiet_runs, duration, fps, video_start, min_pause: float, keep_gap: float):
    """One cut per pause worth shortening, on the clip's video frame grid. The audio says
    where a pause is, the words only say how much of it to keep: more after a sentence end.
    Quiet runs touching the clip edges are left alone, those belong to preview and choose."""
    cuts = []
    for run_ in quiet_runs:
        start, end = run_["start"], run_["end"]
        if start <= 0.01 or end >= duration - 0.01 or end - start < min_pause:
            continue
        before = [i for i, w in enumerate(words) if w["s"] <= start]
        after = before[-1] if before else None
        keep = pause_keep(words[after] if after is not None else None, keep_gap)
        if end - start - keep < TIGHT_MIN_CUT:
            continue
        # Round inwards, so rounding never removes more than planned.
        a = math.ceil((start + keep * TIGHT_HEAD - video_start) * fps - 1e-6)
        b = math.floor((end - keep * (1 - TIGHT_HEAD) - video_start) * fps + 1e-6)
        if b <= a:
            continue
        cuts.append({
            "start_frame": a, "end_frame": b,
            "start": round(video_start + a / fps, 3), "end": round(video_start + b / fps, 3),
            "reason": "pause", "pause": round(end - start, 3),
            "after": after, "after_word": words[after]["w"] if after is not None else "",
        })
    return cuts


def plan_fillers(base: Path, model: Path, words, quiet_runs, fps, video_start):
    """One cut per hesitation, from its onset to just before the next word. It counts only
    where the words file has a gap, and not where the hesitation itself is mostly quiet
    (whisper heard one in a pause)."""
    wav = Path(str(base) + ".fillers.wav")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(base.with_suffix(".mp4")),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    found = [w for w in dtw_words(model, wav, Path(str(base) + ".fillers"), PRESET["filler_prompt"])
             if re.match(PRESET["filler_pattern"], norm_word(w["w"]))]
    wav.unlink()
    cuts = []
    for filler in found:
        before = [i for i, w in enumerate(words) if w["s"] < filler["s"]]
        if not before or before[-1] + 1 >= len(words) or filler["s"] < words[before[-1]]["e"]:
            continue
        i = before[-1]
        start, end = filler["s"], words[i + 1]["s"] - FILLER_KEEP
        sound_end = min(end, filler["e"])
        quiet = sum(max(0.0, min(sound_end, r["end"]) - max(start, r["start"])) for r in quiet_runs)
        if sound_end <= start or quiet > (sound_end - start) / 2:
            continue
        a = math.ceil((start - video_start) * fps - 1e-6)
        b = math.floor((end - video_start) * fps + 1e-6)
        if (b - a) / fps < TIGHT_MIN_CUT:
            continue
        cuts.append({
            "start_frame": a, "end_frame": b,
            "start": round(video_start + a / fps, 3), "end": round(video_start + b / fps, 3),
            "reason": "filler", "text": filler["w"].strip(".,;:?!"),
            "after": i, "after_word": words[i]["w"],
        })
    return cuts


def overlaps(a, b) -> bool:
    return a["start_frame"] < b["end_frame"] and b["start_frame"] < a["end_frame"]


def take_over(cuts, new):
    """cuts without those new overlaps, plus new, in order: a drop takes over a pause cut
    inside it, its edges already sit in the pauses."""
    return sorted([c for c in cuts if not overlaps(c, new)] + [new], key=lambda c: c["start_frame"])


def absorb(cuts, new):
    """cuts plus new, where new also covers every cut it overlaps: a hesitation cut
    swallows the pause or the other hesitation it runs into, so nothing of either stays."""
    hit = [c for c in cuts if overlaps(c, new)]
    if hit:
        first = min(hit + [new], key=lambda c: c["start_frame"])
        last = max(hit + [new], key=lambda c: c["end_frame"])
        new = {**new, "start_frame": first["start_frame"], "start": first["start"],
               "end_frame": last["end_frame"], "end": last["end"],
               "after": first["after"], "after_word": first["after_word"]}
    return sorted([c for c in cuts if not overlaps(c, new)] + [new], key=lambda c: c["start_frame"])


CUT_RANK = {"pause": 0, "filler": 1, "drop": 2}   # what a merged cut is reported as


def merge_close_cuts(cuts, words, keep_gap: float):
    """Two cuts that leave less than a shortened pause between them, and no word, become
    one: a sliver of a few frames between two splices shows as a jump. A drop stays a
    drop, so its words stay out of the captions."""
    merged = []
    for cut in cuts:
        prev = merged[-1] if merged else None
        if (prev is None or cut["start"] - prev["end"] >= keep_gap
                or any(prev["end"] < w["s"] < cut["start"] for w in words)):
            merged.append(cut)
            continue
        base = prev if CUT_RANK[prev["reason"]] >= CUT_RANK[cut["reason"]] else cut
        joined = {**base, "start_frame": prev["start_frame"], "start": prev["start"],
                  "end_frame": cut["end_frame"], "end": cut["end"],
                  "after": prev["after"], "after_word": prev["after_word"]}
        if prev["reason"] == cut["reason"] == "pause":
            joined["pause"] = round(prev["pause"] + cut["pause"], 3)
        if prev["reason"] == cut["reason"] == "drop":
            joined["from_index"], joined["to_index"] = prev["from_index"], cut["to_index"]
            joined["text"] = f"{prev['text']} {cut['text']}"
        merged[-1] = joined
    return merged


def find_words(words, phrase: str, start: int = 0):
    """Indices where the phrase begins in the words list, and its length in words."""
    target = [norm_word(w) for w in phrase.split() if norm_word(w)]
    normed = [norm_word(w["w"]) for w in words]
    hits = [i for i in range(start, len(words) - len(target) + 1)
            if target and normed[i:i + len(target)] == target]
    return hits, len(target)


def plan_drop(words, quiet_levels, fps, video_start, spec: str, clip_id, keep_gap: float):
    """A cut that removes a stretch of speech, given by its words: "first words ... last
    words", or one phrase to drop just that. Word times only find the two pauses, the
    edges then sit inside them, and between them the pause left over is as long as any
    other shortened pause. Or "start-end" in clip seconds, taken as given: for sound the
    words file does not hold."""
    times = STRETCH_RE.match(spec)
    if times:
        start, end = float(times.group(1)), float(times.group(2))
        if not words or start >= end or start <= words[0]["s"] or end >= words[-1]["e"]:
            fail(f"clip {clip_id}: the drop {spec} is empty or reaches the edge of the clip. Move the "
                 "clip's start or end with choose instead.")
        inside = [k for k, w in enumerate(words) if w["s"] >= start and w["e"] <= end]
        a = math.ceil((start - video_start) * fps - 1e-6)
        b = math.floor((end - video_start) * fps + 1e-6)
        after = max(k for k, w in enumerate(words) if w["s"] < start)
        return {
            "start_frame": a, "end_frame": b,
            "start": round(video_start + a / fps, 3), "end": round(video_start + b / fps, 3),
            "reason": "drop", "from_index": inside[0] if inside else after + 1,
            "to_index": inside[-1] if inside else after,
            "text": " ".join(words[k]["w"] for k in inside) or f"{start:.2f}-{end:.2f}",
            "after": after, "after_word": words[after]["w"],
        }
    first, sep, last = spec.partition(DROP_SEP)
    hits, n = find_words(words, first)
    if len(hits) != 1:
        fail(f"clip {clip_id}: \"{first.strip()}\" appears {len(hits)} times in the words file. Copy the "
             "words as written there, and use more of them if they repeat.")
    i = hits[0]
    j = i + n - 1
    if sep:
        hits, n = find_words(words, last, i)
        if not hits:
            fail(f"clip {clip_id}: \"{last.strip()}\" not found after \"{first.strip()}\" in the words file")
        j = hits[0] + n - 1
    if i == 0 or j >= len(words) - 1:
        fail(f"clip {clip_id}: this drop reaches the edge of the clip. Move the clip's start or end "
             "with choose instead.")

    def pause_near(t):
        """The pause that ends closest to t, the start of the first word after an edge.
        quiet_levels: the clip's quiet runs at each of noise_floors()."""
        for runs in quiet_levels:
            near = [r for r in runs if r["end"] >= t - DROP_BACK and r["start"] <= t + DROP_AHEAD]
            if near:
                return min(near, key=lambda r: abs(r["end"] - t))
        return None

    def first_pause_after(prev_word, t):
        """The first pause once prev_word is over, up to t. Any hesitation between it and
        the dropped words goes too."""
        for runs in quiet_levels:
            near = [r for r in runs if prev_word["s"] + 0.2 <= r["start"] <= t + DROP_AHEAD]
            if near:
                return min(near, key=lambda r: r["start"])
        return None

    before = first_pause_after(words[i - 1], words[i]["s"])
    after = pause_near(words[j + 1]["s"])
    if before is None or after is None:
        where = "before" if before is None else "after"
        fail(f"clip {clip_id}: no pause {where} \"{spec}\". A cut inside running speech splits words: "
             "widen the drop to the nearest pauses, or leave it in.")
    keep = pause_keep(words[i - 1], keep_gap)
    start = min(before["start"] + keep * TIGHT_HEAD, before["end"])
    end = max(after["end"] - keep * (1 - TIGHT_HEAD), after["start"])
    a = math.ceil((start - video_start) * fps - 1e-6)
    b = math.floor((end - video_start) * fps + 1e-6)
    if b <= a:
        fail(f"clip {clip_id}: could not place the drop \"{spec}\" (word times out of order?)")
    shown = [w["w"] for w in words[i:j + 1]]
    return {
        "start_frame": a, "end_frame": b,
        "start": round(video_start + a / fps, 3), "end": round(video_start + b / fps, 3),
        "reason": "drop", "from_index": i, "to_index": j,
        "text": " ".join(shown) if len(shown) <= 8 else " ".join(shown[:4] + ["..."] + shown[-4:]),
        "after": i - 1, "after_word": words[i - 1]["w"],
    }


def dropped_words(cuts):
    """Indices of the words that applied drops remove."""
    gone = set()
    for cut in cuts:
        if cut["reason"] == "drop":
            gone.update(range(cut["from_index"], cut["to_index"] + 1))
    return gone


def keep_ranges(cuts, frames: int):
    """Frame ranges [a, b) that survive the applied cuts, in order."""
    keeps, pos = [], 0
    for cut in sorted(cuts, key=lambda c: c["start_frame"]):
        a, b = max(cut["start_frame"], pos), min(cut["end_frame"], frames)
        if b <= a:
            continue
        if a > pos:
            keeps.append((pos, a))
        pos = b
    if pos < frames:
        keeps.append((pos, frames))
    return keeps


def tight_time(t: float, keeps, fps, video_start) -> float:
    """Clip time -> time in the tightened clip. A time inside a removed range lands on
    the splice."""
    out = 0.0
    for a, b in keeps:
        s, e = video_start + a / fps, video_start + b / fps
        if t < s:
            return out
        if t < e:
            return out + (t - s)
        out += e - s
    return out


def remap_words(words, keeps, fps, video_start, gone=()):
    """The words of words.tsv moved onto the tightened clip's timeline, without the
    dropped ones (gone: their indices)."""
    out = []
    for i, word in enumerate(words):
        if i in gone:
            continue
        s = tight_time(word["s"], keeps, fps, video_start)
        e = tight_time(word["e"], keeps, fps, video_start)
        out.append({"w": word["w"], "s": s, "e": max(e, s + MIN_WORD)})
    return out


def tighten_graph(keeps, fps, video_start) -> str:
    """trim/atrim each kept range and concat them. Video is trimmed half a frame early so a
    frame timestamp never sits on a boundary; audio uses the exact frame times, so both
    streams of a piece have the same length and concat has nothing to pad. (aselect would
    only cut on whole audio frames and drift.)"""
    n = len(keeps)
    lines = [f"[0:v]split={n}" + "".join(f"[v{i}]" for i in range(n)),
             f"[0:a]asplit={n}" + "".join(f"[a{i}]" for i in range(n))]
    for i, (a, b) in enumerate(keeps):
        vs = max(0.0, video_start + (a - 0.5) / fps)
        ve = video_start + (b - 0.5) / fps
        ts, te = video_start + a / fps, video_start + b / fps
        lines.append(f"[v{i}]trim=start={vs:.6f}:end={ve:.6f},setpts=PTS-STARTPTS[pv{i}]")
        fades = ""
        if i > 0:
            fades += f",afade=t=in:d={TIGHT_FADE}"
        if i < n - 1:
            fades += f",afade=t=out:st={te - ts - TIGHT_FADE:.6f}:d={TIGHT_FADE}"
        lines.append(f"[a{i}]atrim=start={ts:.6f}:end={te:.6f},asetpts=PTS-STARTPTS{fades}[pa{i}]")
    lines.append("".join(f"[pv{i}][pa{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
    return ";\n".join(lines) + "\n"


def print_tighten_report(clip_id, words, plan, keeps, gaps):
    """Cut times are in the tightened clip, as its player shows them."""
    fps = plan["fps"]
    duration = plan["frames"] / fps
    tight = sum(b - a for a, b in keeps) / fps
    removed = duration - tight
    print(f"Clip {clip_id}: {duration:.1f} s -> {tight:.1f} s "
          f"({removed:.1f} s out, {100 * removed / duration:.0f}%), {len(plan['cuts'])} cuts")
    st = plan["settings"]
    print(f"  pauses: quieter than {st['floor']} dB for {st['min_pause']:.2f} s or more, "
          f"shortened to {st['keep']:.2f} s (+{TIGHT_SENTENCE_EXTRA:.2f} s after a sentence)")
    for n, cut in enumerate(plan["cuts"], 1):
        length = cut["end"] - cut["start"]
        if cut["reason"] == "drop":
            state = f"dropped \"{cut['text']}\", {length:.1f} s out"
        elif cut["reason"] == "filler":
            state = f"hesitation \"{cut['text']}\", {length:.2f} s out"
        else:
            state = f"pause {cut['pause']:.2f} s -> {cut['pause'] - length:.2f} s"
        at = tight_time(cut["start"], keeps, fps, plan["video_start"])
        print(f"  [{n}] {clock(at)} after \"{cut['after_word']}\": {state}")
    marks = {}
    for n, cut in enumerate(plan["cuts"], 1):
        marks.setdefault(cut["after"], []).append(f"[{n}]")
    gone = dropped_words(plan["cuts"])
    text = " ".join(marks.get(None, []))
    for i, word in enumerate(words):
        if i not in gone:
            text += " " + " ".join([word["w"]] + marks.get(i, []))
    print(textwrap.fill(text.strip(), width=100, initial_indent="  ", subsequent_indent="  "))
    for gap in gaps:
        at = tight_time(gap["start"], keeps, fps, plan["video_start"])
        print(f"  check at {clock(at)}: {describe_untranscribed(gap, words)}. A hesitation goes with "
              f"--drop '{clip_id}=<start>-<end>' (clip seconds), speech past the edge with choose.")
    if tight > TOO_LONG_S:
        print(f"  warning: still over {TOO_LONG_S:.0f} s. Drop more, or move the clip's start or end with choose.")


def cmd_tighten(args, root: Path, work_dir: Path):
    """Plan the cuts (long pauses shortened, --drop stretches removed) from scratch, write
    the plan and render the tightened clip, without captions."""
    drops = id_pairs(args.drop)
    for clip_id in clip_ids(args, work_dir):
        final, base = clip_paths(work_dir, clip_id)
        clip = base.with_suffix(".mp4")
        words = read_words(Path(str(base) + ".words.tsv"))
        fps, video_start, frames = ffprobe_video(clip)
        levels = [merge_quiet_runs(detect_silences(clip, TIGHT_DETECT_S, noise), TIGHT_MERGE_S)
                  for noise in noise_floors()]
        quiet = merge_quiet_runs(detect_silences(clip, TIGHT_DETECT_S, f"{args.floor}dB"), TIGHT_MERGE_S)
        duration = ffprobe_duration(clip)
        cuts = plan_pauses(words, quiet, duration, fps, video_start, args.min_pause, args.keep)
        if args.fillers:
            for filler in plan_fillers(base, default_model(root), words, quiet, fps, video_start):
                cuts = absorb(cuts, filler)
        for cid, spec in drops:
            if cid == clip_id:
                cuts = take_over(cuts, plan_drop(words, levels, fps, video_start, spec, clip_id, args.keep))
        cuts = merge_close_cuts(cuts, words, args.keep)
        plan = {"fps": fps, "video_start": video_start, "frames": frames, "words": len(words), "cuts": cuts,
                "settings": {"floor": args.floor, "min_pause": args.min_pause, "keep": args.keep}}
        save_json(Path(str(base) + ".tighten.json"), plan)
        keeps = keep_ranges(cuts, frames)
        print_tighten_report(clip_id, words, plan, keeps, untranscribed(words, quiet, duration, cuts))
        if len(keeps) < 2:
            print("  nothing to tighten: burn will use the clip as it is.")
            continue
        graph_name, out_name = f"clip_{clip_id}.tighten.graph", f"clip_{clip_id}.tight.mp4"
        (final / graph_name).write_text(tighten_graph(keeps, fps, video_start), encoding="utf-8")
        # One decode, one encode, run inside edit/ like burn. The graph goes in a file:
        # a long clip has dozens of pieces.
        if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", clip.name,
                "-/filter_complex", graph_name, "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_name], cwd=final).returncode:
            fail(f"ffmpeg failed tightening clip {clip_id}")
        print(f"Wrote {final / out_name}")


def tightened_inputs(base: Path, clip: Path, words):
    """(clip, words) for burn: the tightened pair when tighten has shortened something."""
    plan_path = Path(str(base) + ".tighten.json")
    if not plan_path.is_file():
        return clip, words
    plan = load_json(plan_path)
    keeps = keep_ranges(plan["cuts"], plan["frames"])
    if len(keeps) < 2:
        return clip, words
    if plan["words"] != len(words):
        fail("the words file gained or lost a line since tighten: run tighten again (with the drops)")
    return (Path(str(base) + ".tight.mp4"),
            remap_words(words, keeps, plan["fps"], plan["video_start"], dropped_words(plan["cuts"])))


# ------------------------------------------------------------------ edit (fine-tune in a video editor)

# The proxy holds this much of the recording before and after the cut, so an edge can be
# dragged out in the editor (to finish a word the cut lands in). No words there: no captions.
EDIT_PAD = 5.0


def edit_origin(cut) -> float:
    """Source time of the proxy's first frame."""
    return round(max(0.0, cut["start"] - EDIT_PAD), 2)


def otio_timeline(name, items, metadata):
    """An OpenTimelineIO timeline, as plain JSON: items (file, first frame, end frame, frames
    in the file, fps) one after the other on V1 and A1."""
    def rt(value, fps):
        return {"OTIO_SCHEMA": "RationalTime.1", "rate": fps, "value": float(value)}

    def tr(start, duration, fps):
        return {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(start, fps), "duration": rt(duration, fps)}

    def track(kind, track_name):
        return {"OTIO_SCHEMA": "Track.1", "name": track_name, "kind": kind, "metadata": {}, "effects": [],
                "markers": [], "source_range": None,
                "children": [{"OTIO_SCHEMA": "Clip.1", "name": f"{name} {n}", "metadata": {}, "effects": [],
                              "markers": [], "source_range": tr(a, b - a, fps),
                              "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": path.name,
                                                  "metadata": {}, "target_url": path.resolve().as_uri(),
                                                  "available_range": tr(0, frames, fps)}}
                             for n, (path, a, b, frames, fps) in enumerate(items, 1)]}
    return {"OTIO_SCHEMA": "Timeline.1", "name": name, "metadata": {"clips": metadata},
            "global_start_time": rt(0, items[0][4]),
            "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "metadata": {}, "effects": [], "markers": [],
                       "source_range": None, "children": [track("Video", "V1"), track("Audio", "A1")]}}


def captions_srt(words) -> str:
    """Plain captions for the proxy, a few words at a time."""
    chunks = make_chunks(words, lambda c: len(c) <= 4 and sum(len(w["w"]) + 1 for w in c) <= 24)
    blocks = []
    for n, chunk in enumerate(chunks):
        end = chunk[-1]["e"] + LAST_WORD_HOLD
        if n + 1 < len(chunks):
            end = min(end, chunks[n + 1][0]["s"])
        text = " ".join(display(w["w"], PRESET["style"]) for w in chunk)
        blocks.append(f"{n + 1}\n{srt_time(chunk[0]['s'])} --> {srt_time(end)}\n{text}\n")
    return "\n".join(blocks)


def cmd_edit(args, root: Path, work_dir: Path):
    """For each cut clip: edit/clip_<id>.edit.mp4, the recording from EDIT_PAD before the cut
    to EDIT_PAD after it with the captions burned in, and edit/clip_<id>.otio, a timeline
    of it holding the cut and the tighten plan, to open in a video editor. An export of the
    edited timeline to edit/clip_<id>.edited.otio is what burn uses then."""
    cands = {c["id"]: c for c in load_json(work_dir / "highlights.json")["candidates"]}
    for clip_id in clip_ids(args, work_dir):
        final, base = clip_paths(work_dir, clip_id)
        cut = cands[clip_id]["cut"]
        timeline, edited = Path(str(base) + ".otio"), Path(str(base) + ".edited.otio")
        if edited.is_file() and timeline.is_file() and edited_is_stale(timeline, cut):
            fail(f"clip {clip_id}: the cut moved, so {edited.name} no longer fits the new proxy. Delete or "
                 "rename it (it holds the edits made in the editor), then run edit again.")
        clip = base.with_suffix(".mp4")
        fps, video_start, frames = ffprobe_video(clip)
        keeps = [(0, frames)]
        plan_path = Path(str(base) + ".tighten.json")
        if plan_path.is_file():
            plan = load_json(plan_path)
            keeps = keep_ranges(plan["cuts"], plan["frames"])
        origin = edit_origin(cut)
        shift = cut["start"] - origin
        offset = round(shift * fps)
        words = [dict(w, s=w["s"] + shift, e=w["e"] + shift) for w in read_words(Path(str(base) + ".words.tsv"))]
        srt_name, proxy_name = f"clip_{clip_id}.edit.srt", f"clip_{clip_id}.edit.mp4"
        (final / srt_name).write_text(captions_srt(words), encoding="utf-8")
        # Run inside edit/ so the subtitles filter gets a bare file name (no escaping).
        if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
                "-ss", f"{origin:.2f}", "-t", f"{cut['end'] + EDIT_PAD - origin:.2f}",
                "-i", str((work_dir / "source.mp4").resolve()),
                "-vf", f"scale=-2:540,subtitles={srt_name}:force_style='FontSize=20,Outline=2,MarginV=24'",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", proxy_name], cwd=final).returncode:
            fail(f"ffmpeg failed rendering the proxy of clip {clip_id}")
        proxy = final / proxy_name
        proxy_frames = ffprobe_video(proxy)[2]
        save_json(timeline, otio_timeline(f"{work_dir.name} clip {clip_id}",
                                          [(proxy, a + offset, b + offset, proxy_frames, fps) for a, b in keeps],
                                          {"origin": origin, "cut": [cut["start"], cut["end"]]}))
        print(f"Wrote {proxy} and {timeline}: open the .otio in the editor, export it as {edited.name}")


def otio_ranges(path: Path, name: str):
    """The edited timeline's cut: [(file, start s, end s)] of its audio track, in order. The
    audio is the cut: a drag that moved the video alone cannot put picture and speech apart.
    name: what the timeline is, for the warnings."""
    ranges = {}
    for track in load_json(path)["tracks"]["children"]:
        found = []
        for c in track["children"]:
            if not c["OTIO_SCHEMA"].startswith("Clip."):
                continue   # a gap: left out, as if closed
            # Clip.1 has one media_reference; Clip.2 (Resolve's export) a dict of them.
            ref = c.get("media_reference") or c["media_references"][c["active_media_reference_key"]]
            url = ref["target_url"]
            start, duration = c["source_range"]["start_time"], c["source_range"]["duration"]
            found.append((unquote(urlparse(url).path) if url.startswith("file:") else url,
                          start["value"] / start["rate"], (start["value"] + duration["value"]) / duration["rate"]))
        ranges.setdefault(track["kind"], found)
    if not ranges.get("Audio"):
        fail(f"{path}: no audio track with clips in it")
    if ranges.get("Video") != ranges["Audio"]:
        print(f"warning: {name}: the video and audio tracks of {path.name} differ; the audio is used")
    print(f"{name}: using the edited timeline {path.name}")
    return ranges["Audio"]


def edited_is_stale(timeline: Path, cut) -> bool:
    """True when the cut moved since edit wrote the timeline (and its proxy)."""
    return load_json(timeline)["metadata"]["clips"]["cut"] != [cut["start"], cut["end"]]


def edited_inputs(work_dir: Path, clip_id, base: Path, cut, words):
    """(clip, words) for burn from the edited timeline, edit/clip_<id>.edited.otio: its
    audio ranges cut from the recording into clip_<id>.edited.mp4, and the words moved onto
    it. None when there is no edited timeline."""
    edited = Path(str(base) + ".edited.otio")
    if not edited.is_file():
        return None
    timeline = Path(str(base) + ".otio")
    if edited_is_stale(timeline, cut):
        fail(f"clip {clip_id}: the cut moved after edit, so {edited.name} no longer fits. Rename it (it "
             "holds the edits made in the editor), run edit again, redo the edits and export again.")
    origin = load_json(timeline)["metadata"]["clips"]["origin"]
    proxy = Path(str(base) + ".edit.mp4")
    fps, video_start, frames = ffprobe_video(proxy)
    keeps = [(round(a * fps), round(b * fps)) for _, a, b in otio_ranges(edited, f"clip {clip_id}")]
    shift = cut["start"] - origin
    first, last = shift, cut["end"] - origin
    for a, b in keeps:
        for lo, hi in ((a / fps, min(b / fps, first)), (max(a / fps, last), b / fps)):
            if hi - lo > 0.1:
                print(f"  warning: {clock(lo)}-{clock(hi)} in the proxy is outside the cut: no captions there. "
                      "To caption it, move the edge with choose, then cut --force and edit again.")
    words = [dict(w, s=w["s"] + shift, e=w["e"] + shift) for w in words]
    inside = lambda t: any(video_start + a / fps <= t < video_start + b / fps for a, b in keeps)
    gone = {i for i, w in enumerate(words) if not inside(w["s"])}
    final = base.parent
    graph_name, out_name = f"clip_{clip_id}.edited.graph", f"clip_{clip_id}.edited.mp4"
    (final / graph_name).write_text(tighten_graph(keeps, fps, video_start), encoding="utf-8")
    # The same stretch of the recording as the proxy, so frame numbers match.
    if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{origin:.2f}",
            "-t", f"{frames / fps:.3f}", "-i", str((work_dir / "source.mp4").resolve()),
            "-/filter_complex", graph_name, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_name], cwd=final).returncode:
        fail(f"ffmpeg failed cutting the edited timeline of clip {clip_id}")
    return final / out_name, remap_words(words, keeps, fps, video_start, gone)


# ------------------------------------------------------------------ burn

def ass_colour(hex_rgb: str) -> str:
    """RRGGBB as an ASS colour (&HAABBGGRR, opaque)."""
    h = hex_rgb.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ass_text(text: str) -> str:
    """Text libass draws as written: { } and \\ would start override tags."""
    return text.replace("{", "(").replace("}", ")").replace("\\", "/")


def display(word: str, style) -> str:
    text = ass_text(word.rstrip(STRIP_PUNCT).lstrip("¿¡"))
    return text.upper() if style["uppercase"] else text


def make_chunks(words, fits):
    """What is on screen at once: words while fits(words) holds. A long pause or a word
    ending a sentence always closes a chunk."""
    chunks, cur = [], []
    for word in words:
        if cur:
            gap = word["s"] - cur[-1]["e"]
            if not fits(cur + [word]) or gap >= GAP_BREAK or cur[-1]["w"][-1:] in BREAK_AFTER:
                chunks.append(cur)
                cur = []
        cur.append(word)
    if cur:
        chunks.append(cur)
    return chunks


def ass_header(*styles) -> str:
    """An .ass file header for the vertical canvas. Each style is (name, font, size, colour,
    outline, shadow, alignment, margin_v). A bold is often not a family of its own (Satoshi
    Bold is the bold of Satoshi), so a font name ending in " Bold" sets the bold flag.
    "YCbCr Matrix: None": colours as written; without it libass shifts them (03E0CF came out
    00C9D0, off from the logos)."""
    lines = [f"Style: {name},{font.removesuffix(' Bold')},{size:.2f},{colour},{colour},&H00000000,&H80000000,"
             f"{-1 if font.endswith(' Bold') else 0},0,0,0,100,100,0,0,1,{outline},{shadow},{align},0,0,{margin_v},1"
             for name, font, size, colour, outline, shadow, align, margin_v in styles]
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {CANVAS_W}
PlayResY: {CANVAS_H}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{chr(10).join(lines)}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def cubic_bezier(points):
    """CSS cubic-bezier(x1, y1, x2, y2) as a function of time 0..1 (Newton's method, as
    stream/overlay/background.js does)."""
    x1, y1, x2, y2 = points
    cx, cy = 3 * x1, 3 * y1
    bx, by = 3 * (x2 - x1) - cx, 3 * (y2 - y1) - cy
    ax, ay = 1 - cx - bx, 1 - cy - by

    def ease(x):
        t = x
        for _ in range(8):
            err = ((ax * t + bx) * t + cx) * t - x
            slope = (3 * ax * t + 2 * bx) * t + cx
            if abs(err) < 1e-6 or abs(slope) < 1e-6:
                break
            t -= err / slope
        t = min(1.0, max(0.0, t))
        return ((ay * t + by) * t + cy) * t
    return ease


def ass_drawing_rect(x, y, w, h) -> str:
    return f"{{\\an7\\pos({x:.1f},{y:.1f})\\p1}}m 0 0 l {w:.1f} 0 l {w:.1f} {h:.1f} l 0 {h:.1f}{{\\p0}}"


def build_captions(words, duration: float, fps: float, cap) -> list:
    """Dialogue lines for the captions: one line of words at a time, centred, and a box that
    slides from each word to the next as it is spoken, taking its width. The word under the
    box turns accent_text: the same words, clipped to the box, drawn on top."""
    st = PRESET["style"]
    font, px = look_font("Bold"), cap["size"]
    shown = {id(w): display(w["w"], st) for w in words}
    widths = {id(w): text_width(shown[id(w)], font, px) for w in words}

    def line_width(chunk):
        return sum(widths[id(w)] for w in chunk) + cap["gap"] * (len(chunk) - 1)

    ease = cubic_bezier(cap["ease"])
    top, height, pad = cap["y"], cap["height"], cap["pad"]
    mid = top + height / 2
    frame = 1 / fps
    out = []
    chunks = make_chunks(words, lambda c: line_width(c) <= cap["max_width"])
    for ci, chunk in enumerate(chunks):
        start = chunk[0]["s"]
        end = max(chunk[-1]["e"], chunk[-1]["s"] + 0.15) + LAST_WORD_HOLD
        if ci + 1 < len(chunks):
            end = min(end, chunks[ci + 1][0]["s"])
        end = min(end, duration)
        if end <= start:
            continue
        x = cap["center"] - line_width(chunk) / 2
        placed = []                                     # (x, width, text) per word
        for w in chunk:
            placed.append((x, widths[id(w)], shown[id(w)]))
            x += widths[id(w)] + cap["gap"]
        rects = [(px_ - pad, wd + 2 * pad) for px_, wd, _ in placed]
        # the box: still on each word, sliding into the next one from its start
        pieces = []                                     # (t0, t1, x, width)
        t = start
        for i in range(len(chunk)):
            nxt = chunk[i + 1]["s"] - cap["lead"] if i + 1 < len(chunk) else end
            nxt = min(max(nxt, t), end)
            if i + 1 < len(chunk):
                limit = chunk[i + 2]["s"] - cap["lead"] if i + 2 < len(chunk) else end
                move_end = min(nxt + cap["move"], max(limit, nxt), end)
            if nxt > t:
                pieces.append((t, nxt, *rects[i]))
            if i + 1 < len(chunk) and move_end > nxt:
                steps = max(1, round((move_end - nxt) / frame))
                (x0, w0), (x1, w1) = rects[i], rects[i + 1]
                for k in range(steps):
                    a, b = nxt + (move_end - nxt) * k / steps, nxt + (move_end - nxt) * (k + 1) / steps
                    e = ease((k + 0.5) / steps)
                    pieces.append((a, b, x0 + (x1 - x0) * e, w0 + (w1 - w0) * e))
                t = move_end
            else:
                t = nxt
        for px_, _, text in placed:
            out.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},Word,,0,0,0,,{{\\an4\\pos({px_:.1f},{mid:.1f})}}{text}")
        for t0, t1, bx, bw in pieces:
            a, b = ass_time(t0), ass_time(t1)
            if a == b:
                continue
            out.append(f"Dialogue: 0,{a},{b},Box,,0,0,0,,{ass_drawing_rect(bx, top, bw, height)}")
            clip = f"\\clip({bx:.1f},{top:.1f},{bx + bw:.1f},{top + height:.1f})"
            for px_, wd, text in placed:
                if px_ < bx + bw and px_ + wd > bx:
                    out.append(f"Dialogue: 2,{a},{b},Active,,0,0,0,,{{\\an4\\pos({px_:.1f},{mid:.1f}){clip}}}{text}")
    return out


def text_box(item, values) -> tuple:
    """(left, top, width, height, ass line) of a layout text: its template filled from values,
    aligned at x (left, center or right), its line box starting at y."""
    text = item["text"].format(**values)
    font = look_font(item.get("weight", "Medium"))
    width = text_width(text, font, item["size"])
    height = item["size"] * item.get("line_height", 1.3)
    align = item.get("align", "left")
    left = item["x"] - {"left": 0, "center": width / 2, "right": width}[align]
    an = {"left": 4, "center": 5, "right": 6}[align]
    line = (f"{{\\an{an}\\pos({item['x']:.1f},{item['y'] + height / 2:.1f})\\fn{font.removesuffix(' Bold')}"
            f"\\b{1 if font.endswith(' Bold') else 0}\\fs{ass_size(font, item['size']):.2f}"
            f"\\c{ass_colour(item['colour'])}}}{text}")
    return left, item["y"], width, height, line


def image_box(item) -> tuple:
    """(left, top, width, height) of a layout image: its own size, or scaled to width w."""
    w, h = ffprobe_size(item["file"])
    if item.get("w"):
        w, h = item["w"], item["w"] * h / w
    left = item["x"] - {"left": 0, "center": w / 2, "right": w}[item.get("align", "left")]
    return left, item["y"], w, h


def overlay_images(images, first_input: int, label: str):
    """ffmpeg inputs and filter steps that place the layout's images on [label]."""
    inputs, steps = [], []
    for n, item in enumerate(images):
        left, top, w, _ = image_box(item)
        inputs += ["-loop", "1", "-i", str(item["file"])]
        k = first_input + n
        steps.append(f"[{k}:v]scale={round(w)}:-1:flags=lanczos[im{n}];"
                     f"[{label}][im{n}]overlay={round(left)}:{round(top)}:shortest=1[{label}{n}]")
        label = f"{label}{n}"
    return inputs, steps, label


# ------------------------------------------------------------------ background blocks
# A port of stream/overlay/background.js to the vertical canvas: horizontal stripes on a
# grid of cells, cut by a density map, that slide and bend the way the overlays do. Here
# the density map is random for each clip (seeded, so the same clip always gets the same
# background) and the motion ends where it started, so the reel loops without a jump.

def random_density_map(rng, cols: int, rows: int, spec) -> list:
    """rows of digits (tenths of the stripe thickness): one to three dense spots at random
    corners and edges, at least one in the top half and one in the bottom half, fading
    with distance."""
    anchors = [(0, 0), (0.5, 0), (1, 0), (0, 0.3), (1, 0.3), (0, 0.7), (1, 0.7), (0, 1), (0.5, 1), (1, 1)]
    if spec["anchors"] == "corners":
        anchors = [(0, 0), (1, 0), (0, 1), (1, 1)]
    top = [a for a in anchors if a[1] < 0.5]
    bottom = [a for a in anchors if a[1] > 0.5]
    spots = [rng.choice(top), rng.choice(bottom)]
    spots += rng.sample(anchors, rng.randint(spec["spots"][0], spec["spots"][1]) - 2) if spec["spots"][1] > 2 else []
    grid = [[0.0] * cols for _ in range(rows)]
    for ax, ay in spots:
        peak = rng.uniform(*spec["peak"])
        radius = rng.uniform(*spec["radius"])
        for r in range(rows):
            for c in range(cols):
                fx, fy = (c + 0.5) / cols, (r + 0.5) / rows
                d = math.hypot((fx - ax) * cols / max(cols, rows) * 2, (fy - ay) * rows / max(cols, rows) * 2)
                grid[r][c] = max(grid[r][c], peak * max(0.0, 1 - d / radius))
    return ["".join(str(min(9, int(v))) for v in row) for row in grid]


def lit_cells(spec, density, avoid, around=()) -> list:
    """(row, col, share) of the cells that can light up: the map spread smoothly over the
    grid, minus the cells within the margin of what avoid lists (x, y, w, h), and minus
    the cells touching an ellipse round each of around (logos, texts): its box grown by
    round_margin across and down, so the blocks keep a wide, rounded berth."""
    cols, rows = spec["grid"]
    cw, ch = CANVAS_W / cols, CANVAS_H / rows
    m = spec["margin"]
    boxes = [(x - m, y - m, x + w + m, y + h + m) for x, y, w, h in avoid]
    mx, my = spec["round_margin"]
    ellipses = [(x + w / 2, y + h / 2, w / 2 + mx, h / 2 + my) for x, y, w, h in around]
    if spec["safe"]:
        ellipses.append(tuple(spec["safe"]))

    def touches(x0, y0, ex, ey, rx, ry):
        nx, ny = min(max(ex, x0), x0 + cw), min(max(ey, y0), y0 + ch)   # the cell's point nearest the centre
        return ((nx - ex) / rx) ** 2 + ((ny - ey) / ry) ** 2 < 1

    def digit(x, y):
        y = min(len(density) - 1, max(0, y))
        x = min(len(density[0]) - 1, max(0, x))
        return int(density[y][x]) / 10

    cells = []
    for row in range(rows):
        for col in range(cols):
            fx = (col + 0.5) / cols * len(density[0]) - 0.5
            fy = (row + 0.5) / rows * len(density) - 0.5
            x, y = math.floor(fx), math.floor(fy)
            a, b = fx - x, fy - y
            share = ((digit(x, y) * (1 - a) + digit(x + 1, y) * a) * (1 - b)
                     + (digit(x, y + 1) * (1 - a) + digit(x + 1, y + 1) * a) * b)
            if share <= 0:
                continue
            x0, y0 = col * cw, row * ch
            if any(x0 < r and x0 + cw > l and y0 < bt and y0 + ch > t for l, t, r, bt in boxes):
                continue
            if any(touches(x0, y0, *e) for e in ellipses):
                continue
            cells.append((row, col, share))
    return cells


def block_offsets(rng, spec, frames: int) -> list:
    """(x, y) offset per frame: moves picked at random like the overlays (a gap from gaps,
    a spot within step of the last one, inside reach), the last one landing back on (0, 0)
    on the final frame."""
    ease = cubic_bezier(spec["ease"])
    gaps, (sx, sy), (rx, ry) = spec["gaps"], spec["step"], spec["reach"]

    def within(now, step, reach):
        lo, hi = max(-reach, now - step), min(reach, now + step)
        return lo + rng.random() * (hi - lo)

    keys = [(0, 0.0, 0.0)]
    shortest = min(gaps)
    while True:
        f = keys[-1][0] + rng.choice(gaps)
        if f > frames - shortest:
            break
        keys.append((f, within(keys[-1][1], sx, rx), within(keys[-1][2], sy, ry)))
    keys.append((max(frames, keys[-1][0] + 1), 0.0, 0.0))
    out, k = [], 0
    for f in range(frames):
        while f >= keys[k + 1][0]:
            k += 1
        (f0, x0, y0), (f1, x1, y1) = keys[k], keys[k + 1]
        e = ease((f - f0) / (f1 - f0))
        out.append((x0 + (x1 - x0) * e, y0 + (y1 - y0) * e))
    return out


def block_mask(spec, cells, offset) -> bytes:
    """One frame of the blocks at the grid's resolution: a byte per cell, 255 where lit."""
    cols, rows = spec["grid"]
    period, ox, oy = spec["period"], offset[0], offset[1]
    base = spec["phase"] - ox / 100 * period
    mask = bytearray(cols * rows)
    for row, col, share in cells:
        wave = -spec["wave"] * math.sin(((cols / 2 - (col + 0.5)) / cols + oy / 100) * 2 * math.pi)
        d = row - base - wave
        distance = abs(((d % period) + period + period / 2) % period - period / 2)
        if distance < share * period / 2:
            mask[row * cols + col] = 255
    return bytes(mask)


def background_graph(spec, mask_input: int, noise_input: int, fps: str, label: str) -> str:
    """Filter steps for [label]: the background colour, the blocks from the mask input
    (with their grain), then the noise over both, as the overlays do."""
    st = PRESET["style"]
    cols, rows = spec["grid"]
    steps = [f"color=c=0x{st['background']}:s={CANVAS_W}x{CANVAS_H}:r={fps},format=gbrp[bgc]",
             f"[{mask_input}:v]scale={CANVAS_W}:{CANVAS_H}:flags=neighbor,format=gray[mask]",
             f"color=c=0x{spec['color']}:s={CANVAS_W}x{CANVAS_H}:r={fps},format=gbrp[blk]"]
    if spec["noise"]:
        steps.append(f"[{noise_input}:v]transpose=1,scale={CANVAS_W}:{CANVAS_H},format=gbrp,split[n1][n2]")
        grain = spec["grain"] * 3.5 / 2 / 255
        # normal blend: top x opacity + bottom x (1 - opacity), so the noise goes on top
        steps.append(f"[n1][blk]blend=all_mode=normal:all_opacity={grain:.4f}:shortest=1[blkg]")
        blocks = "blkg"
    else:
        blocks = "blk"
    steps.append(f"[{blocks}]format=gbrap[blka];[blka][mask]alphamerge[blocks]")
    steps.append("[bgc][blocks]overlay=0:0:shortest=1,format=gbrp[bgb]")
    if spec["noise"]:
        steps.append(f"[bgb][n2]blend=all_mode=overlay:all_opacity={spec['noise_opacity']}:shortest=1[{label}]")
    else:
        steps.append(f"[bgb]null[{label}]")
    return ";".join(steps)


# ------------------------------------------------------------------ the picture

def stream_layouts() -> dict:
    """stream/overlay/layouts.js: the OBS scenes' slots, [x, y, w, h] on the 1920x1080
    recording. obs-scenes.py reads the same file the same way."""
    path = repo_root().parent / "stream" / "overlay" / "layouts.js"
    text = path.read_text(encoding="utf-8")
    return json.loads(text[text.index("=", text.index("window.LAYOUTS")) + 1:].strip().rstrip(";"))


def scene_crop(scene: str, show: str) -> str:
    layouts = stream_layouts()
    if scene not in layouts:
        fail(f"no scene \"{scene}\" in stream/overlay/layouts.js: {', '.join(layouts)}")
    if show not in layouts[scene]:
        have = [k for k in ("camera", "screen") if k in layouts[scene]]
        fail(f"scene \"{scene}\" has no {show}: it shows {', '.join(have)}")
    x, y, w, h = layouts[scene][show]
    return f"{w}:{h}:{x}:{y}"


def check_crop(crop: str) -> str:
    """--crop: W:H:X:Y in recording pixels, or "none"; checked before it is stored."""
    if crop != "none" and not re.fullmatch(r"\d+:\d+:\d+:\d+", crop):
        fail(f"--crop {crop}: give W:H:X:Y in recording pixels, e.g. 898:720:500:100, or none")
    return crop


def framing_options(args) -> dict:
    """The picture's crop and fit, and the screen slot, as burn's options give them (None:
    not given). --scene and --show pick a slot of the OBS layouts, --crop a part of the
    recording ("none" clears it). A camera fills the picture box (its sides cut); the
    screen fits inside it whole; --fit overrides that. --scene also gives its screen slot,
    for a look with a screen box when the talk has no PDF (the PDF's pages, --slide, go
    first); a scene of a single shot (a room camera) has none: its screen box takes the PDF
    only."""
    crop = fit = screen = None
    if args.scene or args.show:
        if not (args.scene and args.show):
            fail("give --scene and --show together")
        crop, fit = scene_crop(args.scene, args.show), ("fit" if args.show == "screen" else "fill")
        screen = scene_crop(args.scene, "screen") if "screen" in stream_layouts()[args.scene] else "none"
    elif args.crop:
        crop, fit = check_crop(args.crop), "fill"
    return {"crop": crop, "fit": args.fit or fit, "screen": screen}


def parse_stretches(given, flag: str, regex, usage: str, make):
    """A repeatable burn option: each value matched by regex (a stretch START-END first, in
    the final clip's seconds) and made into a stored item by make. None when not given, []
    when cleared ("none")."""
    if not given:
        return None
    items = []
    for spec in given:
        if spec == "none":
            continue
        m = regex.match(spec)
        if not m or float(m.group(1)) >= float(m.group(2)):
            fail(f"{flag} {spec}: give {usage}")
        items.append(make(m))
    return items


def slide_option(given):
    """--slide A-B:PAGE: pages of the talk's PDF shown for a while, in the talk's order."""
    slides = parse_stretches(given, "--slide", SLIDE_RE, "START-END:PAGE in the final clip's seconds, e.g. 6.5-11:20",
                             lambda m: {"start": float(m.group(1)), "end": float(m.group(2)), "page": int(m.group(3))})
    if slides:
        slides.sort(key=lambda sl: sl["start"])
        pages = [sl["page"] for sl in slides]
        if pages != sorted(pages):
            fail(f"--slide pages go back ({', '.join(map(str, pages))}): keep the talk's order, like the speaker")
    return slides


def zoom_option(given):
    """--zoom A-B:W:H:X:Y[:whole]: stretches where the picture box shows a part of the
    camera, such as the person speaking (recording pixels)."""
    zooms = parse_stretches(given, "--zoom", ZOOM_RE,
                            "START-END:W:H:X:Y[:whole], final clip seconds and recording pixels",
                            lambda m: {"start": float(m.group(1)), "end": float(m.group(2)),
                                       "crop": ":".join(m.group(k) for k in range(3, 7)), "whole": bool(m.group(7))})
    if zooms:
        zooms.sort(key=lambda z: z["start"])
        if any(a["end"] > b["start"] for a, b in zip(zooms, zooms[1:])):
            fail("--zoom stretches overlap")
    return zooms


def stretch_option(given, flag: str, example: str):
    """--mute or --tone A-B: stretches of the final clip, sorted."""
    stretches = parse_stretches(given, flag, STRETCH_RE, f"START-END in the final clip's seconds, e.g. {example}",
                                lambda m: [float(m.group(1)), float(m.group(2))])
    return None if stretches is None else sorted(stretches)


def store(cands, ids, key: str, value):
    """Burn's options belong to the clip: stored on its candidate, so later burns and the
    cover keep them. None leaves what is stored; "none" or [] clears it."""
    if value is None:
        return
    for i in ids:
        cands[i].pop(key, None)
        if value != "none" and value != []:
            cands[i][key] = value


def fill_crop(crop, size, box) -> tuple:
    """(w, h, x, y): the crop (or the whole picture, of size) cut to the box's shape round
    its middle, so it covers the box."""
    bw, bh = box[2], box[3]
    width, height = size
    cx = cy = 0
    if crop:
        width, height, cx, cy = (int(v) for v in crop.split(":"))
    if width / height > bw / bh:
        w2 = round(height * bw / bh)
        cx, width = cx + (width - w2) // 2, w2
    else:
        h2 = round(width * bh / bw)
        cy, height = cy + (height - h2) // 2, h2
    return width, height, cx, cy


def picture_graph(crop, fit, size, box) -> tuple:
    """(filter for [0:v], x, y, w, h) placing the (cropped) picture in box [x, y, w, h]:
    fill covers the box, cutting the excess off the middle; fit shows it whole, centred."""
    bx, by, bw, bh = box
    if fit == "fill":
        w, h, x, y = fill_crop(crop, size, box)
        return f"crop={w}:{h}:{x}:{y},scale={bw}:{bh},setsar=1", bx, by, bw, bh
    width, height = size
    cx = cy = 0
    if crop:
        width, height, cx, cy = (int(v) for v in crop.split(":"))
    if width / height > bw / bh:
        sw, sh = bw, round(bw * height / width / 2) * 2
    else:
        sw, sh = round(bh * width / height / 2) * 2, bh
    return (f"crop={width}:{height}:{cx}:{cy},scale={sw}:{sh},setsar=1",
            bx + (bw - sw) // 2, by + (bh - sh) // 2, sw, sh)


def fit_in_box(w: int, h: int, colour: str) -> str:
    """Filter steps showing a picture whole in a w x h box, centred on colour."""
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"crop='min(iw,{w})':'min(ih,{h})',pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x{colour}")


def anchored(item, shifts):
    """A layout item moved with the picture: "anchor": "top" follows its top edge, "bottom"
    its bottom edge (a picture shorter than the box, like slides, moves them in so the
    gaps stay as designed); no anchor stays put."""
    shift = shifts.get(item.get("anchor"), 0)
    return dict(item, y=item["y"] + shift) if shift else item


def layout_values(work_dir: Path) -> dict:
    """What layout text templates can use: {event} (YYYY-MM-DD)."""
    return {"event": work_dir.name}


def ass_filter(name: str, cwd: Path) -> str:
    """The ass filter for a file in cwd (ffmpeg runs there), with clips/fonts/ as fontsdir.
    Relative path: no drive colon or spaces to escape in the filter graph."""
    fonts = fonts_dir()
    if not fonts:
        return f"ass={name}"
    try:
        where = os.path.relpath(fonts, cwd)
    except ValueError:      # another drive (Windows): absolute, its colon escaped for the option
        where = str(fonts)
    return f"ass={name}:fontsdir='{Path(where).as_posix().replace(':', chr(92) + ':')}'"


SLIDE_FADE = 0.2       # seconds a slide takes to appear and to go
SLIDE_RE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?):(\d+)$")


def event_pdf(work_dir: Path) -> Path:
    """The talk's slides: the PDF in events/<event>/."""
    folder = repo_root().parent / "events" / work_dir.name
    pdfs = sorted(folder.glob("*.pdf"))
    if len(pdfs) != 1:
        fail(f"--slide needs exactly one PDF in {folder}, found {len(pdfs)}")
    return pdfs[0]


def pdf_aspect(pdf: Path, page: int) -> float:
    """Width over height of a page of the PDF (pdfinfo, from poppler)."""
    try:
        proc = run(["pdfinfo", "-f", str(page), "-l", str(page), str(pdf)], capture_output=True, text=True)
    except FileNotFoundError:
        fail("pdfinfo is not installed (poppler): needed to show slides from the PDF")
    m = re.search(r"Page\s+\d+\s+size:\s+([\d.]+) x ([\d.]+)", proc.stdout)
    if proc.returncode or not m:
        fail(f"could not read the size of page {page} of {pdf.name}")
    return float(m.group(1)) / float(m.group(2))


def render_slide(pdf: Path, page: int, out: Path):
    """One page of the PDF as a PNG, sharp enough for the picture box (pdftoppm, from poppler)."""
    stem = out.with_suffix("")
    try:
        proc = run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-png",
                    "-scale-to", "1600", str(pdf), str(stem)], capture_output=True, text=True)
    except FileNotFoundError:
        fail("pdftoppm is not installed (poppler): needed to show slides from the PDF")
    if proc.returncode or not out.is_file():
        fail(f"could not render page {page} of {pdf.name}: {proc.stderr.strip()}")


ZOOM_RE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?):(\d+):(\d+):(\d+):(\d+)(:whole)?$")


def white_balance(clip: Path, crop, seek=None) -> str:
    """A filter ("" or ending in ",") taking a colour cast out of the camera: the mean
    colour of the mid-tones over a dozen frames (or the frame at seek) inside crop, each
    channel scaled toward their grey (grey world) by the preset's share, at most max
    either way, the brightness kept; only when a channel is off by more than threshold.
    Gentle on purpose: grey world takes yellow chairs and cream walls for a cast too."""
    pic = PRESET["picture"]
    if not pic["white_balance"]:
        return ""
    region = f"crop={crop}," if crop else ""
    if seek is None:
        duration = ffprobe_duration(clip)
        cmd = ["ffmpeg", "-v", "error", "-i", str(clip), "-vf", f"{region}fps=12/{duration:.3f},scale=96:54"]
    else:
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{seek}", "-i", str(clip), "-frames:v", "1", "-vf", f"{region}scale=96:54"]
    proc = run(cmd + ["-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True)
    data = proc.stdout
    sums, n = [0, 0, 0], 0
    for i in range(0, len(data) - 2, 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        if 30 < (r + g + b) / 3 < 220 and max(r, g, b) < 250:     # mid-tones, not clipped
            sums[0] += r; sums[1] += g; sums[2] += b; n += 1
    if proc.returncode or n < 100:
        return ""
    means = [v / n for v in sums]
    grey = sum(means) / 3
    gains = [1 + pic["white_balance"] * (grey / m - 1) for m in means]
    if max(abs(g - 1) for g in gains) <= pic["threshold"]:
        return ""
    gains = [min(1 + pic["max"], max(1 - pic["max"], g)) for g in gains]
    luma = 0.299 * gains[0] + 0.587 * gains[1] + 0.114 * gains[2]
    gains = [g / luma for g in gains]          # same brightness, only the colour moves
    print(f"white balance: R {gains[0]:.2f} G {gains[1]:.2f} B {gains[2]:.2f}")
    return f"colorchannelmixer=rr={gains[0]:.3f}:gg={gains[1]:.3f}:bb={gains[2]:.3f},"


def exposure(clip: Path, crop, spec) -> str:
    """A filter ("" or ending in ",") brightening the camera: the mean luma of the middle
    of the shot (half its width, the top three quarters: the speaker) over a dozen frames,
    bright light left out (a projection, a window), brought to spec's target with a gamma,
    at most spec's max, with a little contrast so it does not go grey."""
    if not spec:
        return ""
    duration = ffprobe_duration(clip)
    region = f"crop={crop}," if crop else ""
    proc = run(["ffmpeg", "-v", "error", "-i", str(clip), "-vf",
                f"{region}crop=iw/2:ih*3/4:iw/4:0,fps=12/{duration:.3f},scale=64:48,format=gray",
                "-f", "rawvideo", "-"], capture_output=True)
    values = [v for v in proc.stdout if v < 190]      # not a projection or a window behind
    if proc.returncode or len(values) < 100:
        return ""
    mean = sum(values) / len(values) / 255
    if mean <= 0.01 or mean >= spec["target"]:      # black (no camera) or bright enough
        return ""
    gamma = min(spec["max"], math.log(mean) / math.log(spec["target"]))
    print(f"exposure: middle of the shot at {mean:.2f}, gamma {gamma:.2f}")
    return f"eq=gamma={gamma:.3f}:contrast={spec.get('contrast', 1.15)}:saturation=1.1,"


FOLLOW_FPS = 5          # frames a second the follow analysis looks at
FOLLOW_MEDIAN = 1.2     # seconds: the speaker's place is the median over this (hands do not count)
FOLLOW_DEADZONE = 0.18  # share of the shot's width either side of the centre where the shot stays still
FOLLOW_SPEED = 90       # pixels a second a move covers on average: slow, it goes with the eye
FOLLOW_MOVE = (2.5, 4.5)  # seconds a move takes, at least and at most; centred on when the
                          # speaker leaves the dead zone, so half of it comes before


def follow_range(crop: str, size) -> tuple:
    """(left, right) the follow shot may move between: the camera slot of the OBS layouts
    the crop lies in, else the whole width of the recording."""
    w, h, x, y = (int(v) for v in crop.split(":"))
    for scene in stream_layouts().values():
        if "camera" in scene:
            sx, sy, sw, sh = scene["camera"]
            if sx <= x and x + w <= sx + sw and sy <= y and y + h <= sy + sh:
                return sx, sx + sw
    return 0, size[0]


def follow_graph(clip: Path, crop: str, size, box) -> str:
    """The camera filter for a shot that follows the speaker: the crop's window (cut to
    the box's shape) moves across like an operator would move it. The speaker's place is
    where the picture moves (a slide change, which moves everything, is ignored), as a
    running median; the shot stays still while they stay near its centre and glides once,
    slow and eased, to centre them again when they leave, half of the glide before."""
    w, h, x, y = fill_crop(crop, size, box)
    tail = f"scale={box[2]}:{box[3]},setsar=1"
    left, right = follow_range(crop, size)
    span = right - left
    cols = 96
    rows = max(8, round(cols * h / span))
    proc = run(["ffmpeg", "-v", "error", "-i", str(clip), "-vf",
                f"crop={span}:{h}:{left}:{y},fps={FOLLOW_FPS},scale={cols}:{rows},format=gray",
                "-f", "rawvideo", "-"], capture_output=True)
    frame = cols * rows
    data = proc.stdout
    frames = [data[i:i + frame] for i in range(0, len(data) - frame + 1, frame)]
    centres = []
    for prev, cur in zip(frames, frames[1:]):
        diffs = [abs(a - b) for a, b in zip(prev, cur)]
        moving = [d if d > 12 else 0 for d in diffs]
        share = sum(1 for d in moving if d) / frame
        if share < 0.003 or share > 0.25:        # still, or everything changed (a slide)
            centres.append(None)
            continue
        weight = [sum(moving[r * cols + c] for r in range(rows)) for c in range(cols)]
        total = sum(weight)
        centres.append(sum(c * wgt for c, wgt in enumerate(weight)) / total / cols * span + left)
    if not any(c is not None for c in centres):
        print("follow: no movement found, the shot stays put")
        return f"crop={w}:{h}:{x}:{y},{tail}"
    # the speaker's place: gaps filled with the last known one, then a running median
    known = next(c for c in centres if c is not None)
    filled = []
    for c in centres:
        known = c if c is not None else known
        filled.append(known)
    half = max(1, round(FOLLOW_MEDIAN * FOLLOW_FPS / 2))
    place = [sorted(filled[max(0, i - half):i + half + 1])[len(filled[max(0, i - half):i + half + 1]) // 2]
             for i in range(len(filled))]
    # like a camera operator: still while the speaker stays in the dead zone; when they
    # leave it, one eased move that centres them again, started a little before (the
    # recording tells where they go)
    clamp = lambda c: min(max(c - w / 2, left), right - w)
    dead = FOLLOW_DEADZONE * w
    shot = clamp(place[0])
    moves, i, n = [], 0, len(place)
    while i < n:
        if abs(place[i] - (shot + w / 2)) > dead:
            ahead = place[i:i + FOLLOW_FPS]                  # where they settle over the next second
            target = clamp(sorted(ahead)[len(ahead) // 2])
            if abs(target - shot) < 8:
                i += 1
                continue
            length = min(max(abs(target - shot) / FOLLOW_SPEED, FOLLOW_MOVE[0]), FOLLOW_MOVE[1])
            start = max(i / FOLLOW_FPS - length / 2, moves[-1][1] if moves else 0.0)
            moves.append((start, start + length, shot, target))
            shot = target
            i = int((start + length) * FOLLOW_FPS) + 1
        else:
            i += 1
    if not moves:
        print("follow: the speaker stays in the shot, it stays put")
        return f"crop={w}:{h}:{shot:.1f}:{y},{tail}"
    # x(t): still between moves, smootherstep through each
    expr = f"{moves[-1][3]:.1f}"
    for k in range(len(moves) - 1, -1, -1):
        t0, t1, x0, x1 = moves[k]
        u = f"((t-{t0:.2f})/{t1 - t0:.2f})"
        glide = f"{x0:.1f}+({x1 - x0:.1f})*{u}*{u}*{u}*({u}*({u}*6-15)+10)"
        expr = f"if(lt(t,{t0:.2f}),{x0:.1f},if(lt(t,{t1:.2f}),{glide},{expr}))"
    print(f"follow: {len(moves)} move(s): " + ", ".join(f"{t0:.1f}-{t1:.1f} s" for t0, t1, _, _ in moves))
    return f"crop={w}:{h}:'{expr}':{y},{tail}"


def zoom_graph(crop, size, box, zooms, move) -> str:
    """The picture filter for a filled box with zooms: the framing's crop (cut to the box's
    shape) as the wide shot, each zoom a part of it, reached with a straight cut (move 0)
    or pushing in and out over move seconds, eased."""
    bw, bh = box[2], box[3]
    rw, rh, rx, ry = fill_crop(crop, size, box)
    terms_w, terms_x, terms_y = [], [], []
    for z in zooms:
        zw, zh, zx, zy = (int(v) for v in z["crop"].split(":"))
        cx, cy = zx + zw / 2, zy + zh / 2
        zw = min(max(zw, zh * bw / bh), rw)                  # the box's shape round its centre
        zh = zw * bh / bw
        zx = min(max(cx - zw / 2, rx), rx + rw - zw) - rx    # inside the wide shot
        zy = min(max(cy - zh / 2, ry), ry + rh - zh) - ry
        a, b = z["start"], z["end"]
        if move > 0:
            u = f"clip(min((t-{a:.3f})/{move},({b:.3f}-t)/{move}),0,1)"
            p = f"({u}*{u}*(3-2*{u}))"
        else:
            p = f"between(t,{a:.3f},{b - 0.001:.3f})"
        terms_w.append(f"{zw - rw:.2f}*{p}")
        terms_x.append(f"{zx:.2f}*{p}")
        terms_y.append(f"{zy:.2f}*{p}")
    w = f"({rw}+{'+'.join(terms_w)})"                        # width of the shown part, recording pixels
    k = f"({bw}/{w})"                                        # its scale to the box
    return (f"crop={rw}:{rh}:{rx}:{ry},format=yuv444p,"
            f"scale=w='2*ceil({rw}*{k}/2)':h='2*ceil({rh}*{k}/2)':eval=frame:flags=bicubic,"
            f"crop={bw}:{bh}:'({'+'.join(terms_x)})*{k}':'({'+'.join(terms_y)})*{k}',setsar=1")


def burn_boxes(work_dir: Path, lay, slides) -> tuple:
    """(layout, outer picture box) for this clip: the screen box narrowed to the slides'
    shape (as tall, same centre: a 4:3 PDF in a 16:9 box), then the picture and screen
    boxes moved inside the frame's border, the screen's outer box kept as "outer"."""
    if lay["screen"] and slides:
        sx0, sy0, sw0, sh0 = lay["screen"]["box"]
        aspect = pdf_aspect(event_pdf(work_dir), slides[0]["page"])
        if aspect < sw0 / sh0 - 0.01:
            w = 2 * round(sh0 * aspect / 2)
            lay = dict(lay, screen=dict(lay["screen"], box=[sx0 + (sw0 - w) // 2, sy0, w, sh0]))
    outer = lay["video"]
    if lay["frame"]:
        w = lay["frame"]["width"]
        lay = dict(lay, video=[outer[0] + w, outer[1] + w, outer[2] - 2 * w, outer[3] - 2 * w])
        if lay["screen"]:
            sx0, sy0, sw0, sh0 = lay["screen"]["box"]
            lay["screen"] = dict(lay["screen"], box=[sx0 + w, sy0 + w, sw0 - 2 * w, sh0 - 2 * w],
                                 outer=[sx0, sy0, sw0, sh0])
    return lay, outer


def camera_filter(clip: Path, clip_id, lay, crop, fit, zooms, zoom_move, follow) -> tuple:
    """(filter, colour fix, (x, y, w, h)) of the picture in its box: the framing, the zooms
    or the follow shot, and for a camera (not a screen) its white balance and exposure."""
    size = ffprobe_size(clip)
    vfilter, *vbox = picture_graph(crop, fit, size, lay["video"])
    if zooms:
        if fit != "fill":
            fail(f"clip {clip_id}: --zoom works on a camera that fills the box, not with --fit fit")
        vfilter = zoom_graph(crop, size, lay["video"], zooms, zoom_move)
    if follow:
        if zooms or fit != "fill" or not crop:
            fail(f"clip {clip_id}: --follow needs a camera that fills the box (--crop or a camera slot), no --zoom")
        vfilter = follow_graph(clip, crop, size, lay["video"])
    colour = ""
    if fit == "fill":       # a camera, not a screen
        colour = white_balance(clip, crop) + exposure(clip, crop, lay["exposure"])
    return colour + vfilter, colour, vbox


def write_captions(path: Path, words, duration: float, fps: float, cap, texts):
    """The clip's .ass: the layout's texts for the whole clip, then the captions."""
    st = PRESET["style"]
    font = look_font("Bold")
    size = ass_size(font, cap["size"])
    header = ass_header(
        ("Word", font, size, ass_colour(st["text"]), 0, 0, 4, 0),
        ("Active", font, size, ass_colour(st["accent_text"]), 0, 0, 4, 0),
        ("Box", font, 10, ass_colour(st["accent"]), 0, 0, 7, 0),
        ("Text", font, 40, ass_colour(st["text"]), 0, 0, 4, 0))
    events = [f"Dialogue: 0,{ass_time(0)},{ass_time(duration)},Text,,0,0,0,,{t[4]}" for t in texts]
    events += build_captions(words, duration, fps, cap)
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")


def picture_steps(vfilter, colour, vbox, wholes, screen, screen_box) -> list:
    """Filter steps from [0:v] to [pic], the picture for its box, with each ":whole" zoom
    on it: a part narrower than the box shown as it is, as tall as the box, its blurred
    self at the sides (a small camera inset at the same scale as the rest). With a screen
    slot, also [scrp]: the screen whole in the screen box."""
    pic_out = "pic0" if wholes else "pic"
    taps = "".join(f"[wh{k}]" for k in range(len(wholes)))
    if screen_box and screen:
        _, _, sw, sh = screen_box["box"]
        steps = [f"[0:v]split={2 + len(wholes)}[cam][scr]{taps}", f"[cam]{vfilter}[{pic_out}]",
                 f"[scr]crop={screen},{fit_in_box(sw, sh, screen_box['colour'])},setsar=1[scrp]"]
    elif wholes:
        steps = [f"[0:v]split={1 + len(wholes)}[cam]{taps}", f"[cam]{vfilter}[{pic_out}]"]
    else:
        steps = [f"[0:v]{vfilter}[pic]"]
    under, (_, _, vw, vh) = pic_out, vbox
    for k, z in enumerate(wholes):
        out = "pic" if k == len(wholes) - 1 else f"picw{k}"
        steps.append(f"[wh{k}]{colour}crop={z['crop']},setsar=1,split[whb{k}][whf{k}];"
                     f"[whb{k}]scale={vw}:{vh}:force_original_aspect_ratio=increase,crop={vw}:{vh},"
                     f"boxblur=24:3,eq=brightness=-0.08[whbb{k}];"
                     f"[whf{k}]scale=-2:{vh}:flags=lanczos[whff{k}];"
                     f"[whbb{k}][whff{k}]overlay=(W-w)/2:0[whc{k}];"
                     f"[{under}][whc{k}]overlay=0:0:enable='between(t,{z['start']:.3f},{z['end'] - 0.001:.3f})'[{out}]")
        under = f"picw{k}"
    return steps


def block_cells(spec, seed: str, avoid, around) -> tuple:
    """(rng, lit cells) of a background: its random density map, seeded so the same clip
    always gets the same one."""
    rng = random.Random(seed)
    density = random_density_map(rng, *spec["map"], spec)
    return rng, lit_cells(spec, density, avoid, around)


def slide_steps(work_dir: Path, clip_id, slides, duration: float, fps_text: str, box, colour: str,
                in_screen: bool, label: str, first_input: int) -> tuple:
    """(inputs, steps, label, files) placing the PDF's pages on [label], each whole in box
    on colour: in the screen box a page stays until the next one; in the picture box it
    fades in and out over its stretch."""
    final = clip_paths(work_dir, clip_id)[0]
    bx, by, bw, bh = box
    inputs, steps, files = [], [], []
    for k, slide in enumerate(slides):
        a, b = slide["start"], min(slide["end"], duration)
        if in_screen:
            a = 0.0 if k == 0 else a
            b = slides[k + 1]["start"] if k + 1 < len(slides) else duration
        if a >= duration:
            print(f"warning: clip {clip_id}: slide at {a:.1f} s starts after the end, skipped")
            continue
        png = final / f"clip_{clip_id}.slide{k}.png"
        render_slide(event_pdf(work_dir), slide["page"], png)
        files.append(png)
        n = first_input + inputs.count("-i")
        inputs += ["-loop", "1", "-framerate", fps_text, "-t", f"{duration:.3f}", "-i", png.name]
        fade = ("null" if in_screen else
                f"fade=t=in:st={a:.3f}:d={SLIDE_FADE}:alpha=1,fade=t=out:st={b - SLIDE_FADE:.3f}:d={SLIDE_FADE}:alpha=1")
        steps.append(f"[{n}:v]{fit_in_box(bw, bh, colour)},format=rgba,{fade}[sl{k}];"
                     f"[{label}][sl{k}]overlay={bx}:{by}:enable='between(t,{a:.3f},{b:.3f})'[slide{k}]")
        label = f"slide{k}"
    return inputs, steps, label, files


def _burn_one(work_dir: Path, cand, zoom_move: float, tag: str):
    """Burn one clip: its picture in the layout's boxes, the background, the layout's
    images and texts, the captions and the sound, into its folder in final/."""
    clip_id = cand["id"]
    final, base = clip_paths(work_dir, clip_id)
    words = read_words(Path(str(base) + ".words.tsv"))
    clip, words = (edited_inputs(work_dir, clip_id, base, cand["cut"], words)
                   or tightened_inputs(base, base.with_suffix(".mp4"), words))
    st = PRESET["style"]
    crop, fit, screen = cand.get("crop"), cand.get("fit", "fill"), cand.get("screen")
    slides = cand.get("slides", [])
    zooms = [z for z in cand.get("zooms", []) if not z.get("whole")]
    wholes = [z for z in cand.get("zooms", []) if z.get("whole")]
    duration = ffprobe_duration(clip)
    if duration > TOO_LONG_S:
        # preview lets a cut run to RAW_TOO_LONG_S on the promise that tighten shortens it
        print(f"warning: clip {clip_id} is {duration:.0f} s, over {TOO_LONG_S:.0f} s. Drop stretches with tighten first.")
    fps_text = ffprobe_fps(clip)
    num, _, den = fps_text.partition("/")
    fps = float(num) / float(den or 1)
    frames = math.ceil(duration * fps) + 1

    lay, outer = burn_boxes(work_dir, PRESET["layout"]["clip"], slides)
    screen_box, border, spec = lay["screen"], lay["frame"], lay["blocks"]
    if screen_box and not screen and not slides:
        fail(f"clip {clip_id}: this look has a screen box: give the PDF's pages with --slide (each stays "
             "until the next), or --scene with a screen slot")
    vfilter, colour, vbox = camera_filter(clip, clip_id, lay, crop, fit, zooms, zoom_move, cand.get("follow", False))
    vx, vy, vw, vh = vbox
    # a picture shorter than the box (slides) brings what is anchored to it along
    shifts = {"top": vy - lay["video"][1], "bottom": vy + vh - lay["video"][1] - lay["video"][3]}
    images = [anchored(item, shifts) for item in lay["images"]]
    cap = anchored(dict(lay["captions"], anchor="bottom"), shifts)
    texts = [text_box(anchored(item, shifts), layout_values(work_dir)) for item in lay["texts"]]
    ass_name = f"clip_{clip_id}.ass"
    write_captions(final / ass_name, words, duration, fps, cap, texts)
    out_path = finished_path(work_dir, clip_id, "mp4", tag)

    # the background, its blocks clear of the boxes, the captions, the images and texts
    avoid = [tuple(outer), (cap["center"] - cap["max_width"] / 2, cap["y"], cap["max_width"], cap["height"])]
    if screen_box:
        avoid.append(tuple(screen_box.get("outer", screen_box["box"])))
    around = [image_box(item) for item in images] + [t[:4] for t in texts]
    inputs, temp = ["-i", clip.name], []
    steps = picture_steps(vfilter, colour, vbox, wholes, screen, screen_box)
    if spec["on"]:
        rng, cells = block_cells(spec, f"{work_dir.name}:{clip_id}:{cand.get('background', 1)}", avoid, around)
        cols, rows = spec["grid"]
        mask = final / f"clip_{clip_id}.blocks.gray"
        mask.write_bytes(b"".join(block_mask(spec, cells, o) for o in block_offsets(rng, spec, frames)))
        temp.append(mask)
        inputs += ["-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{cols}x{rows}", "-r", fps_text, "-i", mask.name]
        if spec["noise"]:
            inputs += ["-loop", "1", "-framerate", fps_text, "-i", str(spec["noise"])]
        steps.append(background_graph(spec, 1, 2, fps_text, "bg"))
    else:
        steps.append(f"color=c=0x{st['background']}:s={CANVAS_W}x{CANVAS_H}:r={fps_text}[bg]")

    # the frame (the outer boxes in its colour), the picture, the screen box, the slides
    under = "bg"
    if border:
        for k, (fx, fy, fw, fh) in enumerate([outer] + ([screen_box["outer"]] if screen_box else [])):
            steps.append(f"color=c=0x{border['colour']}:s={fw}x{fh}[fr{k}];"
                         f"[{under}][fr{k}]overlay={fx}:{fy}:shortest=1[bgf{k}]")
            under = f"bgf{k}"
    steps.append(f"[{under}][pic]overlay={vx}:{vy}:shortest=1[base]")
    label, box, slide_colour = "base", lay["video"], st["background"]
    if screen_box:          # slides from the PDF go in the screen box
        label, box, slide_colour = "base2", screen_box["box"], screen_box["colour"]
        bx, by, bw, bh = box
        if screen:
            steps.append(f"[base][scrp]overlay={bx}:{by}:shortest=1[base2]")
        else:               # slides only: the box empty in between
            steps.append(f"color=c=0x{slide_colour}:s={bw}x{bh}[scrc];[base][scrc]overlay={bx}:{by}:shortest=1[base2]")
    more, more_steps, label, files = slide_steps(work_dir, clip_id, slides, duration, fps_text, box, slide_colour,
                                                 bool(screen_box), label, inputs.count("-i"))
    inputs, steps, temp = inputs + more, steps + more_steps, temp + files
    more, more_steps, label = overlay_images(images, inputs.count("-i"), label)
    inputs, steps = inputs + more, steps + more_steps
    # to the delivery format: colour halved with a sharp filter (the default smears the
    # edges of coloured boxes and logos), tagged BT.709 like the platforms expect
    steps.append(f"[{label}]{ass_filter(ass_name, final)},"
                 f"scale=flags=lanczos+accurate_rnd+full_chroma_int:out_color_matrix=bt709,format=yuv420p[out]")

    # the sound: its --tone stretches repaired, its --mute stretches silenced, then loudness
    sound, tones, mutes = clip, cand.get("tones", []), mute_filter(cand.get("mutes", []))
    if tones:
        sound = final / f"clip_{clip_id}.voice.wav"
        repair_tone(clip, tones, sound)
        temp.append(sound)
        inputs += ["-i", sound.name]
    steps.append(f"[{inputs.count('-i') - 1 if tones else 0}:a]{loudnorm_filter(sound, mutes)}[au]")

    out = PRESET["output"]
    video_kbps = int(out["max_mb"] * 8000 * 0.92 / duration - 160)    # what fits under max_mb
    encode = ["-c:v", "libx264", "-crf", str(out["crf"]), "-maxrate", f"{video_kbps}k",
              "-bufsize", f"{video_kbps * 2}k", "-preset", "slow", "-pix_fmt", "yuv420p",
              "-x264-params", "aq-mode=3:deblock=-1,-1", "-colorspace", "bt709",
              "-color_primaries", "bt709", "-color_trc", "bt709",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(steps),
           "-map", "[out]", "-map", "[au]", "-t", f"{duration:.3f}"] + encode + [str(out_path)]
    # Run inside edit/ so the ass filter gets a bare file name (no escaping needed).
    proc = run(cmd, cwd=final)
    for f in temp:
        f.unlink(missing_ok=True)
    if proc.returncode != 0:
        fail("ffmpeg failed burning the clip (is the ass filter available? use ffmpeg-full on macOS)")
    size = out_path.stat().st_size / 1e6
    if size > out["max_mb"]:
        print(f"warning: {out_path.name} is {size:.1f} MB, over the {out['max_mb']} MB the platforms take")
    if not tag:                                  # a tagged version is an alternative, not the clip
        highlights = load_json(work_dir / "highlights.json")
        for c in highlights["candidates"]:
            if c["id"] == clip_id:
                c["final"] = out_path.name       # what join uses: the last burned (its folder can be renamed)
        save_json(work_dir / "highlights.json", highlights)
    print(f"Wrote {out_path}")


TONE_FADE = 0.3       # seconds a --tone repair takes to come in and go
TONE_BANDS = (63, 125, 250, 500, 1000, 2000, 4000, 8000)   # Hz, octave bands a --tone repair matches


def band_levels(clip: Path, start=None, length=None) -> list:
    """RMS level in dB of the clip's sound in each of TONE_BANDS, over a stretch (default:
    the whole clip), all bands from one decode."""
    seek = (["-ss", f"{start:.3f}", "-t", f"{length:.3f}"] if start is not None else [])
    n = len(TONE_BANDS)
    graph = (f"[0:a]asplit={n}{''.join(f'[b{k}]' for k in range(n))};"
             + ";".join(f"[b{k}]bandpass=f={f}:width_type=o:w=1,astats=metadata=0" + ("[out]" if k == 0 else ",anullsink")
                        for k, f in enumerate(TONE_BANDS)))
    proc = run(["ffmpeg", "-hide_banner", "-nostats", *seek, "-i", str(clip), "-filter_complex", graph,
                "-map", "[out]", "-f", "null", "-"], capture_output=True, text=True)
    # each astats instance reports its channels, then Overall: the last value per instance
    levels = dict(re.findall(r"\[Parsed_astats_(\d+) @ [^\]]+\] RMS level dB: (-?[\d.]+|-inf)", proc.stderr))
    if proc.returncode or len(levels) != n or "-inf" in levels.values():
        fail(f"could not measure the sound of {clip}")
    return [float(levels[i]) for i in sorted(levels, key=int)]


def repair_tone(clip: Path, tones, out: Path):
    """out: the clip's sound with each --tone stretch brought to the tone of the rest of
    the clip, octave band by octave band (a voice too close to the mic booms, one turned
    away sounds muffled): each band moved by how far it is from the rest, cut up to 12 dB,
    lifted up to 6, faded in and out."""
    duration = ffprobe_duration(clip)
    whole = band_levels(clip)
    parts, weights = [], []
    for k, (a, b) in enumerate(tones):
        b = min(b, duration)
        length = b - a
        gains = []
        for level, level_in in zip(whole, band_levels(clip, a, length)):
            energy, inside = 10 ** (level / 10) * duration, 10 ** (level_in / 10) * length
            rest = max(energy - inside, 1e-12) / max(duration - length, 1e-6)
            diff = 10 * math.log10(inside / length) - 10 * math.log10(rest)
            gains.append(min(6.0, max(-12.0, -diff)) if abs(diff) > 2 else 0.0)
        print(f"tone {a:.1f}-{b:.1f} s: " + ", ".join(f"{f} Hz {g:+.1f}" for f, g in zip(TONE_BANDS, gains)))
        eq = ",".join(f"equalizer=f={f}:t=o:w=1:g={g:.1f}" for f, g in zip(TONE_BANDS, gains) if g)
        fade = TONE_FADE
        weight = f"clip((t-{a - fade:.3f})/{fade},0,1)*clip(({b + fade:.3f}-t)/{fade},0,1)"
        weights.append(weight)
        parts.append(f"[s{k}]{eq or 'anull'},volume='{weight}':eval=frame[r{k}]")
    n = len(tones)
    graph = (f"[0:a]asplit={n + 1}[keep]{''.join(f'[s{k}]' for k in range(n))};"
             f"[keep]volume='1-min(1,{'+'.join(weights)})':eval=frame[k0];" + ";".join(parts) + ";"
             f"[k0]{''.join(f'[r{k}]' for k in range(n))}amix=inputs={n + 1}:normalize=0[a]")
    proc = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(clip), "-filter_complex", graph,
                "-map", "[a]", "-c:a", "pcm_s16le", str(out)])
    if proc.returncode:
        fail("ffmpeg failed repairing the tone")


MUTE_FADE = 0.08      # seconds the sound takes to go and come back around a --mute


def mute_filter(mutes) -> str:
    """An audio filter silencing each stretch, fading out over its first MUTE_FADE and back
    in over its last, so the sound around it stays whole ("" if none). The gain is computed
    every 64 samples: per audio frame (1024 to 4096 samples) the fade would be a step."""
    if not mutes:
        return ""
    f = MUTE_FADE
    parts = [f"clip((t-{a:.3f})/{f},0,1)*clip(({b:.3f}-t)/{f},0,1)" for a, b in mutes]
    return f"asetnsamples=n=64:p=0,volume='1-min(1,{'+'.join(parts)})':eval=frame,"


def measure_loudness(clip: Path, pre: str = "") -> dict:
    """loudnorm's measurement of the clip's sound after the filters in pre (ending in ",")."""
    target = f"I={LOUDNESS_TARGET}:TP={LOUDNESS_PEAK}:LRA=11"
    proc = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(clip), "-vn",
                "-af", f"{pre}loudnorm={target}:print_format=json", "-f", "null", "-"],
               capture_output=True, text=True)
    found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr)
    if proc.returncode != 0 or not found:
        fail(f"could not measure the loudness of {clip}")
    return json.loads(found[-1])


def loudnorm_filter(clip: Path, pre: str = "") -> str:
    """Loudness normalization to LOUDNESS_TARGET, so every clip, and every piece of a
    montage, plays equally loud. First the preset's voice chain: a gain to its level, the
    voice filters, a gain to the target and a clean limiter at its peak; then loudnorm,
    measured on all that, which is left with one small gain (linear mode)."""
    audio = PRESET["audio"]
    target = f"I={LOUDNESS_TARGET}:TP={LOUDNESS_PEAK}:LRA=11"
    got = measure_loudness(clip, pre)
    if audio["voice"] and float(got["input_i"]) > -70:       # not silent
        pre += f"volume={audio['level'] - float(got['input_i']):.2f}dB,{audio['voice']},"
        got = measure_loudness(clip, pre)
        pre += (f"volume={LOUDNESS_TARGET - float(got['input_i']):.2f}dB,"
                f"alimiter=limit={10 ** (audio['peak'] / 20):.4f}:attack=3:release=60:level=false,")
        got = measure_loudness(clip, pre)
    return (f"{pre}loudnorm={target}:measured_I={got['input_i']}:measured_TP={got['input_tp']}:"
            f"measured_LRA={got['input_lra']}:measured_thresh={got['input_thresh']}:"
            f"offset={got['target_offset']}:linear=true,aresample=48000")


def check_tag(tag: str) -> str:
    """--tag: a number ("2": "Cover 2.png") or lowercase words with dashes ("zoom-fluido":
    "Reel (zoom fluido).mp4")."""
    if not re.fullmatch(r"[a-z0-9-]+", tag):
        fail("--tag: a number or lowercase words with dashes, e.g. 2 or zoom-fluido")
    return tag


def cmd_burn(args, root: Path, work_dir: Path):
    ids = clip_ids(args, work_dir)
    if args.name is not None:
        if len(ids) != 1:
            fail("--name names one clip: give its id with --ids")
        clip_folder(work_dir, ids[0], args.name)
    tag = check_tag(args.tag) if args.tag else ""
    # the fonts first: a missing one should stop burn before the slow analysis passes
    for font in {look_font("Bold")} | {look_font(t.get("weight", "Medium")) for t in PRESET["layout"]["clip"]["texts"]}:
        find_font(font)
    path = work_dir / "highlights.json"
    highlights = load_json(path)
    cands = {c["id"]: c for c in highlights["candidates"]}
    options = {**framing_options(args), "background": args.background, "slides": slide_option(args.slide),
               "zooms": zoom_option(args.zoom), "mutes": stretch_option(args.mute, "--mute", "51.8-52.5"),
               "tones": stretch_option(args.tone, "--tone", "9-15"),
               "follow": None if args.follow is None else args.follow == "on"}
    for key, value in options.items():
        store(cands, ids, key, value)
    save_json(path, highlights)
    move = PRESET["layout"]["clip"]["zoom_move"] if args.zoom_move is None else args.zoom_move
    for clip_id in ids:
        _burn_one(work_dir, cands[clip_id], move, tag)


# ------------------------------------------------------------------ cover

def title_label(lines, item, text_colour, x, y) -> tuple:
    """(height, width, ass lines) of a cover label: a box in the accent colour holding
    lines of text, left-aligned, with item's padding."""
    font, px = look_font("Bold"), item["size"]
    pad_x, pad_y = item["pad"]
    step = px * item["line_height"]
    width = max(text_width(line, font, px) for line in lines) + 2 * pad_x
    height = step * len(lines) + 2 * pad_y
    out = [f"Dialogue: 0,{ass_time(0)},{ass_time(1)},Box,,0,0,0,,{ass_drawing_rect(x, y, width, height)}"]
    size = ass_size(font, px)
    out += [f"Dialogue: 1,{ass_time(0)},{ass_time(1)},Word,,0,0,0,,{{\\an4\\pos({x + pad_x:.1f},{y + pad_y + step * (n + 0.5):.1f})"
            f"\\fs{size:.2f}\\c{ass_colour(text_colour)}}}{line}" for n, line in enumerate(lines)]
    return height, width, out


def cmd_cover(args, root: Path, work_dir: Path):
    """final/<NN> - <name>/Cover.png: a photo (--photo) filling the canvas, or a frame of the
    clip in the layout's frame box fading into the canvas colour, the blocks over it, the
    noise over both, the title (and an optional subtitle) on labels in the accent colour,
    the layout's images."""
    ids = clip_ids(args, work_dir) if args.ids else []
    if len(ids) != 1:
        fail("give exactly one clip with --ids")
    clip_id = ids[0]
    if args.name is not None:
        clip_folder(work_dir, clip_id, args.name)
    tag = check_tag(args.tag) if args.tag else ""
    cand = next(c for c in load_json(work_dir / "highlights.json")["candidates"] if c["id"] == clip_id)
    st, lay = PRESET["style"], PRESET["layout"]["cover"]
    up = (lambda s: s.upper()) if st["uppercase"] else (lambda s: s)
    lines = [ass_text(up(line)) for line in args.title]
    if not 1 <= len(lines) <= lay["title"]["max_lines"]:
        fail(f"give 1 to {lay['title']['max_lines']} --title lines")
    final, base = clip_paths(work_dir, clip_id)
    if args.photo:
        source, seek = Path(args.photo).resolve(), []
        if not source.is_file():
            fail(f"no photo at {source}")
        crop = None
    else:
        if Path(str(base) + ".edited.otio").is_file():
            source = Path(str(base) + ".edited.mp4")   # cut by burn from the edited timeline
            if not source.is_file():
                fail(f"clip {clip_id}: run burn first, it cuts {source.name} from the edited timeline")
        else:
            source, _ = tightened_inputs(base, base.with_suffix(".mp4"), read_words(Path(str(base) + ".words.tsv")))
        if args.at is None:
            fail("give --at (a frame of the clip) or --photo")
        if not 0 <= args.at < ffprobe_duration(source):
            fail(f"--at is past the end of {source.name}")
        seek = ["-ss", str(args.at)]
        crop = cand.get("crop")
        if cand.get("fit", "fill") == "fit":
            crop = None    # slides: the whole frame, the room and the speaker around them
        if args.crop:       # a part of the recording for the cover only (not stored)
            crop = None if check_crop(args.crop) == "none" else args.crop

    # labels: the title, then the subtitle under it
    t, s = lay["title"], lay["subtitle"]
    title_h, title_w, label_lines = title_label(lines, t, st["title_text"], t["x"], t["y"])
    if t["x"] + title_w > t["max_right"]:
        fail(f"a title line is too wide for the cover ({t['x'] + title_w:.0f} px > {t['max_right']}): split it")
    avoid = [(t["x"], t["y"], title_w, title_h)]
    if args.subtitle:
        sub_y = t["y"] + title_h + s["gap"]
        sub_h, sub_w, sub_lines = title_label([ass_text(up(args.subtitle))], s, st["accent_text"], t["x"], sub_y)
        label_lines += sub_lines
        avoid.append((t["x"], sub_y, sub_w, sub_h))
    around = [image_box(item) for item in lay["images"]]
    font = look_font("Bold")
    header = ass_header(("Word", font, ass_size(font, t["size"]), ass_colour(st["title_text"]), 0, 0, 4, 0),
                        ("Box", font, 10, ass_colour(st["accent"]), 0, 0, 7, 0))
    ass_name = f"clip_{clip_id}.cover.ass"
    out_path = finished_path(work_dir, clip_id, "png", tag)
    out_name = str(out_path)
    (final / ass_name).write_text(header + "\n".join(label_lines) + "\n", encoding="utf-8-sig")

    # a photo fills the canvas; a frame of the clip fills the layout's frame box, on the
    # canvas colour, fading into it at the top and bottom
    size = ffprobe_size(source)
    frame = None if args.photo else lay["frame"]
    box = tuple(frame["box"]) if frame else (0, 0, CANVAS_W, CANVAS_H)
    spec = dict(lay["blocks"], safe=None) if frame else lay["blocks"]
    if frame:
        avoid.append(box)
    pfilter = picture_graph(crop, "fill", size, box)[0]
    if not args.photo:
        pfilter = white_balance(source, crop, args.at) + pfilter
    inputs = [*seek, "-i", str(source)]
    look = "" if args.photo or not lay["frame_filter"] else f",{lay['frame_filter']}"
    if frame:
        bx, by, bw, bh = box
        top, bottom = frame["fade"]
        # smoothstep from the edge in: no hard line where the picture starts
        ramp = (f"clip(min(Y/{max(top, 1)},(H-1-Y)/{max(bottom, 1)}),0,1)")
        alpha = f"255*({ramp})*({ramp})*(3-2*({ramp}))"
        steps = [f"[0:v]{pfilter}{look},setpts=PTS-STARTPTS,format=gbrap,"
                 f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha}'[pic]",
                 f"color=c=0x{st['background']}:s={CANVAS_W}x{CANVAS_H}:d=1,format=gbrp[bg]",
                 f"[bg][pic]overlay={bx}:{by},format=gbrp[photo]"]
    else:
        steps = [f"[0:v]{pfilter}{look},format=gbrp,setpts=PTS-STARTPTS[photo]"]
    first_image = 1
    if spec["on"]:
        rng, cells = block_cells(spec, f"{work_dir.name}:{clip_id}:{cand.get('background', 1)}:cover", avoid, around)
        cols, rows = spec["grid"]
        offset = (rng.uniform(-spec["reach"][0], spec["reach"][0]), rng.uniform(-spec["reach"][1], spec["reach"][1]))
        mask_name = f"clip_{clip_id}.cover.gray"
        (final / mask_name).write_bytes(block_mask(spec, cells, offset))
        inputs += ["-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{cols}x{rows}", "-i", mask_name]
        steps += [f"[1:v]scale={CANVAS_W}:{CANVAS_H}:flags=neighbor,format=gray[mask]",
                  f"color=c=0x{spec['color']}:s={CANVAS_W}x{CANVAS_H}:d=1,format=gbrap[blk]",
                  "[blk][mask]alphamerge[blocks]",
                  "[photo][blocks]overlay=0:0:eof_action=repeat,format=gbrp[pb]"]
        first_image = 2
        last = "pb"
    else:
        last = "photo"
    if spec["noise"]:
        inputs += ["-i", str(spec["noise"])]
        steps += [f"[{first_image}:v]transpose=1,scale={CANVAS_W}:{CANVAS_H},format=gbrp[nz]",
                  f"[{last}][nz]blend=all_mode=overlay:all_opacity={spec['noise_opacity']}[pn]"]
        first_image += 1
        last = "pn"
    image_inputs, image_steps, label = overlay_images(lay["images"], first_image, last)
    inputs += image_inputs
    steps += image_steps
    steps.append(f"[{label}]{ass_filter(ass_name, final)}[out]")
    mask_cleanup = final / f"clip_{clip_id}.cover.gray"
    proc = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(steps),
                "-map", "[out]", "-frames:v", "1", "-update", "1", out_name], cwd=final)
    mask_cleanup.unlink(missing_ok=True)
    if proc.returncode:
        fail("ffmpeg failed drawing the cover")
    print(f"Wrote {out_path}")


# ==================================================================
# join (montage of finished clips, from one or more events)
# ==================================================================

def finished_clip(work_dir: Path, clip_id: int) -> Path:
    """The clip's finished file: the one burn wrote last, in the clip's folder in final/."""
    cand = next((c for c in load_json(work_dir / "highlights.json")["candidates"] if c["id"] == clip_id), None)
    path = cand and cand.get("final") and clip_folder(work_dir, clip_id) / cand["final"]
    if not path or not path.is_file():
        fail(f"{work_dir.name}: clip {clip_id} is not burned yet")
    return path


def build_card(out_dir: Path, card, root: Path) -> Path:
    """card.mp4: the layout's card duration of brand background, logo, the card's lines
    (line "accent", default the last, in the accent colour), an optional subtitle and the
    link, with silent audio."""
    st, lay = PRESET["style"], PRESET["layout"]["card"]
    lines = card["lines"]
    accent = card.get("accent", len(lines))
    events = [(lay["lines_y"] + n * lay["line_step"], "Line", ("{\\c%s}" % ass_colour(st["accent"]) if n + 1 == accent else "") + ass_text(text))
              for n, text in enumerate(lines)]
    if card.get("subtitle"):
        events.append((lay["lines_y"] + len(lines) * lay["line_step"] + lay["sub_gap"], "Sub", ass_text(card["subtitle"])))
    if card.get("link"):
        events.append((lay["link_y"], "Footer", ass_text(card["link"])))
    ass = ass_header(("Line", look_font("Bold"), lay["line_size"], ass_colour(st["text"]), 0, 0, 8, 0),
                     ("Sub", look_font(), lay["sub_size"], ass_colour(st["text"]), 0, 0, 8, 0),
                     ("Footer", look_font("Bold"), lay["link_size"], ass_colour(st["accent"]), 0, 0, 8, 0))
    ass += "".join(f"Dialogue: 0,{ass_time(0)},{ass_time(lay['duration'])},{name},,0,0,0,,{{\\an8\\pos({CANVAS_W // 2},{y})}}{text}\n"
                   for y, name, text in events)
    (out_dir / "card.ass").write_text(ass, encoding="utf-8-sig")
    graph = (f"color=c=0x{st['background']}:s={CANVAS_W}x{CANVAS_H}:r={MONTAGE_FPS}:d={lay['duration']}[bg];"
             f"[0:v]scale={lay['logo_w']}:-1[lg];[bg][lg]overlay=(W-w)/2:{lay['logo_y']}[b];"
             f"[b]{ass_filter('card.ass', out_dir)},fade=t=in:d={lay['fade']}[v]")
    if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            *logo_input(),
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", graph,
            "-map", "[v]", "-map", "1:a", "-t", str(lay["duration"]), "-c:v", "libx264", "-crf", "18",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "card.mp4"], cwd=out_dir).returncode:
        fail("ffmpeg failed drawing the end card")
    return out_dir / "card.mp4"


def cmd_join(args, root: Path, work_dir):
    """Join finished clips (burned, so already equally loud) and an optional end card into
    clips/work/<slug>/<slug>.mp4, as listed in clips/work/<slug>/montage.json:
    {"pieces": ["YYYY-MM-DD:id", ...], "card": {"lines": [...], "accent": n, "subtitle": "...", "link": "..."}}
    Also writes <slug>.otio, a timeline of those files to rearrange in a video editor; an export
    of it to <slug>.edited.otio is what join uses then, instead of the order in montage.json."""
    out_dir = root / "work" / args.montage
    montage = load_json(out_dir / "montage.json")
    inputs = [finished_clip(work_dir_for(root, event), int(cid))
              for event, _, cid in (piece.partition(":") for piece in montage["pieces"])]
    if montage.get("card"):
        inputs.append(build_card(out_dir, montage["card"], root))
    timeline, edited = out_dir / f"{args.montage}.otio", out_dir / f"{args.montage}.edited.otio"
    videos = [ffprobe_video(c) for c in inputs]
    frames = [[str(c.resolve()), video[2]] for c, video in zip(inputs, videos)]
    if not edited.is_file():
        save_json(timeline, otio_timeline(args.montage, [(c, 0, n, n, video[0]) for c, video, (_, n)
                                                         in zip(inputs, videos, frames)], {"frames": frames}))
        print(f"Wrote {timeline}: to rearrange it in a video editor, export it as {edited.name}")
        segments = [(c, None) for c in inputs]
    else:
        if load_json(timeline)["metadata"]["clips"]["frames"] != frames:
            fail(f"a piece or the piece list changed since {timeline.name} was written, so {edited.name} no "
                 f"longer fits. Delete or rename it (it holds the edits made in the editor), then join again.")
        segments = [(Path(path), (a, b)) for path, a, b in otio_ranges(edited, f"montage {args.montage}")]
    # Plain cuts: one frame rate, and a few milliseconds of audio fade each side of a join
    # so it does not click. An edited piece is trimmed first; video half a frame early, so a
    # frame timestamp never sits on a boundary.
    graph = ""
    for n, (clip, span) in enumerate(segments):
        vtrim = atrim = ""
        duration = ffprobe_duration(clip)
        if span:
            a, b = span
            half = 0.5 / MONTAGE_FPS
            vtrim = f"trim=start={max(0.0, a - half):.6f}:end={b - half:.6f},setpts=PTS-STARTPTS,"
            atrim = f"atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS,"
            duration = b - a
        fade_out = duration - JOIN_FADE_OUT
        graph += (f"[{n}:v]{vtrim}scale={CANVAS_W}:{CANVAS_H}:flags=lanczos,fps={MONTAGE_FPS},setsar=1[v{n}];[{n}:a]{atrim}aresample=48000,afade=t=in:d={JOIN_FADE_IN},"
                  f"afade=t=out:st={fade_out:.3f}:d={JOIN_FADE_OUT}[a{n}];")
    inputs = [clip for clip, _ in segments]
    graph += "".join(f"[v{n}][a{n}]" for n in range(len(inputs))) + f"concat=n={len(inputs)}:v=1:a=1[v][a]"
    out = out_dir / f"{args.montage}.mp4"
    if run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *[a for c in inputs for a in ("-i", str(c))],
            "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]).returncode:
        fail("ffmpeg failed joining the montage")
    print(f"Wrote {out} ({ffprobe_duration(out):.1f}s)")


# ==================================================================
# argument parsing
# ==================================================================

def build_parser():
    parser = argparse.ArgumentParser(prog="clips.py", description="Clipping pipeline for talk recordings.")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name, func, help_text, ids=None):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
        if name != "join":
            p.add_argument("--event", required=True, help="Event date, YYYY-MM-DD.")
            p.add_argument("--work-dir", help=argparse.SUPPRESS)  # testing override for clips/work/<event>
        p.add_argument("--preset", metavar="NAME_OR_DIR", help="Preset: a folder in clips/presets/, or a path. "
                       "ingest records it, later commands for the event use it.")
        if ids:
            p.add_argument("--ids", help=ids)
        return p

    chosen = "Comma-separated candidate ids (default: every chosen candidate)."
    p = command("ingest", cmd_ingest, "Link or remux the recording to source.mp4 and extract audio.wav.")
    p.add_argument("--source", required=True, help="Path to the recording (mp4, mkv, mov).")
    p.add_argument("--audio-track", default="0", help="0-based index among the audio streams (default: 0).")
    p = command("transcribe", cmd_transcribe, "Run whisper.cpp and derive transcript.json.")
    p.add_argument("--compact-only", action="store_true", help="Rebuild transcript.json from transcript.raw.json.")
    command("render", cmd_render, "Print the transcript as `[i] mm:ss text` lines ([i]~: likely invented).")
    p = command("preview", cmd_preview, "Place the cut of new or re-spanned candidates and render their previews.",
                ids="Also render these candidates' previews again.")
    p.add_argument("--pad", type=float, default=PREVIEW_PAD, help="Seconds shown before and after the cut.")
    p = command("choose", cmd_choose, "Mark candidates chosen and move their cut edges.",
                ids="Candidate ids to mark chosen.")
    p.add_argument("--unchoose", metavar="IDS", help="Candidate ids to mark not chosen.")
    for flag, what in (("--start", "start"), ("--end", "end")):
        p.add_argument(flag, action="append", metavar="ID=TIME", help=f"Move the {what} to a time read off the preview player.")
    p.add_argument("--start-at", action="append", metavar="ID=WORDS", help="Start the clip at these words from the transcript.")
    p.add_argument("--end-after", action="append", metavar="ID=WORDS", help="End the clip right after these words.")
    p.add_argument("--reset", metavar="IDS", help="Compute these candidates' cuts again.")
    command("status", cmd_status, "Print each candidate: range, edges, preview, text.", ids="Only these candidates.")
    p = command("cut", cmd_cut, "Cut chosen clips and align their words.tsv for the captions.", ids=chosen)
    p.add_argument("--force", action="store_true", help="Overwrite an existing clip and its words file.")
    p = command("tighten", cmd_tighten, "Shorten long pauses and drop stretches: edit/clip_<id>.tight.mp4.", ids=chosen)
    p.add_argument("--drop", action="append", metavar="ID=WORDS",
                   help=f"Remove a stretch quoted from the words file: 3=\"first words{DROP_SEP}last words\", or 3=12.4-14.5 in clip seconds.")
    p.add_argument("--fillers", action="store_true", help="Also cut hesitations (eh, ehm, mmh) between words.")
    p.add_argument("--floor", type=int, default=TIGHT_FLOOR_DB, metavar="DB",
                   help=f"Noise floor of a pause, in dB (default {TIGHT_FLOOR_DB}).")
    p.add_argument("--min-pause", type=float, default=TIGHT_MIN_PAUSE, metavar="S",
                   help=f"Shortest pause that gets shortened, in seconds (default {TIGHT_MIN_PAUSE}).")
    p.add_argument("--keep", type=float, default=TIGHT_GAP, metavar="S",
                   help=f"What a pause is shortened to, in seconds (default {TIGHT_GAP}; "
                        f"{TIGHT_SENTENCE_EXTRA} more after a sentence).")
    command("edit", cmd_edit, "Write a captioned proxy and a timeline to fine-tune the cut in a video editor: "
            "edit/clip_<id>.otio.", ids=chosen)
    p = command("burn", cmd_burn, "Render the final vertical clip with captions.", ids=chosen)
    p.add_argument("--scene", help="OBS scene of the recording, as in stream/overlay/layouts.js (talk, panel, ...). "
                   "With --show; stored.")
    p.add_argument("--show", choices=("camera", "screen"), help="Which slot of the scene goes in the picture box.")
    p.add_argument("--crop", metavar="W:H:X:Y", help="Show only this part of the picture, instead of a scene slot "
                   "(stored; \"none\" clears it).")
    p.add_argument("--follow", choices=("on", "off"), help="The camera shot follows the speaker across the scene's "
                   "camera slot (or the whole recording, with --crop): the crop gives its size (stored).")
    p.add_argument("--fit", choices=("fill", "fit"), help="fill: cover the picture box, cutting the sides (camera); "
                   "fit: whole, inside it (screen). Default from --show; stored.")
    p.add_argument("--background", type=int, metavar="N", help="Another random background for the clip (stored; default 1).")
    p.add_argument("--slide", action="append", metavar="A-B:PAGE",
                   help="Show page PAGE of the talk's PDF (events/<event>/) in the picture box from A to B, in the "
                        "final clip's seconds; repeat for more (stored; \"none\" clears them).")
    p.add_argument("--zoom", action="append", metavar="A-B:W:H:X:Y",
                   help="From A to B (final clip's seconds) show only the part W:H:X:Y of the recording, e.g. the "
                        "person speaking; repeat for more (stored; \"none\" clears them).")
    p.add_argument("--mute", action="append", metavar="A-B",
                   help="Silence the sound from A to B (final clip's seconds), e.g. someone else talking at the "
                        "end; repeat for more (stored; \"none\" clears them).")
    p.add_argument("--tone", action="append", metavar="A-B",
                   help="Bring the sound from A to B (final clip's seconds) to the tone of the rest: less rumble, "
                        "less muffled; repeat for more (stored; \"none\" clears them).")
    p.add_argument("--name", metavar="TITLE", help="The clip's name: its folder in final/ is \"<NN> - TITLE\" (stored).")
    p.add_argument("--tag", metavar="NAME", help="Keep an alternative version next to the clip, without replacing it: "
                   "a number (Reel 2.mp4) or words with dashes (zoom-fluido: Reel (zoom fluido).mp4). Not stored.")
    p.add_argument("--zoom-move", type=float, metavar="SECONDS",
                   help="Seconds to push in and out of a --zoom; 0 is a straight cut (default from the preset).")
    p = command("cover", cmd_cover, "Draw a cover still: final/<NN> - <name>/Cover.png.", ids="The clip (one id).")
    p.add_argument("--at", type=float, help="Frame time in seconds, as the player shows the final clip.")
    p.add_argument("--tag", metavar="NAME", help="Keep another cover next to the first: a number (Cover 2.png) or "
                   "words with dashes (foto: Cover (foto).png). Not stored.")
    p.add_argument("--name", metavar="TITLE", help="The clip's name: its folder in final/ is \"<NN> - TITLE\" (stored).")
    p.add_argument("--photo", help="A photo to use instead of a frame of the clip.")
    p.add_argument("--crop", metavar="W:H:X:Y", help="The part of the recording the frame comes from (e.g. the "
                   "speaker's side); its upright middle fills the cover. Default: the clip's framing.")
    p.add_argument("--title", action="append", required=True, metavar="LINE", help="A title line; repeat for more lines.")
    p.add_argument("--subtitle", help="A smaller label under the title (e.g. \"Parte 1\").")
    p = command("join", cmd_join, "Join finished clips (and an optional end card) as listed in clips/work/<slug>/montage.json.")
    p.add_argument("--montage", required=True, metavar="SLUG", help="Montage name, e.g. chi-siamo.")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    root = repo_root()
    work_dir = work_dir_for(root, args.event, args.work_dir) if hasattr(args, "event") else None
    args.preset = preset_dir(args, root, work_dir)
    if args.preset:
        load_preset(args.preset)
        # ingest.json keeps a bare name, so the event survives moving the repo
        args.preset = args.preset.name if args.preset.parent == root / "presets" else str(args.preset)
    try:
        args.func(args, root, work_dir)
        sys.stdout.flush()
    except BrokenPipeError:
        # the reader went away (render | head): stop quietly
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)

if __name__ == "__main__":
    main()
