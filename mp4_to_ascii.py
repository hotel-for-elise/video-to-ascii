#!/usr/bin/env python3
"""
mp4_to_ascii.py — Convert MP4 video to ASCII art

Run without arguments to open the GUI.

Usage (CLI):
  python mp4_to_ascii.py input.mp4 [options]

Output formats:
  .html  — Animated ASCII in your browser (opens automatically)
  .mp4   — ASCII rendered as a video file

Options:
  --width INT       Characters wide              (default: 120)
  --height INT      Characters tall              (default: 40)
  --font-size INT   Text size in pixels          (default: 12)
  --color           Color output (default is B&W)
  --output PATH     Output file (.html or .mp4)
  --chars STR       ASCII ramp, light→dark       (default: built-in 10-char ramp)
  --fps FLOAT       Output FPS; source FPS used if omitted
  --max-frames INT  Process only first N frames  (useful for testing)
"""

import argparse
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from types import SimpleNamespace

try:
    import cv2
except ImportError:
    sys.exit("Missing: opencv-python  →  pip install opencv-python")

try:
    import numpy as np
except ImportError:
    sys.exit("Missing: numpy  →  pip install numpy")

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("Missing: Pillow  →  pip install Pillow")

# ---------------------------------------------------------------------------
# ASCII character ramp (index 0 = lightest, last index = darkest)
# ---------------------------------------------------------------------------
DEFAULT_CHARS = " .:-=+*#%@"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Convert MP4 to ASCII art (HTML animation or MP4 video)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("input", nargs="?", default=None, help="Input .mp4 file (omit to open GUI)")
    p.add_argument("--width", type=int, default=120, metavar="INT")
    p.add_argument("--height", type=int, default=40, metavar="INT")
    p.add_argument("--font-size", type=int, default=12, metavar="INT")
    p.add_argument("--color", action="store_true")
    p.add_argument("--output", default=None, metavar="PATH")
    p.add_argument("--chars", default=DEFAULT_CHARS, metavar="STR")
    p.add_argument("--fps", type=float, default=None, metavar="FLOAT")
    p.add_argument("--max-frames", type=int, default=None, metavar="INT")
    return p.parse_args()


# ---------------------------------------------------------------------------
# Core: frame → ASCII rows
# ---------------------------------------------------------------------------

def brightness_to_char(brightness: int, chars: str) -> str:
    idx = int(brightness / 255 * (len(chars) - 1))
    return chars[idx]


def frame_to_ascii(
    frame_bgr: np.ndarray,
    width: int,
    height: int,
    color: bool,
    chars: str,
) -> list[list[tuple]]:
    """Return list-of-rows, each row is list of (char, color_or_None)."""
    img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
    img = img.resize((width, height), Image.LANCZOS)
    gray = np.array(img.convert("L"))

    if color:
        rgb = np.array(img)
        return [
            [
                (brightness_to_char(gray[y, x], chars),
                 (int(rgb[y, x, 0]), int(rgb[y, x, 1]), int(rgb[y, x, 2])))
                for x in range(width)
            ]
            for y in range(height)
        ]
    else:
        return [
            [(brightness_to_char(gray[y, x], chars), None) for x in range(width)]
            for y in range(height)
        ]


# ---------------------------------------------------------------------------
# HTML output
# ---------------------------------------------------------------------------

def _escape_html(ch: str) -> str:
    return ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _escape_js_template(s: str) -> str:
    return s.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")


def rows_to_html_string(rows: list[list[tuple]], color: bool) -> str:
    parts: list[str] = []
    for row in rows:
        for char, col in row:
            esc = _escape_html(char)
            if col:
                r, g, b = col
                parts.append(f'<span style="color:rgb({r},{g},{b})">{esc}</span>')
            else:
                parts.append(esc)
        parts.append("\n")
    return "".join(parts)


def build_html(all_rows: list, fps: float, font_size: int) -> str:
    interval_ms = max(1, int(1000 / fps))
    js_frames = ",\n".join(
        "`" + _escape_js_template(s) + "`" for s in all_rows
    )
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>ASCII Video</title>
<style>
  body {{
    background: #000;
    margin: 0;
    padding: 16px;
  }}
  pre {{
    font-family: 'Courier New', Courier, monospace;
    font-size: {font_size}px;
    line-height: 1;
    white-space: pre;
    color: #fff;
    margin: 0;
  }}
</style>
</head>
<body>
<pre id="v"></pre>
<script>
const frames = [
{js_frames}
];
let i = 0;
const el = document.getElementById('v');
function tick() {{ el.innerHTML = frames[i]; i = (i + 1) % frames.length; }}
tick();
setInterval(tick, {interval_ms});
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Video output helpers
# ---------------------------------------------------------------------------

FONT_SEARCH_PATHS = [
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/cour.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
]


def load_font(font_size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_SEARCH_PATHS:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, font_size)
            except Exception:
                continue
    print("Warning: no TrueType monospace font found; using PIL default bitmap font.")
    return ImageFont.load_default()


