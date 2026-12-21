---
title: dashcam-toolkit
description: Turn a dashcam's SD card into something useful. Lossless, local, and works with AI agents.
hide:
  - navigation
  - toc
---

<div class="dt-hero" markdown>

# Your dashcam footage, <span>finally useful.</span>

Join the clips on your card into whole drives. Find an incident by time or by sight. Turn a road trip into a scenic album, a searchable index and two films. Work locally from the terminal or ask your agent in plain language.

[Get started](getting-started/install.md){ .md-button .md-button--primary }
[Command examples](reference/examples.md){ .md-button }

`curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash`

<ul class="dt-facts">
  <li><strong>Lossless joins</strong></li>
  <li><strong>Local processing</strong></li>
  <li><strong>17 supported agents</strong></li>
  <li><strong>Optional CLIP</strong></li>
</ul>

</div>

<div class="dt-preview" id="demo" markdown>
<video width="1280" height="720" controls playsinline preload="none" poster="demo/mumbai-lonavala.jpg" src="demo/mumbai-lonavala.mp4" aria-label="One-minute Dashcam Toolkit demo from Mumbai to Lonavala">
  <a href="demo/mumbai-lonavala.mp4">Watch the Mumbai and Lonavala demo (MP4)</a>
</video>
<div markdown>

## Mumbai to Lonavala in 60 seconds

Find a tunnel exit in Mumbai, replay a night drive with GPS and follow the forest road to Pawna Lake. The film pairs real dashcam footage with animated walkthroughs and music.

