# Install

Install **Python 3.8 or newer**, **FFmpeg** and **ffprobe**. Then choose the [agent installer](#2-install-the-skill) or [standalone CLI](#or-use-it-without-an-agent). Both can make a full trip memory without downloading an AI model.

## 1. Install Python and FFmpeg

FFmpeg includes `ffprobe`, which the toolkit uses to inspect recordings.

=== "macOS"

    ```bash
    brew install python ffmpeg
    ```

    This needs [Homebrew](https://brew.sh).

=== "Ubuntu / Debian"

    ```bash
    sudo apt install python3 ffmpeg
    ```

=== "Fedora"

    ```bash
    sudo dnf install python3 ffmpeg
    ```

    ffmpeg comes from [RPM Fusion](https://rpmfusion.org) on Fedora.

=== "Windows"

    ```powershell
    winget install Gyan.FFmpeg
    winget install Python.Python.3.13
    ```

    Open a new terminal afterwards so both are on your `PATH`.

Check all three tools. On Windows use `py` in place of `python3`.

```bash
ffmpeg -version
ffprobe -version
python3 --version
```

## 2. Install the skill

The one-line installer finds the AI agents on your computer and copies the skill into each one's skills folder. Run it in Bash with `curl` installed. On Windows use Git Bash or see [other installation methods](#other-ways-to-install). Run it again to update.

```bash
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash
```

Starting with **3.1.0**, the installer offers [optional CLIP scene recognition](#optional-clip-add-on) once for all detected agents. Press **Enter** to skip it or type **yes** to install it. Start a **new** agent session when installation finishes.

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
    | `--with-ai` | Install and enable CLIP without asking. |
    | `--no-ai` | Skip the offer. Preserve any existing CLIP installation and setting. |
    | `--uninstall` | Remove the skill. Shared CLIP files and your archive remain. |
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

## Optional CLIP add-on

[OpenAI CLIP ViT-B/16](../guides/road-memory.md#optional-local-ai) ranks scenic photos across a drive and lets you search by description or example image. It processes images locally in batches, using Apple Silicon acceleration when available or the CPU. A standard install still includes the album, both films and the searchable recording index.

| Storage | Estimate on Apple Silicon |
| --- | --- |
| Installed add-on | **About 1.1 GB total** for 603 MB of model files and the add-on packages |
| Free space during setup | **At least 3 GB** for downloads and conversion |
| Additional space | Python itself, shared package caches, your archive and exports |

Other platforms may need considerably more space. Setup needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and `curl`. It downloads a separate Python 3.13 environment as needed, verifies pinned package and model hashes and stores the add-on in `~/.local/share/dashcam-toolkit/ai`. If setup fails, the installer reports an error and the standard toolkit remains installed.

### Choose during installation

In a terminal the Bash installer shows the space estimate before asking for your choice.

```text
Install CLIP and enable automatic trip ranking? [y/N]
```

Only `y` or `yes` accepts. If CLIP is already installed, updates keep its current setting. CI and sessions without a terminal skip the offer. Cloning the repository or installing with `npx` also skips it.

To make an explicit choice in scripts, use **one** of these installer options.

```bash
# Standard installation or update, preserving existing CLIP settings
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --no-ai

# Install and enable the shared add-on
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --with-ai
```

If every agent folder is skipped, for example because you use a Git checkout or symlink, the piped installer exits with an error for `--with-ai`. Run the following from a local Dashcam Toolkit checkout. It uses that checkout for CLIP setup and leaves managed symlinks and Git checkouts intact.

```bash
bash install.sh --from . --with-ai
```

### Add it later or change your choice

Run these from your checkout or the installed `dashcam-toolkit` folder. For Codex that is `~/.agents/skills/dashcam-toolkit`. The first command only shows status and storage.

```bash
python3 scripts/dashcam.py setup-ai
```

To download and enable CLIP, run this once.

```bash
python3 scripts/dashcam.py setup-ai --install
```

Change automatic ranking without deleting the model or your archive.

```bash
# Turn automatic ranking off
python3 scripts/dashcam.py setup-ai --disable

# Turn it back on
python3 scripts/dashcam.py setup-ai --enable
```

Use `trip-memory --no-ai` to skip ranking for one trip. For visual search, see the [index and search examples](../reference/examples.md#optional-visual-search).

## Or use it without an agent

Keep `scripts/dashcam.py` and the `scripts/dashcam_core/` package together. Download the repository (or clone it) and run it with Python:

```bash
git clone https://github.com/ialimustufa/dashcam-toolkit
cd dashcam-toolkit
python3 scripts/dashcam.py doctor
```

On Windows, use `py` instead of `python3`.

Continue with [first steps](first-steps.md) or [command examples](../reference/examples.md).
