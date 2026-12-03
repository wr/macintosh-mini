# SPDX-License-Identifier: CERN-OHL-S-2.0
"""3D model of the power board's USB-C socket, SHOU HAN TYPE-C 16P LTH6.8 (LCSC C5187468).

Drawn from the maker's drawing (ver A, 07/19'21): the sizes with a comment are read off it, the
rest is filled in to look right. For renders and a rough fit check, not for tolerances.

Origin: the footprint's centre, on the board's surface. X runs along the socket's long side,
Z points away from the board.

    python3.14 -m venv .venv && .venv/bin/pip install build123d==0.11.1
    .venv/bin/python usb_c_socket.py

writes maclock-power.3dshapes/USB_C_Receptacle_ShouHan_TYPE-C-16P-LTH6.8_Vertical.step
"""
import os
from build123d import (Align, Box, Color, Compound, Cylinder, Location, Pos, SlotOverall, extrude,
                       export_step)

NAME = 'USB_C_Receptacle_ShouHan_TYPE-C-16P-LTH6.8_Vertical'

SHELL_L, SHELL_W = 8.94, 3.16      # shell, outside
OPEN_L, OPEN_W = 8.34, 2.56        # the plug's opening (shell is 0.30 steel)
HEIGHT = 6.80                      # board to the shell's rim
CAVITY = 5.20                      # rim down to the plastic floor
TONGUE_L, TONGUE_T = 6.69, 0.70    # tongue across, and thick
TONGUE_H = 4.45                    # tongue, floor to tip
LEG_X, LEG_Y = 2.40, 2.15          # shell legs: 4.80 and 4.30 apart
LEG_W, LEG_T, LEG_DOWN = 0.50, 0.30, 0.95
PEG_X, PEG_D, PEG_DOWN = 3.75, 0.40, 0.40
TAIL_XS = (-2.75, -1.25, -0.75, -0.25, 0.25, 0.75, 1.25, 2.75)   # the footprint's pads
TAIL_Y, TAIL_L, TAIL_W, TAIL_T = 0.865, 0.87, 0.25, 0.12
SHELL_Z0 = 0.30                    # the shell stops short of the board, over the tails
LEG_TOP = 1.00                     # where a leg leaves the shell (not on the drawing)

STEEL = Color(0.70, 0.70, 0.69)
BLACK = Color(0.10, 0.10, 0.11)
GOLD = Color(0.86, 0.69, 0.25)

BOTTOM = (Align.CENTER, Align.CENTER, Align.MIN)


def shell():
    ring = SlotOverall(SHELL_L, SHELL_W) - SlotOverall(OPEN_L, OPEN_W)
    s = Pos(0, 0, SHELL_Z0) * extrude(ring, HEIGHT - SHELL_Z0)
    for sx in (-1, 1):
        for sy in (-1, 1):
            # a leg: out from the shell's side, then down through the board
            reach = LEG_Y + LEG_T / 2 - OPEN_W / 2
            s += Pos(sx * LEG_X, sy * (OPEN_W / 2 + reach / 2), LEG_TOP - LEG_T) * Box(LEG_W, reach, LEG_T, align=BOTTOM)
            s += Pos(sx * LEG_X, sy * LEG_Y, -LEG_DOWN) * Box(LEG_W, LEG_T, LEG_DOWN + LEG_TOP, align=BOTTOM)
    s.color = STEEL
    s.label = 'shell'
    return s


def housing():
    floor = HEIGHT - CAVITY
    h = Pos(0, 0, TAIL_T) * extrude(SlotOverall(OPEN_L, OPEN_W), floor - TAIL_T)
    h += Pos(0, 0, floor) * Box(TONGUE_L, TONGUE_T, TONGUE_H, align=BOTTOM)
    for sx in (-1, 1):
        h += Pos(sx * PEG_X, 0, -PEG_DOWN) * Cylinder(PEG_D / 2, PEG_DOWN + TAIL_T, align=BOTTOM)
    h.color = BLACK
    h.label = 'housing'
    return h


def terminals():
    floor = HEIGHT - CAVITY
    t = None
    for sy in (-1, 1):
        for x in TAIL_XS:
            tail = Pos(x, sy * TAIL_Y, 0) * Box(TAIL_W, TAIL_L, TAIL_T, align=BOTTOM)
            t = tail if t is None else t + tail
        for i in range(12):                    # the contacts on each face of the tongue
            x = (i - 5.5) * 0.5
            t += Pos(x, sy * (TONGUE_T / 2 + 0.02), floor + 0.6) * Box(0.25, 0.04, TONGUE_H - 1.1, align=BOTTOM)
    t.color = GOLD
    t.label = 'terminals'
    return t


def socket():
    return Compound(label=NAME, children=[shell(), housing(), terminals()])


if __name__ == '__main__':
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'maclock-power.3dshapes')
    os.makedirs(out, exist_ok=True)
    s = socket()
    export_step(s, os.path.join(out, NAME + '.step'))
    bb = s.bounding_box()
    print('size %.2f x %.2f x %.2f, z %.2f to %.2f' % (bb.size.X, bb.size.Y, bb.size.Z, bb.min.Z, bb.max.Z))
