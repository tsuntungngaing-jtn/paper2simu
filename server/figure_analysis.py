"""Offline paper-figure evidence extraction. Never calls or controls COMSOL.

Optional dependencies are loaded only for the requested operation. All paths stay
within COMSOL_OUTPUT_ROOT; extraction is always a digitized estimate, not a
scientifically validated paper value.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from uuid import uuid4

from .runtime import inside

ORIGIN = "digitized_estimate"
MAX_PIXELS = 25_000_000
MAX_FIELD_PIXELS = 200_000  # bound expensive palette matching / CSV export


def _number(value, name):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"{name} must be finite")
    return x


def _rect(values, width, height):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise ValueError("ROI must be [left, top, right, bottom] in image pixels")
    x0, y0, x1, y1 = [int(v) for v in values]
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("ROI is empty or outside the image")
    return (x0, y0, x1, y1)


def _axis(point, axis):
    pixels = [_number(v, "axis pixel") for v in axis["pixels"]]
    values = [_number(v, "axis value") for v in axis["values"]]
    if len(pixels) != 2 or len(values) != 2 or pixels[0] == pixels[1]:
        raise ValueError("Each axis needs two distinct pixel anchors and two values")
    scale = axis.get("scale", "linear")
    if scale not in ("linear", "log10"):
        raise ValueError("Axis scale must be linear or log10")
    if scale == "log10":
        if min(values) <= 0:
            raise ValueError("Log axes require positive values")
        values = [math.log10(v) for v in values]
    t = (point - pixels[0]) / (pixels[1] - pixels[0])
    value = values[0] + t * (values[1] - values[0])
    return 10 ** value if scale == "log10" else value


def _save_csv(path, headings, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headings)
        writer.writerows(rows)


def _image(source):
    from PIL import Image, ImageOps
    with Image.open(source) as raw:
        if raw.width * raw.height > MAX_PIXELS:
            raise ValueError("Image exceeds 25 million pixels")
        return ImageOps.exif_transpose(raw).convert("RGB")


def _pixel(image, spec, out):
    import numpy as np
    data = np.asarray(image, dtype=np.float32)
    radius = int(spec.get("radius", 0))
    if not 0 <= radius <= 20:
        raise ValueError("radius must be 0..20")
    positions = spec.get("samples", [])
    if not positions or len(positions) > 1000:
        raise ValueError("Provide 1..1000 samples as [x,y] image pixels")
    rows = []
    for pos in positions:
        if len(pos) != 2:
            raise ValueError("Each sample must be [x,y]")
        x, y = int(pos[0]), int(pos[1])
        if not (0 <= x < image.width and 0 <= y < image.height):
            raise ValueError("Sample outside image")
        p = data[max(y-radius, 0):min(y+radius+1, image.height),
                 max(x-radius, 0):min(x+radius+1, image.width)]
        rgb = np.mean(p, axis=(0, 1)).tolist()
        rows.append((x, y, *[round(v, 4) for v in rgb]))
    target = out / "pixels.csv"
    _save_csv(target, ["pixel_x", "pixel_y", "R_mean", "G_mean", "B_mean"], rows)
    return {"samples": len(rows), "files": [str(target)], "preview": rows[:10]}


def _curve(image, spec, out, *, scatter=False):
    import numpy as np
    from PIL import ImageDraw
    roi = _rect(spec["roi"], image.width, image.height)
    color = np.asarray(spec["rgb"], dtype=float)
    if color.shape != (3,) or not np.all(np.isfinite(color)) or not np.all((0 <= color) & (color <= 255)):
        raise ValueError("rgb must have three values in 0..255")
    tolerance = _number(spec.get("rgb_distance_max", 24), "rgb_distance_max")
    if not 0 <= tolerance <= 441.673:
        raise ValueError("rgb_distance_max must be nonnegative and <= 441.673")
    x0, y0, x1, y1 = roi
    if scatter and (x1-x0)*(y1-y0)>MAX_FIELD_PIXELS:
        raise ValueError("scatter ROI exceeds 200000 pixels; select a smaller panel")
    # Reject invalid calibration even if no unambiguous curve pixels are found.
    _axis(x0, spec["x_axis"])
    _axis(y0, spec["y_axis"])
    data = np.asarray(image, dtype=np.int16)[y0:y1, x0:x1, :].astype(float)
    distances = np.sqrt(((data-color)**2).sum(axis=2))
    mask = distances <= tolerance
    rows, ambiguity = [], 0
    overlay = image.copy()
    draw = ImageDraw.Draw(overlay)
    if scatter:
        for px,py in _markers(mask,spec):
            x,y=x0+px,y0+py
            rows.append((x,y,_axis(x,spec["x_axis"]),_axis(y,spec["y_axis"])))
            draw.ellipse((x-2,y-2,x+2,y+2),outline=(255,0,255))
        rows.sort()
    for ix in range(0 if scatter else mask.shape[1]):
        matches = np.flatnonzero(mask[:, ix])
        if len(matches) == 0:
            continue
        if int(matches[-1])-int(matches[0]) > int(spec.get("max_vertical_spread_px", 5)):
            ambiguity += 1
            continue  # never guess which overlapping curve is correct
        x = x0 + ix
        y = y0 + float(np.median(matches))
        X = _axis(x, spec["x_axis"])
        Y = _axis(y, spec["y_axis"])
        rows.append((x, round(y, 3), X, Y))
        draw.point((x, round(y)), fill=(255, 0, 255))
    file_csv, file_png = out / "curve.csv", out / "curve_overlay.png"
    _save_csv(file_csv, ["pixel_x", "pixel_y", "x_value", "y_value"], rows)
    overlay.save(file_png)
    if scatter:
        return dict(points=len(rows),files=[str(file_csv),str(file_png)],
                    warnings=["Inspect marker identities and centroids. Connected or edge-clipped marks may be omitted."])
    return {"points": len(rows), "ambiguous_columns_skipped": ambiguity,
            "missing_columns": (x1-x0)-len(rows)-ambiguity,
            "files": [str(file_csv), str(file_png)],
            "warnings": (["Multiple colored paths overlap; ambiguous columns were skipped."] if ambiguity else []) +
                        (["No trace found; inspect ROI, RGB and tolerance."] if not rows else [])}


def _markers(mask,spec):
    """Isolated connected symbols only. Do not interpolate gaps or split crossings."""
    import numpy as np
    low,high=spec["marker_span_px"]
    if type(low)!=int or type(high)!=int or not 1<=low<=high:
        raise ValueError("invalid marker span")
    height,width=mask.shape
    for y,x in zip(*np.nonzero(mask)):
        if not mask[y,x]:
            continue
        pending=[(int(x),int(y))]
        mask[y,x]=False
        left=right=int(x)
        top=bottom=int(y)
        while pending:
            a,b=pending.pop()
            left,right=min(left,a),max(right,a)
            top,bottom=min(top,b),max(bottom,b)
            for j in range(max(0,b-1),min(height,b+2)):
                for i in range(max(0,a-1),min(width,a+2)):
                    if mask[j,i]:
                        mask[j,i]=False
                        pending.append((i,j))
        if left and top and right<width-1 and bottom<height-1 and (
                low<=right-left+1<=high and low<=bottom-top+1<=high):
            yield (left+right)/2,(top+bottom)/2


def _series(image,spec,out):
    import numpy as np
    results=[]
    colors=[]
    tolerance=_number(spec.get("rgb_distance_max",24),"rgb_distance_max")
    if not isinstance(spec["series"],list) or not spec["series"]:
        raise ValueError("provide at least one labeled series")
    for i,item in enumerate(spec["series"]):
        name=item["label"]
        if not isinstance(name,str) or not name.strip() or any(r["label"]==name for r in results):
            raise ValueError("missing or duplicate series label")
        if item["mode"] not in ("curve","scatter"):
            raise ValueError("use curve or scatter")
        color=np.asarray(item["rgb"],dtype=float)
        if any(np.linalg.norm(color-old)<=2*tolerance for old in colors):
            raise ValueError("overlapping series colors; isolate panels before tracing")
        colors.append(color)
        folder=out/str(i)
        folder.mkdir()
        params=dict(spec,rgb=item["rgb"],marker_span_px=item.get("marker_span_px"))
        results.append(dict(label=name,**_curve(image,params,folder,scatter=item["mode"]=="scatter")))
    return dict(series=results,files=[p for r in results for p in r["files"]])


def _field(image, spec, out, *, grid=False):
    import numpy as np
    from PIL import Image
    field = _rect(spec["field_roi"], image.width, image.height)
    bar = _rect(spec["colorbar_roi"], image.width, image.height)
    left, top, right, bottom = field
    if (right-left)*(bottom-top) > MAX_FIELD_PIXELS:
        raise ValueError("field ROI exceeds 200000 pixels; crop or downsample first")
    if bar[3]-bar[1] < 3:
        raise ValueError("Colorbar must contain at least 3 rows")
    top_value = _number(spec["top_value"], "top_value")
    bottom_value = _number(spec["bottom_value"], "bottom_value")
    if top_value == bottom_value:
        raise ValueError("Colorbar endpoints must differ")
    threshold = _number(spec.get("rgb_distance_max", 30), "rgb_distance_max")
    if not 0 <= threshold <= 441.673:
        raise ValueError("Invalid color distance")
    data = np.asarray(image, dtype=np.uint8)
    bx0, by0, bx1, by1 = bar
    # Median of central strip of the actual figure's legend, not a guessed colormap.
    margin = max(0, (bx1-bx0)//3)
    strip = data[by0:by1, bx0+margin:bx1-margin]
    palette = np.median(strip, axis=1).astype(np.float32)
    values = np.linspace(top_value, bottom_value, num=len(palette))
    patch = data[top:bottom, left:right].reshape(-1, 3).astype(np.float32)
    best_idx = np.zeros(len(patch), dtype=np.int32)
    errors = np.zeros(len(patch), dtype=np.float32)
    # Bounded batches avoid building a whole-image N_pixels x N_palette array.
    for start in range(0, len(patch), 512):
        block = patch[start:start+512]
        diff = block[:, None, :] - palette[None, :, :]
        sqdist = np.sum(diff*diff, axis=2)
        idx = np.argmin(sqdist, axis=1)
        end = start + len(block)
        best_idx[start:end] = idx
        errors[start:end] = np.sqrt(sqdist[np.arange(len(block)), idx])
    keep = errors <= threshold
    if grid:
        return np.where(keep,values[best_idx],np.nan).reshape(bottom-top,right-left)
    outfile, maskfile = out / "field_pixels.csv", out / "field_match_mask.png"
    def generate():
        for i, rgb in enumerate(patch.astype(np.uint8)):
            x, y = left + i % (right-left), top + i // (right-left)
            yield (x, y, *[int(z) for z in rgb],
                   float(values[best_idx[i]]) if keep[i] else "", round(float(errors[i]), 4),
                   "matched" if keep[i] else "unmatched")
    _save_csv(outfile, ["pixel_x", "pixel_y", "R", "G", "B", "value_estimate", "rgb_distance", "match_status"], generate())
    binary = (keep.reshape(bottom-top, right-left).astype(np.uint8)*255)
    Image.fromarray(binary, mode="L").save(maskfile)
    return {"field_pixels": len(patch), "matched_pixels": int(keep.sum()),
            "matched_fraction": float(np.mean(keep)),
            "colorbar_step": abs(top_value-bottom_value)/(len(palette)-1),
            "mean_rgb_distance_matched": float(np.mean(errors[keep])) if keep.any() else None,
            "files": [str(outfile), str(maskfile)],
            "warnings": ["Colors may be nonunique or distorted by compression, transparency or interpolation; manual review required."]}


def _field_pair(image,spec,out,root):
    import numpy as np
    if spec.get("aligned") is not True or any(not isinstance(spec.get(k),str) or not spec[k].strip()
            for k in ("quantity","unit","section","case","orientation")):
        raise ValueError("require aligned fields with shared quantity, unit, case, section and orientation")
    other=inside(root,spec["simulation_image"])
    if not other.is_file() or other.suffix.lower() not in (".png",".jpg",".jpeg",".tif",".tiff",".bmp"):
        raise ValueError("missing simulation raster")
    stamp=hashlib.sha256(other.read_bytes()).hexdigest()
    if stamp!=spec["simulation_sha256"]:
        raise ValueError("changed simulation image")
    a=_field(image,spec["paper"],out,grid=True)
    b=_field(_image(other),spec["simulation"],out,grid=True)
    if a.shape!=b.shape or hashlib.sha256(other.read_bytes()).hexdigest()!=stamp:
        raise ValueError("unaligned fields or changed simulation image")
    keep=np.isfinite(a)&np.isfinite(b)
    if not keep.any():
        raise ValueError("no shared colorbar matches")
    def features(field):
        valid=field[keep]
        y,x=np.nonzero(keep & (field==valid.max()))
        return dict(minimum=float(valid.min()),maximum=float(valid.max()),mean=float(valid.mean()),
                    maximum_centroid_roi_px=[float(x.mean()),float(y.mean())])
    return dict(paper=features(a),simulation=features(b),common_fraction=float(keep.mean()),
                mean_absolute_difference=float(np.abs(a[keep]-b[keep]).mean()),files=[],
                warnings=["Diagnostic on shared pixels only. Verify masks, legends and physical registration."])


def _ocr(image, spec, out):
    try:
        import pytesseract
        from pytesseract import Output
        results = pytesseract.image_to_data(image, output_type=Output.DICT, config="--psm 11")
    except (ImportError, FileNotFoundError) as error:
        raise RuntimeError("OCR requires pytesseract and a local Tesseract executable") from error
    rows = []
    for i, label in enumerate(results["text"]):
        if label.strip():
            rows.append([label, results["left"][i], results["top"][i],
                         results["width"][i], results["height"][i], results["conf"][i]])
    target = out / "ocr.csv"
    _save_csv(target, ["text", "left", "top", "width", "height", "confidence"], rows)
    return {"text_boxes": len(rows), "files": [str(target)], "warnings": ["OCR values and units require checking against the source figure."]}


def _pdf_crop(pdf, spec, out):
    try:
        import fitz
    except ImportError as error:
        raise RuntimeError("PDF figure extraction requires PyMuPDF (pymupdf)") from error
    page_no = int(spec["page"]) - 1  # human-readable 1-based page
    dpi = int(spec.get("dpi", 250))
    if not 72 <= dpi <= 600:
        raise ValueError("dpi must be 72..600")
    with fitz.open(pdf) as doc:
        if not 0 <= page_no < len(doc):
            raise ValueError("Page number outside PDF")
        page = doc[page_no]
        if "bbox" not in spec:
            raise ValueError("PDF crop requires [left,top,right,bottom] PDF-point bbox")
        rect = fitz.Rect(*[float(v) for v in spec["bbox"]])
        if rect.is_empty or rect.is_infinite or not page.rect.contains(rect):
            raise ValueError("PDF bbox outside page or empty")
        if rect.width*rect.height*(dpi/72)**2 > MAX_PIXELS:
            raise ValueError("PDF render exceeds 25 million pixels")
        pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False)
        path = out / "figure.png"
        pix.save(str(path))
        return {"page": page_no + 1, "bbox_pdf_points": list(rect),
                "image_size": [pix.width, pix.height], "files": [str(path)]}


def analyze_figure(output_root, operation: str, source_path: str, spec: dict) -> dict:
    """Perform one offline operation with a fresh, immutable output directory."""
    try:
        if not isinstance(spec, dict):
            raise ValueError("spec must be an object")
        operation = str(operation).lower()
        if operation not in ("pdf_crop","pdf_index","pixel","curve","series","field","field_pair","ocr"):
            raise ValueError("Unsupported figure operation")
        root = Path(output_root).resolve()
        source = inside(root, source_path)
        if not source.is_file():
            raise FileNotFoundError("Source must be an existing file inside COMSOL_OUTPUT_ROOT")
        suffix = ".pdf" if operation in ("pdf_crop","pdf_index") else None
        if suffix and source.suffix.lower() != suffix:
            raise ValueError(operation+" requires PDF input")
        if not suffix and source.suffix.lower() not in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
            raise ValueError("Image operation requires a raster image")
        image = None if suffix else _image(source)
        destination = inside(root, "figure-evidence/" + uuid4().hex)
        destination.mkdir(parents=True, exist_ok=False)
        from .paper_visual import export_index
        actions = {"pdf_crop": _pdf_crop,"pdf_index":export_index,"pixel": _pixel, "curve": _curve,
                   "series":_series,"field_pair":lambda im,s,d: _field_pair(im,s,d,root),
                   "field": _field, "ocr": _ocr}
        result = actions[operation](source if suffix else image, spec, destination)
        h = hashlib.sha256()
        with source.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        manifest = {"operation": operation, "source": str(source), "source_sha256": h.hexdigest(),
                    "spec": spec, "origin": ORIGIN, "source_type": "figure",
                    "may_promote_to_reported": False, "scientific_status": "NOT_RUN",
                    "status": "REVIEW_REQUIRED", "result": result}
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"success": True, "status": "REVIEW_REQUIRED", "origin": ORIGIN,
                "may_promote_to_reported": False, "scientific_status": "NOT_RUN",
                "manifest": str(destination / "manifest.json"), **result}
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError) as error:
        return {"success": False, "status": "BLOCKED", "origin": ORIGIN,
                "scientific_status": "NOT_RUN", "error": str(error)}


def register_figure_tools(mcp, runtime):
    @mcp.tool()
    async def paper_figure_analyze(operation: str, source_path: str, spec: dict) -> dict:
        """Offline pdf_index, pdf_crop, pixel, curve, series (curves or scatter), field, aligned field_pair or ocr. Use files inside COMSOL_OUTPUT_ROOT only. Results require inspection and cannot grant scientific PASS."""
        return analyze_figure(runtime.output_root, operation, source_path, spec)
