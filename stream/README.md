# Streaming

OBS setup for streaming meetups on YouTube: brand overlays and a generated scene collection. The look follows the design by Giovanni Serretiello.

- `overlay/`: one HTML page per scene, loaded in OBS as 1920x1080 browser sources. `layouts.js` holds the video slots. The event info comes from the front matter of today's `events/<date>/README.md`, else of the next or newest event folder on GitHub's `main` (pull first). With none, the overlays show a generic Mantova Dev version.
- `site/js/background.js` draws the animated blocks (the site's engine, loaded from there, like the social icons and the event logos); `overlay/backgrounds.js` holds, for each theme, the colors and a density map for each filler page plus one shared by the video scenes. To keep an area clear, set its map digits to 0. The blocks move at random, calm behind the video scenes and faster on the fillers, and never come within 40 px of text and logos. `overlay/assets/noise.png` is the grain over them.
- `obs-scenes.py`: writes an OBS scene collection whose video sources sit on the same slots.

## Scenes

| Scene | Content |
|---|---|
| Inizio | Filler: date, "Starting soon", logos (in the `talk` theme they change color with the background) |
| Talk | Speaker screen 16:9, camera cropped 5:7, speaker card (name, role, company, bio), footer with logos, talk title and subtitle |
| Talk 4:3 | Speaker screen 4:3, side column with camera cropped 5:6, speaker name, talk title and subtitle, logos |
| Demo | Speaker screen and footer |
| Solo camera | Camera and footer: introductions, Q&A |
| Big camera | Camera cropped 4:3, side column with the speaker screen small, speaker card, talk title and subtitle, logos |
| Panel | Camera, the speakers' names in a column where the current one opens with role, company and bio (in turn, 15 s each), and footer: discussions without slides |
| Pausa | Filler: date, "Torniamo tra poco", logos |
| Fine | Filler: Mantova Dev logo, "Grazie", the claim, a card with the social icons and the QR to mantova.dev |

Mic and speaker laptop audio are global devices (`Microfono`, `Audio speaker`), so they are the same in every scene. `Audio speaker` starts muted. The mic has gentle Speex noise suppression (-10 dB) for the hiss, then +14 dB gain and a limiter at -2 dB. The gain brings the talk near YouTube's loudness (-14 LUFS): YouTube turns loud videos down but never turns quiet ones up, and with +4 dB the stream of #7 came out at -24 LUFS. These were picked by ear on past meetup recordings; RNNoise and a compressor clipped words and made a distant mic in a big room sound robotic, so avoid them.

## Setup (once per Mac)

1. Generate the collection. The first time on a Mac, run it without `--devices` and pick the devices in step 4. To regenerate later, copy the devices from the current "Mantova Dev" collection (before removing it in step 3):

   ```sh
   python3 stream/obs-scenes.py -o ~/Desktop/mantovadev-obs.json \
     --devices ~/Library/Application\ Support/obs-studio/basic/scenes/Mantova_Dev.json
   ```

   The overlay paths in the file are absolute: regenerate it if the repo moves.
2. In OBS, set Settings > Video > Base and Output to 1920x1080 before importing: OBS places the scene items relative to the current canvas.
3. In OBS: Scene Collection > Import, pick the file, then switch to the "Mantova Dev" collection. To reimport, remove the old collection first (Scene Collection > Remove).
4. Check the devices: `Schermo speaker` and `Camera` in their properties, `Microfono` and `Audio speaker` in Settings > Audio. Without `--devices` both audio sources use the default input, so unmuting `Audio speaker` doubles the mic. Set the frame rate to 30; for `Camera`, untick "Use Preset" to see it.
5. Frame the speaker: slots keep the center of the camera image. To pan, select `Camera` in a scene, open Edit Transform (Cmd+E) and crop one side (Crop Left 400 moves the view about 200 camera pixels right); crop top and bottom to zoom in.

## Before each meetup

1. Fill in the front matter of the event's README (from `events/_template.md`): the theme and, for each talk, time, title, subtitle and its speakers, each with name, role, company and bio. Only title and the speakers' names are required; list the talks in time order. `theme` is `talk` (the default), `events` or `mono` (black and white, designed for events with a partner). Keep each bio under 30 words, fewer with a long role: longer bios shrink, and past about 35 words they get cut.

   For an event with a partner, add a `partner` block with the paths of its logo files, relative to the event folder (for example in `logos/`). Each slot is optional and falls back to our logos; a logo keeps the slot's height and shrinks to fit its width.

   | Slot | Where | Height, max width (px) |
   |---|---|---|
   | `logo` | Top right of Inizio and Pausa (moves the date and event logo to the top) | 90, 360 |
   | `lockup` | In place of the Mantova Dev logo: bottom of Inizio and Pausa, top of Fine, left of the footer | 73 and 36, 1000 and 480 |
   | `talk` | In place of the event logo, right of the footer | 48, 480 |
   | `side` | In place of the event logo in the side column of Talk 4:3 and Big camera | 40, 216 |
2. After editing it, refresh the overlays: in OBS, open each `Overlay ...` source and press "Refresh cache of current page", or restart OBS.
3. Run a short unlisted test stream from the venue.

On the evening, the overlays with a talk show the last one whose `time` has come, and switch on their own. The overlays need internet to load the YAML parser and the font, and on other days to list the events on GitHub; without it, they show the generic version.

## Settings checklist

YouTube figures from its [encoder settings](https://support.google.com/youtube/answer/2853702) page: 1080p30 is 10 Mbps recommended for HEVC, 14 Mbps for H.264; keyframes every 2 s; CBR.

| Where | Setting |
|---|---|
| Output | Output Mode: Advanced |
| Output > Streaming | Encoder: Apple VT HEVC Hardware Encoder; Rate Control: CBR; Bitrate: 10000 Kbps; Keyframe Interval: 2 s |
| Output > Recording | Type: Standard; Format: Fragmented MP4; Encoder: Apple VT HEVC Hardware Encoder; Rate Control: CRF, Quality about 65 (default 60; no official recommendation) |
| Video | Base and Output 1920x1080; FPS 30. Use 25 only if the camera flickers under 50 Hz lights |
| Advanced > Network | Dynamically change bitrate to manage congestion: on |
| General > Output | Automatically record when streaming: on |
| Main window | Studio Mode on: pick the next scene in Preview, then Transition |
| Edit > Advanced Audio Properties | Check lip sync; set a Sync Offset on `Microfono` if the voice is ahead of the camera |

Bitrate 10000 needs about 15 Mbps of stable upload; lower it to 6000 to 8000 on a weak venue connection.
