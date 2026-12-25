# memmap.py: vector drawings

Draws memory maps and I/O port maps as SVG, in the style of late-1970s technical
manuals. It reads [map files](../docs/format.md) in YAML or JSON.

![Sorcerer 2 memory map](../examples/hand-written/rendered/sorcerer2-memory.svg)

It works by itself: `memmap.py` is the only file you need. YAML input needs
PyYAML, and JSON input needs nothing but Python 3.8 or later.

    pip install pyyaml

From this folder:

    python memmap.py ../examples/hand-written/sorcerer.yaml
    python memmap.py ../examples/hand-written/*.yaml -o out -f svg,pdf,png

Each figure in a file becomes its own drawing, such as `sorcerer-memory.svg` and
`sorcerer-ports.svg`.

| Option | Meaning |
|---|---|
| `-o DIR` | Output folder; the default is the current one |
| `-f svg,pdf,png` | Formats to write; the default is `svg` |
| `--figure ID` | Only the figure with this `id` |
| `--check` | Check the files without writing anything |
| `--to-json` | Print the file as JSON |

## PDF and PNG

SVG needs nothing extra. For PDF and PNG, the script passes the SVG to another
program. You need only one of these. It uses the first one it finds, in this
order:

| Converter | Needs |
|---|---|
| `rsvg-convert` (part of librsvg) | To be on your PATH |
| Inkscape 1.0 or later | To be on your PATH |
| [CairoSVG](https://cairosvg.org/) | `pip install cairosvg`, and the Cairo library |

pip does not install the Cairo library, and Windows does not come with it, so
Inkscape is usually the easier choice there.

To put Inkscape on your PATH in Windows:

1. Find the folder that holds `inkscape.exe`, usually
   `C:\Program Files\Inkscape\bin`.
2. Open the Start menu, search for "environment variables" and choose "Edit
   environment variables for your account".
3. Select `Path`, choose Edit, then New, and paste in the folder. Choose OK in
   each window.
4. Open a new terminal, because ones already open keep the old PATH.

To check it, on any system:

    inkscape --version

If no converter is found, the script stops with "output needs rsvg-convert,
Inkscape or the cairosvg package".

For a version you can click through, see [html-viewer](../html-viewer/).
