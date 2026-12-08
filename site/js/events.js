// Every meetup, newest first, added by hand when it is created from its events/<date>/README.md. The page sorts them out
// by date on its own, so nothing needs touching after the meetup:
//   - the next one (date today or later) is the hero card "Iscriviti all'evento", linking to signup
//   - the past ones fill "archivio" (the latest 9), and the newest with a video is also the hero card "Riguarda l'evento"
// Fields:
//   theme: as in the README front matter: "talk" (default), "events" or "mono" (black and white, for partner events)
//   date: YYYY-MM-DD; title: the README's H1 after "Mantova Dev #N - ", the same as its first talk's title in the front
//   matter; subtitle: the first talk's subtitle
//   speakers: every talk's speakers
//   signup: the registration page; video: the YouTube live, the same link before and after the meetup (leave it out if
//           there is no recording: the archive row then has no button). Clean links only: no timestamp (&t=) and no
//           tracking parameters (si=, utm_..., fbclid, aff...)
//   logos: optional, replaces the theme's logo (a partner event: our logo plus theirs), paths inside site/
window.EVENTS = [
  {
    theme: "talk",
    date: "2026-12-10",
    title: "ORM: Parola vietata!",
    subtitle: "Trade-off e alternative agli ORM per la gestione dei dati",
    speakers: ["Federico Marchesi"],
    signup: "https://www.eventbrite.com/e/2005406009358",
    video: "https://www.youtube.com/watch?v=LOvL46kvVmI",
  },
  {
    theme: "mono",
    date: "2026-11-12",
    title: "Da Notion a tutto il resto",
    subtitle: "I nuovi vasti orizzonti dell'organizzazione digitale",
    speakers: ["Debora Montoli", "Elia Golfetto", "Andrea Pinotti"],
    logos: ["assets/logos/talk-mono.svg", "assets/logos/ifweb.svg"],
    signup: "https://www.eventbrite.it/e/biglietti-da-notion-a-tutto-il-resto-nuovi-orizzonti-dellorganizzazione-digitale-2003057411639",
    video: "https://www.youtube.com/watch?v=5R_9_7_PjIA",
  },
  {
    theme: "talk",
    date: "2026-10-15",
    title: "Il Tablettone",
    subtitle: "Un player MP3/MP4 realizzato in Python con un Raspberry Pi",
    speakers: ["Stefano Salvi"],
    video: "https://www.youtube.com/watch?v=OYlXOACwaH4",
  },
  {
    theme: "talk",
    date: "2026-09-17",
    title: "Green Computing in Pratica",
    subtitle: "Quanta energia consuma il tuo codice? Impariamo a misurarlo!",
    speakers: ["Andrea Manzini"],
    video: "https://www.youtube.com/watch?v=14IwzV3kSEE",
  },
  {
    theme: "talk",
    date: "2026-06-18",
    title: "Trasformare un'idea in videogioco",
    subtitle: "Un viaggio pratico nel game development con Godot",
    speakers: ["Lorenzo Mazzola"],
    video: "https://www.youtube.com/watch?v=0nmaIK3_lm0",
  },
  {
    theme: "talk",
    date: "2026-05-14",
    title: "Anatomia di un Large Language Model",
    subtitle: "Dalle reti neurali all'illusione del ragionamento",
    speakers: ["Stefano Simonazzi"],
    // not recorded: in the archive without a button
  },
  {
    theme: "talk",
    date: "2026-04-09",
    title: "Parla con i tuoi dati",
    subtitle: "Accesso ai database in linguaggio naturale con Java",
    speakers: ["Marco Belladelli"],
    video: "https://www.youtube.com/watch?v=hIzCNddVFiw",
  },
];
