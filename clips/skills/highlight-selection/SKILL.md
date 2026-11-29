# highlight-selection

## Trigger

An event has a transcript (`clips/work/<event>/transcript.json`) and the human wants a
clip from it: the first one, or one more. Also for a montage: a piece is a candidate
like any other, from any event.

## What it does

A funnel, cheap steps first, then one clip at a time:

1. You read the whole talk and give the human a **long list** of every moment that
   could work as a clip, in the chat only.
2. The human **picks the moment**, from the list or from memory.
3. You define it as a candidate in `clips/work/<event>/highlights.json`, by segment
   index and exact quote, never by timestamp. `preview` places each cut edge on the
   quoted words (on a pause when there is one) and renders a small review file.
4. The human reviews the preview with you: keep, adjust or drop. A kept candidate is
   marked with `choose` and goes on to `produce-clip`.
5. Then the human decides whether to make another: back to 2, the long list stays
   valid.

You never compute timestamps: `clips.py` works from segment indices and quoted words.

## How

1. Run `clips/clips.py render --event <event>` and read the **entire** output before
   picking anything. One line per segment: `[<i>] <mm:ss> <text>`. `<i>` is the index
   you reference; `<mm:ss>` only helps navigate and tell the human when a moment
   happens. `[<i>]~` marks text whisper likely invented: avoid building on it.
   Skip the organisational intro, Q&A whose question is inaudible, and closing
   logistics, unless the human asks for exactly those (e.g. a "chi siamo" montage).

2. Give the human the **long list**, in the chat only: every moment that could stop
   someone scrolling (see "What stops the scroll" below), in talk order, up to about
   12 for a one hour talk. Fewer is fine, and so is none: say a stretch has nothing
   strong rather than padding the list with pleasant but forgettable moments. Cover
   the whole talk. Look for a contiguous span that works in under
   60 s, and for a longer span (up to 120 s) whose hook and payoff are kept apart by
   something droppable (a tangent, a stretch that needs the screen, a repetition).
   Start with one table:

   | # | When | Hook (first words) | Takeaway | Raw | After drops | Stop | Value | Alone | Score |
   |---|------|--------------------|----------|-----|-------------|------|-------|-------|-------|

   `Hook` is the sentence the clip opens on, as said; `Takeaway` what a viewer who
   never heard of the talk knows or feels after it, in one line (if you cannot write
   one, it is not a candidate). `Raw` is the span's length, `After drops` its length
   once the drops are out, rough, to the nearest 5 s. Score each moment out of 100:
   `Stop` (0-40) how likely the first 3 s stop a thumb, `Value` (0-40) how much the
   takeaway is worth to someone outside the room, `Alone` (0-20) how well it works with
   no context and no slides; `Score` is their sum. Star the ones you would pick (about
   5), only from 70 up, and none with `Stop` under 25: a clip that does not stop the
   scroll is not seen, however good its second half. Below the table, per moment: one
   or two sentences, what you would drop, caveats (needs the slides, garbled
   transcript, depends on earlier context). Then
   ask which moment to work on and whether they remember others: they were in the
   room, and their picks outrank yours. If they describe a moment loosely, find it,
   quote it back and have them confirm it.

