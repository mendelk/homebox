#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "reportlab>=4.0",
#   "segno>=1.6",
# ]
# ///
"""
Generate print-ready Avery 5195 (2/3" x 1-3/4", 60 labels/sheet) PDFs with
TWO URL-agnostic Homebox Asset ID QR stickers per label (120 stickers/sheet).

Each Avery 5195 label is split horizontally into two 7/8" x 2/3" halves:
  - Left side of each half: vector QR code encoding just the Asset ID (e.g. "000-001"),
    sized to maximize vertical height.
  - Right side of each half: the Asset ID printed vertically (rotated 90°).

Usage:
  uv run scripts/generate_avery_5195_labels.py --start 1 --sheets 1 -o labels.pdf
  uv run scripts/generate_avery_5195_labels.py --start 121 --count 60 --skip 10 -o labels.pdf
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import segno
from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

# Official Avery 5195 geometry (US Letter: 8.5" x 11.0", 4 cols x 15 rows = 60 labels)
PAGE_WIDTH, PAGE_HEIGHT = letter  # 612pt x 792pt
COLS = 4
ROWS = 15
LABELS_PER_SHEET = COLS * ROWS  # 60 physical labels
STICKERS_PER_LABEL = 2
STICKERS_PER_SHEET = LABELS_PER_SHEET * STICKERS_PER_LABEL  # 120 QR stickers

LABEL_W = 1.75 * inch          # 126 pt
LABEL_H = (2.0 / 3.0) * inch   # 48 pt
HALF_W = LABEL_W / 2.0         # 63 pt (0.875")

H_PITCH = 2.0625 * inch        # 148.5 pt (1.75" label + 5/16" gap)
V_PITCH = LABEL_H              # 48 pt (0" vertical gap)

# Centered horizontally: (8.5 - (4*1.75 + 3*0.3125)) / 2 = 0.28125" (9/32")
LEFT_MARGIN = (PAGE_WIDTH - (COLS * LABEL_W + (COLS - 1) * (H_PITCH - LABEL_W))) / 2.0
# Centered vertically: (11.0 - 15*(2/3)) / 2 = 0.5"
TOP_MARGIN = (PAGE_HEIGHT - (ROWS * LABEL_H)) / 2.0


def format_asset_id(num: int) -> str:
    """Format an integer asset ID using Homebox's canonical XXX-XXX format."""
    if num < 1:
        raise ValueError(f"Asset ID must be >= 1, got {num}")
    digits = f"{num:06d}"
    return f"{digits[:3]}-{digits[3:]}"


def draw_vector_qr(
    c: canvas.Canvas,
    payload: str,
    x: float,
    y: float,
    size: float,
    error: str = "Q",
) -> None:
    """Draw a razor-sharp vector QR code (no quiet zone; caller controls padding)."""
    qr = segno.make(payload, error=error)
    matrix = qr.matrix
    modules = len(matrix)
    cell = size / modules

    c.saveState()
    c.setFillColor(black)
    c.setStrokeColor(black)
    # Slight overlap (0.05pt) avoids hairlines between adjacent vector modules in some PDF viewers.
    eps = 0.05
    for row_idx, row in enumerate(matrix):
        # PDF y grows upward, QR row 0 is at the top.
        py = y + size - (row_idx + 1) * cell
        for col_idx, dark in enumerate(row):
            if dark:
                px = x + col_idx * cell
                c.rect(px, py, cell + eps, cell + eps, stroke=0, fill=1)
    c.restoreState()


def draw_half_sticker(
    c: canvas.Canvas,
    asset_id: str,
    x: float,
    y: float,
    w: float,
    h: float,
    qr_error: str = "Q",
) -> None:
    """
    Draw one half-label sticker (w=63pt, h=48pt):
      - QR code maximizes vertical height on the left (with quiet zone)
      - Asset ID text runs vertically along the right side
    """
    pad_y = 3.5       # ~1.2 mm quiet zone top & bottom
    pad_left = 3.5    # ~1.2 mm quiet zone left
    pad_right = 2.5   # ~0.9 mm right margin

    qr_size = h - 2 * pad_y  # 41 pt (~0.57")
    qr_x = x + pad_left
    qr_y = y + pad_y

    draw_vector_qr(c, asset_id, qr_x, qr_y, qr_size, error=qr_error)

    # Vertical text in the remaining horizontal strip to the right of the QR code
    text_strip_left = qr_x + qr_size + 1.5
    text_strip_right = x + w - pad_right
    text_center_x = (text_strip_left + text_strip_right) / 2.0
    text_center_y = y + h / 2.0

    # Fit font size cleanly to the available vertical height (qr_size)
    font_name = "Courier-Bold"
    font_size = 8.5
    while font_size > 5.0 and c.stringWidth(asset_id, font_name, font_size) > qr_size:
        font_size -= 0.25

    c.saveState()
    c.setFillColor(black)
    c.setFont(font_name, font_size)
    # Translate to center of right strip and rotate 90° CCW so text reads bottom-to-top
    c.translate(text_center_x, text_center_y)
    c.rotate(90)
    # Vertically center glyphs (cap height ≈ 0.68 * font_size)
    c.drawCentredString(0, -font_size * 0.34, asset_id)
    c.restoreState()


