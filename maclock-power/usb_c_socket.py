# SPDX-License-Identifier: CERN-OHL-S-2.0
"""3D model of the power board's USB-C socket, GCT USB4145-03-0230-C (LCSC C5291559).

Drawn from the maker's drawing (rev A2, 31/01/23): the sizes with a comment are read off it, the
rest is filled in to look right. For renders and a rough fit check, not for tolerances.

Origin: the footprint's centre, on the board's surface. X runs along the socket's long side,
Z points away from the board.

    python3.14 -m venv .venv && .venv/bin/pip install build123d==0.11.1
    .venv/bin/python usb_c_socket.py

writes maclock-power.3dshapes/USB_C_Receptacle_GCT_USB4145-03-0230_Vertical.step
"""
import os
from build123d import (Align, Box, Color, Compound, Cylinder, Pos, SlotOverall, extrude,
                       export_step)

NAME = 'USB_C_Receptacle_GCT_USB4145-03-0230_Vertical'

SHELL_L, SHELL_W = 8.94, 3.16      # shell, outside
OPEN_L, OPEN_W = 8.34, 2.56        # the plug's opening (shell is 0.30 steel)
HEIGHT = 7.46                      # board to the shell's rim
SHELL_Z0 = 0.30                    # the shell stops short of the board, over the tails
CAVITY = 5.90                      # rim down to the plastic floor
TONGUE_L, TONGUE_T = 6.69, 0.70    # tongue across (not on the drawing), and thick
TONGUE_H = 5.15                    # tongue, floor to tip (not on the drawing)
ROOT_T, ROOT_DOWN = 1.20, 4.65     # the tongue's thick root, and how far below the rim it starts
LEG_X, LEG_Y = 4.00, 1.43          # shell legs: 8.00 and 2.86 apart
LEG_W, LEG_T, LEG_DOWN = 0.70, 0.30, 2.30
ARM_X0, ARM_Z0, ARM_Z1 = 2.60, 0.45, 1.45   # the shell's arm out to each leg (not on the drawing)
PEG_X, PEG_D, PEG_DOWN = 4.00, 0.56, 0.64
FOOT_X0, FOOT_X1, FOOT_W = 3.30, 4.40, 1.90  # plastic foot round each peg (not on the drawing)
TAIL_XS = (-2.75, -1.25, -0.75, -0.25, 0.25, 0.75, 1.25, 2.75)   # the footprint's pads
TAIL_TIP, TAIL_L, TAIL_W, TAIL_T = 1.845, 0.90, 0.20, 0.12       # tail's end, from the centre

STEEL = Color(0.70, 0.70, 0.69)
BLACK = Color(0.10, 0.10, 0.11)
GOLD = Color(0.86, 0.69, 0.25)

BOTTOM = (Align.CENTER, Align.CENTER, Align.MIN)


def shell():
    ring = SlotOverall(SHELL_L, SHELL_W) - SlotOverall(OPEN_L, OPEN_W)
    s = Pos(0, 0, SHELL_Z0) * extrude(ring, HEIGHT - SHELL_Z0)
    for sx in (-1, 1):
        for sy in (-1, 1):
            # a leg: the shell's side runs on past its round end, then down through the board
            end = LEG_X + LEG_W / 2
            s += Pos(sx * (ARM_X0 + end) / 2, sy * LEG_Y, ARM_Z0) * Box(end - ARM_X0, LEG_T, ARM_Z1 - ARM_Z0, align=BOTTOM)
            s += Pos(sx * LEG_X, sy * LEG_Y, -LEG_DOWN) * Box(LEG_W, LEG_T, LEG_DOWN + ARM_Z1, align=BOTTOM)
    s.color = STEEL
    s.label = 'shell'
    return s


def housing():
    floor = HEIGHT - CAVITY
    h = Pos(0, 0, TAIL_T) * extrude(SlotOverall(OPEN_L, OPEN_W), floor - TAIL_T)
    h += Pos(0, 0, floor) * Box(TONGUE_L, TONGUE_T, TONGUE_H, align=BOTTOM)
    h += Pos(0, 0, floor) * Box(TONGUE_L, ROOT_T, CAVITY - ROOT_DOWN, align=BOTTOM)
    for sx in (-1, 1):
        h += Pos(sx * (FOOT_X0 + FOOT_X1) / 2, 0, 0) * Box(FOOT_X1 - FOOT_X0, FOOT_W, SHELL_Z0, align=BOTTOM)
        h += Pos(sx * PEG_X, 0, -PEG_DOWN) * Cylinder(PEG_D / 2, PEG_DOWN + TAIL_T, align=BOTTOM)
    h.color = BLACK
    h.label = 'housing'
    return h


def terminals():
    root = HEIGHT - ROOT_DOWN
    tip = HEIGHT - CAVITY + TONGUE_H
    t = None
    for sy in (-1, 1):
        for x in TAIL_XS:
            tail = Pos(x, sy * (TAIL_TIP - TAIL_L / 2), 0) * Box(TAIL_W, TAIL_L, TAIL_T, align=BOTTOM)
            t = tail if t is None else t + tail
        for i in range(12):                    # the contacts on each face of the tongue
            x = (i - 5.5) * 0.5
            t += Pos(x, sy * (TONGUE_T / 2 + 0.02), root) * Box(0.25, 0.04, tip - root - 0.5, align=BOTTOM)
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