3. Define the candidate the human picked, appended to `candidates` (leave the others
   as they are). `id` is the next free number and never changes: every file of a clip
   is named after it.

   ```json
   {
     "event": "<YYYY-MM-DD>",
     "source_transcript": "clips/work/<YYYY-MM-DD>/transcript.json",
     "candidates": [
       {
         "id": 1,
         "start_seg": 42,
         "end_seg": 47,
         "start_quote": "<exact text of segment 42>",
         "end_quote": "<exact text of segment 47>",
         "note": "<optional, English: planned drops, doubts to check>"
       }
     ]
   }
   ```

   `start_quote` / `end_quote` are the **exact text** of the first and last segment,
   copied from `render`: they are a checksum, and the edges are placed on their words.
   `clips.py` writes every other key (`cut`, `chosen`, the clip's burn options, `name`,
   `final`; see `clips/schemas/highlights.schema.json`); never write or remove those.

   What stops the scroll. The viewer is someone who codes or works in tech, scrolling
   fast, who has never heard of Mantova Dev or the speaker. They give a clip about
   2 seconds. What holds them, strongest first:
   - A counterintuitive claim or result, ideally with a number ("più Watt, meno
     Joule", "metà energia con un'opzione").
   - A myth busted or a common mistake named ("tutti fanno X, ed è sbagliato perché").
   - A practical trick they can use today: a command, a setting, a habit.
   - A clear, strong opinion on something people argue about.
   - A problem everyone has, then the way out.
   - A short, sharp explanation of something people use without understanding it.
   - A vivid result: a demo working, a before and after.
   What does not, however nice in the room: the speaker's own build or project steps
   told as a story ("poi ho fatto, poi ho rifatto") when the choice teaches nothing
   general; jokes that need the room; introductions, thanks, logistics; a list of
   features. A personal story earns a place only when it ends on a lesson others can
   take home, and then the clip opens on the lesson or on the surprise, not on the
   story's beginning.

   The first sentence is the hook. Start where the strongest line is, even if the
   speaker built up to it: cut the setup, never the payoff. If the strong line comes
   only at the end, the moment is weaker; look for a version that opens on a question
   or a claim the rest answers. Read the first words aloud and ask: would I stop?

   Then, in rough priority order:
   - Self-contained: makes sense with zero prior context. The first segment must work
     for someone who heard nothing before it: no dangling pronoun, no tail of the
     previous thought, no connective pointing back ("Infatti", "Però", "Quindi")
     unless it opens a complete rhetorical question.
   - Works without the slides where possible.
   - Ending: read the two or three segments after `end_seg`; if the punchline is
     there, include it. When a span runs long, cut setup, not payoff.
   - Length: 15 to 60 s, aiming at 25 to 50 s, with margin under 60. A span up to
     120 s only when drops are planned (name them in `note`): one to three large
     drops of whole sentences, each starting and ending on a real pause.
   - Nothing dated or false: no "bentornati dalle vacanze", "ci vediamo a settembre"
     or next-event dates, no claims that are not true today ("non c'era niente di
     simile": other groups exist). A clip lives for months.
   - A recorded sign-off rarely works as an ending (it trails into logistics): end on
     a complete sentence. The reel plays in a loop with no end card, so the last
     sentence leads straight back into the first; the invitation to the next meetup
     belongs in the post text.

4. Run:

   ```
   clips/clips.py preview --event <event>
   ```

   It computes the cut of every new or re-spanned candidate, renders its preview
   (`previews/candidate_<id>.mp4`: sentence captions, 5 s of padding either side
   marked "OUTSIDE CUT") and prints its status. `cut edges` says how each edge was
   placed: on a pause; on the words with no pause there (tight against the next word:
   listen to it); not checked against the words (check it in the preview). Status also
   warns when the span is under 15 s (fine only as a montage piece), over 60 s (needs
   drops) or covers text whisper likely invented. A quote that does not match the
   transcript stops the run: copy it again from `render`.

5. Review **with the human**; never decide for them.
   - Open the preview (`open clips/work/<event>/previews/candidate_<id>.mp4`), one
     `open` per file. In the same message: the duration, your honest opinion in a
     line or two, the transcript from the status output, and where the clip starts
     and ends in the player. For planned drops, strike them out in the text and give
     the rough length that remains.
   - The human answers with player times or with words. Apply either; the preview is
     rendered again, open it again and ask again:

     ```
     clips/clips.py choose --event <event> --start 2=0:12 --end 2=0:58
     clips/clips.py choose --event <event> --start-at 2="mi sono dimenticato" --end-after 2="mila euro"
     ```

     `--start` / `--end` take a player time (seconds or `M:SS`, may point into the
     padding). `--start-at` / `--end-after` take words copied from the transcript and
     place the edge on them like `preview` does. `--reset 2` computes the cut again.
   - For a different span rather than a nudge, edit `start_seg` / `end_seg` and the
     quotes, and run `preview` again.

6. When the human keeps it: `clips/clips.py choose --event <event> --ids <id>`
   (`--unchoose <id>` takes it back). Next: `produce-clip` for this clip. If they drop
   it, offer the next moment from the long list.

`clips/clips.py status --event <event> [--ids <id>]` prints the state of the
candidates at any time.