def generate_pdf(
    output_path: Path,
    start: int,
    count: int,
    skip: int = 0,
    cut_lines: bool = True,
    show_outlines: bool = False,
    x_offset_in: float = 0.0,
    y_offset_in: float = 0.0,
    qr_error: str = "Q",
) -> int:
    """Render deterministic Avery 5195 PDF and return total pages written."""
    if start < 1:
        raise ValueError("--start must be >= 1")
    if count < 1:
        raise ValueError("--count must be >= 1")
    if skip < 0:
        raise ValueError("--skip must be >= 0")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(output_path), pagesize=letter)
    c.setTitle(f"Homebox Asset Labels {format_asset_id(start)} to {format_asset_id(start + count - 1)}")

    x_off = x_offset_in * inch
    y_off = y_offset_in * inch

    total_slots = skip + count
    total_pages = math.ceil(total_slots / STICKERS_PER_SHEET)

    guide_color = Color(0.75, 0.75, 0.75)
    outline_color = Color(0.85, 0.85, 0.85)

    current_id = start
    end_id = start + count - 1

    for page in range(total_pages):
        for slot in range(STICKERS_PER_SHEET):
            global_slot = page * STICKERS_PER_SHEET + slot
            if global_slot < skip or current_id > end_id:
                continue

            label_idx = slot // STICKERS_PER_LABEL
            half_idx = slot % STICKERS_PER_LABEL  # 0 = left half, 1 = right half

            row = label_idx // COLS
            col = label_idx % COLS

            label_x = LEFT_MARGIN + col * H_PITCH + x_off
            label_y = PAGE_HEIGHT - TOP_MARGIN - (row + 1) * V_PITCH + y_off

            half_x = label_x + half_idx * HALF_W
            asset_id = format_asset_id(current_id)

            draw_half_sticker(c, asset_id, half_x, label_y, HALF_W, LABEL_H, qr_error=qr_error)

            # Draw subtle center cut line once per physical label (when left half is drawn,
            # or right half if left half was skipped)
            if cut_lines and (half_idx == 0 or global_slot == skip):
                c.saveState()
                c.setStrokeColor(guide_color)
                c.setLineWidth(0.35)
                c.setDash(2, 2)
                mid_x = label_x + HALF_W
                c.line(mid_x, label_y + 1.5, mid_x, label_y + LABEL_H - 1.5)
                c.restoreState()

            if show_outlines and (half_idx == 0 or global_slot == skip):
                c.saveState()
                c.setStrokeColor(outline_color)
                c.setLineWidth(0.35)
                c.rect(label_x, label_y, LABEL_W, LABEL_H, stroke=1, fill=0)
                c.restoreState()

            current_id += 1

        c.showPage()

    c.save()
    return total_pages


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Avery 5195 PDF sheets with 2 URL-agnostic Homebox Asset ID QR codes per label (120/sheet)."
    )
    parser.add_argument("--start", type=int, default=1, help="Starting Asset ID number (default: 1 -> 000-001)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--count", type=int, help="Total number of QR stickers to generate")
    group.add_argument("--sheets", type=int, default=1, help="Number of full sheets (120 stickers/sheet, default: 1)")
    parser.add_argument(
        "--skip",
        type=int,
        default=0,
        help="Number of half-label sticker slots to skip on the first sheet (0-119)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output PDF path (default: avery-5195-<start>-<end>.pdf)",
    )
    parser.add_argument("--no-cut-lines", action="store_true", help="Omit the dashed center cut line on each label")
    parser.add_argument(
        "--show-outlines",
        action="store_true",
        help="Draw light outlines around each 1.75\" x 2/3\" label (useful for plain-paper alignment tests)",
    )
    parser.add_argument("--x-offset", type=float, default=0.0, help="Horizontal calibration nudge in inches")
    parser.add_argument("--y-offset", type=float, default=0.0, help="Vertical calibration nudge in inches")
    parser.add_argument(
        "--qr-error",
        choices=["L", "M", "Q", "H"],
        default="Q",
        help="QR error correction level (default: Q = 25%%)",
    )

    args = parser.parse_args()
    count = args.count if args.count is not None else args.sheets * STICKERS_PER_SHEET - args.skip
    if count < 1:
        raise SystemExit("Error: resulting sticker count must be >= 1")

    end = args.start + count - 1
    out = args.output or Path(f"avery-5195-{format_asset_id(args.start)}-to-{format_asset_id(end)}.pdf")

    pages = generate_pdf(
        output_path=out,
        start=args.start,
        count=count,
        skip=args.skip,
        cut_lines=not args.no_cut_lines,
        show_outlines=args.show_outlines,
        x_offset_in=args.x_offset,
        y_offset_in=args.y_offset,
        qr_error=args.qr_error,
    )
    print(
        f"Generated {out} ({pages} page(s), {count} stickers: "
        f"{format_asset_id(args.start)} .. {format_asset_id(end)})"
    )


if __name__ == "__main__":
    main()
