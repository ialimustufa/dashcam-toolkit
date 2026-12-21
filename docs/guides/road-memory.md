# Road Memory

Keep a searchable archive of your drives, make a postcard from one second of footage or turn a year of recordings into Dashcam Wrapped. Everything runs locally. The basic workflow needs Python 3.8+, FFmpeg and ffprobe.

## Start with one folder

```bash
python3 scripts/dashcam.py index ~/Dashcam
python3 scripts/dashcam.py ask --gallery --limit 60
python3 scripts/dashcam.py postcard --style palette --best 3
python3 scripts/dashcam.py sunset --atlas --tz Asia/Kolkata
python3 scripts/dashcam.py wrapped --year 2026 --tz Asia/Kolkata
```

Open the printed `index.html` in a browser. The page carries its own photos, charts and route drawing, so it also works offline. Click a point to see a photograph, filter the gallery by camera or tag, or play a slideshow. The private edition links to available footage.

The catalog lives in `~/dashcam-memory/road.sqlite3`. Use `--memory DIR` on each command to keep different libraries separate. Exports go under `DIR/dashcam-output/` or to `--out DIR`. A nonempty destination gets a numbered sibling. Back up the database when the toolkit is idle. It contains private locations and photos. This is a fresh archive format and does not load old notes folders.

## Trip memories

<div class="dt-preview dt-preview-portrait" markdown>
<video width="540" height="960" controls playsinline preload="none" poster="../../demo/lonavala/dashboard.jpg" src="../../demo/lonavala/dashboard.mp4" aria-label="Dashboard film of the forest bends and open hills near Lonavala">
  <a href="../../demo/lonavala/dashboard.mp4">Watch the Lonavala dashboard clip (MP4)</a>
</video>
<div markdown>

Ask the skill to “make a trip memory” for an outing. It reviews the scenery and creates a private page with a photo slideshow, a widescreen film and a vertical dashboard film. The recording index stays separate so repeated stops stay out of the album.

**Lonavala and Pawna Lake** · Watch the speed drop as the car enters the forest bends. The dot on the route follows the car as the road opens out into the hills.

</div>
</div>

```bash
python3 scripts/dashcam.py trip-memory --from 2026-11-19 --to 2026-11-19 --title "The lake road"
```

