"""Document ingestion, preprocessing, OCR (English + Hindi), hashing, and page classification (M2)."""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
import pymupdf
import pytesseract
from PIL import Image

from .config import RENDER_DIR

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def compute_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """Compute a 64-bit perceptual difference hash for duplicate-image detection."""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    arr = np.asarray(gray)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = "".join("1" if b else "0" for b in diff.flatten())
    return f"{int(bits, 2):016x}"


def hamming_distance_hex(h1: str, h2: str) -> int:
    if not h1 or not h2 or len(h1) != len(h2):
        return 64
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def _auto_crop_and_deskew(bgr: np.ndarray) -> np.ndarray:
    """Crop dark phone-photo borders and deskew slightly rotated scans/cards."""
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # Detect bright document area inside dark phone-photo background (e.g., ID cards, Rx photos)
    border_pixels = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    border_median = float(np.median(border_pixels))
    if border_median < 170:
        _, mask = cv2.threshold(gray, min(200, int(border_median + 35)), 255, cv2.THRESH_BINARY)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            largest = max(contours, key=cv2.contourArea)
            area = cv2.contourArea(largest)
            if 0.15 * (h * w) < area < 0.96 * (h * w):
                rect = cv2.minAreaRect(largest)
                angle = rect[2]
                if angle < -45:
                    angle += 90
                elif angle > 45:
                    angle -= 90
                if 0.8 < abs(angle) < 18:
                    center = (w // 2, h // 2)
                    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
                    bgr = cv2.warpAffine(bgr, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    _, mask = cv2.threshold(gray, min(200, int(border_median + 35)), 255, cv2.THRESH_BINARY)
                    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
                    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if contours:
                        largest = max(contours, key=cv2.contourArea)
                x, y, bw, bh = cv2.boundingRect(largest)
                pad = 8
                x0, y0 = max(0, x - pad), max(0, y - pad)
                x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)
                if bw > 100 and bh > 100:
                    bgr = bgr[y0:y1, x0:x1]
    return bgr


def preprocess_for_ocr(img: Image.Image) -> Tuple[Image.Image, Image.Image]:
    """Return (cropped_color_pil, ocr_ready_gray_pil)."""
    rgb = np.asarray(img.convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    cropped = _auto_crop_and_deskew(bgr)

    # Upscale small images for sharper OCR
    h, w = cropped.shape[:2]
    if max(h, w) < 1400:
        scale = 1600.0 / max(h, w)
        cropped = cv2.resize(cropped, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)
    # Mild normalization without amplifying background paper grain on white scans
    bg_median = float(np.median(gray))
    if bg_median > 200:
        # Remove faint speckle noise while keeping thin decimal points sharp
        denoised = cv2.medianBlur(gray, 3) if min(h, w) > 1500 else gray
        # Gently push off-white background (>225) to pure white for cleaner Tesseract output
        lut = np.arange(256, dtype=np.uint8)
        lut[220:] = 255
        enhanced = cv2.LUT(denoised, lut)
    else:
        clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
    cropped_pil = Image.fromarray(cv2.cvtColor(cropped, cv2.COLOR_BGR2RGB))
    ocr_pil = Image.fromarray(enhanced)
    return cropped_pil, ocr_pil


def _run_tesseract(pil_img: Image.Image, lang: str = "eng", psm: int = 6) -> Tuple[str, float]:
    cfg = f"--oem 3 --psm {psm}"
    data = pytesseract.image_to_data(pil_img, lang=lang, config=cfg, output_type=pytesseract.Output.DICT)
    lines_map: Dict[Tuple[int, int, int], List[str]] = {}
    confs: List[float] = []
    n = len(data.get("text", []))
    for i in range(n):
        t = (data["text"][i] or "").strip()
        if not t:
            continue
        try:
            c = float(data["conf"][i])
        except (ValueError, TypeError):
            c = -1.0
        if c >= 0:
            confs.append(c)
        key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
        lines_map.setdefault(key, []).append(t)
    full_text = "\n".join(" ".join(ws) for ws in lines_map.values())
    avg_conf = round(sum(confs) / len(confs) / 100.0, 3) if confs else 0.0
    return full_text, avg_conf


def ocr_image_with_hindi_fallback(pil_img: Image.Image) -> Tuple[str, float, str]:
    """Run English OCR, and automatically re-run with Hindi+English if Devanagari/very low confidence."""
    text_en, conf_en = _run_tesseract(pil_img, lang="eng", psm=6)
    if len(text_en.strip()) < 20:
        t3, c3 = _run_tesseract(pil_img, lang="eng", psm=3)
        if len(t3.strip()) > len(text_en.strip()):
            text_en, conf_en = t3, c3

    has_deva = bool(DEVANAGARI_RE.search(text_en))
    hindi_hints = any(k in text_en.lower() for k in ("rogi", "dawai", "dawa", "tithi", "mareez"))
    if has_deva or hindi_hints or (conf_en < 0.40 and len(text_en.strip()) > 10):
        try:
            text_hi, conf_hi = _run_tesseract(pil_img, lang="hin+eng", psm=6)
            if DEVANAGARI_RE.search(text_hi) and (conf_hi >= conf_en - 0.08 or len(DEVANAGARI_RE.findall(text_hi)) >= 4):
                lang = "hin" if len(DEVANAGARI_RE.findall(text_hi)) > len(re.findall(r"[A-Za-z]", text_hi)) else "mixed"
                return text_hi, max(conf_hi, conf_en), lang
        except Exception:
            pass
    return text_en, conf_en, "eng"


def classify_page(text: str, filename: str = "") -> Tuple[str, float]:
    """Classify OCR text into bill | discharge | prescription | id | lab | other."""
    low = (text or "").lower()
    scores: Dict[str, float] = {
        "bill": 0.0,
        "discharge": 0.0,
        "prescription": 0.0,
        "id": 0.0,
        "lab": 0.0,
    }

    # Bill signals
    bill_kws = [
        ("final bill", 4.0),
        ("invoice", 3.0),
        ("particulars", 3.0),
        ("bill no", 3.0),
        ("bill date", 2.0),
        ("gstin", 2.5),
        ("amount (rs", 2.5),
        ("authorised signatory", 2.0),
        ("room rent", 2.0),
        ("nursing charges", 1.5),
        ("total", 1.0),
    ]
    for kw, w in bill_kws:
        if kw in low:
            scores["bill"] += w

    # Discharge summary signals
    dc_kws = [
        ("discharge summary", 5.0),
        ("course in hospital", 3.5),
        ("ip no", 2.5),
        ("treating doctor", 2.5),
        ("date of admission", 2.0),
        ("date of discharge", 2.0),
        ("diagnosis", 2.0),
        ("discharged in stable", 2.5),
        ("procedure:", 1.5),
        ("day care", 1.5),
        ("day-care", 1.5),
    ]
    for kw, w in dc_kws:
        if kw in low:
            scores["discharge"] += w

    # Prescription signals (English + Hindi)
    rx_kws = [
        ("mbbs", 3.0),
        ("rx ", 3.0),
        ("\nrx", 3.0),
        ("tab ", 2.5),
        ("cap ", 2.5),
        ("syp ", 2.5),
        ("sos", 2.0),
        ("1-0-1", 2.5),
        ("1-1-1", 2.5),
        ("1-0-0", 2.5),
        ("0-0-1", 2.0),
        ("dr.", 1.5),
        ("दवा", 3.0),
        ("रोगी", 2.0),
        ("पर्ची", 3.0),
        ("गोली", 2.5),
    ]
    for kw, w in rx_kws:
        if kw in low:
            scores["prescription"] += w

    # Member ID card signals
    id_kws = [
        ("starr health insurance", 5.0),
        ("sum insured", 3.5),
        ("member:", 3.0),
        ("plan:", 2.5),
        ("dob:", 2.5),
        ("policy no", 2.0),
    ]
    for kw, w in id_kws:
        if kw in low:
            scores["id"] += w

    # Lab report signals
    lab_kws = [
        ("diagnostics lab", 4.0),
        ("laboratory", 3.0),
        ("haemoglobin", 3.0),
        ("hemoglobin", 3.0),
        ("total wbc", 3.0),
        ("platelets", 3.0),
        ("creatinine", 3.0),
        ("collected:", 2.5),
        ("g/dl", 2.5),
        ("mg/dl", 2.5),
        ("/cumm", 2.5),
        ("pathology", 2.5),
    ]
    for kw, w in lab_kws:
        if kw in low:
            scores["lab"] += w

    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < 2.0:
        return ("other", 0.35)
    total_pos = sum(v for v in scores.values() if v > 0)
    conf = round(min(0.99, max(0.50, best_score / max(total_pos, 1.0))), 2)
    return (best_type, conf)


def ingest_claim_files(claim_id: str, file_paths: List[Path]) -> List[Dict[str, Any]]:
    """Render PDFs/images, preprocess, OCR (eng+hin), hash, and classify every page."""
    out_dir = RENDER_DIR / claim_id
    out_dir.mkdir(parents=True, exist_ok=True)
    pages: List[Dict[str, Any]] = []
    seen_hashes: Dict[str, str] = {}

    for fp in sorted(file_paths, key=lambda p: p.name):
        if not fp.exists():
            continue
        ext = fp.suffix.lower()
        pil_pages: List[Tuple[int, Image.Image, str]] = []
        if ext == ".pdf":
            doc = pymupdf.open(str(fp))
            for i in range(len(doc)):
                pdf_page = doc[i]
                embedded_text = (pdf_page.get_text("text") or "").strip()
                pix = pdf_page.get_pixmap(dpi=250)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                pil_pages.append((i + 1, img, embedded_text))
            doc.close()
        elif ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
            img = Image.open(str(fp))
            pil_pages.append((1, img, ""))
        else:
            continue

        for pnum, raw_img, embedded_text in pil_pages:
            page_id = f"{claim_id}__{fp.stem}__p{pnum}"
            cropped_pil, ocr_pil = preprocess_for_ocr(raw_img)
            img_path = out_dir / f"{fp.stem}_p{pnum}.png"
            cropped_pil.save(str(img_path), format="PNG", optimize=True)

            # Use embedded text only if substantial (scanned PDFs in Starr pack have empty text layer)
            if len(embedded_text) > 120:
                ocr_text, ocr_conf, lang = embedded_text, 0.99, "eng"
            else:
                ocr_text, ocr_conf, lang = ocr_image_with_hindi_fallback(ocr_pil)

            norm_text = re.sub(r"\s+", " ", ocr_text.lower()).strip()
            sha = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()
            phash = compute_dhash(cropped_pil)

            is_intra_dup = False
            if len(norm_text) > 40:
                if sha in seen_hashes:
                    is_intra_dup = True
                else:
                    seen_hashes[sha] = page_id

            page_type, ptype_conf = classify_page(ocr_text, fp.name)
            pages.append(
                {
                    "page_id": page_id,
                    "filename": fp.name,
                    "page_number": pnum,
                    "page_type": page_type,
                    "page_type_confidence": ptype_conf,
                    "language": lang,
                    "ocr_confidence": ocr_conf,
                    "ocr_text": ocr_text,
                    "sha256_hash": sha,
                    "phash": phash,
                    "image_path": str(img_path),
                    "source_path": str(fp),
                    "is_intra_claim_dup": is_intra_dup,
                }
            )
    return pages