def measure_char(font) -> tuple[int, int]:
    probe = Image.new("RGB", (200, 200))
    draw = ImageDraw.Draw(probe)
    bbox = draw.textbbox((0, 0), "W", font=font)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def rows_to_image(
    rows: list[list[tuple]],
    font,
    char_w: int,
    char_h: int,
) -> np.ndarray:
    h, w = len(rows), len(rows[0]) if rows else 0
    img = Image.new("RGB", (w * char_w, h * char_h), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    for y, row in enumerate(rows):
        for x, (char, col) in enumerate(row):
            fill = col if col else (255, 255, 255)
            draw.text((x * char_w, y * char_h), char, font=font, fill=fill)
    return np.array(img)


# ---------------------------------------------------------------------------
# Core conversion (shared by CLI and GUI)
# ---------------------------------------------------------------------------

def run_conversion(args, log=print) -> str:
    """Run the conversion with an args namespace. log() receives progress strings.
    Returns the output path on success, raises on error."""

    if not os.path.exists(args.input):
        raise FileNotFoundError(f"File not found: {args.input}")

    base = os.path.splitext(args.input)[0]
    out_path = args.output or (base + "_ascii.html")
    out_ext = os.path.splitext(out_path)[1].lower()

    if out_ext not in (".html", ".mp4"):
        raise ValueError("Output must be .html or .mp4")

    cap = cv2.VideoCapture(args.input)
    src_fps: float = cap.get(cv2.CAP_PROP_FPS) or 30.0
    fps = args.fps if args.fps else src_fps
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_step = max(1, round(src_fps / fps))

    log(f"Input       : {args.input}")
    log(f"Grid        : {args.width}w × {args.height}h chars")
    log(f"Font size   : {args.font_size}px")
    log(f"Color       : {'yes' if args.color else 'no (B&W)'}")
    log(f"FPS         : {fps:.1f} (source: {src_fps:.1f}, step: {frame_step})")
    log(f"Output      : {out_path}")
    log("")

    if out_ext == ".html":
        html_frame_strings: list[str] = []
        frame_idx = 0
        processed = 0

        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if args.max_frames and processed >= args.max_frames:
                break
            if frame_idx % frame_step == 0:
                rows = frame_to_ascii(frame, args.width, args.height, args.color, args.chars)
                html_frame_strings.append(rows_to_html_string(rows, args.color))
                processed += 1
                log(f"  Frame {processed:>5} / ~{total_frames // frame_step}")
            frame_idx += 1

        cap.release()
        log(f"Building HTML ({len(html_frame_strings)} frames)...")
        html = build_html(html_frame_strings, fps, args.font_size)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        size_mb = os.path.getsize(out_path) / 1_048_576
        log(f"Saved: {out_path}  ({size_mb:.1f} MB)")
        log("Open the file in your browser to play it.")

        if sys.platform == "win32":
            os.startfile(out_path)

    elif out_ext == ".mp4":
        font = load_font(args.font_size)
        char_w, char_h = measure_char(font)
        out_w = args.width * char_w
        out_h = args.height * char_h
        log(f"Output resolution: {out_w}×{out_h}px")

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(out_path, fourcc, fps, (out_w, out_h))

        frame_idx = 0
        processed = 0

        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if args.max_frames and processed >= args.max_frames:
                break
            if frame_idx % frame_step == 0:
                rows = frame_to_ascii(frame, args.width, args.height, args.color, args.chars)
                out_frame = rows_to_image(rows, font, char_w, char_h)
                writer.write(cv2.cvtColor(out_frame, cv2.COLOR_RGB2BGR))
                processed += 1
                log(f"  Frame {processed:>5} / ~{total_frames // frame_step}")
            frame_idx += 1

        cap.release()
        writer.release()
        size_mb = os.path.getsize(out_path) / 1_048_576
        log(f"Saved: {out_path}  ({size_mb:.1f} MB)")

    return out_path


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MP4 to ASCII Converter")
        self.resizable(False, False)
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # ── Input file ──────────────────────────────────────────────────────
        file_frame = ttk.LabelFrame(self, text="Input / Output", padding=8)
        file_frame.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))

        ttk.Label(file_frame, text="Input MP4:").grid(row=0, column=0, sticky="w", **pad)
        self.input_var = tk.StringVar()
        ttk.Entry(file_frame, textvariable=self.input_var, width=48).grid(row=0, column=1, **pad)
        ttk.Button(file_frame, text="Browse…", command=self._browse_input).grid(row=0, column=2, **pad)

        ttk.Label(file_frame, text="Output file:").grid(row=1, column=0, sticky="w", **pad)
        self.output_var = tk.StringVar()
        ttk.Entry(file_frame, textvariable=self.output_var, width=48).grid(row=1, column=1, **pad)
        ttk.Button(file_frame, text="Browse…", command=self._browse_output).grid(row=1, column=2, **pad)
        ttk.Label(file_frame, text="(leave blank for <input>_ascii.html)", foreground="gray").grid(
            row=2, column=1, sticky="w", padx=8)

        # ── Options ─────────────────────────────────────────────────────────
        opt_frame = ttk.LabelFrame(self, text="Options", padding=8)
        opt_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=4)

        def lbl(text, r, c):
            ttk.Label(opt_frame, text=text).grid(row=r, column=c, sticky="w", **pad)

        lbl("Width (chars):", 0, 0)
        self.width_var = tk.IntVar(value=120)
        ttk.Spinbox(opt_frame, from_=20, to=400, textvariable=self.width_var, width=7).grid(row=0, column=1, **pad)

        lbl("Height (chars):", 0, 2)
        self.height_var = tk.IntVar(value=40)
        ttk.Spinbox(opt_frame, from_=5, to=200, textvariable=self.height_var, width=7).grid(row=0, column=3, **pad)

        lbl("Font size (px):", 1, 0)
        self.font_size_var = tk.IntVar(value=12)
        ttk.Spinbox(opt_frame, from_=4, to=48, textvariable=self.font_size_var, width=7).grid(row=1, column=1, **pad)

        lbl("FPS (blank = source):", 1, 2)
        self.fps_var = tk.StringVar(value="")
        ttk.Entry(opt_frame, textvariable=self.fps_var, width=7).grid(row=1, column=3, **pad)

        lbl("Max frames (blank = all):", 2, 0)
        self.max_frames_var = tk.StringVar(value="")
        ttk.Entry(opt_frame, textvariable=self.max_frames_var, width=7).grid(row=2, column=1, **pad)

        lbl("ASCII chars:", 2, 2)
        self.chars_var = tk.StringVar(value=DEFAULT_CHARS)
        ttk.Entry(opt_frame, textvariable=self.chars_var, width=16).grid(row=2, column=3, **pad)

        self.color_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt_frame, text="Color output", variable=self.color_var).grid(
            row=3, column=0, columnspan=2, sticky="w", **pad)

        # ── Convert button ───────────────────────────────────────────────────
        self.convert_btn = ttk.Button(self, text="Convert", command=self._start_conversion)
        self.convert_btn.grid(row=2, column=0, pady=8)

        # ── Log ─────────────────────────────────────────────────────────────
        log_frame = ttk.LabelFrame(self, text="Progress", padding=8)
        log_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 12))

        self.log_box = scrolledtext.ScrolledText(log_frame, width=70, height=12,
                                                  state="disabled", font=("Courier New", 9))
        self.log_box.pack()

        self._log_queue: queue.Queue[str | None] = queue.Queue()
        self._poll_log()

    def _browse_input(self):
        path = filedialog.askopenfilename(
            title="Select input MP4",
            filetypes=[("MP4 video", "*.mp4"), ("All files", "*.*")],
        )
        if path:
            self.input_var.set(path)
            if not self.output_var.get():
                base = os.path.splitext(path)[0]
                self.output_var.set(base + "_ascii.html")

    def _browse_output(self):
        path = filedialog.asksaveasfilename(
            title="Save output as",
            defaultextension=".html",
            filetypes=[("HTML animation", "*.html"), ("MP4 video", "*.mp4")],
        )
        if path:
            self.output_var.set(path)

    def _log(self, text: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _poll_log(self):
        try:
            while True:
                msg = self._log_queue.get_nowait()
                if msg is None:
                    self.convert_btn.configure(state="normal")
                else:
                    self._log(msg)
        except queue.Empty:
            pass
        self.after(100, self._poll_log)

    def _start_conversion(self):
        input_path = self.input_var.get().strip()
        if not input_path:
            messagebox.showerror("No input", "Please select an input MP4 file.")
            return

        fps_raw = self.fps_var.get().strip()
        max_frames_raw = self.max_frames_var.get().strip()

        try:
            fps_val = float(fps_raw) if fps_raw else None
            max_frames_val = int(max_frames_raw) if max_frames_raw else None
        except ValueError:
            messagebox.showerror("Invalid input", "FPS and Max frames must be numbers.")
            return

        args = SimpleNamespace(
            input=input_path,
            output=self.output_var.get().strip() or None,
            width=self.width_var.get(),
            height=self.height_var.get(),
            font_size=self.font_size_var.get(),
            color=self.color_var.get(),
            chars=self.chars_var.get() or DEFAULT_CHARS,
            fps=fps_val,
            max_frames=max_frames_val,
        )

        self.convert_btn.configure(state="disabled")
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        def worker():
            try:
                run_conversion(args, log=self._log_queue.put)
                self._log_queue.put("Done!")
            except Exception as exc:
                self._log_queue.put(f"ERROR: {exc}")
            finally:
                self._log_queue.put(None)  # signal completion

        threading.Thread(target=worker, daemon=True).start()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    args = parse_args()

    if args.input is None:
        App().mainloop()
        return

    if not os.path.exists(args.input):
        sys.exit(f"Error: file not found — {args.input}")

    try:
        run_conversion(args)
    except Exception as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
