# Machines converted from MAME

These 24 files were written by [mame2memmap.py](../../mame-converter/) with
`--describe`, so each block carries the driver line it came from. They have not
been edited. `rendered` has each map as SVG and PDF.

| Map file | Machine | MAME driver | Drawings |
|---|---|---|---|
| [a7800.yaml](a7800.yaml) | Atari 7800 (NTSC) | `src/mame/atari/a7800.cpp` | [map](rendered/a7800.svg) |
| [apple2e.yaml](apple2e.yaml) | Apple //e | `src/mame/apple/apple2e.cpp` | [map](rendered/apple2e.svg) |
| [bbcb.yaml](bbcb.yaml) | BBC Micro Model B | `src/mame/acorn/bbcb.cpp` | [map](rendered/bbcb.svg) |
| [bublbobl.yaml](bublbobl.yaml) | Bubble Bobble (Japan, Ver 0.1) | `src/mame/taito/bublbobl.cpp` | [audiocpu-program](rendered/bublbobl-audiocpu-program.svg), [maincpu-program](rendered/bublbobl-maincpu-program.svg), [subcpu-program](rendered/bublbobl-subcpu-program.svg) |
| [coleco.yaml](coleco.yaml) | ColecoVision (NTSC) | `src/mame/coleco/coleco.cpp` | [maincpu-io](rendered/coleco-maincpu-io.svg), [maincpu-program](rendered/coleco-maincpu-program.svg) |
| [contra.yaml](contra.yaml) | Contra (US / Asia, set 1) | `src/mame/konami/contra.cpp` | [audiocpu-program](rendered/contra-audiocpu-program.svg), [maincpu-program](rendered/contra-maincpu-program.svg) |
| [ddragon.yaml](ddragon.yaml) | Double Dragon (World set 1) (Technos Japan | `src/mame/technos/ddragon.cpp` | [maincpu-program](rendered/ddragon-maincpu-program.svg), [soundcpu-program](rendered/ddragon-soundcpu-program.svg), [sub-program](rendered/ddragon-sub-program.svg) |
| [esb.yaml](esb.yaml) | The Empire Strikes Back | `src/mame/atari/starwars.cpp` | [audiocpu-program](rendered/esb-audiocpu-program.svg), [maincpu-program](rendered/esb-maincpu-program.svg) |
| [ffight.yaml](ffight.yaml) | Final Fight (World, set 1) | `src/mame/capcom/cps1.cpp` | [audiocpu-program](rendered/ffight-audiocpu-program.svg), [maincpu-as_cpu_space](rendered/ffight-maincpu-as_cpu_space.svg), [maincpu-program](rendered/ffight-maincpu-program.svg) |
| [gbcolor.yaml](gbcolor.yaml) | Game Boy Color | `src/mame/nintendo/gb.cpp` | [map](rendered/gbcolor.svg) |
| [genesis.yaml](genesis.yaml) | Genesis (USA, NTSC) | `src/mame/sega/mdconsole.cpp` | [genesis_snd_z80-program](rendered/genesis-genesis_snd_z80-program.svg), [maincpu-as_cpu_space](rendered/genesis-maincpu-as_cpu_space.svg), [maincpu-program](rendered/genesis-maincpu-program.svg) |
| [gng.yaml](gng.yaml) | Ghosts'n Goblins (World? set 1) | `src/mame/capcom/gng.cpp` | [audiocpu-program](rendered/gng-audiocpu-program.svg), [maincpu-program](rendered/gng-maincpu-program.svg) |
| [joust2.yaml](joust2.yaml) | Joust 2 - Survival of the Fittest (revision 2) | `src/mame/williams/williams.cpp` | [maincpu-program](rendered/joust2-maincpu-program.svg), [soundcpu-program](rendered/joust2-soundcpu-program.svg) |
| [kaypro484.yaml](kaypro484.yaml) | Kaypro 4/84 | `src/mame/kaypro/kaypro.cpp` | [maincpu-io](rendered/kaypro484-maincpu-io.svg), [maincpu-program](rendered/kaypro484-maincpu-program.svg) |
| [lynx128k.yaml](lynx128k.yaml) | Lynx 128k | `src/mame/camputers/camplynx.cpp` | [maincpu-io](rendered/lynx128k-maincpu-io.svg), [maincpu-program](rendered/lynx128k-maincpu-program.svg) |
| [neogeo.yaml](neogeo.yaml) | Neo-Geo MV-6F | `src/mame/snk/neogeo.cpp` | [audiocpu-io](rendered/neogeo-audiocpu-io.svg), [audiocpu-program](rendered/neogeo-audiocpu-program.svg), [maincpu-program](rendered/neogeo-maincpu-program.svg) |
| [nsadvant.yaml](nsadvant.yaml) | Advantage | `src/mame/northstar/advantage.cpp` | [kbdcpu-io](rendered/nsadvant-kbdcpu-io.svg), [kbdcpu-program](rendered/nsadvant-kbdcpu-program.svg), [maincpu-io](rendered/nsadvant-maincpu-io.svg), [maincpu-program](rendered/nsadvant-maincpu-program.svg) |
| [osborne1.yaml](osborne1.yaml) | Osborne-1 | `src/mame/osborne/osborne1.cpp` | [maincpu-io](rendered/osborne1-maincpu-io.svg), [maincpu-opcodes](rendered/osborne1-maincpu-opcodes.svg), [maincpu-program](rendered/osborne1-maincpu-program.svg) |
| [pce.yaml](pce.yaml) | PC Engine | `src/mame/nec/pce.cpp` | [maincpu-io](rendered/pce-maincpu-io.svg), [maincpu-program](rendered/pce-maincpu-program.svg) |
| [sms.yaml](sms.yaml) | Master System II | `src/mame/sega/sms.cpp` | [maincpu-io](rendered/sms-maincpu-io.svg), [maincpu-program](rendered/sms-maincpu-program.svg) |
| [sorcerer.yaml](sorcerer.yaml) | Sorcerer | `src/mame/exidy/sorcerer.cpp` | [maincpu-io](rendered/sorcerer-maincpu-io.svg), [maincpu-program](rendered/sorcerer-maincpu-program.svg) |
| [spec128.yaml](spec128.yaml) | ZX Spectrum 128 | `src/mame/sinclair/spec128.cpp` | [maincpu-io](rendered/spec128-maincpu-io.svg), [maincpu-opcodes](rendered/spec128-maincpu-opcodes.svg), [maincpu-program](rendered/spec128-maincpu-program.svg) |
| [trs80m4.yaml](trs80m4.yaml) | TRS-80 Model 4 | `src/mame/trs/trs80m3.cpp` | [m4_banked_mem-banked](rendered/trs80m4-m4_banked_mem-banked.svg), [maincpu-io](rendered/trs80m4-maincpu-io.svg), [maincpu-program](rendered/trs80m4-maincpu-program.svg) |
| [wbml.yaml](wbml.yaml) | Wonder Boy: Monster Land (Japan New Ver., MC-8123, 317-0043) | `src/mame/sega/system1.cpp` | [maincpu-io](rendered/wbml-maincpu-io.svg), [maincpu-opcodes](rendered/wbml-maincpu-opcodes.svg), [maincpu-program](rendered/wbml-maincpu-program.svg), [soundcpu-program](rendered/wbml-soundcpu-program.svg) |

Some machines are incomplete. The Master System, for example, installs its
cartridge from code, and the Neo-Geo's sound bank entries could not be read. The
[converter's README](../../mame-converter/#readme) lists what it cannot see.

The descriptions quote lines from [MAME](https://github.com/mamedev/mame), which
has its own licences, stated at the top of each driver.
