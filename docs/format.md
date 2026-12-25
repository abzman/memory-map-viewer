# Map file format

One YAML or JSON file describes the memory and port maps of a machine. All three
tools use it: [memmap.py](../svg-renderer/) and
[memmap_html.py](../html-viewer/) read it, and
[mame2memmap.py](../mame-converter/) writes it. See [examples](../examples/) for
finished files.

## The idea

A file holds one or more **figures**. A figure is a row of **columns**. A column
is a stack of **blocks**. That is the whole model:

- another configuration is another column
- a zoomed section is a column with `zoom`
- a port map is a figure with `space: ports`
- the bits of a port are a column with `space: bits`

A complete file:

```yaml
title: "My Z80 Board"
columns:
  - id: MAP
    gap_label: UNUSED
    blocks:
      - {range: E000-FFFF, label: VIDEO RAM}
      - {range: 0100-1FFF, label: ROM}
      - {range: 0000-00FF, label: RESTARTS}
  - id: LOW
    heading: PAGE ZERO
    zoom: MAP@0000-00FF
    blocks:
      - {range: 0066-00FF, label: NMI HANDLER}
      - {range: 0000-0065, label: RST VECTORS}
```

## Addresses

- Addresses are always hexadecimal: `E000`, `$E000`, `0xE000` and `E000H` are
  the same. Bit numbers are decimal.
- YAML files are read so that a bare `1000` stays hexadecimal 1000. In JSON,
  put addresses in quotes. The script rejects bare numbers there.
- A block has `range: E000-EFFF`, `range: FE` for one address, or `start` with
  `end` or `size`. Sizes are decimal (`4K`, `112`) or `0x70`.

## Figure

| Key | Meaning |
|---|---|
| `id` | Used in the output file name and by `--figure` |
| `title` | Caption under the figure |
| `space` | `memory` (16 bits, default), `ports` (8 bits) or `bits` (0-7) |
| `address_bits` | Override the width, e.g. 18, or 16 for fully decoded Z80 ports |
| `range` | Part of the address space to show |
| `height` | Drawing height; grows if the content needs more |
| `columns` | The columns, left to right |
| `groups` | Braces underneath: `{columns: [A, B], label: ...}` |
| `spacing` | Space between columns that have no connectors |
| `style` | `font`, `ink`, `paper`, `stroke`, `label_size`, `address_size` |

A file with one figure can put these keys at the top level. A file with several
lists them under `figures:`. Top-level `machine` and `sources` are not drawn, but
the HTML viewer shows them. Any key starting with `x-` is ignored, which is handy
for YAML anchors.

## Column

| Key | Meaning |
|---|---|
| `id` | Name used by `zoom`, `to`, `groups` and so on |
| `heading`, `footer` | Text above and below |
| `layout` | `scale` (heights follow size) or `even` (every block readable). Memory defaults to `scale`; zooms, ports and bits default to `even` |
| `blocks` | See below |
| `gaps`, `gap_label` | Outline of unused addresses (`dashed`, `solid`, `none`) and their label |
| `addresses` | `left`, `right`, `both`, `none`, or the detailed form below |
| `zoom` | See below |
| `inset_in`, `top` | Float this column inside another, starting at address `top` |
| `below` | Stack this column under another one |
| `space`, `address_bits`, `range` | Give the column its own address space or range |
| `cells` | Headings for split blocks, e.g. `[READ, WRITE]` |
| `notes` | `[{at: F000, text: ...}]`, set beside the column with a brace |
| `width` | Width of the column. The default is 118, or 118 for each part of a split column, and more if a long word needs it |
| `row_height` | Least height of a row in an `even` column. The default is 46 for memory and 34 for ports and bits |
| `align` | `top`, `center` or `bottom`: where an `even` column sits when it is shorter than the figure. By default a zoom sits level with what it expands, and other columns are centred. No effect if the column has unused addresses to stretch, or uses `inset_in` or `below` |
| `notes_side` | `auto` (default), `left` or `right`. `auto` picks the side without addresses |
| `note_width` | Width at which notes wrap; the default is 150 |

Widths and heights are in SVG units, the same as the figure's `height`.

Detailed addresses: `{left: {}, right: {offset: 4000}}` labels both sides and
adds 4000 on the right. Each side takes `style` (`boundary`, `range` or
`ruler`), `step` (makes a ruler), `offset`, `prefix` and `suffix`.

## Block

| Key | Meaning |
|---|---|
| `range`, or `start` with `end`/`size` | Where it is |
| `label` | Text; it wraps by itself, and `"\n"` forces a break |
| `read`, `write` | Split the block in two; use `null` for no function |
| `cells` | The same, for headings of your own |
| `style` | `solid`, `dashed`, `hatched` (mirrors) or `blank` |
| `fill` | Any SVG colour |
| `note` | Text beside the block |
| `to` | Arrow to another column, e.g. `PHYS@20000-23FFF` |
| `arrow` | `solid`, `dashed` or `none` (they alternate by default) |
| `repeat` | `{count: 8, step: 0x10, first: 0}`; `{n}` in the label is the number. `step` is a size |
| `height` | Row height in an `even` column |
| `description` | Longer text for the HTML viewer |

In a `scale` column blocks may overlap, and later ones are drawn on top. Blocks
too small to see are drawn a few points high. Blocks too small to label give a
warning, unless another column zooms in on them.

## Zoom

- `zoom: B` draws an arrow from each block to the same address in column B.
- `zoom: B@0000-03FF` draws dashed lines from that range of B to the whole
  column. The two columns may use different address spaces, so
  `zoom: PORTS@FE` can expand one port into its bits.
- `zoom: [{of: C}, {of: D, offset: 4000}]` points one detail box at two
  configurations. `connector` can be `arrows`, `funnel` or `none`.

Connectors do not route around a column in between, so put a zoom next to the
column it expands.

## Extra keys for the viewer

`memmap.py` accepts these and leaves them out of the drawing.

| Key | On | Meaning |
|---|---|---|
| `description` | figure, column, block | Longer text. Web addresses become links |
| `name` | column | A clearer name than a heading like "B" |
| `option` | zoomed column | This column is one setting of the named switch |
| `bank` | zoomed column | Its blocks are what the named bank can show |
| `same_at` | `option` column | `{NAME: 4000-7FFF}`: another switch offers the same there |

Without them the viewer goes by the zooms. One section of a range opens in
place. Several sections of the same range become settings of a switch. A section
with a wider address space becomes a bank. A section in `bits` is listed when you
click its port. A switch setting hides what was there before only where it has
blocks, unless it has a `gap_label` other than `UNCHANGED`.

A column that points at another with plain arrows (`zoom: B`), or an inset, is
not shown. Its labels are used for the strips too thin to label in the drawing.
With `gaps: none`, empty stretches read "Not covered" and are never counted as
differences.
