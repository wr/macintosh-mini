# Macintosh Mini GPIO interposer

<img alt="Interposer, screen side" src="./maclock-interposer.png" width="400" /> <img alt="Interposer, Pi side" src="./maclock-interposer-back.png" width="400" />

A 52.1 × 27.4 mm, 2-layer, 1.6 mm thick KiCad 10 board that sits between the Raspberry Pi (a Zero 2 W or a 3 A+) and the Waveshare 2.8" DPI display. Order it fully assembled — no soldering, and no bent, cut, or desoldered pins on the Pi.

Current revision: 2027.01, for the rev 2027.01 [main board](../maclock-pcb/). **It hasn't been built or tested yet.** The two revisions don't mix, because their link pins differ: with a rev 2026.11 main board, use the 2026.11 interposer at commit [`e557f70`](https://github.com/wr/macintosh-mini/tree/e557f70d8a1d978d0e488f638d03199df252ab32/maclock-interposer).

An SMD pin header on top plugs into the display and an SMD socket underneath plugs onto the Pi. The socket sits 6 mm lower than the header, so a Pi 3 A+ (65 × 56 mm) fits under the handle at the top of the Maclock's rear shell (checked in the shell). 35 pins run from one to the other, one via each. Header pins 13, 19, 23, 35 and 37 connect to the Pi side **only** and never reach the display. Four of them, plus 5V and GND, come out on a straight 1×8 female socket (J2) on the screen side at the GPIO 21 end. J2 plugs straight onto pins 3 to 10 of the main board's 10-pin `Link` header, so its pin 1 (SDA) sits at the end away from GPIO 21 and lands on the header's pin 3. The header's pins 1 and 2, the rear socket's USB data pair, stand free beside J2: they are for the ESP32-P4 build, so on a Pi the rear USB-C socket is power only. A straight 8-way male-to-female Dupont cable works too. Pin 37 (GPIO 26) is unused.

The display uses the Pi's hardware I²C pins for its sync signals, so the Pi reaches the main board's input chip over a software I²C bus on GPIO 10 and 11. Three resistors on the Pi side complete the link. R1 and R2 pull SDA and SCL up to the Pi's 3.3 V. R3 pulls up INT, which the main board's input chip only ever pulls low. The main board has none of these, because the ESP32-P4 build brings its own. The Pi's own pull-up or pull-down on GPIO 10, 11 and 27 should be switched off in software.

The board is drawn the way it sits in the Maclock: Pi mounted upside-down, seen from the screen. Order it **1.6 mm thick**, with **red solder mask and white silkscreen** like the 2027.01 main board, so it can't be paired with a blue 2026.11 board by mistake. On the screen side, THIS SIDE FACING SCREEN sits on a white label and the rest of the silk is plain white. Branding is on the Pi side, and J2's pin labels are on both sides.

| J2 pin | Main board `Link` pin | Silk | Net   | Pi header pin | GPIO |
| ------ | --------------------- | ---- | ----- | ------------- | ---- |
| 1      | 3 | SDA  | SDA   | 19            | 10   |
| 2      | 4 | SCL  | SCL   | 23            | 11   |
| 3      | 5 | GND  | GND   | all GNDs      | —    |
| 4      | 6 | 5V   | 5V    | 2, 4          | —    |
| 5      | 7 | 5V   | 5V    | 2, 4          | —    |
| 6      | 8 | GND  | GND   | all GNDs      | —    |
| 7      | 9 | INT  | INT   | 13            | 27   |
| 8      | 10 | AUD  | AUDIO | 35            | 19   |

## Bill of materials

| Ref | Qty | Part                                                                  | LCSC                                                                  | Notes                                             |
| --- | --- | --------------------------------------------------------------------- | --------------------------------------------------------------------- | ------------------------------------------------- |
| J1  | 1   | 2×20 female socket, 2.54 mm, SMD, 7.1 mm, two locating pegs — Liansheng `FH-00148` | [`C2685092`](https://www.lcsc.com/product-detail/C2685092.html) | **Bottom** side, plugs onto the Pi. LCSC had 3,698 in stock on 2026-11-28 |
| J3  | 1   | 2×20 pin header, 2.54 mm, SMD, 3 mm pins, two locating pegs — Liansheng `PH-00695` | [`C2685180`](https://www.lcsc.com/product-detail/C2685180.html) | Top side, plugs into the display. LCSC had 650 in stock on 2026-11-29 |
| J2  | 1   | 1×8 female header (socket), 2.54 mm, 3.55 mm, THT — XFCN `PM254V-11-08-H355-U` | [`C55595096`](https://www.lcsc.com/product-detail/C55595096.html) | Top (screen) side. LCSC had 490 in stock on 2026-11-29 |
| R1, R2 | 2 | 2.2 kΩ ±1% 0402 — UNI-ROYAL `0402WGF2201TCE`                          | [`C25879`](https://www.lcsc.com/product-detail/C25879.html)           | Bottom side. I²C pull-ups on SDA and SCL          |
| R3  | 1   | 10 kΩ ±1% 0402 — UNI-ROYAL `0402WGF1002TCE`                            | [`C25744`](https://www.lcsc.com/product-detail/C25744.html)           | Bottom side. Pull-up on INT                       |

Both sides carry parts, so order two-sided assembly. J1's and J3's footprints (in `maclock-interposer.pretty`) follow their datasheets. J1 has 2.3 × 1.02 mm pads and two 1.2 mm holes for its pegs. J3 has 3.37 × 1.02 mm pads and two 1.8 mm holes for its pegs. Neither part's pegs come out the far side: J1's are 1.4 mm long and J3's reach about 1 mm into the board.

The display's own socket is only 3.9 mm tall, so J3 has 3 mm pins: they go all the way in and the display sits flat on J3. A header with the usual 6 mm pins bottoms out on the display's board instead, with about 2 mm of bare pin showing.

## Use

Stack Pi → interposer → display, with the side marked `THIS SIDE FACING SCREEN` toward the display. Plug J2 onto the main board's `Link` header with `SDA` (J2's square pad) on `SDA`, leaving the header's `D+` and `D−` pins free. Each side's labels then line up with the other's.

The interposer adds about 11.2 mm between the Pi and the display (7.1 mm socket + 1.6 mm PCB + 2.54 mm for J3's plastic, which rests on the display's socket). The Pi sits 6 mm lower than the display's socket, so a Pi 3 A+ ends about 2.5 mm above the display's top edge and a Zero 2 W about 23.5 mm below it. The board reaches 4.2 mm past the Pi's header edge. It has no screw holes. Two printed [spacers](../maclock-pi-spacer/) screw into the Pi's top mounting holes and rest on the back of the display, so the Pi is held at both ends. J2 stands 3.55 mm off the screen side. The main board's back sits about 1.2 mm in front of the display's board, so its link header (4 mm pins) goes 2.4 mm into J2, with about 1.6 mm of pin showing. A Dupont plug in J2 points toward the display; check it against your case and the display board.

## License

CERN-OHL-S-2.0, same as the [main board](../maclock-pcb/README.md#license) — see [`LICENSE`](./LICENSE).
