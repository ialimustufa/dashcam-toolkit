"""Optional local OCR and batched CLIP. Never fetch model files during inference."""

import hashlib
import io
import os
import shutil
import struct
import subprocess
from pathlib import Path

from .common import warn


class Deep:
    def __init__(self, model=None, ocr=False, *, device="auto", batch_size=16):
        if not 1 <= batch_size <= 64:
            raise ValueError("--batch-size must be between 1 and 64")
        self.ocr = ocr
        self.batch_size = batch_size
        self.automatic = device == "auto"
        if ocr and not shutil.which("tesseract"):
            raise ValueError("--ocr needs the tesseract executable on PATH")
        self.model = None
        self.key = "deep" + ("+ocr" if ocr else "")
        if not model:
            return
        folder = Path(model).expanduser().resolve()
        if not folder.is_dir() or not list(folder.glob("*.safetensors")):
            raise ValueError("--model needs a local CLIP directory with safetensors weights")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            import torch
            from PIL import Image
            from transformers import CLIPModel, CLIPProcessor
        except ImportError as e:
            raise ValueError("--model needs torch, transformers and Pillow") from e
        self.torch, self.Image = torch, Image
        self.processor = CLIPProcessor.from_pretrained(folder, local_files_only=True, use_fast=False)
        self.model = CLIPModel.from_pretrained(folder, local_files_only=True, use_safetensors=True).eval()
        mps = hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
        if device == "mps" and not mps:
            raise ValueError("Apple GPU unavailable. Try --device auto or cpu.")
        self.device = ("mps" if mps else "cpu") if self.automatic else device
        try:
            self.model.to(self.device)
        except RuntimeError as exc:
            self._fallback(exc)
        signature = hashlib.sha256(str(folder).encode())
        for path in sorted(folder.glob("*.safetensors")):
            stat = path.stat()
            signature.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode())
        self.model_id = signature.hexdigest()[:16]
        self.key += "+" + self.model_id

    def _fallback(self, exc):
        if not self.automatic or self.device != "mps":
            raise ValueError(f"CLIP on {self.device} failed. Try a smaller batch or CPU. {exc}") from exc
        warn("Apple GPU failed. Continuing local AI analysis on the CPU.")
        self.device = "cpu"
        self.model.to("cpu")

    def _encode(self, inputs, text):
        with self.torch.inference_mode():
            batch = {k: v.to(self.device) for k, v in inputs.items()}
            fn = self.model.get_text_features if text else self.model.get_image_features
            output = fn(**batch)
            vectors = getattr(output, "pooler_output", output)
            vectors = self.torch.nn.functional.normalize(vectors.float(), dim=-1).cpu()
            if not self.torch.isfinite(vectors).all():
                raise RuntimeError("non-finite CLIP features")
            return vectors.tolist()

    def vectors(self, items, *, text=False):
        result = []
        for offset in range(0, len(items), self.batch_size):
            batch = items[offset : offset + self.batch_size]
            if text:
                inputs = self.processor(text=batch, return_tensors="pt", padding=True, truncation=True)
            else:
                images = [self.Image.open(io.BytesIO(jpeg)).convert("RGB") for jpeg in batch]
                inputs = self.processor(images=images, return_tensors="pt")
            try:
                encoded = self._encode(inputs, text)
            except RuntimeError as exc:
                self._fallback(exc)
                encoded = self._encode(inputs, text)
            if len(encoded) != len(batch):
                raise ValueError("CLIP returned an incomplete batch")
            result.extend(encoded)
        return result

    def vector(self, text=None, jpeg=None):
        return self.vectors([text if text is not None else jpeg], text=text is not None)[0]

    def frames(self, jpegs):
        vectors = self.vectors(jpegs) if self.model is not None else [None] * len(jpegs)
        result = []
        for jpeg, vector in zip(jpegs, vectors):
            text = ""
            if self.ocr:
                p = subprocess.run(
                    ["tesseract", "stdin", "stdout", "--psm", "11"],
                    input=jpeg,
                    check=False,
                    capture_output=True,
                )
                if p.returncode:
                    raise ValueError(p.stderr.decode(errors="replace")[-300:] or "Tesseract failed")
                text = " ".join(p.stdout.decode(errors="replace").split())
            result.append((text, struct.pack(f"<{len(vector)}f", *vector) if vector else None))
        return result

    def frame(self, jpeg):
        return self.frames([jpeg])[0]
