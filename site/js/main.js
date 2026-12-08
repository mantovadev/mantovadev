// Page behaviour: the grain, the stripes, the event cards, the fade-ins, the navbar, the footer logo, the phone photo row
// and the footer year.
// Every part runs on its own: if one fails (a bad entry in events.js, a script that did not load) it is logged and the rest
// of the page, the fade-ins above all, still works.
const safely = (part) => {
  try {
    part();
  } catch (error) {
    console.error(error);
  }
};

// Grain: the same specks background.js lays on its blocks (grainTile), tiled over the whole page background. The stripes keep
// the teal theme strength of stream/overlay/backgrounds.js; the page gets a little less, as the dark background shows it more.
const GRAIN = 3.9;
const PAGE_GRAIN = 2.8;
safely(() => {
  document.documentElement.style.setProperty("--grain", `url(${window.grainTile(PAGE_GRAIN).toDataURL()})`);
});

// Stripes: the overlay engine on a transparent canvas, so the page shows through. The canvas fills its section and its
// cells keep the size they have in the 1440 px design (scale): a wider window makes the stripes longer, never taller.
// Each digit of a map is how thick the stripes get there, in tenths, over 14 x 6 blocks stretched across the section.
// whole keeps out stripes cut at the top or bottom, and minRun slivers narrower than three cells.
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
// phones get their own map and cell size (phone, phoneScale), drawn for the room the layout leaves them there
const narrow = matchMedia("(max-width: 720px)");
const runs = [];
const start = (run, intro) => {
  const { selector, map, phone, scale, phoneScale, color, avoid } = run;
  const canvas = document.querySelector(`${selector} .stripes canvas`);
  if (!canvas) return;
  run.handle?.stop();
  run.handle = window.playBackground(canvas, {
    map: phone && narrow.matches ? phone : map,
    scale: phoneScale && narrow.matches ? phoneScale : scale,
    colors: [[0, "transparent", color]],
    grain: GRAIN,
    // the calm motion of the overlays' video scenes, so it doesn't pull the eye from the text
    motion: { gaps: [60], x: 60, y: 40 },
    avoid,
    // with less motion asked for: one still frame, no growing in
    intro: calm ? null : intro,
    still: calm,
    whole: true,
    minRun: 105,
    stairs: true,
  });
};
const stripes = (run) => {
  runs.push(run);
  safely(() => start(run, run.intro));
};
// a window that crosses 720 px (a phone turned sideways) gets the other map and cells, without the intro again
narrow.addEventListener("change", () => {
  for (const run of runs) if (run.handle) safely(() => start(run, null));
});
// the hero: light on the left, so the stripes on the right stand out
stripes({
  selector: ".hero",
  map: ["00000000123577", "10000000013466", "32100000002455", "43210000012345", "32100000001234", "10000000000123"],
  // on phones, the gap between the text and the cards (see .hero in style.css)
  phone: ["00000000000000", "00000000000000", "66666664200000", "00000002466770", "00000000000000", "00000000000000"],
  scale: 0.8333, // the hero at 1440 x 900 shows 1728 x 1080 canvas px
  phoneScale: 0.65, // smaller cells on phones, so whole stripes fit in the gap between the text and the cards
  color: "#03e0cf",
  avoid: ".nav-inner > *, .hero h1, .hero .about, .hero .socials, .hero .card, .event",
  // they grow in once the hero text and cards are in (see the fade-ins below)
  intro: { delay: 1.2, duration: 1.5 },
});
// the talk.md band, in magenta: top right and bottom, around the text. Started when the band scrolls into view, so its
// stripes grow in as the visitor gets there, after the text fades in
const band = () =>
  stripes({
    selector: "#proponi .band-inner",
    map: ["00000000234577", "00000000012456", "00000000001234", "00000000000012", "10000000001234", "32100000123456"],
    scale: 0.75, // the band at 1440 px wide shows 1920 canvas px
    phoneScale: 0.65, // the same cells as the hero on phones, so the stripes are as thick in both
    color: "#e00384",
    avoid: "#proponi .talk-head > *, #proponi .talk-body, #proponi .talk-cta > *",
    intro: { delay: 0.6, duration: 1.5 },
  });
