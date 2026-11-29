# produce-clip

## Trigger

The human has kept a candidate in `highlight-selection` (`chosen: true`) and its cut
is settled. This skill takes that one clip to the finish before another is started.
It also joins finished clips into a montage.

## What it does

1. `cut`: frame-accurate cut of the source, then a fresh transcription of the clip
   for precise word timing, written to an editable words file with the preset's
   glossary applied.
2. `tighten` (optional): drops stretches the human agreed to lose and shortens long
   pauses. This is how a raw cut of up to 120 s becomes a clip under 60 s.
3. `burn`: the 1080x1920 clip in the preset's look and layout: the animated block
   background, the preset's logos and texts, the picture in a fixed box, captions on
   one line with a box that slides from word to word as they are spoken. Brought to a
   common loudness (-14 LUFS). The preset's layout keeps everything clear of the
   TikTok and Shorts UI (top ~230 px, bottom ~345 px, action buttons on the right).
   This is the finished video of a single-clip post: reels loop (the background ends
   where it starts), so there is no end card.
4. `cover`: a 1080x1920 still to upload as the post's cover (Instagram, TikTok,
   YouTube Studio): a frame of the clip (or a photo) filling the canvas, blocks over
   it, a title label and logos, kept inside the 3:4 and 4:5 crops of profile grids
   and feeds.
5. `join`: montages of finished clips from any events.

