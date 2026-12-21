"""Opt-in local CLIP installation. Normal commands never download weights or dependencies."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REVISION = "57c216476eefef5ab752ec549e440a49ae4ae5f3"
URL = f"https://huggingface.co/openai/clip-vit-base-patch16/resolve/{REVISION}"
FILES = {
    "config.json": "eaf1c9089a8553c913d27ea66407f8bfc2be9989c80c9f331ddb3d63d4c5e8ad",
    "merges.txt": "9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a",
    "preprocessor_config.json": "910e70b3956ac9879ebc90b22fb3bc8a75b6a0677814500101a4c072bd7857bd",
    "pytorch_model.bin": "ec89c7b09c749a60aae3c9cd910516f24b58214a7df060b48962d14c469cfbf0",
    "special_tokens_map.json": "f8c0d6c39aee3f8431078ef6646567b0aba7f2246e9c54b8b99d55c22b707cbf",
    "tokenizer.json": "a83e0809aa4c3af7208b2df632a7a69668c6d48775b3c3fe4e1b1199d1f8b8f4",
    "tokenizer_config.json": "3f74b6a4d97fee70b3b96921a687fc5e3f2fb583f5f81e7c178c0c22281beade",
    "vocab.json": "3f0c4f7d2086b61b38487075278ea9ed04edb53a03cbb045b86c27190fa8fb69",
}

ROOT = Path.home() / ".local/share/dashcam-toolkit/ai"
MODEL = ROOT / "clip-vit-base-patch16"
PYTHON = ROOT / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
ENABLED = ROOT / "enabled"
LOCKFILE = Path(__file__).resolve().with_name("ai-requirements.txt")
INSTALL_BYTES = 3_000_000_000


def check(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != FILES[path.name]:
        raise ValueError(f"Checksum mismatch for {path.name}. Installation stopped.")


def convert(source, dest):
    """Only the pinned, verified OpenAI checkpoint is ever opened as a PyTorch file."""
    import torch
    from safetensors.torch import save_file
    from transformers import CLIPModel, CLIPProcessor

    for name in FILES:
        check(source / name)
    dest.mkdir()
    for name in FILES:
        if name != "pytorch_model.bin":
            shutil.copyfile(source / name, dest / name)
    state = torch.load(source / "pytorch_model.bin", map_location="cpu", weights_only=True)
    save_file(state, dest / "model.safetensors", metadata={"format": "pt"})
    del state
    CLIPProcessor.from_pretrained(dest, local_files_only=True, use_fast=False)
    model, info = CLIPModel.from_pretrained(
        dest, local_files_only=True, use_safetensors=True, output_loading_info=True
    )
    if (
        info["missing_keys"]
        or model.config.vision_config.patch_size != 16
        or model.config.projection_dim != 512
    ):
        raise ValueError("Incomplete CLIP ViT-B/16 conversion")


def ready():
    required = set(FILES) - {"pytorch_model.bin"} | {"model.safetensors"}
    return PYTHON.is_file() and all((MODEL / name).is_file() for name in required)


def install():
    if ready():
        return
    if MODEL.exists():
        raise ValueError(f"An incomplete installation exists at {MODEL}. Move it aside before retrying.")
    if not LOCKFILE.is_file():
        raise ValueError("Missing AI dependency lock file. Reinstall dashcam-toolkit before AI setup.")
    if not shutil.which("uv") or not shutil.which("curl"):
        raise ValueError("Optional AI setup needs uv and curl. Standard features work without them.")
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(ROOT).free < INSTALL_BYTES:
        raise ValueError("Allow at least 3 GB of free space for AI setup.")
    if not PYTHON.exists():
        subprocess.run(["uv", "venv", "--python", "3.13", str(ROOT / "venv")], check=True)
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--only-binary=:all:",
            "--require-hashes",
            "--python",
            str(PYTHON),
            "-r",
            str(LOCKFILE),
        ],
        check=True,
    )
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        stage = Path(folder)
        for name in FILES:
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "-fsSL",
                    "--retry",
                    "3",
                    "-o",
                    str(stage / name),
                    f"{URL}/{name}",
                ],
                check=True,
            )
        subprocess.run([str(PYTHON), "-I", str(Path(__file__).resolve()), str(stage)], check=True)
        (stage / "converted").rename(MODEL)


def setup(a):
    if a.prompt and ready():
        state = "on" if ENABLED.is_file() else "off"
        print(f"CLIP is already installed. Automatic trip ranking stays {state}.")
        return
    print("Optional local AI • OpenAI CLIP ViT-B/16")
    print("Rank scenic photos and search by description or example image. Footage stays local.")
    print("About 1.1 GB installed on Mac, including 603 MB of model files and the add-on packages.")
    print("Allow 3 GB free during Mac setup. Python and shared caches use extra space.")
    print("Other platforms may need more space. Setup requires uv and curl.")
    if a.prompt:
        try:
            answer = (
                input("Install CLIP and enable automatic trip ranking? [y/N] ") if sys.stdin.isatty() else ""
            )
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Skipped CLIP. You can add it later with setup-ai --install.")
            return
    else:
        print("Each cached image vector adds 2 KiB before database overhead.")
        print("Apple Silicon GPU when available, otherwise CPU. No API key.")
        print(f"Location: {ROOT}", flush=True)
    try:
        if a.install or a.prompt:
            install()
        if a.enable or a.install or a.prompt:
            if not ready():
                raise ValueError("Run setup-ai --install first.")
            ENABLED.touch()
        if a.disable:
            ENABLED.unlink(missing_ok=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"AI setup failed. {exc}") from exc
    if not ready():
        print("Not installed. Use setup-ai --install to install and enable automatic trip ranking.")
    else:
        size = sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file() and not p.is_symlink())
        print(
            f"Installed files: {size / 1e9:.2f} GB. Automatic trip ranking: {'on' if ENABLED.exists() else 'off'}."
        )
        print("Use setup-ai --disable or --enable to change automatic ranking. No re-download needed.")


def register(sub):
    p = sub.add_parser("setup-ai", help="preview optional local CLIP features, storage and installation")
    actions = p.add_mutually_exclusive_group()
    actions.add_argument("--prompt", action="store_true", help="offer CLIP interactively on first install")
    actions.add_argument(
        "--install", action="store_true", help="download, verify and enable the local add-on"
    )
    actions.add_argument("--enable", action="store_true", help="enable automatic Trip Memory ranking")
    actions.add_argument(
        "--disable", action="store_true", help="turn off automatic ranking, keeping the files"
    )
    p.set_defaults(func=setup)


def configure(a, launcher=None):
    """Use the managed interpreter for the managed model only. Explicit picks always win."""
    if a.command not in ("trip-memory", "index", "ask"):
        return
    if not 1 <= a.batch_size <= 64:
        raise ValueError("--batch-size must be between 1 and 64")
    if a.command == "trip-memory" and (a.picks or a.collection):
        a.model = None
        return
    automatic = a.command == "trip-memory" and a.ai is None and not a.model and ENABLED.is_file()
    a.automatic_ai = automatic and a.device == "auto"
    if not automatic and not a.ai:
        return
    if not ready():
        if automatic:
            print("AI add-on unavailable. Using standard selection.", file=sys.stderr)
            return
        raise ValueError("Run setup-ai --install before using --ai.")
    if launcher and Path(sys.prefix).resolve() != (ROOT / "venv").resolve():
        command = [str(PYTHON), str(launcher), *sys.argv[1:]]
        try:
            if os.name == "nt":
                # Keep the supervised parent alive so taskkill /T reaches the AI process.
                sys.exit(subprocess.call(command))
            os.execv(command[0], command)
        except OSError as exc:
            raise ValueError(f"Could not launch AI runtime. {exc}") from exc
    a.model = str(MODEL)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    convert(folder, folder / "converted")
