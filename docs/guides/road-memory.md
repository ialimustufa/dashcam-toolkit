# Road memory

Road memory keeps notes on what each drive passed, so you can search every drive you've ever made: *"when did I pass a yellow truck?"*, *"the night we went over the Sea Link"*, *"every toll plaza"*. Your AI agent writes the notes by looking at the footage; the tool keeps them, with the time, speed and place of each.

It matters because an SD card records over its oldest footage after a few hours of driving. The notes, the GPS track and the contact sheets stay in road memory after the footage is gone.

!!! tip "Ask your agent"
    *"Remember last night's drives"*, then later *"When did I pass a sleeper bus?"*

## 1. Save the drives

```bash
python3 scripts/dashcam.py remember /Volumes/70MAI
```

For each drive, it makes a folder in `~/dashcam-memory/` (`--memory DIR` for elsewhere), named by the drive's date and time:

| File | |
|---|---|
| `sheets/` | [Contact sheets](find-by-looking.md) of the front camera, a frame every 10 seconds (`--every`), each labelled with the time and speed. A 30-minute drive is about 12 sheets. |
| `track.csv` | The GPS track: time, position and speed, once a second. |
| `notes.md` | The notes. |

Drives already in memory are skipped and notes are never overwritten, so run it every time you copy a card.

## 2. Write the notes

The agent looks at each sheet and writes a line for each thing worth remembering, starting with the time under the frame:

```markdown
- 00:57:20 Coastal Road tunnel entrance, green arrow lane signs
- 01:05:20 white Maruti Ertiga changing lanes on the Sea Link
- 01:07:20 Sea Link toll plaza
- 01:17:00 big white sleeper bus on the left
```

Vehicles, the road (tunnels, bridges, tolls, jams, roadworks), landmarks, place names on signs, the weather, people, animals and anything that happened. You can write and edit notes yourself too; it's a plain text file.

## 3. Search

```bash
python3 scripts/dashcam.py recall sleeper bus
```

```text
1 note(s) match "sleeper bus" (62 notes from 1 drive(s) in /Users/you/dashcam-memory)

2026-11-23 01:17:00    55 km/h  big white sleeper bus on the left
    https://maps.google.com/?q=...   sheet: /Users/you/dashcam-memory/2026-11-23_00-53/sheets/...
```

A note matches when it has all the words, in any case. `recall` with no words lists every note, and `--json` gives them as data. If the footage is still on the card or in your library, cut the moment out with [moment](moment.md).

## Privacy

Road memory stays on your computer. The notes say where you were and when, like the footage itself, so treat the folder the same way. The agent is told not to copy number plates or write down where you live.
