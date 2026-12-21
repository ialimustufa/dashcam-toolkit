# Using it with an AI agent

dashcam-toolkit is an [Agent Skill](https://agentskills.io): a folder with instructions (`SKILL.md`) and the tool itself. Once it's [installed](install.md), your agent uses it on its own whenever you talk about dashcam footage, SD cards, an incident on the road, or car videos.

You can also call it by name: `/dashcam-toolkit` in Claude Code, or `$dashcam-toolkit` in Codex.

## Things you can ask

| You say | The agent runs |
|---|---|
| *"Back up my dashcam card to ~/Dashcam"* | `import /Volumes/SDCARD ~/Dashcam` |
| *"Make a memory of our lake drive with both films"* | `trip-memory` with reviewed photos and the selected dates |
| *"Show me what the optional scenic ranking would download"* | `setup-ai` previews the add-on without installing it |
| *"Join yesterday's drives into single videos"* | `trips ~/Dashcam/2026-11-19` |
| *"Get the clip from 4:57 pm, 30 seconds either side"* | `moment ... --at "16:57"` |
| *"Find when the white bus cut me off"* | `sheet ~/Dashcam/2026-11-19`, looks at the sheets, zooms in with `--every 1`, then `moment` |
| *"Any close calls on today's drive?"* | `nearmiss ~/Dashcam/2026-11-19` (`--reel` for a video of them) |
| *"Show me the drive on a map"* | `replay ~/Dashcam/2026-11-19` |
| *"What did the G-sensor catch this week?"* | `events ~/Dashcam` |
| *"Someone hit me at 10:13. Make a pack for my insurer."* | `pack ... --at "10:13" --note "..." --zip` |
| *"How far did I drive, and what was my top speed?"* | `log ~/Dashcam` |
| *"Remove the audio before I post this"* | `privacy clip.mp4` |
| *"Blur the speed and location on the video"* | `privacy clip.mp4 --blur-stamp` |
| *"Make a 2-minute film of the road trip"* | `sheet` to find the best bits, then `film ~/Dashcam --title "..." --keep "..."` |
| *"Is my dashcam card OK?"* | `health /Volumes/SDCARD` |
| *"Put the front and rear side by side"* | Not built in yet: the agent uses ffmpeg directly, guided by the skill |

## What the agent does

1. **Checks the setup** with `doctor`. If ffmpeg is missing, it tells you the install command and asks before installing anything.
2. **Scans first**, so it knows what you have: cameras, drives, GPS, emergency clips. It won't promise a speed if the footage has no GPS.
3. **Runs the right command** and checks the result.
4. **Reports back**: what it made, where, how big, and anything worth knowing (a gap in the recording, no GPS on the rear camera). For moments, it tells you your speed and location.

## What it won't do without asking

- **Overwrite your files.** `privacy --replace` and `import --move` change or remove the camera's files, so the agent only uses them when you've clearly asked.
- **Install software.** It gives you the command and waits.
- **Upload anything.** Everything stays on your computer.
- **Guess the time of an incident.** If you don't know it, the agent checks the emergency clips and near misses, and looks through contact sheets of the footage, then confirms the moment with you before building an evidence pack.

## Tips

- **Give the folder.** "My footage is in ~/Desktop/dash-cam" saves a search.
- **Read the time off the picture.** The stamp at the bottom of the video is what the toolkit uses.
- **Say what it's for.** "For my insurer" gets an evidence pack with untouched originals; "for Instagram" gets a private copy without audio.
