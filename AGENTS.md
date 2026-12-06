# AGENTS.md

Mantova Dev is a tech community in Mantova (Italy) that organizes free meetups.

## Layout

- `events/YYYY-MM-DD/`: one folder per meetup. `README.md` in Italian, copied from `events/_template.md` (keep its front matter and section headings), plus talk materials.
- `assets/`: brand assets. `assets/export-png.sh -o <dir>` exports PNGs from `assets/svg/`.
- `clips/`: local pipeline that turns a meetup recording into short vertical clips. Start from `clips/README.md`. Each step is a skill in `clips/skills/<name>/`: read its `SKILL.md` before running its scripts. All run outputs go in the gitignored `clips/work/`: `<event>/`, and `<slug>/` for a montage. Ingest with `--preset mantovadev-talk`.
- `stream/`: OBS overlays and scene collection generator for streaming meetups on YouTube. Start from `stream/README.md`. Overlays are in Italian and read per-event info from the front matter of `events/<date>/README.md`.
- `site/`: the mantova.dev landing page, in Italian. Plain static files with no build step; the host serves this folder as is, so every file the page uses must live inside it: `css/`, `js/`, `assets/` (images, icon sprite, logos), with `index.html`, `404.html`, favicons, `robots.txt` and `sitemap.xml` at the root. Keep it timeless: no dates, times, venues, event frequency or past events, except the two event cards in the hero (next and last meetup) and the archive of past meetups. They come from `site/js/events.js`: add each meetup there when it is created, with its signup and YouTube live links, and the page sorts it into next or archive by date. `site/js/background.js` is a copy of `stream/overlay/background.js` that can also clear its background, grow its stripes in (`intro`), leave out slivers (`minRun`), keep its cells one size at any width (`scale`) and never draws a stripe cut at the top or bottom: keep the two in step.

## Rules

- Inspect first, check in at decision points, and mark unverified claims as unverified.
- Ask before installing software, downloading models, deleting or overwriting files, or pushing.
- Never publish anything. Clips and social copy are drafts that a human reviews and posts.
- Never commit run outputs (media, transcripts, highlights, captions, clips); they live in `clips/work/`. The clips pipeline never writes into `events/`.
- The clips source video is always a local file path given by a human. A human picks which candidate clips get cut.

## Style

- Community-facing content (event READMEs, captions, social copy) is in Italian, informal and welcoming. Tooling, code comments and agent docs are in English.
- Concise markdown. No em dashes, en dashes, or `--` as sentence punctuation (CLI flags are fine).
- Shell scripts: POSIX where practical, quoted variables, print each action before running it.