The standalone command selects up to 72 distinct views by default. It spreads selections across drives and ten-minute stretches before filling remaining spaces by score. Change the limit with `--best N`. Short trips can have fewer photos. For editorial control, supply reviewed frame IDs with [`--picks`](../reference/cli.md#trip-memory). Both cuts aim for 45 seconds and run shorter on sparse trips. They use silent original footage. The dashboard pairs matching rear video with the front camera and derives the speed, G-force estimate, chart and route from GPS. No map service is needed.

Keep the output folder together. Open `index.html` to switch films, browse or save photos, and search the recording index. Keep the card or library connected through rendering. A trip memory preserves selected moments and does not back up the original videos.

## Keep up with new footage

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam --remember
python3 scripts/dashcam.py index --status
python3 scripts/dashcam.py index --resume
python3 scripts/dashcam.py index --verify
```

The optional import step indexes the destination after copying succeeds. A dry run leaves the archive alone. You can also give `postcard`, `sunset` or `wrapped` a folder directly. The tool indexes the folder and restricts that export to its clips.

| Index mode | What it keeps |
|---|---|
| `--lite` | Clip metadata and available GPS. Enough for a statistical recap. |
| Default | Adds a cropped 480-pixel-wide preview, palette and image measurements every 30 seconds per camera. |
| `--deep` | Samples every 5 seconds at 960 pixels wide. |
| `--every 10` | Sets a custom interval in seconds. Smaller intervals take more time and space. |

Each completed clip is committed separately. After an interruption, `index --resume` scans registered sources again and skips completed work. `--verify` checks SQLite integrity and reports missing or changed sources. `--rebuild` refreshes derived data and retains notes and collections. `--cache-mb 500` trims replaceable previews, protecting collected and offline photos. The limit applies to previews alone.

## Find a moment and keep it

```bash
python3 scripts/dashcam.py ask "night without rain" --camera front
python3 scripts/dashcam.py ask "over 60 km/h" --month 2026-11
python3 scripts/dashcam.py ask --near 19.04,72.82 --radius 2 --gallery
python3 scripts/dashcam.py ask --like favourite.jpg --limit 8
python3 scripts/dashcam.py ask --on-this-day
python3 scripts/dashcam.py ask --firsts --gallery
```

Search checks words across notes, tags, camera, date, time of day, collections and any indexed text. It recognises a few synonyms, speed comparisons and exclusions. `--firsts` finds the earliest sampled visit to each approximate GPS cell. `--like` compares colour and composition. Search results describe sampled frames. A missing match says little about what happened between them.

Copy the ID printed next to a result into `FRAME_ID` below.

```bash
python3 scripts/dashcam.py ask --id FRAME_ID --note "Red bus at the toll plaza" --favorite --capsule
python3 scripts/dashcam.py ask --id FRAME_ID --add-to "Coastal drives"
python3 scripts/dashcam.py ask --id FRAME_ID --clip
python3 scripts/dashcam.py ask "red bus" --save Buses
python3 scripts/dashcam.py ask --saved Buses --gallery
python3 scripts/dashcam.py postcard --collection "Coastal drives" --best 5
```

A **capsule** keeps a full-resolution JPEG with the bottom strip cropped. A preview can still produce a smaller source image offline. If both are missing, only the searchable record remains. A muted clip uses up to six seconds on either side of the match and requires the video. Saved searches store the words, and indexing reports their match counts.

## Optional local AI

The [3.1 installer](../getting-started/install.md#optional-clip-add-on) offers CLIP once per interactive install if it is missing. Press Enter to continue with the standard album and films. You can add CLIP later.

The [OpenAI CLIP ViT-B/16 model](https://huggingface.co/openai/clip-vit-base-patch16/tree/main) compares photos with descriptions. It can favour a lake, a wooded bend, a cable-stayed span, an arch or a lit bridge. A dark underpass, a queue or a garage sign counts against a photo. The selection also considers speed, obstructions and similarity between cameras. Review the results before naming a specific place.

| What to allow for | Estimate |
| --- | --- |
| One-time download | About 603 MB of model files plus Python and packages |
| Installation space on a Mac | Allow 3 GB free. The tested Apple Silicon installation occupies about 1.1 GB, excluding shared package caches and Python itself. |
| Archive growth | 2 KiB per image vector. Eight hours with two cameras at ten-second intervals adds about 11.25 MiB of vectors. Previews, extra samples, database overhead and films use additional space. |

Preview the setup first. Only the second command downloads files. It requires `uv` and `curl`, installs an isolated Python 3.13 environment, checks packages and model files against pinned hashes and converts the weights locally to safetensors. The files live in `~/.local/share/dashcam-toolkit/ai`.

```bash
python3 scripts/dashcam.py setup-ai
python3 scripts/dashcam.py setup-ai --install
```

The add-on enables automatic ranking in Trip Memory. It scores both exterior cameras, checks up to four nearby frames around each of up to twelve promising moments when originals are online, and puts the strongest pick first. The films keep chronological order. Reviewed `--picks` and `--collection` take precedence. The searchable index keeps the full selection window. Original footage, previews and derived features stay local.

Each landscape gets three descriptions and the same scoring rules. A straight desert highway can rank alongside a snowy pass, a coastal bend or a road through farmland. Related views such as dunes and mesas count as one scene type when choosing a varied album. The model also checks for obscured windscreens, service stops and traffic. Scene labels describe visual similarities and can be wrong, especially where two landscapes meet.

```bash
python3 scripts/dashcam.py trip-memory ~/Dashcam --every 10
python3 scripts/dashcam.py index ~/Dashcam --ai --every 10
python3 scripts/dashcam.py ask "an illuminated bridge at night" --ai --gallery
python3 scripts/dashcam.py ask --like ~/Pictures/lake.jpg --ai --limit 5
```

Search uses existing vectors from an AI trip or an AI index. Use the same `--memory` folder for both. A trip with reviewed picks skips automatic analysis, so index separately for semantic search if needed. Resume an AI index with `index --resume --ai`.

Automatic mode prefers Apple Silicon acceleration and retries on the CPU if the GPU fails. Use `--device cpu` or `--device mps` to request a specific processor. Try `--batch-size 4` for less memory use. The default is 16, with a range of 1–64. The trip's `memory.json` records the device, newly encoded images and reused vectors. Use `trip-memory --no-ai` to skip AI once. Switch automatic ranking off or on with `setup-ai --disable` and `setup-ai --enable`. Both keep the installation and local index.

### Custom models and text recognition

For visible signs, install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) locally and use `index ~/Dashcam --ocr`. The toolkit uses sparse text mode (`--psm 11`) to find words scattered across a frame. If recognition fails, the error includes up to the last 300 characters of Tesseract’s diagnostic message.

To refresh text cached with version 3.1.0, reconnect the original footage and run `index ~/Dashcam --ocr --rebuild` with your usual archive and sampling options. Replace `~/Dashcam` with the folder you want to reprocess.

For semantic ranking, install PyTorch, Pillow and Transformers in the Python environment used by the CLI and supply a complete local [CLIP model and processor](https://huggingface.co/docs/transformers/model_doc/clip) with safetensors weights.

```bash
python3 scripts/dashcam.py index ~/Dashcam --deep --model ~/models/clip
python3 scripts/dashcam.py ask "a suspension bridge in the rain" --model ~/models/clip --limit 8 --gallery
```

Use the same model directory for both steps. Supply the original recognition options when resuming. Custom model loading, indexing and search never download weights. Without recognition, add notes for objects and landmarks you see. Check the actual frame before making a claim.

## Choosing a camera

Automatic highlights open and close on the front camera when both cameras are available. Sets of up to three highlights use the front view. A four to seven shot selection can include one rear view and a longer set can include two. Use `--camera front` or `--camera rear` on `wrapped`, `sunset` or `postcard` to choose a single camera. Wrapped still calculates the driving statistics from all available coverage. A time-lapse keeps the front view for each drive when available. Search retains both views, and `diptych` deliberately pairs them.

## Postcards

<figure>
  <video width="900" height="600" controls playsinline preload="none" poster="../../demo/lonavala/postcard.jpg" src="../../demo/lonavala/postcard.mp4" aria-label="The road to Pawna Lake in a moving postcard with a five-colour palette">
    <a href="../../demo/lonavala/postcard.mp4">Watch the Pawna Lake postcard (MP4)</a>
  </video>
  <figcaption>The road to Pawna Lake. The footage plays forward and back while the colour swatches stay still.</figcaption>
</figure>

```bash
python3 scripts/dashcam.py postcard --at "2026-11-23 00:58:15" --title "Mumbai after midnight" --style palette --living
python3 scripts/dashcam.py postcard --style diptych --one-per-drive
python3 scripts/dashcam.py postcard --style then-now --format phone
python3 scripts/dashcam.py postcard --monthly --preview
```

Pick a specific moment, use `--id` or let the toolkit favour saved photos and varied compositions. `diptych` needs front and rear samples within two seconds. `triptych` uses three photos. `then-now` pairs the same camera near the same GPS location on different dates. `explorer` draws the route when available. `--living` plays footage forward and back inside a single-photo layout with a border. `--original` adds the uncropped frame.

## Chase the light

<figure>
  <video width="1280" height="720" controls playsinline preload="none" poster="../../demo/lonavala/highlights.jpg" src="../../demo/lonavala/highlights.mp4" aria-label="Lonavala forest roads, Pawna Lake and sunset on the return drive">
    <a href="../../demo/lonavala/highlights.mp4">Watch the Lonavala highlights (MP4)</a>
  </video>
  <figcaption>From the forest roads of Lonavala to Pawna Lake. On the drive back, the sky still glows with the sun 2.6° below the horizon.</figcaption>
</figure>

```bash
python3 scripts/dashcam.py sunset --tz Asia/Kolkata --calendar --best 10
python3 scripts/dashcam.py sunset --sunrise --tz Asia/Kolkata --location 19.04,72.82 --film
python3 scripts/dashcam.py sunset --golden-hour --camera front --timelapse --vertical
```

Choose the **camera clock's time zone**. The default is the computer's local zone. Named zones use Python 3.9+ with a time zone database. For a fixed offset use `--tz +05:30` or `--tz=-05:00`.

The atlas ranks likely light windows using solar elevation, camera direction while moving, image quality and sky colour. Mountains, buildings and cloud cover can hide the sun. A manual location fills in missing GPS. With neither, matches are labelled visual estimates based on colour and time of day. `--atlas` includes every candidate. `--calendar` picks one per day and adds a private CSV. A time-lapse follows sampled frames in order.

## Dashcam Wrapped

<figure>
  <video width="1280" height="720" controls playsinline preload="none" poster="../../demo/lonavala/wrapped.jpg" src="../../demo/lonavala/wrapped.mp4" aria-label="Animated preview of the Lonavala Wrapped poster and story cards">
    <a href="../../demo/lonavala/wrapped.mp4">Watch the Lonavala Wrapped preview (MP4)</a>
  </video>
  <figcaption>Wrapped counted 259.3 km on the round trip from Mumbai to Pawna Lake using the full GPS log. The surviving clips covered 180.7 km.</figcaption>
</figure>

```bash
python3 scripts/dashcam.py wrapped --year 2026 --tz Asia/Kolkata --stories --reel --photos
python3 scripts/dashcam.py wrapped --from 2026-11-01 --to 2026-11-15 --film --share
```

Each recap includes an interactive page, `poster.png`, `wrapped.json` and `drives.csv`. Explore a calendar, route drawing, speed and daylight breakdowns, favourite moments, colour palette and a driving personality with the reason it was chosen. Add vertical story cards, a portrait reel, a landscape film or individual photographs. Videos are silent.

### How far did you drive?

A camera can overwrite the morning video while keeping the GPS log. On recorded days, Wrapped and Trip Memory both use verified 70mai logs for distance, including those earlier kilometres. The toolkit keeps verified fixes locally so they remain available after you remove the card. Clip GPS fills gaps within the log and covers time outside it. Overlapping intervals count once. To limit the recap to one outing, specify both timestamps. Using `--drive` keeps the estimate within the selected drive windows.

`index`, `wrapped` and `import --remember` look for `GPSData*.txt` on the card and cache matching fixes in your private archive. If you saved the log separately, attach it once.

```bash
python3 scripts/dashcam.py index --gps-log /path/to/GPSData000001.txt
python3 scripts/dashcam.py wrapped --from "2026-11-19 08:00" --to "2026-11-19 22:30"
```

Check `distance_source` in `wrapped.json` to see which GPS sources contributed to `km`. The card and clip totals can cover the same road. The per-drive CSV reports clip distance only.

Recorded time merges overlapping cameras and excludes gaps and parking clips. GPS coverage measures how much recorded time has usable clip GPS. Missing measurements stay unavailable. Sunset counts represent days recorded near sunset, even if the camera faced away from the sun.

## Before sharing

Use `--share` to omit source links, notes, OCR text, exact coordinates and route shapes. Wrapped still includes calendar dates and aggregate statistics. Use a neutral title and caption. `--hide-ends 3` filters photos within three minutes of either end of each drive. With `--share --hide-zone 19.04,72.82,1`, photos within one kilometre and photos without GPS are excluded. Repeat for multiple zones. Zone filtering is limited to stills and sampled time-lapses.

Review the entire export. Cropping the lower 12% can hide a typical stamp. Faces, plates, other stamps, signs and recognisable locations can remain. Nearby video frames can show more than a selected photograph. Keep the private edition and database local.
