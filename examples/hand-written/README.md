# Hand-written maps

Written from manuals, schematics and firmware. Each file names its sources.
`rendered` has every figure as SVG, PDF and PNG.

| Map file | Machine | Shows | Drawings |
|---|---|---|---|
| [sorcerer.yaml](sorcerer.yaml) | Exidy Sorcerer | A detail box serving two configurations; ports with bit detail | [memory](rendered/sorcerer-memory.svg), [ports](rendered/sorcerer-ports.svg) |
| [sorcerer2.yaml](sorcerer2.yaml) | Exidy Sorcerer 2 | Overlapping optional ROM PACs | [memory](rendered/sorcerer2-memory.svg), [ports](rendered/sorcerer2-ports.svg) |
| [cyberamic.yaml](cyberamic.yaml) | Pizza Time Theatre Cyberamic Control Center | 6502 with mirrors, two board revisions, chained zooms, device registers | [memory](rendered/cyberamic-memory.svg), [registers](rendered/cyberamic-registers.svg) |
| [advantage.yaml](advantage.yaml) | North Star Advantage | Bank-switched Z80 with 64K windows onto a 256K space; stacked port zooms | [memory](rendered/advantage-memory.svg), [ports](rendered/advantage-ports.svg) |

[advantage.json](advantage.json) is `advantage.yaml` as JSON.

The Sorcerer and Advantage are also in [../mame](../mame/), converted from their
MAME drivers.
