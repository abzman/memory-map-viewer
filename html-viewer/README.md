# memmap_html.py: interactive viewer

Builds one HTML page from any number of [map files](../docs/format.md). You can
click blocks for details, zoom in, switch banks and compare configurations or
machines side by side. The page needs no server and no network. It has been tested
in Chrome, but not in Firefox or Safari.

[examples/maps.html](../examples/maps.html) has every example in it. Download it
and open it in a browser, because GitHub shows only its source.

This script uses `memmap.py` to read the files. In this repository it finds it in
[svg-renderer](../svg-renderer/). To use the viewer elsewhere, copy
`memmap_html.py` and `memmap.py` into the same folder. YAML input also needs
PyYAML, and all of it needs Python 3.8 or later:

    pip install pyyaml

From this folder:

    python memmap_html.py ../examples/hand-written/sorcerer.yaml
    python memmap_html.py ../examples/hand-written/*.yaml ../examples/mame/*.yaml -o maps.html

| Option | Meaning |
|---|---|
| `-o FILE` | HTML file to write; the default is the first input's name with `.html`, in the current folder |
| `-t TITLE` | Title of the page |

## Using the page

- **Pick a map** from the menu, and one or more of its columns beside "Show".
  "Add a column" brings in one from any other map.
- **Click** a block to read about it. **Double-click** to zoom in. **+** opens a
  block in place.
- **Compare**: columns with the same address space share one address axis, so a
  given address is always at the same height, and zooming or opening a block
  does it in all of them. "Zoom together" turns that off. "Mark differences"
  marks and lists them.
- **Banks and switches** become menus above a column. The **+** beside a
  column's name shows it twice, to compare two settings.
- **Readable** gives every block a legible height. **To scale** does not.
- **Find** takes a name or an address and searches every map.
- The page address keeps what you are looking at, so it can be bookmarked.

Keys: arrows move, Enter zooms in, Esc goes back, `/` finds. Ctrl and the wheel
zoom freely.

A few keys in the map file exist only for the viewer, such as `description`. They
are listed under
[extra keys for the viewer](../docs/format.md#extra-keys-for-the-viewer).