Pass `--ids <id>` on every command: without it a command acts on every chosen
candidate. Working files are in `clips/work/<event>/edit/`: `clip_<id>.mp4` (the
cut), `clip_<id>.words.tsv` (`start<TAB>end<TAB>word`, clip seconds: the file you
edit), `clip_<id>.tight.mp4` (tightened, no captions), captions and graphs.
`clips/work/<event>/final/` holds only what the human posts, one folder per clip,
`<NN> - <name>/` (the clip's id, two digits, and its name: give it with `--name
"<title>"` on `burn` or `cover` as soon as the reel has a title; stored, and the
folder follows it). Inside, files named for a person: `Reel.mp4` and `Cover.png`
for the main look, `Reel (Stack).mp4`, `Reel (Events).mp4` and so on for the others
(the preset's `label`), so versions in other looks stay side by side, and
`Descrizione post.txt`, the post text. Keep it that way: test stills, contact sheets
and comparisons go in a scratch folder, never in `final/`. A second version the
human wants to keep goes next to the first with `--tag` on `burn` or `cover`: words
with dashes (`--tag zoom-fluido`: `Reel (zoom fluido).mp4`) or a number (`--tag 2`:
`Cover 2.png`). Never delete a finished clip or cover without asking.

## How

Before the first command for a clip, ask the human which look it uses, with your
guess and why: for Mantova Dev, `mantovadev-talk` for a moment of a talk,
`mantovadev-events` for a reel about Mantova Dev or its events. Pass it as `--preset`
on `burn` and `cover` when it is not the one the event was ingested with. A clip has
one look in the post: burning it with another adds `clip_<id>.<other look>.mp4` next
to it, and the last one burned is the one `join` uses. Each look also
comes as `<look>-stack` (slide above, camera below): propose it when the slides carry
the moment (code, numbers, a chart) and the talk has its PDF in `events/<event>/`.

1. Cut and align:

   ```
   clips/clips.py cut --event <event> --ids <id>
   ```

   `--force` cuts again after the edges changed; it also rewrites the words file, so
   hand edits are lost and `tighten` must run again.

2. Decide what goes in the picture box. Look at a frame
   (`ffmpeg -ss 10 -i clips/work/<event>/edit/clip_<id>.mp4 -frames:v 1
   <scratch folder>/clip_<id>.jpg`). Recordings since the stream overlays are
   OBS's output: name the scene you see (`talk`, `talk-4x3`, `live` (Demo),
   `big-camera`, `panel`: the slots in `stream/overlay/layouts.js`, described in
   `stream/README.md`) and propose `camera` or `screen` to the human. The camera fills
   the box, its sides cut; the screen fits inside it whole, the background around it.
   A camera slot under about 600 px wide (Talk, Talk 4:3) looks soft blown up: prefer
   the screen there. If the scene changes inside the clip, ask the human which part
   matters. Older recordings without overlays: `--crop W:H:X:Y` instead. Other clips
   of the event show earlier choices (`crop` and `fit` in `highlights.json`).

3. Read the words file and fix what whisper mis-heard: jargon, acronyms ("cp" is
   "CPU"), flags. Edit the word, keep the times. A name it keeps getting wrong goes in
   the preset's `glossary.tsv` instead. Show the human the clip's text and ask for
   corrections.

4. Tighten, when the clip is over 60 s or the human wants something out:

   ```
   clips/clips.py tighten --event <event> --ids <id> --drop '<id>=<first words> ... <last words>'
   ```

   - What to drop is the human's call. Propose it as the clip's text with the
     stretches struck out, one to three large drops; never single filler words, never
     reorder or reword. Quote the words as in the words file.
   - Both edges of a drop must land on a real pause, or `tighten` refuses it: widen it
     to the nearest pauses, or leave the stretch in.
   - Pauses of 0.4 s or more are shortened to about 0.3 s. Estimate the gain from the
     pauses in the report, not from gaps in the words file. Drops are what shortens a
     clip. Only if the human asks for it, `--floor`, `--min-pause` and `--keep` change
     which pauses are shortened and to what.
   - Quiet audio (a stream, a room mic) fools the floor: soft speech falls under
     -25 dB and is cut as a pause, and the clip no longer makes sense. Suspect it
     when the report shortens many pauses inside sentences (after "la", "per",
     "sul") or takes out much more than the gaps in the words file add up to. Then
     do not burn: compare with the gaps in the words file, raise the floor's
     strictness (`--floor -30` or lower) and shorten only long pauses
     (`--min-pause 0.8 --keep 0.5`), and drop sound with no words the report flags.
   - `--fillers` also cuts hesitations (eh, ehm, mmh) between words; the report lists
     each one. Pass it on every run once the human wants them out. Cuts that would
     leave only a sliver between them (shorter than `--keep`, no word) become one
     splice.
   - The report flags sound with no words (a hesitation or a false start whisper left
     out). Ask the human; to cut it, `--drop '<id>=<start>-<end>'` in clip seconds, as
     the report prints them. Report times are the tightened player's. Often it is a
     drawn-out vowel or the tail of a word: never drop these stretches whole without
     the human hearing them first.
   - Every run plans from scratch: give all the drops each time. The clip's start and
     end are not `tighten`'s job: move them with `choose`, then `cut --force`.
   - Open `clip_<id>.tight.mp4` and ask about each splice.

   Optional, when the human wants to fine-tune the cut by hand in a video editor:

   ```
   clips/clips.py edit --event <event> --ids <id>
   ```

   It writes `clip_<id>.otio`, a timeline of the cut and the tighten plan, on
   `clip_<id>.edit.mp4`: the recording from 5 s before the cut to 5 s after it, with
   plain captions. The human opens the `.otio` in their editor,
   trims, deletes, drags edges into the extra seconds, and exports the timeline as
   `clip_<id>.edited.otio` in the same folder. From then on `burn` and `cover` use that
   export (the audio track decides the cut) instead of the tighten plan; delete it to
   go back. After `choose` and `cut --force`, `burn` refuses an old export: rename it, run
   `edit` again and redo the edits. A fixed word in the words file shows in the editor after `edit` runs again.

5. Burn, with the framing you decided (stored on the clip, so later burns and the
   cover reuse it):

   ```
   clips/clips.py burn --event <event> --ids <id> --scene <scene> --show camera|screen
   clips/clips.py burn --event <event> --ids <id> --crop <W:H:X:Y>      # older recordings
   ```

   `--fit fill|fit` overrides how the picture sits in the box. The background is random
   but the same at every burn of the clip; `--background 2` (3, ...) draws another one
   when the human asks.

   A slide in the middle: when the speaker talks about a slide that adds something to
   what is heard (numbers, a chart, code) and it reads badly in the recording, propose
   showing the PDF page for 4 to 5 s at that moment, one per clip. Find the page in
   `events/<event>/*.pdf` (`pdftotext -f N -l N -layout <pdf> -` reads one page), then
   `--slide <start>-<end>:<page>` in the final clip's seconds (stored; `--slide none`
   removes it). It fades in and out in the picture box; captions and the rest stay
   put. Skip it when the slide only repeats what is said, or for demos and Q&A.

   A `-stack` look has a slide box above the camera, and the slides always come from
   the PDF: give its pages with `--slide`, each from where the speaker moves to it (in
   the final clip's seconds) until the next one; the first shows from the start, so
   the box is never empty. Follow the slide the speaker really shows (a frame of the
   recording tells): if it stays on one slide, keep that one for the whole clip. A
   change the recording does not have only when another page of the PDF makes what is
   said clearer, and always forward, in the talk's order, never back to a page
   already shown (`burn` refuses pages that go back).
   Only without a PDF does the box take the screen slot of an OBS scene (`--scene`).
   A recording of a single shot (a room camera that films speaker and projection) is
   never split in two: the camera box gets the speaker (`--crop`), the slide box the
   PDF. The stack looks brighten a dark camera on their own (the preset's
   `exposure`, with a little contrast): a projection behind the speaker may burn out,
   the slide is above. `--follow on` makes the camera shot follow the speaker like an
   operator: still while they stay near the centre, one slow eased glide of 2.5 to 4.5 s
   to centre them again when they walk off, half of it before they do (it prints the
   moves). It moves across the scene's camera slot or, with `--crop`, the whole
   recording; the crop gives the shot's size and height: about the box's size
   (898x720, sharpest at 1:1) with room above the head. Check a few frames: the shot
   cannot go past the edge of the recording.

   Zooms on who speaks: when the camera fills the box with several people (a panel,
   a Q&A), propose closer shots of the person speaking, to keep the clip lively:
   `--zoom <start>-<end>:<W:H:X:Y>`, the part of the recording to show, in the final
   clip's seconds (stored; `--zoom none` removes them). Find who speaks from a few
   frames (who gestures, who the others look at) and check each framing on a still
   before burning: the speaker centred, head not cut. By default, two framings: the
   wide shot for the first few seconds, one zoom on the speaker from where a
   sentence starts, held until 3 to 5 s before the end, then the wide shot again (the
   loop goes back to it). More zooms only when the speaker changes or the human asks:
   then vary the framings (close on the speaker, two people, wider); the same framing
   may come back, never twice in a row. Burn after `tighten`: zoom times are the
   final clip's. The preset's `zoom_move` (`--zoom-move` for one run) is 0, a
   straight cut, the default; a smooth push in and out takes about 1.2 s (shorter
   feels rushed). A zoom blows the picture up: past about 2x it looks soft.
   When the recording's layout changes inside the clip and the camera becomes a
   smaller inset for a while, `--zoom <start>-<end>:<W:H:X:Y>:whole` shows that part
   as it is, as tall as the box, its blurred self at the sides: pick its height so the
   speaker keeps the size they have in the rest of the clip, and its end on the frame
   where the layout changes.

   Someone else talking over the edges (the next question starting, a comment from
   the room) when the cut cannot move: `--mute <start>-<end>` silences that stretch
   of the final clip, with a short fade, and leaves the picture (stored; `--mute
   none` removes it). Find the start from the last word in the words file and check
   the levels or listen: the speaker's last word stays whole.

   A stretch that sounds different from the rest (boomy: the speaker too close to the
   mic; muffled: turned away), when the human points at it: `--tone <start>-<end>`
   matches its tone to the rest of the clip, octave band by octave band, and prints
   the corrections (stored; `--tone none` removes it). Find the edges first: the
   level below 250 Hz every half second shows where the boom starts and stops, and a
   stretch wider than the problem dilutes the correction. It repairs the tone, not
   distortion already in the recording.

6. Open the clip's `Reel.mp4` (or `Reel (<label>).mp4`) in `final/` and ask about text, caption timing and look. A wrong word
   or one late caption: edit the words file (for a tightened clip, find the word by its
   text; the player shows tightened times) and burn again. Repeat until approved.

7. Propose the post text in the chat, as the preset's `conventions.md` says (no
   preset conventions: ask the human for language and tone). Only what the clip says,
   no hype, nothing dated. With no end card, the call to action (the full talk, the
   next meetup) goes in the post text. Save it as `Descrizione post.txt` in the clip's folder in
   `final/`, in the layout `conventions.md` gives (caption, hashtags), and update it
   there after each change the human asks for.

8. Cover. Propose a cover title with the post text: 1 to 3 short lines, the topic in a
   few words, not the post's opening line verbatim (`cover` refuses a line too wide for the
   label), and a subtitle only when it helps ("Parte 1"). Then pick a frame: the
   speaker still (no motion blur), facing the room. The frame goes in the layout's
   frame box (`layout.cover.frame`: the middle of the canvas, under the title, fading
   into the background at the top and bottom), brightened a little; the camera slot,
   or the whole frame for a screen clip, cut to the box's shape. It is a draft: if the
   human has a photo of the talk, `--photo <file>` fills the whole canvas with it
   instead; they may also replace the cover by hand later. When the speaker is off the
   middle of the recording, `--crop W:H:X:Y` picks the part of the recording the frame
   comes from (for the cover only). A contact sheet helps the human choose:

   ```
   ffmpeg -i "clips/work/<event>/final/<NN> - <name>/Reel.mp4" -vf "select='isnan(prev_selected_t)+gte(t-prev_selected_t,1.5)',scale=384:-2,tile=5x8" -frames:v 1 <scratch folder>/clip_<id>.frames.png
   ```

   ```
   clips/clips.py cover --event <event> --ids <id> --at <seconds> --title "Chi siamo" --title "e cosa facciamo" [--subtitle "Parte 1"] [--photo <file>]
   ```

   Tile n of the sheet (from 0, row by row) is at n × 1.5 s. `--at` is in the final
   clip's time, as its player shows it. The blocks follow the clip's `--background`.
   Open the clip's `Cover.png` in `final/` and iterate until approved. For a montage, draw it from
   one of its pieces.

9. Save the post outside the repo, in a folder of its own, as the preset's
   `conventions.md` says: the video (`Reel.mp4`, or the montage), the cover
   and the approved text. Ask where, and ask before replacing an existing folder.

10. Ask whether they want another clip; if so, back to `highlight-selection`.

## Montage

A single clip needs no `join`: its `Reel.mp4` is the post's video. For a
montage (e.g. "chi siamo"), finish each piece as above, then write
`clips/work/<slug>/montage.json` and run `clips/clips.py join --montage <slug>`:

```json
{
  "pieces": ["2026-06-18:1", "2026-09-17:3", "2026-04-09:7"]
}
```

Pieces play in order, as plain cuts, at the same loudness, with no end card: the
montage loops like a single clip. The result is `clips/work/<slug>/<slug>.mp4`.
Pieces can be short (8 to 25 s each); keep the whole under 90 s and the middle brisk,
and pick the last piece so it leads back into the first.

`join` still draws an end card if `montage.json` has a `"card"` key (`"lines"`,
optional `"accent"`, `"subtitle"`, `"link"`; measures in the preset's `layout.card`),
but posts do not use one. Add it only if the human asks for it.

Optional, to rearrange by hand: `join` also writes `clips/work/<slug>/<slug>.otio`, the
finished pieces (and the card, if any) on one timeline. The human reorders, trims or drops
pieces in their editor and exports it as `<slug>.edited.otio` in the same folder; from
then on `join` follows that export (its audio track) instead of the order in
`montage.json`. Delete it to go back. After a piece is burned again or the piece list
changes, `join` refuses the old export. Work on a piece's own cut (edges past it,
captions, crop) happens on that piece, with `edit` and `burn`.
