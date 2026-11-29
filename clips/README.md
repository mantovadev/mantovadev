# Clips pipeline

Turns the local recording of a talk into short vertical clips (1080x1920, 15 to 60 s)
with word-by-word captions, ready for YouTube Shorts, Instagram Reels and TikTok.
Reels play in a loop, so there is no end card: a single clip is delivered as it comes
out of `burn`, and clips from several events can be joined into one montage.

## How it works

One tool, `clips/clips.py`, and one skill per step. An agent reads the skill's
`SKILL.md` before running that step.

| Step | Skill | Commands | Human decides |
|------|-------|----------|---------------|
| 1 | `skills/ingest` | `ingest` | which file, which audio track |
| 2 | `skills/transcript-extract` | `transcribe`, `render` | nothing (agent sanity-checks the text) |
| 3 | `skills/highlight-selection` | `preview`, `choose`, `status` | which moment to work on, whether to keep it, where it starts and ends |
| 4 | `skills/produce-clip` | `cut`, `tighten`, `edit`, `burn`, `cover`, `join` | caption fixes, what to drop, final approval, cover, post text |

To start, tell the agent something like: "make clips from `/path/to/recording.mp4`
for event <YYYY-MM-DD>, follow `clips/README.md`". Every command but `join` takes
`--event <YYYY-MM-DD>`; `clips/clips.py <command> --help` lists the options.

The look (fonts, colours, logos, the animated background), the layout (where logos,
texts, picture, captions and cover labels sit, in pixels on the 1080x1920 canvas, as
in the design) and the language come from a preset, `clips/presets/<name>/`: a
`preset.json` with what differs from the built-in default (listed in `PRESET` in
`clips.py`, `style` and `layout` key by key), the files it names, and an optional
`conventions.md` for the agent (post text, delivery). A preset can start from another
with `"extends"`. A graphic variant is another preset folder; no code changes.
`ingest --preset <name>` records it for the event, and `--preset` on `burn`, `cover`
or `join` overrides it for that run. Without one, clips are in English with a plain
look (captions in Arial).

Mantova Dev has a base, `mantovadev` (language, glossary, post conventions, wordmark),
and looks from the design in Figma: `mantovadev-talk` for clips of a talk,
`mantovadev-talk-ifweb-notion` for the talks of #6 (with the partners' logos) and
`mantovadev-events` for reels about Mantova Dev and its events, each also as `-stack`
(slide above, camera below). The animated background
is the one of the stream overlays (`stream/overlay/background.js`) ported to the
vertical canvas, with a random density for each clip, and `--scene` reads the OBS
layouts in `stream/overlay/layouts.js`: the clips pipeline reads `stream/`, never
writes it.

Clips are made one at a time: steps 3 and 4 run once per clip, and after each clip you
decide whether to make another. The agent proposes, opens a preview for you, you
answer in plain words ("start at 0:12", "drop this one", "it's CPU, not cp"), it
applies the change and shows you the result again.

The tool does the mechanical work: it places cut edges on the quoted words (on a pause
when there is one), fixes known names in the captions (the preset's `glossary.tsv`),
brings every clip to the same loudness, flags transcript stretches whisper likely
invented. The human and the agent only decide.

Optionally, cuts can be fine-tuned by hand in any video editor that imports and exports
OpenTimelineIO (`.otio`): `edit` writes a clip's timeline, and `join` a montage's.
Export the edited timeline next to it as `<name>.edited.otio`, and `burn` or `join`
follows it. The produce-clip skill has the details.

## Prerequisites

Ask before installing or downloading anything.

```
brew install ffmpeg-full whisper-cpp poppler
```

- `ffmpeg-full`, not plain `ffmpeg`: the captions need `libass`.
- `poppler` (`pdftoppm`, `pdfinfo`): only to show slides from the talk's PDF (`burn
  --slide`).
- On Windows: `winget install Gyan.FFmpeg oschwartz10612.Poppler`, and `whisper-cli`
  from the whisper.cpp releases on GitHub (the CUDA build with an NVIDIA card).
- Python 3.9 or later, standard library only.
- Whisper models, downloaded by hand into `clips/models/` (gitignored):
  `ggml-large-v3-turbo.bin` (about 1.5 GB) from
  https://huggingface.co/ggerganov/whisper.cpp and `ggml-silero-v5.1.2.bin` from
  https://huggingface.co/ggml-org/whisper-vad.
- The font family the preset names (`style.font`), installed on the machine as
  separate weights: Bold for captions and labels, Medium for texts. `burn` and `cover`
  measure the words from the font files and stop if a font is missing. A variable font
  (one file for all weights) does not work with libass: put the static weights in
  `clips/fonts/` (gitignored), which is searched first and passed to ffmpeg. The
  Mantova Dev presets use Satoshi, the font of the stream overlays and the website:
  free to use, also in videos, but its license forbids redistributing it, so never
  commit it or pass the files on. Each person downloads it from fontshare.com and puts
  `Satoshi-Regular.otf`, `-Medium.otf` and `-Bold.otf` in `clips/fonts/`. To use
  another installed family without changing the presets, set `CLIPS_FONT`
  (`CLIPS_FONT="Inter" clips/clips.py burn ...`).

## Where things live

- `clips/clips.py`, `clips/skills/`, `clips/schemas/`, `clips/presets/`: the process.
  This is all that is committed.
- `clips/work/<event>/`: everything a run produces. Gitignored and disposable.
  `edit/` has the working files; `final/` only what gets posted, one folder per clip,
  `<NN> - <name>/`, with `Reel.mp4`, `Cover.png` (`Reel (<label>).mp4` and so on for
  other looks) and `Descrizione post.txt`, ready to post as they are.
  A montage is `clips/work/<slug>/<slug>.mp4`.
- `clips/models/`: Whisper models. Gitignored.
- `events/`: never written by the pipeline.
- Delivery: each approved post goes outside the repo in its own folder, as the
  preset's `conventions.md` says.

## Recording checklist (for whoever streams the event)

- Record locally in OBS while streaming. The local file is better than anything
  downloaded later. Use a separate recording encoder if the machine can afford it.
- Format: Hybrid MP4 or MKV (both survive a crash). MKV if there are several audio
  tracks. If practical, put the speaker's microphone on its own track too.
- Keep the camera fixed, with the speaker and the slides both in frame.

A human watches every clip to the end before it goes out.
