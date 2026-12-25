# Examples

- **[hand-written](hand-written/)**: four machines, written by hand. Start here
  to learn the [format](../docs/format.md).
- **[mame](mame/)**: 24 arcade games, computers and consoles, converted from MAME.
- **[maps.html](maps.html)**: all of them in the
  [interactive viewer](../html-viewer/). Download it and open it in a browser.

To rebuild everything you need PyYAML, and a
[converter for PDF and PNG](../svg-renderer/README.md#pdf-and-png) such as Inkscape on your
PATH. To do without the converter, leave out the `-f` options, which makes only
SVG. From the top of the repository:

    python svg-renderer/memmap.py examples/hand-written/*.yaml -o examples/hand-written/rendered -f svg,pdf,png
    python svg-renderer/memmap.py examples/mame/*.yaml -o examples/mame/rendered -f svg,pdf
    python html-viewer/memmap_html.py examples/hand-written/*.yaml examples/mame/*.yaml -o examples/maps.html -t "Memory and Port Maps"
