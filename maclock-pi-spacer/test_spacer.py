import unittest

from build123d import Box, Cylinder, Pos

import params as p
import spacer


def overlap(part, probe):
    """Volume a probe shares with the part. Solid & Box, not Compound & Box,
    which returns an empty Compound in build123d 0.11."""
    hit = part.solids()[0] & probe
    return hit.volume if hit else 0.0


def slice_box(part, z):
    """Bounding box of the part's cross-section in a thin layer at height z."""
    hit = part.solids()[0] & Pos(0, 0, z) * Box(20, 20, 0.02)
    return hit.bounding_box()


class TestSpacer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.part = spacer.spacer()

    def test_one_valid_solid(self):
        self.assertTrue(self.part.is_valid)
        self.assertEqual(len(self.part.solids()), 1)

    def test_fills_the_gap_between_screen_and_pi(self):
        self.assertAlmostEqual(p.LENGTH, 17.74, places=6)
        bb = self.part.bounding_box()
        self.assertAlmostEqual(bb.min.Z, 0, places=3)
        self.assertAlmostEqual(bb.max.Z, p.LENGTH, places=3)

    def test_screw_hole_is_blind(self):
        hole = Pos(0, 0, p.LENGTH - p.PILOT_DEPTH / 2 + 0.05) * Cylinder(p.PILOT_D / 2 - 0.05, p.PILOT_DEPTH - 0.1)
        self.assertLess(overlap(self.part, hole), 1e-3)
        below = Pos(0, 0, p.LENGTH - p.PILOT_DEPTH - 0.3) * Cylinder(p.PILOT_D / 2 - 0.05, 0.4)
        self.assertGreater(overlap(self.part, below), 0.5)

    def test_even_wall_round_the_whole_screw_hole(self):
        depth = p.PILOT_DEPTH + 0.2
        ring = (Cylinder(p.PILOT_D / 2 + p.MIN_WALL, depth) - Cylinder(p.PILOT_D / 2 + 0.01, depth))
        ring = Pos(0, 0, p.LENGTH - depth / 2) * ring
        self.assertAlmostEqual(overlap(self.part, ring), ring.volume, delta=ring.volume * 1e-3)

    def test_top_sits_on_the_pis_ring_round_the_screw(self):
        bb = slice_box(self.part, p.LENGTH - 0.02)
        self.assertLessEqual(max(-bb.min.X, bb.max.X, -bb.min.Y, bb.max.Y), p.PI_HOLE_PAD_D / 2)

    def test_foot_lands_on_a_3a_plus_screen(self):
        # +Y is away from the header, toward the screen's top edge, which is
        # A_PLUS_HOLE_IN past the screw
        self.assertAlmostEqual(p.A_PLUS_HOLE_IN, 1.03, places=6)
        bb = slice_box(self.part, 0.02)
        self.assertLessEqual(bb.max.Y, p.A_PLUS_HOLE_IN - 0.5)

    def test_passes_beside_the_interposer(self):
        bb = self.part.bounding_box()
        half = max(-bb.min.X, bb.max.X)
        # on a Zero 2 W the spacers stand just above the interposer's top corners
        self.assertAlmostEqual(p.PI_TOP_HOLE_X - half - p.INTERPOSER_HALF_W, 0.57, places=6)
        self.assertGreaterEqual(p.PI_TOP_HOLE_X - half - p.INTERPOSER_HALF_W, 0.5)


if __name__ == "__main__":
    unittest.main()
