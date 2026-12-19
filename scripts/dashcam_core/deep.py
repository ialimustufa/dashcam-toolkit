"""Optional local OCR and CLIP. No auto-installation, remote model code or downloads."""

import hashlib
import io
import os
import shutil
import struct
import subprocess
from pathlib import Path


class Deep:
    def __init__(self, model=None, ocr=False):
        self.ocr = ocr
        if ocr and not shutil.which("tesseract"):
            raise ValueError("--ocr needs the tesseract executable on PATH")
        self.model = None
        self.key = "deep" + ("+ocr" if ocr else "")
        if model:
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
            self.processor = CLIPProcessor.from_pretrained(str(folder), local_files_only=True)
            self.model = CLIPModel.from_pretrained(
                str(folder), local_files_only=True, use_safetensors=True
            ).eval()
            signature = hashlib.sha256(str(folder).encode())
            for path in sorted(folder.glob("*.safetensors")):
                stat = path.stat()
                signature.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode())
            self.model_id = signature.hexdigest()[:16]
            self.key += "+" + self.model_id

    def vector(self, text=None, jpeg=None):
        with self.torch.inference_mode():
            if text is not None:
                inputs = self.processor(text=[text], return_tensors="pt", truncation=True)
                output = self.model.get_text_features(**inputs)
            else:
                image = self.Image.open(io.BytesIO(jpeg)).convert("RGB")
                inputs = self.processor(images=image, return_tensors="pt")
                output = self.model.get_image_features(pixel_values=inputs["pixel_values"])
            v = getattr(output, "pooler_output", output)[0]
            return (v / v.norm()).tolist()

    def frame(self, jpeg):
        text = ""
        if self.ocr:
            p = subprocess.run(
                ["tesseract", "stdin", "stdout", "--psm", "11"],
                input=jpeg,
                check=False,
                capture_output=True,
            )
            if p.returncode:
                raise ValueError(p.stderr.decode(errors="replace")[-300:])
            text = " ".join(p.stdout.decode(errors="replace").split())
        if self.model is None:
            return text, None
        vector = self.vector(jpeg=jpeg)
        return text, struct.pack(f"<{len(vector)}f", *vector)
