"""Bounded offline decoder. Input and result travel over pipes, never paths."""

import base64
import io
import json
import resource
import sys
from zipfile import ZipFile


def extract(ext, raw):
    if ext in ("png", "jpg", "jpeg", "webp"):
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as src:
            if (
                src.format.lower() != ("jpeg" if ext == "jpg" else ext)
                or src.width * src.height > 20_000_000
                or getattr(src, "n_frames", 1) != 1
            ):
                raise ValueError
            src.thumbnail((2048, 2048))
            img = ImageOps.exif_transpose(src).convert("RGBA")
            canvas = Image.new("RGB", img.size, "white")
            canvas.paste(img, mask=img.getchannel("A"))
            out = io.BytesIO()
            canvas.save(out, format="JPEG", quality=92)
            return {"picture": base64.b64encode(out.getvalue()).decode()}
    if ext == "pdf":
        from pypdf import PdfReader

        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted or len(pdf.pages) > 80:
            raise ValueError
        text = "\n".join(page.extract_text() for page in pdf.pages)
    elif ext == "docx":
        from defusedxml.ElementTree import fromstring

        with ZipFile(io.BytesIO(raw)) as z:
            part = z.getinfo("word/document.xml")
            if part.file_size > 8_000_000:
                raise ValueError
            root = fromstring(z.read(part))
            text = "\n".join(
                "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                for p in root.iter()
                if p.tag.endswith("}p")
            )
    else:
        text = raw.decode("utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError
    return {"text": text[:12000], "truncated": len(text) > 12000}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    print(json.dumps(extract(sys.argv[1], sys.stdin.buffer.read())))
