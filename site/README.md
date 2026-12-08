# Site

The mantova.dev landing page, in Italian. Plain static files with no build step: the host serves this folder as is, so every file the page uses lives inside it.

- `index.html`: the page. The sections are written in HTML; the two event cards in the hero and the archive start with a link and are filled by `js/main.js`.
- `css/style.css`: all the styling, with the breakpoints at 1100 px (tablet) and 720 px (phone).
- `js/events.js`: every meetup, newest first. Add each one when it is created, copying title, subtitle and speakers exactly from `events/<date>/README.md`, with the signup and YouTube live links, clean: no timestamp or tracking parameters. The page sorts them by date: the next one is the "Iscriviti" card, the newest past one with a video is the "Riguarda" card, and the latest nine fill the archive.
- `js/main.js`: the grain, the stripes, the event cards, the fade-ins, the navbar, the footer logo and the phone photo row. Each part runs on its own, so one that fails is logged and the rest of the page still works.
- `js/background.js`: the animated stripes, the same engine the stream overlays use (options in its header).
- `assets/`: images, the icon sprite (`icons.svg`), logos.

The stream overlays load `js/background.js`, `assets/icons.svg` and the event logos in `assets/logos/` from here. Before moving, renaming or changing one of them, check `stream/overlay/` in OBS.

Keep the page timeless: no dates, times, venues or event frequency, except in the event cards and the archive.

To check a change, open `index.html` from a local server (for example `python3 -m http.server` in this folder).
