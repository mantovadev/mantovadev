# Mantova Dev conventions

Read by the agent in `produce-clip`. The looks use Satoshi, as the stream overlays do:
see "Prerequisites" in `clips/README.md` (each person downloads it; never commit it).
Without it, `burn` and `cover` stop.

## Post text

Italian, warm and descriptive, full sentences, no hype, no numbers thrown in for
effect (a number the clip is about is welcome). Only what the clip says and what
`events/<event>/README.md` holds. Keep it timeless (no date) and put no URL in it. The
link in bio goes to the website (mantova.dev), not to the talks: the full talks are on
the YouTube channel.

The caption, in short paragraphs:

1. An opening line on its own that sets up a small tension (a paradox, a contrast,
   a problem the reader knows) and makes them go on without being clickbait: "Usare
   più core può far consumare meno.", "Ogni cliente ha i suoi strumenti. La tua base
   di conoscenza però può restare una sola."
2. The substance, in 2 to 4 sentences that tell rather than sum up: where we are (the
   talk, the evening, with a partner if there was one), who speaks (full name the first
   time, then the first name), what happens, a concrete example or number from the
   clip or the talk's slides, and why it matters.
3. One call to action on its own line, which may end with one emoji (⚡, 🗂️, 🛠️):
   - a clip of a talk: the full talk on the Mantova Dev YouTube channel, tied to the
     clip's topic, as one or two complete, natural sentences (a question to the
     reader, the speaker by name, what else the talk covers, the questions from the
     audience). Never the same wording as the post before, never a stock formula on
     its own ("Il talk completo lo trovi su YouTube."), never "link in bio".
   - any other reel: what fits it, such as coming to the next event ("Iscriviti
     tramite il link in bio per farci sapere se ci sarai."), following the page, or
     something on the reel's topic.
4. Hashtags, at most 5 (Instagram's limit), lowercase: `#mantovadev` first, then a
   partner if the event had one (`#copiaincolla`), then the topic, Italian or English
   (`#notion`, `#opensource`, `#workflow`); `#mantova` last when there is room.

Write like a person from the community, not a template: vary how posts open and
close, mix short and long sentences, no lists of three adjectives, no "Scopri",
"Sei pronto?", "In un mondo in cui", "non solo... ma anche". Read the last posts in
the delivery folder before writing, and do not echo them.

Example, a clip of a talk:

```
Usare più core può far consumare meno. Sembra un controsenso, ma i numeri dicono
proprio questo.

Durante il talk sul Green Computing, Andrea Manzini ha misurato quanta energia consuma
un semplice sort. Con una sola opzione in più, --parallel=16, il lavoro finisce in meno
della metà del tempo e l'energia totale si dimezza: la potenza sale, ma la CPU torna a
riposo prima. È il principio del race to idle.

Vuoi scoprire di più su come misurare i consumi dei tuoi programmi? Trovi il talk completo di Andrea sul nostro canale YouTube. ⚡

#mantovadev #greencomputing #linux #opensource #mantova
```

## Looks

This is the base preset. Clips of a talk use `mantovadev-talk` (the talks of #6,
`mantovadev-talk-ifweb-notion`); reels about Mantova Dev or its events (e.g. "chi
siamo") use `mantovadev-events`. Each has a `-stack` version, slide above and camera
below. All extend this one, so these conventions apply to all.

## Delivery

One folder per post, default in `~/Movies/MD`:

```
YYYYMMDD-mantovadev-<slug>/   # today's date
  video.mp4                   # final/<NN> - <name>/Reel.mp4 (or Reel (<label>).mp4), or the montage
  cover.png                   # final/<NN> - <name>/Cover.png (or Cover (<label>).png)
  post.txt                    # final/<NN> - <name>/Descrizione post.txt, as below
```

```
<caption>

<hashtags>
```
