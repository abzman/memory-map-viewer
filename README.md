# memory-map-viewer

Visualize memory maps with a standard format for generating them.

![Sorcerer 2 memory map](examples/hand-written/rendered/sorcerer2-memory.svg)

Describe a computer's memory and I/O port maps once, in a short YAML or JSON file,
then draw it or explore it. There are three tools, and each can be used without
the others:

| Folder | Tool | What it does | Needs |
|---|---|---|---|
| [svg-renderer](svg-renderer/) | `memmap.py` | Map file to SVG, PDF or PNG drawings | For PDF and PNG, a [converter](svg-renderer/README.md#pdf-and-png) |
| [html-viewer](html-viewer/) | `memmap_html.py` | Map files to one interactive HTML page | `memmap.py` |
| [mame-converter](mame-converter/) | `mame2memmap.py` | MAME driver source to map file | MAME source |

- **[docs/format.md](docs/format.md)** describes the map file.
- **[examples](examples/)** has 28 machines, with drawings and a ready-made viewer
  page.

## Quick start

    pip install -r requirements.txt
    python svg-renderer/memmap.py examples/hand-written/sorcerer.yaml -o out
    python html-viewer/memmap_html.py examples/hand-written/*.yaml -o out/maps.html

## Requirements

- Python 3.8 or later, for all three tools.
- PyYAML, for `memmap.py` and `memmap_html.py` to read YAML. JSON files do not
  need it, and neither does `mame2memmap.py`.
- For PDF and PNG drawings only: Inkscape, `rsvg-convert` or CairoSVG. Inkscape
  and `rsvg-convert` must be on your PATH.
  [How to set one up](svg-renderer/README.md#pdf-and-png). SVG drawings and the HTML
  viewer do not need one.
