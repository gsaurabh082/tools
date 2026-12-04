from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pydicom
from PIL import Image


class PreviewError(RuntimeError):
    pass


def _first_number(value, fallback: float | None = None) -> float | None:
    if value is None: return fallback
    if isinstance(value, (list, tuple)) or hasattr(value, "__iter__") and not isinstance(value, str): value = list(value)[0]
    return float(value)


def preview_png(path: Path, center: float | None = None, width: float | None = None) -> bytes:
    try:
        ds = pydicom.dcmread(str(path), force=True)
        if "PixelData" not in ds: raise PreviewError("This instance has no Pixel Data element.")
        pixels = ds.pixel_array.astype(np.float32)
    except PreviewError: raise
    except Exception as exc:
        raise PreviewError(f"Could not decode pixel data: {exc}. For compressed transfer syntaxes, install pylibjpeg and an appropriate plugin, or GDCM.") from exc
    if pixels.ndim == 4: pixels = pixels[0]
    if pixels.ndim == 3 and getattr(ds, "SamplesPerPixel", 1) == 1: pixels = pixels[0]
    slope = _first_number(getattr(ds, "RescaleSlope", None), 1.0) or 1.0
    intercept = _first_number(getattr(ds, "RescaleIntercept", None), 0.0) or 0.0
    pixels = pixels * slope + intercept
    center = center if center is not None else _first_number(getattr(ds, "WindowCenter", None))
    width = width if width is not None else _first_number(getattr(ds, "WindowWidth", None))
    if center is not None and width and width > 0:
        low, high = center - width / 2, center + width / 2
        pixels = np.clip(pixels, low, high)
    low, high = float(np.nanmin(pixels)), float(np.nanmax(pixels))
    normalized = np.zeros_like(pixels, dtype=np.uint8) if high <= low else ((pixels - low) / (high - low) * 255).clip(0, 255).astype(np.uint8)
    if getattr(ds, "PhotometricInterpretation", "") == "MONOCHROME1": normalized = 255 - normalized
    try:
        image = Image.fromarray(normalized)
        buffer = io.BytesIO(); image.save(buffer, format="PNG"); return buffer.getvalue()
    except Exception as exc:
        raise PreviewError(f"Could not convert decoded pixels to PNG: {exc}") from exc
