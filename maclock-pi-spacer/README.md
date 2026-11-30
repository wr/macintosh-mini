# Macintosh Mini Pi spacer

A small 3D-printed post that holds the top of the Raspberry Pi off the back of the screen. The [GPIO interposer](../maclock-interposer/) holds the Pi by its header at one end. Two of these spacers hold the other end. It fits a Pi Zero 2 W or a Pi 3 A+.

**Not built or tested yet.**

## Files

| File | Purpose |
| --- | --- |
| `maclock-pi-spacer.stl` | Print two, standing on the end without the hole, at 0.2 mm layers with no supports. A brim helps them stay put. |
| `maclock-pi-spacer.step` | The same part as a solid, to open and edit in any CAD tool. |
| `params.py`, `spacer.py` | The source: every dimension and where it comes from, and how the part is built from them ([build123d](https://github.com/gumyr/build123d)). |

## Fitting

1. Screw one spacer onto each of the Pi's two top mounting holes (the pair farther from the GPIO header). Use an M2.5 × 6 mm screw (no longer) from the back of the Pi. The screw cuts its own thread in the plastic.
2. Hold the spacer while you tighten, so its bottom end leans toward the Pi's header. If it turns with the screw, turn it back by hand. On a Pi 3 A+ the top holes are only about 1 mm inside the screen's top edge. The lean puts the whole end on the screen's board instead of half over the edge. On a Zero 2 W the direction doesn't matter.
3. Plug the Pi onto the interposer. The spacers rest on the back of the screen.

Each spacer is 17.74 mm long. That's the gap between the screen's board and the Pi once the Pi is fully seated in the interposer. If yours rattles or keeps the Pi from seating, scale the print's height to suit.

## Changing it

Change a number in `params.py`, then rebuild. `build.sh` runs the tests and writes the STL and STEP:

    python3.14 -m venv .venv && .venv/bin/pip install -r requirements.txt
    ./build.sh

## License

CERN-OHL-S-2.0, same as the [breakout PCB](../maclock-pcb/README.md#license). See [`LICENSE`](./LICENSE).
