# mp4_to_ascii

Convert MP4 videos into ASCII art — output as an animated HTML page or a rendered MP4 file.

## Requirements

```
pip install opencv-python numpy Pillow
```

## Usage

### GUI (recommended)

Run without arguments to open the graphical interface:

```
python mp4_to_ascii.py
```

Use **Browse…** to select your input file and configure options, then click **Convert**.

### Command line

```
python mp4_to_ascii.py input.mp4 [options]
```

| Option | Default | Description |
|---|---|---|
| `--output PATH` | `<input>_ascii.html` | Output file (`.html` or `.mp4`) |
| `--width INT` | `120` | Characters wide |
| `--height INT` | `40` | Characters tall |
| `--font-size INT` | `12` | Font size in pixels (MP4 output only) |
| `--color` | off | Enable color output |
| `--fps FLOAT` | source FPS | Output frame rate |
| `--max-frames INT` | all | Process only the first N frames |
| `--chars STR` | `" .:-=+*#%@"` | ASCII ramp from lightest to darkest |

## Output formats

- **`.html`** — Self-contained animated page. Opens in your browser automatically on Windows.
- **`.mp4`** — ASCII art rendered as a proper video file using a monospace font.

## Examples

```bash
# GUI
python mp4_to_ascii.py

# Color HTML output at a wider grid
python mp4_to_ascii.py clip.mp4 --color --width 160 --height 50

# ASCII MP4 with smaller font
python mp4_to_ascii.py clip.mp4 --output clip_ascii.mp4 --font-size 8

# Quick test with only the first 100 frames
python mp4_to_ascii.py clip.mp4 --max-frames 100
```