const bandBox = document.querySelector("#proponi .band-inner");
if (bandBox && !calm && "IntersectionObserver" in window) {
  const watch = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    watch.disconnect();
    band();
  }, { threshold: 0.25 });
  watch.observe(bandBox);
} else band();

const SHOWN = 9; // meetups the archive lists
// Event cards and the archive, from js/events.js. The next event hides itself the day after it happens.
safely(() => {
  const LOGOS = { talk: ["assets/logos/talk.svg"], events: ["assets/logos/events.svg"], mono: ["assets/logos/talk-mono.svg"] };
  const icon = (name) => `<svg aria-hidden="true"><use href="assets/icons.svg#${name}"/></svg>`;
  // escapes text for HTML, quotes included, so a value is safe in an attribute too
  const text = (value) => {
    const span = document.createElement("span");
    span.textContent = value ?? "";
    return span.innerHTML.replace(/"/g, "&quot;");
  };
  // a field that should be a list may be written as one value
  const many = (value) => [].concat(value ?? []);
  const themeOf = (event) => (LOGOS[event.theme] ? event.theme : "talk");
  const logosOf = (event, height) => many(event.logos ?? LOGOS[themeOf(event)]).map((src) => `<img src="${text(src)}" alt="" height="${height}">`).join("");
  const namesOf = ({ speakers }) => {
    const names = many(speakers);
    return names.length > 1 ? `${names.slice(0, -1).join(", ")} e ${names.at(-1)}` : names.join("");
  };
  const card = (event, upcoming) => {
    const link = upcoming ? event.signup : event.video; // without one, the card has no button
    const tag = upcoming ? `<span class="event-badge">Evento gratuito</span>` : `<span class="event-yt">${icon("youtube")}YouTube</span>`;
    return `<article class="event" data-theme="${themeOf(event)}"${upcoming ? "" : " data-past"}>
      <div class="event-info">
        <div class="event-row"><span class="event-logos">${logosOf(event, 24)}</span>${tag}</div>
        <h2 class="event-title">${text(event.title)}</h2>
        ${event.subtitle ? `<p class="event-sub">${text(event.subtitle)}</p>` : ""}
        <p class="event-speakers">${text(namesOf(event))}</p>
      </div>
      ${link ? `<a class="event-btn" href="${text(link)}" target="_blank" rel="noopener">${upcoming ? "Iscriviti all'evento" : "Riguarda l'evento"}${icon("arrow")}</a>` : ""}
    </article>`;
  };
  const row = (event) => `<li class="archive-row" data-theme="${themeOf(event)}">
      <span class="archive-date">${text(event.date)}.md</span>
      <div class="archive-title"><h3>${text(event.title)}</h3>${event.subtitle ? `<p>${text(event.subtitle)}</p>` : ""}</div>
      <span class="archive-speakers">${text(namesOf(event))}</span>
      <span class="archive-logos">${logosOf(event, 28)}</span>
      ${event.video ? `<a class="archive-btn" href="${text(event.video)}" target="_blank" rel="noopener">Riguarda l'evento</a>` : ""}
    </li>`;
  if (Array.isArray(window.EVENTS)) {
    const all = window.EVENTS.filter((event) => event && typeof event.date === "string");
    const today = new Date().toLocaleDateString("sv"); // YYYY-MM-DD in local time
    const byDate = (a, b) => b.date.localeCompare(a.date); // newest first
    // the next meetup is the soonest from today on; the archive is every past one, newest first (without a video, its row
    // has no button); the "Riguarda l'evento" card is the newest past one with a video
    const next = all.filter((event) => event.date >= today).sort(byDate).at(-1);
    const archive = all.filter((event) => event.date < today).sort(byDate);
    const watched = archive.find((event) => event.video);
    const events = document.querySelector(".events");
    // what index.html holds in them stays until there is something to put in its place
    const cards = [watched && card(watched, false), next && card(next, true)].filter(Boolean).join("");
    if (events && cards) events.innerHTML = cards;
    // the archive shows the latest nine; older ones stay in events.js but off the page
    const list = document.querySelector(".archive-list");
    if (list && archive.length) list.innerHTML = archive.slice(0, SHOWN).map(row).join("");
    // the button to every meetup is there only when the archive leaves some out
    const more = document.querySelector(".archive-more");
    if (more) more.hidden = archive.length <= SHOWN;
  }
});

// Fade in each block marked data-reveal as it scrolls into view, unless the visitor asked for less motion
// (the script in <head> adds .reveal before the first paint, so the hero starts hidden and fades in too)
safely(() => {
  if (document.documentElement.classList.contains("reveal")) {
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("shown");
        observer.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -10% 0px" });
    const blocks = [...document.querySelectorAll("[data-reveal]")];
    // tells the script in <head> the fade-ins are set up, so it does not undo their hidden state (see index.html)
    document.documentElement.dataset.ready = "";
    // what is on screen at load (the hero) starts two frames later, once its hidden state has been painted, so the
    // fade actually runs; the rest waits for the scroll
    requestAnimationFrame(() => requestAnimationFrame(() => {
      for (const block of blocks) {
        if (block.getBoundingClientRect().top < innerHeight) block.classList.add("shown");
        else observer.observe(block);
      }
    }));
  }
});

// The navbar: dark once the page scrolls, hidden while scrolling down past the hero's top, back as soon as the visitor
// scrolls up. At most one update per frame
safely(() => {
  const nav = document.querySelector(".nav");
  if (nav) {
    let last = scrollY;
    let queued = false;
    const update = () => {
      queued = false;
      const y = scrollY;
      nav.classList.toggle("scrolled", y > 8);
      if (y > 160 && y > last + 4) nav.classList.add("away");
      else if (y < last - 4 || y <= 160) nav.classList.remove("away");
      last = y;
    };
    addEventListener("scroll", () => {
      if (!queued) requestAnimationFrame(update);
      queued = true;
    }, { passive: true });
    update();
  }
});

// The footer logo: its letters swap into their pixel version one at a time, at random. With a mouse over the logo it
// stops and follows the pointer instead: the letter under it is the pixel one
safely(() => {
  const logo = document.querySelector(".footer-logo");
  const letters = logo ? [...logo.querySelectorAll(".letter")] : [];
  if (letters.length) {
    const NS = "http://www.w3.org/2000/svg";
    const SWAP = 450; // ms for a letter to go from plain to pixel or back
    const defs = document.createElementNS(NS, "defs");
    logo.prepend(defs);
    // Each letter has its own filter: a blur, then a hard alpha edge. Its strength follows the swap (none at both ends, so the
    // crisp artwork is shown exactly), which melts the two shapes into one instead of cross-fading them
    const state = letters.map((letter, i) => {
      const filter = document.createElementNS(NS, "filter");
      filter.id = `morph${i}`;
      filter.setAttribute("filterUnits", "userSpaceOnUse");
      filter.setAttribute("x", "0");
      filter.setAttribute("y", "0");
      filter.setAttribute("width", "1311.39");
      filter.setAttribute("height", "177.17");
      filter.setAttribute("color-interpolation-filters", "sRGB");
      const blur = document.createElementNS(NS, "feGaussianBlur");
      const matrix = document.createElementNS(NS, "feColorMatrix");
      filter.append(blur, matrix);
      defs.append(filter);
      return { letter, plain: letter.querySelector(":scope > :not(.pix)"), pixel: letter.querySelector(".pix"), blur, matrix, t: 0, to: 0 };
    });
    // t is how far the letter is toward its pixel version, 0 to 1
    const paint = (item) => {
      const { t } = item;
      const amount = calm ? 0 : Math.sin(Math.PI * t); // 0 at both ends
      const eased = t * t * (3 - 2 * t);
      item.pixel.style.opacity = eased;
      item.plain.style.opacity = 1 - eased;
      if (amount < 0.001) {
        item.letter.style.filter = "";
      } else {
        item.blur.setAttribute("stdDeviation", 3 * amount);
        const k = 1 + 15 * amount; // alpha slope: 1 leaves it alone, 16 makes a hard edge around 50%
        item.matrix.setAttribute("values", `1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 ${k} ${0.5 - k / 2}`);
        item.letter.style.filter = `url(#morph${state.indexOf(item)})`;
      }
    };
    const step = (now) => {
      let moving = false;
      for (const item of state) {
        if (item.t === item.to) continue;
        const dir = Math.sign(item.to - item.t);
        item.t = Math.min(1, Math.max(0, item.t + (dir * (now - item.last)) / SWAP));
        if (dir > 0 ? item.t >= item.to : item.t <= item.to) item.t = item.to;
        item.last = now;
        paint(item);
        if (item.t !== item.to) moving = true;
      }
      if (moving) requestAnimationFrame(step);
      else running = false;
    };
    let running = false;
    const swap = (letter, on) => {
      const item = state.find((entry) => entry.letter === letter);
      const to = on ? 1 : 0;
      if (item.to === to) return;
      item.to = to;
      if (calm) { item.t = to; paint(item); return; }
      item.last = performance.now();
      if (!running) { running = true; requestAnimationFrame(step); }
    };
    // a few independent loops, each turning a random letter that no other loop holds into its pixel version for a while
    const LOOPS = 3;
    const wait = (min, max) => min + Math.random() * (max - min);
    const held = new Set();
    let slots = [];
    const loop = (n) => {
      const free = letters.filter((letter) => !held.has(letter));
      const letter = free[Math.floor(Math.random() * free.length)];
      held.add(letter);
      swap(letter, true);
      slots[n] = setTimeout(() => {
        swap(letter, false);
        setTimeout(() => held.delete(letter), SWAP);
        slots[n] = setTimeout(() => loop(n), wait(300, 800));
      }, wait(900, 1700));
    };
    const startAuto = () => {
      slots = [];
      for (let n = 0; n < LOOPS; n += 1) slots.push(setTimeout(() => loop(n), 400 + n * wait(250, 500)));
    };
    const stopAuto = () => { slots.forEach(clearTimeout); slots = []; held.clear(); letters.forEach((letter) => swap(letter, false)); };
    let visible = false;
    let pointed = false;
    const refresh = () => {
      stopAuto();
      if (visible && !pointed && !calm) startAuto();
    };
    new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (!pointed) refresh(); }).observe(logo);
    // the mouse: the letter whose slot (halfway to its neighbours) holds the pointer; the brand icon on the left has none
    const slotOf = (x) => {
      const edges = letters.map((letter) => letter.getBoundingClientRect());
      const first = edges[0].left - (edges[0].width / 2);
      if (x < first) return -1;
      return edges.findIndex((box, i) => x < (i + 1 < edges.length ? (box.right + edges[i + 1].left) / 2 : Infinity));
    };
    const follow = (event) => {
      if (event.pointerType !== "mouse") return;
      if (!pointed) stopAuto();
      pointed = true;
      const at = slotOf(event.clientX);
      letters.forEach((letter, i) => swap(letter, i === at));
    };
    logo.addEventListener("pointerenter", follow);
    logo.addEventListener("pointermove", follow);
    logo.addEventListener("pointerleave", (event) => {
      if (event.pointerType !== "mouse") return;
      pointed = false;
      letters.forEach((letter) => swap(letter, false));
      refresh();
    });
  }
});

