---
title: dashcam-toolkit
description: Turn a dashcam's SD card into something useful. Lossless, local, and works with AI agents.
hide:
  - navigation
  - toc
---

<div class="dt-hero" markdown>

# Your dashcam footage, <span>finally useful.</span>

Whole drives instead of 3-minute pieces, the exact moment something happened, an evidence pack for your insurer, your route and speed, and clips that are safe to share. Ask your AI agent in plain words, or run it yourself.

[Get started](getting-started/install.md){ .md-button .md-button--primary }
[See the guides](guides/trips.md){ .md-button }

`curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash`

<ul class="dt-facts">
  <li><strong>Lossless</strong>: the camera's video, bit for bit</li>
  <li><strong>Local</strong>: nothing is uploaded</li>
  <li><strong>17 AI agents</strong>: Claude Code, Codex, Cursor and more</li>
  <li><strong>One file</strong>: Python + ffmpeg</li>
</ul>

</div>

## What it does

<div class="grid cards" markdown>

-   :material-sd:{ .lg .middle } **Back up the SD card**

    ---

    Copies every clip into one folder per day and checks each copy against the original by checksum. Re-run it any time: only new clips are copied.

    [:octicons-arrow-right-24: Back up an SD card](guides/import.md)

-   :material-movie-open-outline:{ .lg .middle } **Watch whole drives**

    ---

    Joins the camera's 1- or 3-minute clips into one video per drive and camera, in seconds, without re-encoding. Saves the route as GPX.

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

Or run it yourself:

```bash
python3 scripts/dashcam.py scan ~/Desktop/dash-cam
python3 scripts/dashcam.py trips ~/Desktop/dash-cam
python3 scripts/dashcam.py moment ~/Desktop/dash-cam --at "2026-11-19 16:57:05"
```

## Why it's different

**It doesn't re-encode.** Joining and cutting copy the camera's compressed video as it is, so the picture is identical, down to the bit, and a 9-minute drive is joined in about 2 seconds. The tests prove it by comparing video packet checksums.

**It reads what the maker's app reads.** Many dashcams hide a GPS track inside each file. dashcam-toolkit decodes it, so you get speed, heading and route without the maker's app, and exports it as GPX for Google Earth, Strava or any map.

**It treats footage as evidence.** Your originals are never changed unless you explicitly ask. Every copy is checksum-verified, and evidence packs include untouched originals and a `SHA256SUMS` file anyone can check.

**It stays on your computer.** No account, no upload, no cloud. It's one Python file and ffmpeg.

<p style="margin-top: 2rem"><a class="md-button md-button--primary" href="getting-started/install/">Install it</a></p>
