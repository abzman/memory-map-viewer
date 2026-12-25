# mame2memmap.py: maps from MAME drivers

Reads a MAME driver's C++ source and writes a [map file](../docs/format.md) for
each machine you ask for. The result can be drawn by
[memmap.py](../svg-renderer/) or explored with
[memmap_html.py](../html-viewer/).

It works by itself: `mame2memmap.py` needs only Python 3.8 or later. You also need
the MAME source, but not a MAME build.

From this folder, with the path to your copy of the MAME source:

    python mame2memmap.py path/to/mame/src/mame/capcom/gng.cpp --list
    python mame2memmap.py path/to/mame/src/mame/capcom/gng.cpp -m gng --describe
    python ../svg-renderer/memmap.py gng.yaml
    python ../html-viewer/memmap_html.py gng.yaml

The last two commands use the other tools, which also need PyYAML
(`pip install pyyaml`).

| Option | Meaning |
|---|---|
| `-m NAME` | Machine to convert; the default is the first in the file. Repeat it for more |
| `--map maincpu-io` | Only one device (`maincpu`) or one map (`maincpu-io`) |
| `--notes` | Keep the comments beside map lines as notes |
| `--describe` | Add each block's source line as its description, for the HTML viewer |
| `--list` | List the machines in the file |
| `-o DIR` | Output folder; the default is the current one. Each machine becomes `NAME.yaml` |

It reads the C++ text and needs only Python, not a MAME build. Give it a driver
inside a MAME source tree where you can: headers, companion files and device
register maps are found from there. A lone `.cpp` works if its maps are in it.

What it follows:

- machine configurations, including ones that build on others, to find which
  CPU uses which map
- every `map(...)` line, maps that include other maps, and simple loops. Later
  lines override earlier ones, separately for reads and writes, as in MAME
- mirrors, drawn hatched. Where mirrors are scattered, each block is shown once
  with the address bits it ignores
- `memory_bank` windows and their entries, drawn at their offsets in the ROM or
  RAM behind them. Sizes come from the ROM list and the default RAM size
- `memory_view`, with one column per variant
- `address_map_bank_device`, as a figure of its own

How it lays out a map: large blocks go in a column to scale, and runs of small
ones become zoomed sections to its right. Banks and views go to its left, or
beside the zoomed section they belong to.

What it cannot see, and says so when it happens:

- decoding done inside a handler function (the Commodore 64 driver, for one)
- handlers and cartridges installed while the machine runs
- bank tables built by code it cannot work out

Labels come from the driver's identifiers, so some are terse. The YAML is meant
to be edited. [examples/mame](../examples/mame/) has 24
converted machines.
