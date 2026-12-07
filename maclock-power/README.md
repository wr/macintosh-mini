# Macintosh Mini power board

A 23.8 × 23.4 mm, 2-layer, 1.6 mm thick KiCad 10 board that takes the place of the Maclock's own charging board, behind the USB-C socket in the rear shell. It does two jobs the clock's board can't:

- It makes a steady 5 V for the computer, from USB when a cable is plugged in and from the cell when it isn't, and charges the cell from USB. With no cell plugged in, USB alone runs the computer.
- It passes the socket's USB data pair on to the [main board](../maclock-pcb/), which hands it to the computer. On the ESP32-P4 build that reaches the P4's own USB port, so firmware can be installed and the log read with the case closed. On the Pi build the socket is power only.

Current revision: 2027.01, for the rev 2027.01 main board. **It hasn't been built or tested yet.** Every part has an LCSC number, read on lcsc.com on 2026-12-03, except J1's, which is from search results on 2026-12-07.

One 6-wire PicoBlade lead joins it to the main board's `Power` jack, wired pin 1 to pin 1: 5V, GND, D+, D−, GND, 5V. A lead wired the other way round still lands power correctly but swaps D+ and D−, so check before buying; most cheap 1.25 mm leads don't say which way they are wired.

## How it works

- **J1** is a 16-pin upright USB-C socket, 7.46 mm tall, held by four shell legs that go right through the board. R1 and R2 (5.1 kΩ on the two CC pins) tell a charger to supply 5 V. U1 protects the data pair from static.
- **U2**, a BQ24075, takes USB in, charges the cell at about 0.49 A (set by R4), and feeds a rail called `SYS` from USB when it is there and from the cell when it is not. It limits what it draws from USB to about 1.46 A (R3). R5 stands in for the cell's temperature sensor, which the Maclock's cell doesn't have.
- **U4**, a TPS61023 boost converter, makes 5.06 V from `SYS` (set by R9/R10) and is always on. That is the 5 V the lead carries.
- **U3 and Q1** (DW01A and 8205A) disconnect the cell if it is overcharged, run flat or shorted. The Maclock's own charging board had no such protection.
- **TP1** (`PGOOD`, low while USB power is good) and **TP2** (`CHG`, low while charging) are the two round test pads in the corner, labelled `USB` and `CHG` on the silk, for a meter. Nothing tells the computer how full the cell is or that it is charging: the lead has no wire for it.

The cell plugs into J2, labelled `Li-ion 3.7V` with `B+` and `B−`: one lithium-ion or lithium-polymer cell, 3.7 V nominal and 4.2 V full, with the Maclock's 2-pin PicoBlade plug. Check the plug's polarity against the silk before plugging in a cell that didn't come from a Maclock; nothing protects against a reversed one.

Both jacks are top entry, on the side facing into the case, so a plug can be pushed in with a finger.

## Bill of materials

