"""The Pi spacer, built from params.py."""
from build123d import Circle, Cylinder, Plane, Pos, loft

import params as p


def spacer():
    """One spacer, foot on the print bed, leaning toward the Pi's header (-Y)."""
    foot = Plane.XY * Pos(0, -p.FOOT_OFFSET) * Circle(p.COLUMN_D / 2)
    top = Plane.XY.offset(p.LENGTH) * Circle(p.COLUMN_D / 2)
    column = loft([foot, top])
    pilot = Pos(0, 0, p.LENGTH - p.PILOT_DEPTH / 2) * Cylinder(p.PILOT_D / 2, p.PILOT_DEPTH + 0.02)
    return column - Pos(0, 0, 0.01) * pilot
