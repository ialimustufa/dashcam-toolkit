# Install

dashcam-toolkit needs two things on your computer: **Python 3.8 or newer** and **ffmpeg**. Then you either install it as a skill for your AI agents, or just download it and run it yourself.

## 1. Install ffmpeg

ffmpeg does the actual video work. It comes with `ffprobe`, which the toolkit also uses.

=== "macOS"

    ```bash
    brew install ffmpeg
    ```

    This needs [Homebrew](https://brew.sh). Python 3 is already on your Mac.

=== "Ubuntu / Debian"

    ```bash
    sudo apt install ffmpeg
    ```

=== "Fedora"

    ```bash
    sudo dnf install ffmpeg
    ```

    ffmpeg comes from [RPM Fusion](https://rpmfusion.org) on Fedora.

=== "Windows"

    ```powershell
    winget install Gyan.FFmpeg
    winget install Python.Python.3.13
    ```

    Open a new terminal afterwards so both are on your `PATH`.

Check it worked:

```bash
ffmpeg -version
python3 --version
```

## 2. Install the skill

The one-line installer finds the AI agents on your computer and copies the skill into each one's skills folder. It needs only `curl` and `bash`, and you can run it again any time to update.

```bash
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash
```

Then start a **new** session in your agent so it picks up the skill.

??? info "Options"

    Put options after `bash -s --`:

    ```bash
    # Only for one agent
    curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --agent codex

    # See which agents were found and where the skill would go
    curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --list

    # Remove the skill
    curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --uninstall
    ```

    | Option | What it does |
    |---|---|
    | `--agent NAME` | Install only for this agent. Repeat it for several. |
    | `--all` | Install for every supported agent, even ones not found. |
    | `--list` | Show supported agents, which were found, and where the skill goes. |
    | `--uninstall` | Remove the skill. |
    | `--from DIR` | Install from a local copy instead of downloading. |
    | `--dry-run` | Show what would happen without changing anything. |

    The installer never overwrites a git clone, a symlink, or a different skill with the same name.

??? abstract "Supported agents and where the skill goes"

    | Agent | `--agent` name | Skill folder |
    |---|---|---|
    | Claude Code | `claude-code` | `~/.claude/skills/` |
    | OpenAI Codex | `codex` | `~/.agents/skills/` |
    | Cursor | `cursor` | `~/.cursor/skills/` |
    | GitHub Copilot | `github-copilot` | `~/.copilot/skills/` |
    | Gemini CLI | `gemini-cli` | `~/.gemini/skills/` |
    | OpenCode | `opencode` | `~/.config/opencode/skills/` |
    | Windsurf | `windsurf` | `~/.codeium/windsurf/skills/` |
    | Goose | `goose` | `~/.config/goose/skills/` |
    | Amp | `amp` | `~/.config/agents/skills/` |
    | Roo Code | `roo` | `~/.roo/skills/` |
    | Kiro | `kiro-cli` | `~/.kiro/skills/` |
    | Continue | `continue` | `~/.continue/skills/` |
    | Qwen Code | `qwen-code` | `~/.qwen/skills/` |
    | Kilo Code | `kilo` | `~/.kilo/skills/` |
    | Augment | `augment` | `~/.augment/skills/` |
    | Trae | `trae` | `~/.trae/skills/` |
    | Cline | `cline` | `~/.agents/skills/` |

    If none of these is found, the skill goes to the shared `~/.agents/skills/` folder.

### Other ways to install

- **With the [`skills` CLI](https://github.com/vercel-labs/skills)**, which also works on Windows:

    ```bash
    npx skills add ialimustufa/dashcam-toolkit -g
    ```

- **With git**, cloning into an agent's skills folder. Update it later with `git pull`.

    ```bash
    git clone https://github.com/ialimustufa/dashcam-toolkit ~/.claude/skills/dashcam-toolkit
    ```

## Or use it without an agent

Keep `scripts/dashcam.py` and the `scripts/dashcam_core/` package together. Download the repository (or clone it) and run it with Python:

```bash
git clone https://github.com/ialimustufa/dashcam-toolkit
cd dashcam-toolkit
python3 scripts/dashcam.py doctor
```

On Windows, use `py` instead of `python3`.

Next: [First steps](first-steps.md).
