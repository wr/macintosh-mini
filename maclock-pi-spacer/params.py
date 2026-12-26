"""Every dimension of the Pi spacer, in mm.

The spacer screws into one of the Pi's two top mounting holes (the pair away
from its GPIO header) and rests on the back of the screen's board, so the Pi is
held at both ends: by the interposer's socket at the header, and by two of
these at the top. Print two.

Z = 0 is the print bed, which is the end that rests on the screen. The screw
goes in from the top. -Y points to the Pi's header.
"""

# --- the stack between the screen's board and the Pi --------------------------

SCREEN_SOCKET_H = 3.9
"""The screen's GPIO socket, measured on a real screen from the back of its
board (2026-11-30). Waveshare's 3D model of the 2.8-inch DPI LCD
(2.8inch_DPI_LCD_3D_Drawing.zip) says 4.0."""
J3_PLASTIC = 2.54
"""The interposer's screen header (Liansheng PH-00695): its plastic stands
2.54 off the board and rests on the screen's socket, its 3 mm pins all the way
in. From the datasheet, LCSC C2685180."""
INTERPOSER_T = 1.6
"""The interposer board, a standard 1.6 thick."""
J1_H = 7.1
"""The interposer's Pi socket (Liansheng FH-00148), from its datasheet, LCSC
C2685092."""
PI_HEADER_BASE = 2.5
"""The plastic base of the Pi's own 2x20 header, which stops on J1."""
LENGTH = SCREEN_SOCKET_H + J3_PLASTIC + INTERPOSER_T + J1_H + PI_HEADER_BASE
"""From the back of the screen's board to the Pi's face: 17.64."""

# --- where the spacer lands ---------------------------------------------------

PI_HOLE_PAD_D = 6.0
"""The bare ring round each Pi mounting hole (Raspberry Pi mechanical drawings).
The spacer's top must stay inside it."""
PI_TOP_HOLE_X = 29.0
"""Each top hole is 29 either side of the header's centre (holes 58 apart on
the Zero 2 W and the 3 A+)."""
INTERPOSER_HALF_W = 26.03
"""Half the interposer's width (52.06, rev 2027.01). The spacers pass beside
it, on a Zero 2 W just above its top corners."""
SCREEN_H = 48.0
"""The screen module's height, from Waveshare's 3D model."""
HEADER_BELOW_SCREEN = 2.03
"""The Pi's header line sits this far below the screen's bottom edge: the
screen's socket is centred 4.0 up from that edge (Waveshare's model) and the
interposer drops the Pi's header 6.03 below the screen's socket."""
A_PLUS_HOLE_IN = SCREEN_H - (49.0 - HEADER_BELOW_SCREEN)
"""A Pi 3 A+'s top holes are 49 above its header-side holes, which puts them
only 1.03 inside the screen's top edge. (A Zero 2 W's are 23 above, mid-screen.)"""

# --- the part -----------------------------------------------------------------

COLUMN_D = 4.8
"""Round column, the same at both ends. Small enough to sit on the Pi's 6 mm
ring and to pass the interposer's corner on a Zero 2 W (0.57 clear)."""
STRAIGHT = 6.0
"""The top of the column, round the screw hole, stands straight so the wall
round the screw is the same all the way down; the rest leans."""
FOOT_OFFSET = 2.0
"""The end on the screen sits this far toward the Pi's header from the screw,
so on a 3 A+ the whole foot lands on the screen's board, 0.63 in from its top
edge, instead of hanging over it. The lower part leans about 10 degrees.
Waveshare's 3D model shows nothing on the back of the screen's board where the
feet land on either Pi (its only parts there are the socket and two near the
middle)."""
MIN_WALL = 1.25
"""Plastic left round the pilot hole, all the way down it."""
PILOT_D = 2.2
"""Hole for an M2.5 screw to cut its own thread in PLA or PETG."""
PILOT_DEPTH = 5.0
"""Blind: an M2.5 x 6 screw through the Pi's 1.4 to 1.6 mm board goes about
4.5 in, so use nothing longer than 6. The foot end stays solid so the screw
can't reach the screen."""
