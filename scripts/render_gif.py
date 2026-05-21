"""Render `scripts/demo.gif` from the governed_sql CLI demo.

Self-contained: it runs the real CLI pipeline, captures its coloured output,
and draws terminal-style frames with Pillow. No browser or external recorder
needed.

    pip install pillow
    python scripts/render_gif.py
"""

from __future__ import annotations

import io
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from governed_sql import cli, database  # noqa: E402

# --- Theme -----------------------------------------------------------------
BG = (13, 17, 23)
COLORS = {
    "default": (201, 209, 217),
    "red": (255, 123, 114),
    "green": (63, 185, 80),
    "yellow": (210, 168, 60),
    "cyan": (88, 166, 255),
    "grey": (125, 133, 144),
    "bold": (240, 246, 252),
}
ANSI_COLORS = {"31": "red", "32": "green", "33": "yellow", "36": "cyan", "90": "grey"}
ANSI_RE = re.compile(r"\033\[([0-9;]*)m")

# Glyphs not guaranteed in the render font are swapped for safe equivalents.
GLYPH_SUBS = {"✓": "+", "✗": "x", "⚠": "!"}

FONT_SIZE = 19
TITLE_SIZE = 32
PAD = 30
WRAP_COLS = 96
LINE_H = 26

FONT = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", FONT_SIZE)
FONT_B = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", FONT_SIZE)
FONT_TITLE = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", TITLE_SIZE)
CHAR_W = FONT.getlength("M")

GIF_QUERIES = [
    "show daily yield for line L-200 from 2026-04-05 to 2026-04-12",
    "list temperature measurement readings for line L-200 from 2026-04-01 to 2026-04-09",
    "should we halt line L-200? pull its temperature measurement readings "
    "from 2026-04-01 to 2026-04-09",
    "run a scrap rate analysis for line L-200 from 2026-04-01 to 2026-04-30",
]


def capture(query: str) -> str:
    """Run one CLI query and return its coloured (ANSI) output."""
    cli._USE_COLOR = True
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        cli.run_query(query)
    text = buffer.getvalue()
    for bad, good in GLYPH_SUBS.items():
        text = text.replace(bad, good)
    return text


def to_cells(text: str) -> list[list[tuple]]:
    """Parse ANSI text into lines of (char, color, bold) cells."""
    lines: list[list[tuple]] = []
    color, bold = "default", False
    for raw in text.split("\n"):
        cells: list[tuple] = []
        pos = 0
        for match in ANSI_RE.finditer(raw):
            for ch in raw[pos:match.start()]:
                cells.append((ch, color, bold))
            for code in (match.group(1) or "0").split(";"):
                if code in ("", "0"):
                    color, bold = "default", False
                elif code == "1":
                    bold = True
                elif code in ANSI_COLORS:
                    color = ANSI_COLORS[code]
            pos = match.end()
        for ch in raw[pos:]:
            cells.append((ch, color, bold))
        lines.append(cells)
    return lines


def wrap(cells: list[tuple], width: int, indent: int = 4) -> list[list[tuple]]:
    """Word-wrap one styled line to `width` columns."""
    if len(cells) <= width:
        return [cells]
    pad = [(" ", "default", False)] * indent
    tokens: list[list] = []           # runs of space / non-space cells
    for cell in cells:
        is_space = cell[0] == " "
        if tokens and tokens[-1][1] == is_space:
            tokens[-1][0].append(cell)
        else:
            tokens.append([[cell], is_space])

    out: list[list[tuple]] = []
    line: list[tuple] = []
    for run, is_space in tokens:
        if len(line) + len(run) <= width:
            line += run
        elif len(run) > width - indent:        # token longer than a line
            if line:
                out.append(line)
            chunk, line = run, list(pad)
            while len(line) + len(chunk) > width:
                take = width - len(line)
                out.append(line + chunk[:take])
                chunk, line = chunk[take:], list(pad)
            line += chunk
        else:
            if line:
                out.append(line)
            line = list(pad) + (run if not is_space else [])
    if line:
        out.append(line)
    return out


def build_scene(text: str) -> list[list[tuple]]:
    """Captured output -> wrapped styled lines, trailing blanks trimmed."""
    lines: list[list[tuple]] = []
    for cells in to_cells(text):
        lines.extend(wrap(cells, WRAP_COLS))
    while lines and not lines[-1]:
        lines.pop()
    return lines


def draw_frame(lines: list[list[tuple]], size: tuple[int, int]) -> Image.Image:
    img = Image.new("RGB", size, BG)
    draw = ImageDraw.Draw(img)
    y = PAD
    for line in lines:
        x = float(PAD)
        i = 0
        while i < len(line):
            _, color, bold = line[i]
            j = i
            while j < len(line) and line[j][1] == color and line[j][2] == bold:
                j += 1
            text = "".join(c[0] for c in line[i:j])
            fill = COLORS["bold"] if (bold and color == "default") else COLORS[color]
            draw.text((x, y), text, font=FONT_B if bold else FONT, fill=fill)
            x += CHAR_W * len(text)
            i = j
        y += LINE_H
    return img


def title_frame(size: tuple[int, int]) -> Image.Image:
    img = Image.new("RGB", size, BG)
    draw = ImageDraw.Draw(img)
    line1 = "Governed Text-to-SQL"
    line2 = "templates + a multi-rule validator + a full audit log"
    w1 = FONT_TITLE.getlength(line1)
    w2 = FONT.getlength(line2)
    cy = size[1] // 2
    draw.text(((size[0] - w1) / 2, cy - 46), line1,
              font=FONT_TITLE, fill=COLORS["bold"])
    draw.text(((size[0] - w2) / 2, cy + 6), line2,
              font=FONT, fill=COLORS["grey"])
    return img


def main() -> None:
    database.bootstrap()
    scenes = [build_scene(capture(q)) for q in GIF_QUERIES]

    max_cols = max((len(ln) for sc in scenes for ln in sc), default=WRAP_COLS)
    max_rows = max(len(sc) for sc in scenes)
    size = (int(PAD * 2 + max_cols * CHAR_W), PAD * 2 + max_rows * LINE_H)

    frames: list[Image.Image] = []
    durations: list[int] = []

    frames.append(title_frame(size))
    durations.append(1900)

    for scene in scenes:
        for end in range(3, len(scene), 5):           # progressive reveal
            frames.append(draw_frame(scene[:end], size))
            durations.append(80)
        frames.append(draw_frame(scene, size))        # settled, held
        durations.append(2900)

    out = REPO_ROOT / "scripts" / "demo.gif"
    palette_frames = [f.convert("P", palette=Image.ADAPTIVE, colors=128)
                      for f in frames]
    palette_frames[0].save(
        out, save_all=True, append_images=palette_frames[1:],
        duration=durations, loop=0, optimize=True, disposal=2,
    )
    print(f"wrote {out}  ({out.stat().st_size // 1024} KB, "
          f"{len(frames)} frames, {size[0]}x{size[1]})")


if __name__ == "__main__":
    main()