Explore the Lonavala clips in the Road Memory guide. Try the [dashboard film](guides/road-memory.md#trip-memories), [living postcard](guides/road-memory.md#postcards), [sunset highlights](guides/road-memory.md#chase-the-light) or [Dashcam Wrapped recap](guides/road-memory.md#dashcam-wrapped).

</div>
</div>

## Make a trip memory

> Make a memory of the lake drive. Include the ghat roads and the bridges. Leave the original footage on the card.

[Trip Memory](guides/road-memory.md#trip-memories) combines a scenic slideshow, a widescreen film and a vertical dashboard film on a private page. Keep the recordings connected until both films finish. Use the separate index to find moments that didn’t make the album.

**[Latest release · 3.1.1](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.1.1)** fixes [CLIP setup](getting-started/install.md#choose-during-installation) when every agent folder is skipped. It also restores [sparse text recognition](guides/road-memory.md#custom-models-and-text-recognition) for road signs and reports Tesseract’s error details.

**[New in 3.1.0](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.1.0)** · The album can include up to 72 distinct photos by default. The installer offers [optional CLIP scene recognition](getting-started/install.md#optional-clip-add-on) for scenic ranking and visual search. It uses about **1.1 GB** on Apple Silicon including the model and packages. Allow **3 GB free** during setup. Press Enter to skip it.

Version 3.1.0 also improves [video reuse after reconnecting a card](guides/trips.md) and reports incomplete films in the terminal and in [background jobs](guides/jobs.md). See [all releases](https://github.com/ialimustufa/dashcam-toolkit/releases) and the [roadmap](roadmap.md).

## Explore the toolkit

<div class="grid cards" markdown>

-   :material-image-search-outline:{ .lg .middle } **Find it by looking**

    ---

    "When did the white bus cut me off?" Your agent looks through contact sheets of the footage, labelled with time and speed, zooms in to the second and cuts the clip.

    [:octicons-arrow-right-24: Find a moment by looking](guides/find-by-looking.md)

-   :material-car-brake-alert:{ .lg .middle } **Near misses**

    ---

    Hard braking, sharp turns and swerves, found in the GPS track and ranked, with the ones your G-sensor didn't save marked. Cut them into a reel.

    [:octicons-arrow-right-24: Near misses](guides/near-misses.md)

-   :material-map-clock-outline:{ .lg .middle } **Replay on a map**

    ---

    A page per drive: the video from both cameras, a dot moving along your route, a speedometer and a G-force meter, in sync. Click the map or the chart to jump there. [See a real one](demo/coastal-road/index.html).

    [:octicons-arrow-right-24: Replay a drive](guides/replay.md)

-   :material-filmstrip:{ .lg .middle } **A film of the trip**

    ---

    A two-minute film of a drive or a whole road trip: a timelapse, the best moments at normal speed, music if you like, and the route drawn at the end.

    [:octicons-arrow-right-24: Make a road-trip film](guides/film.md)

-   :material-cellphone:{ .lg .middle } **A vertical video for social media**

    ---

    A video of a drive for Reels, Shorts or TikTok, laid out like the replay: the G-force meter and speedometer on the video, a speed chart and a map that follows the car.

    [:octicons-arrow-right-24: Make a vertical video](guides/social.md)

-   :material-creation:{ .lg .middle } **Light trails**

    ---

    Night traffic as a long-exposure photo, and a short video of the trails building up, in vertical and horizontal. It finds the best stops and stretches of road by itself.

    [:octicons-arrow-right-24: Make light trails](guides/light-trails.md)

-   :material-brain:{ .lg .middle } **Road Memory 2.0**

    ---

    Search your drives by time, place and notes. Save a living postcard, find sunset photos or turn a year of footage into Dashcam Wrapped.

    [:octicons-arrow-right-24: Explore Road Memory](guides/road-memory.md)

-   :material-progress-clock:{ .lg .middle } **Background jobs**

    ---

    Queue a film or a recap, follow its progress, and resume interrupted work from completed steps.

    [:octicons-arrow-right-24: Manage exports](guides/jobs.md)

</div>

## What it does

<div class="grid cards" markdown>

-   :material-sd:{ .lg .middle } **Back up the SD card**

    ---

    Copies every clip into one folder per day and checks each copy against the original by checksum. Re-run it any time: only new clips are copied.

    [:octicons-arrow-right-24: Back up an SD card](guides/import.md)

-   :material-movie-open-outline:{ .lg .middle } **Watch whole drives**

    ---

    Joins the camera's 1- or 3-minute clips into one video per drive and camera, in seconds, without re-encoding, with your speed and position as subtitles.

    [:octicons-arrow-right-24: Watch whole drives](guides/trips.md)

-   :material-target:{ .lg .middle } **Find the moment**

    ---

    "The car that cut me off at 5:40": a cut from every camera around that time, across clip boundaries, with a still frame and your speed and location.

    [:octicons-arrow-right-24: Find a moment](guides/moment.md)

-   :material-alert-octagon-outline:{ .lg .middle } **Emergency clips**

    ---

    Lists what the G-sensor and the emergency button saved, with time, speed and place, and collects them into one folder per event.

    [:octicons-arrow-right-24: Emergency clips](guides/events.md)

-   :material-shield-check-outline:{ .lg .middle } **Evidence pack**

    ---

    For an insurer, the police or a lawyer: clips, a snapshot, untouched originals, the GPS route, a written report and checksums anyone can verify.

    [:octicons-arrow-right-24: Evidence pack](guides/evidence-pack.md)

-   :material-map-marker-path:{ .lg .middle } **Drive log and GPS**

    ---

    Reads the camera's hidden GPS track: distance, top and average speed, start and end points for every drive, as a table and a CSV.

    [:octicons-arrow-right-24: Drive log and GPS](guides/drive-log.md)

-   :material-incognito:{ .lg .middle } **Share privately**

    ---

    Removes the in-car audio, the hidden GPS track and metadata in seconds, and can blur the speed and location stamp before you post.

    [:octicons-arrow-right-24: Share privately](guides/privacy.md)

-   :material-heart-pulse:{ .lg .middle } **Card health**

    ---

    Gaps in the recording, damaged clips and a wrong clock, found before you need the footage, plus how many hours your card holds.

    [:octicons-arrow-right-24: Check a card's health](guides/health.md)

-   :material-robot-outline:{ .lg .middle } **Built for AI agents**

    ---

    An Agent Skill: your agent scans the footage first, picks the right command, never touches the originals without asking, and reports back.

    [:octicons-arrow-right-24: Using it with an agent](getting-started/agents.md)

</div>

## From clips to answers

A dashcam records in short pieces so it can loop over old footage. dashcam-toolkit puts them back together and finds what you need.

<div class="dt-strip" role="img" aria-label="Three 3-minute front-camera clips from 16:54 to 17:03 and an emergency clip at 16:58. trips joins the clips into one video; moment cuts 16:56:35 to 16:57:35 across the boundary between the first two clips.">
  <div class="row"><span class="label">Normal clips</span><div class="track"><span class="seg" style="left:0;width:32.8%">16:54 front</span><span class="seg" style="left:33.4%;width:32.8%">16:57 front</span><span class="seg" style="left:66.8%;width:33.2%">17:00 front</span></div></div>
  <div class="row"><span class="label">Emergency</span><div class="track"><span class="seg event" style="left:46%;width:7%">EV</span></div></div>
  <div class="row"><span class="label"><code>trips</code></span><div class="track"><span class="seg out" style="left:0;width:100%">2026-11-19_16-54_to_17-03_front.mp4 + .gpx</span></div></div>
  <div class="row"><span class="label"><code>moment</code></span><div class="track"><span class="seg out" style="left:28.5%;width:11.5%">16:57:05 ±30 s</span></div></div>
</div>

Ask your agent:

> I copied my dashcam card to ~/Desktop/dash-cam. Join each drive into one video, and tell me how fast I was going when the emergency clip was saved.

For terminal workflows, start with the [command examples](reference/examples.md) or look up a flag in the [full reference](reference/cli.md).

## What happens to your recordings

**Video quality.** Joining and cutting copy the compressed video directly. Creative films and blurred stamps require new video frames. [How it works](reference/how-it-works.md)

**Originals.** Standard imports copy and verify recordings. Moving or replacing originals requires an explicit option. [Evidence packs](guides/evidence-pack.md) include original files and checksums.

**Privacy.** The toolkit processes footage locally. Downloads, online replay maps and any agent you use have separate network requirements. [Privacy and setup FAQ](faq.md#does-it-upload-my-footage-anywhere)

[Install the toolkit](getting-started/install.md){ .md-button .md-button--primary }
