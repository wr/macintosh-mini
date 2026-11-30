"""The Pi spacer, built from params.py."""
from build123d import Circle, Cylinder, Plane, Pos, loft

import params as p


def spacer():
    """One spacer, foot on the print bed: straight round the screw hole at the
    top, leaning toward the Pi's header (-Y) below that."""
    r = p.COLUMN_D / 2
    knee = p.LENGTH - p.STRAIGHT
    foot = Plane.XY * Pos(0, -p.FOOT_OFFSET) * Circle(r)
    lean = loft([foot, Plane.XY.offset(knee) * Circle(r)])
    column = lean + Pos(0, 0, knee + p.STRAIGHT / 2) * Cylinder(r, p.STRAIGHT)
    pilot = Pos(0, 0, p.LENGTH - p.PILOT_DEPTH / 2) * Cylinder(p.PILOT_D / 2, p.PILOT_DEPTH + 0.02)
    return column - Pos(0, 0, 0.01) * pilot
