# Incident and evidence packs

Use this when footage may go to an insurer, the police, a lawyer or a court, or when the user just wants to keep a record of an incident.

## Before building the pack

1. **Pin down the moment.** Ask for the time on the video's stamp if the user knows it. Otherwise:
   - run `events` (the G-sensor and emergency button mark the moment);
   - or grab frames from the likely clip and read the stamp.

   Show the user a snapshot or the time you found, and confirm it before you build the pack.
2. **Choose the window.** The default is 60 s before and 60 s after.
   - Insurers usually want the lead-up, so offer more `--before` for a "how did this happen" question.
   - Keep it short for a quick share.
3. **Ask for a one-line note** for the top of the report. For example: "Silver hatchback changed lanes without signalling, contact at the front right." It's optional, but it helps whoever reads the pack later.

## Run it

```bash
python3 "$DASHCAM" pack <footage folder> --at "2026-11-10 10:13:49" --before 60 --after 60 --note "..." --zip
```

Use the footage on the card or the imported library. Never use files that were already edited, muted or made private: the pack's value is that its originals are the camera's own files.

## What to tell the user

- **Where the pack and the zip are, and what's in them.** Read `report.md` and give the key facts: time, place with its map link, and speed at the moment.
- **The clips are exact cuts.** The picture wasn't re-encoded. Each cut starts at the keyframe just before the requested time, so up to a second early.
- **The originals are byte-for-byte copies** of the camera's files, with SHA-256 fingerprints. Anyone can check that nothing changed by running `shasum -a 256 -c SHA256SUMS` in the pack folder (`sha256sum -c` on Linux, or `Get-FileHash` on Windows), and every line should say OK.
- **Keep the SD card's files as they are.** Copy them off with `import` soon, and don't format the card until the claim is settled. When the card fills up, the camera overwrites its oldest normal recordings; emergency clips are protected from that, but only up to their own limit.
- **Times are the dashcam's clock.** If the clock was wrong (check against a known event, or the phone's photos from that day), say so in the note. Don't "fix" the files.
- **Speeds and locations come from the camera's GPS.** GPS is usually accurate to a few metres and about 1 km/h, but it can lag in tunnels or under bridges. The report states the camera's values; it doesn't claim more.

## What the pack is not

- **It's not a forensic image of the card, and not a legal opinion.** If the user is heading to court, mention that their lawyer or the police may want the SD card itself or a forensic copy, and that the pack helps but doesn't replace that.
- **Don't send or upload it yourself.** The user decides who gets it.
- **Don't use `privacy` on footage for an insurer or the police.** They need the audio and location. Use `privacy` only for public sharing, and if the user is sharing an incident online during an open claim, suggest they check with their insurer first.

## Audio

The clips keep the camera's audio, because it can matter: a horn, a shout, a collision sound. In-car conversation is in it too.
- If the user wants a silent version for social media, make it separately with `privacy`.
- Never mute the pack itself.