| Ref | Qty | Part | LCSC | Notes |
| --- | --- | --- | --- | --- |
| C1, C4, C7 | 3 | 10 µF X5R 0805 — Samsung `CL21A106KAYNNNE` | [`C15850`](https://www.lcsc.com/product-detail/C15850.html) | USB input (C1); cell (C4); `SYS` (C7) |
| C2, C6, C8, C9 | 4 | 22 µF X5R 25 V 0805 — Samsung `CL21A226MAQNNNE` | [`C45783`](https://www.lcsc.com/product-detail/C45783.html) | `SYS` (C6); 5 V output (C2, C8, C9) |
| C3 | 1 | 1 µF X5R 25 V 0402 — Samsung `CL05A105KA5NQNC` | [`C52923`](https://www.lcsc.com/product-detail/C52923.html) | U2's input |
| C5 | 1 | 100 nF X7R 0402 — Samsung `CL05B104KO5NNNC` | [`C1525`](https://www.lcsc.com/product-detail/C1525.html) | U3's supply filter, with R7 |
| C10 | 1 | 220 pF C0G 0402 — Samsung `CL05C221JB5NNNC` | [`C307445`](https://www.lcsc.com/product-detail/C307445.html) | Across R9, steadies the boost |
| J1 | 1 | USB-C socket, 16-pin, upright, 7.46 mm, 2.30 mm shell legs — GCT `USB4145-03-0230-C` | [`C5291559`](https://www.lcsc.com/product-detail/C5291559.html) | Through the rear shell. The `0230` is the leg length, 2.30 mm: they stick out about 0.7 mm behind the board, where the solder can be seen. Its footprint, in `maclock-power.pretty`, follows [GCT's drawing](https://gct.co/files/drawings/usb4145.pdf), except that the A row's pads stop 0.06 mm sooner, beside the case's screw post |
| J2 | 1 | Molex PicoBlade 1×2, 1.25 mm, SMD top entry — `53398-0271` | [`C122410`](https://www.lcsc.com/product-detail/C122410.html) | The cell |
| J3 | 1 | Molex PicoBlade 1×6, 1.25 mm, SMD top entry — `53398-0671` | [`C277393`](https://www.lcsc.com/product-detail/C277393.html) | To the main board: 1 5V, 2 GND, 3 D+, 4 D−, 5 GND, 6 5V |
| L1 | 1 | 1 µH power inductor, 3.2 × 2.5 mm — Murata `DFE322520FD-1R0M=P2` | [`C439775`](https://www.lcsc.com/product-detail/C439775.html) | The boost's inductor |
| Q1 | 1 | Dual N-channel MOSFET, 20 V, TSSOP-8 — TECH PUBLIC `8205A` | [`C7419210`](https://www.lcsc.com/product-detail/C7419210.html) | The cell protection's switch. Fortune's original `FS8205A` in this package is no longer stocked, and the parts LCSC sells under that name are SOT-23-6, which doesn't fit |
| R1, R2 | 2 | 5.1 kΩ ±1% 0402 — UNI-ROYAL `0402WGF5101TCE` | [`C25905`](https://www.lcsc.com/product-detail/C25905.html) | USB-C CC pins |
| R3 | 1 | 1.1 kΩ ±1% 0402 — UNI-ROYAL `0402WGF1101TCE` | [`C25860`](https://www.lcsc.com/product-detail/C25860.html) | USB input limit, about 1.46 A |
| R4 | 1 | 1.8 kΩ ±1% 0402 — YAGEO `RC0402FR-071K8L` | [`C163481`](https://www.lcsc.com/product-detail/C163481.html) | Charge current, about 0.49 A |
| R5 | 1 | 10 kΩ ±1% 0402 — UNI-ROYAL `0402WGF1002TCE` | [`C25744`](https://www.lcsc.com/product-detail/C25744.html) | In place of a cell temperature sensor |
| R7 | 1 | 100 Ω ±1% 0402 — UNI-ROYAL `0402WGF1000TCE` | [`C25076`](https://www.lcsc.com/product-detail/C25076.html) | U3's supply filter, with C5 |
| R8 | 1 | 1 kΩ ±1% 0402 — UNI-ROYAL `0402WGF1001TCE` | [`C11702`](https://www.lcsc.com/product-detail/C11702.html) | U3's current sense |
| R9 | 1 | 750 kΩ ±1% 0402 — UNI-ROYAL `0402WGF7503TCE` | [`C122545`](https://www.lcsc.com/product-detail/C122545.html) | Sets the boost to 5.06 V, with R10 |
| R10 | 1 | 100 kΩ ±1% 0402 — UNI-ROYAL `0402WGF1003TCE` | [`C25741`](https://www.lcsc.com/product-detail/C25741.html) | With R9 |
| U1 | 1 | USB ESD protection, SOT-23-6 — ST `USBLC6-2SC6` | [`C7519`](https://www.lcsc.com/product-detail/C7519.html) | On the data pair |
| U2 | 1 | Charger with power path, VQFN-16 3 × 3 mm — TI `BQ24075RGTR` | [`C15464`](https://www.lcsc.com/product-detail/C15464.html) | Its thermal pad is soldered in two strips. The holes between them sit under solder mask, so they can't draw the solder away and need no filling |
| U3 | 1 | Cell protection, SOT-23-6 — PUOLOP `DW01A` | [`C351410`](https://www.lcsc.com/product-detail/C351410.html) | |
| U4 | 1 | 5 V boost converter, SOT-563 — TI `TPS61023DRLR` | [`C919459`](https://www.lcsc.com/product-detail/C919459.html) | |

Both sides carry parts. Order it **1.6 mm thick**, like the Maclock's own charging board and to suit the socket's legs, with red solder mask and white silkscreen like the other rev 2027.01 boards.

The USB-C socket's 3D model (`maclock-power.3dshapes/`) is drawn for this project from the maker's drawing by `usb_c_socket.py` (build123d 0.11.1). It is for renders and a rough fit check: the outside sizes are the drawing's, the inside is filled in to look right.

## Not checked yet

- Nothing here has been built. The socket's and holes' positions were measured on the clock's own board; the outline was tried in the case as a larger rectangle.
- The case's screw post beside the socket. It measures about 3.5 mm across, which leaves about 0.35 mm to the socket's pins (0.2 mm with the longest pins GCT allows). A post wider than 3.9 mm would touch them.
- Power-up with no cell plugged in. TI's datasheet says the BQ24075 runs without one; this board hasn't been tried that way.
- The room behind the board for two upright plugs, about 8 to 10 mm by estimate.
- At full load the boost needs more than the 1.46 A the charger chip will take from USB, so the cell makes up the difference, and with no cell the 5 V tops out at about 1.1 to 1.2 A (an estimate).
- A cell that runs flat cuts the computer's power with no warning.
- A computer plugged into its own USB port feeds 5 V back up the lead; what the boost and charger do with it hasn't been tried.

## License

CERN-OHL-S-2.0, same as the [main board](../maclock-pcb/README.md#license) — see [`LICENSE`](./LICENSE).
