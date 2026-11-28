# Mantova Dev conventions

Read by the agent in `produce-clip`. Aeonik Pro (proprietary, not in the repo) must be
installed on the machine: without it, captions fall back to a default font.

## Post text

Italian, warm and descriptive, full sentences, no hype, no numbers thrown in for
effect (a number the clip is about is welcome). Only what the clip says and what `events/<event>/README.md` holds. Keep it
timeless (no date) and put no URL in it. The link in bio goes to the website
(mantova.dev), not to the talks: the full talks are on the YouTube channel. Earlier `post.txt`
files in the delivery folder show the tone.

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
   - a clip of a talk: the full talk, tied to the clip's topic, in a different form
     each time, as one or two complete, natural sentences, never a clipped phrase.
     These are ideas, not a template: naming the speaker, asking the reader a
     question, pointing at what else the talk covers all work, mix them freely. Ways in: a question about the reader ("Vuoi scoprire di più su come
     misurare i consumi dei tuoi programmi? ..."),
     "se ti interessa l'argomento ...", "se anche tu ... ", "approfondisci ...",
     "riguarda ...", "il resto della chiacchierata, con le domande del pubblico, ...",
     "curioso di sapere com'è andata a finire? ...". Ways out: "è sul canale YouTube
     di Mantova Dev", "lo trovi sul nostro canale YouTube", "ti aspetta sul nostro
     canale". Never "link in bio" for a talk.
     Never the same wording as the post before; never a stock formula on its own
     ("Il talk completo lo trovi su YouTube.").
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

A title too, for YouTube Shorts only: at most 60 characters, the topic in plain words
(it may be the opening line when it is short enough).

Example, a clip of a talk:

```
Più CPU, meno energia

Usare più core può far consumare meno. Sembra un controsenso, ma i numeri dicono
proprio questo.

Durante il talk sul Green Computing, Andrea Manzini ha misurato quanta energia consuma
un semplice sort. Con una sola opzione in più, --parallel=16, il lavoro finisce in meno
della metà del tempo e l'energia totale si dimezza: la potenza sale, ma la CPU torna a
riposo prima. È il principio del race to idle.

Vuoi scoprire di più su come misurare i consumi dei tuoi programmi? Trovi il talk completo di Andrea sul nostro canale YouTube. ⚡

#mantovadev #greencomputing #linux #opensource #mantova
```

The video has no end card (reels loop): the call to action lives only in the caption.

## Looks

This is the base preset. Clips of a talk use `mantovadev-talk`; reels about Mantova
Dev or its events (e.g. "chi siamo") use `mantovadev-events`. Both extend this one,
so these conventions apply to both.

## Delivery

One folder per post, default in `~/Movies/MD`:

```
YYYYMMDD-mantovadev-<slug>/   # today's date
  video.mp4                   # final/clip_<id>.<look>.mp4, or the montage
  cover.png                   # final/clip_<id>.<look>.cover.png
  post.txt                    # the approved text, as below
```

```
<title, for YouTube Shorts>

<caption>

<hashtags>
```