// The photos on phones (a swipeable row, see .photos in style.css): they move on by one every few seconds while on screen,
// one pass only, and stop for good once the visitor moves the row
safely(() => {
  const photos = document.querySelector(".photos");
  if (photos && !calm) {
    const phone = matchMedia("(max-width: 720px)");
    let visible = false;
    // our own ease-in-out glide instead of the browser's quick smooth scroll, which fights the snapping and steps; the
    // snapping is off while it runs
    let glideFrame = 0;
    const stopGlide = () => { cancelAnimationFrame(glideFrame); photos.classList.remove("moving"); };
    const glide = (to, ms) => {
      stopGlide();
      photos.classList.add("moving");
      const from = photos.scrollLeft;
      const start = performance.now();
      const tick = (now) => {
        const p = Math.min(1, (now - start) / ms);
        photos.scrollLeft = from + (to - from) * (p < 0.5 ? 4 * p * p * p : 1 - ((-2 * p + 2) ** 3) / 2);
        if (p < 1) glideFrame = requestAnimationFrame(tick);
        else photos.classList.remove("moving");
      };
      glideFrame = requestAnimationFrame(tick);
    };
    const next = () => {
      if (!phone.matches || !visible) return;
      const step = photos.children[1].offsetLeft - photos.children[0].offsetLeft; // one photo and its gap
      const end = photos.scrollWidth - photos.clientWidth - 2;
      if (photos.scrollLeft >= end) { clearInterval(timer); return; } // one pass, so it never keeps moving for good
      glide((Math.round(photos.scrollLeft / step) + 1) * step, 1000);
    };
    new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }, { threshold: 0.5 }).observe(photos);
    const timer = setInterval(next, 3200);
    // a mouse can drag the row like a finger swipes it; on release it settles on the nearest photo
    let grab = null;
    photos.addEventListener("pointerdown", (event) => {
      if (event.pointerType !== "mouse" || !phone.matches) return;
      grab = { x: event.clientX, left: photos.scrollLeft };
      photos.classList.add("dragging");
      photos.setPointerCapture(event.pointerId);
    });
    photos.addEventListener("pointermove", (event) => { if (grab) photos.scrollLeft = grab.left - (event.clientX - grab.x); });
    const drop = () => {
      if (!grab) return;
      grab = null;
      photos.classList.remove("dragging");
      const step = photos.children[1].offsetLeft - photos.children[0].offsetLeft;
      glide(Math.round(photos.scrollLeft / step) * step, 600);
    };
    photos.addEventListener("pointerup", drop);
    photos.addEventListener("pointercancel", drop);
    photos.addEventListener("dragstart", (event) => event.preventDefault());
    // a sideways swipe, a mouse drag or a sideways wheel hands the row to the visitor: no more auto advance. A page scroll
    // that only starts on the row pauses the glide under the finger and leaves the rest as it was
    const handOver = () => { clearInterval(timer); stopGlide(); };
    let touch = null;
    photos.addEventListener("touchstart", (event) => {
      stopGlide();
      touch = { x: event.touches[0].clientX, y: event.touches[0].clientY };
    }, { passive: true });
    photos.addEventListener("touchmove", (event) => {
      if (!touch) return;
      const dx = Math.abs(event.touches[0].clientX - touch.x);
      const dy = Math.abs(event.touches[0].clientY - touch.y);
      if (dx > 10 && dx > dy) handOver();
      if (dx > 10 || dy > 10) touch = null; // decided by the first move
    }, { passive: true });
    photos.addEventListener("pointerdown", (event) => { if (event.pointerType === "mouse") handOver(); });
    photos.addEventListener("wheel", (event) => { if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) handOver(); }, { passive: true });
  }
});

// Footer year
safely(() => {
  for (const year of document.querySelectorAll("[data-year]")) year.textContent = new Date().getFullYear();
});
