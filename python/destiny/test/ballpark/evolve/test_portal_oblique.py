"""The arbitrary spin cut reuses the original motion and closes real 3-D cells."""

from collections import Counter
from importlib.util import find_spec
import math
import unittest

from destiny import portal_voxel_bar as bar
from destiny._util.portal_polyhedra import oblique_cut, polyhedron_inertia, prism_faces
from destiny._util.portal_rotation import conjugate, cross, prism_inertia, rotate
from .test_portal_spin import invariants, relative_angle


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


class TestSolidCellGeometry(unittest.TestCase):
    def test_full_polyhedral_integral_matches_known_reference_and_diagonal(self):
        prisms = [bar._prism(i, y, bar._unit_square(x, z)) for i, (x, y, z) in bar.CELLS]
        shape = [prism_faces(c) for c in prisms]
        center = (0., 0., .5/math.sqrt(2.))
        clipped, _ = oblique_cut(shape, center, (0., 0., 0., 1.), bar.A, bar.B, 4., 1.)
        exact = bar.diagonal_cut(center, bar.A, bar.B, 4.)
        for side in ('A', 'B'):
            self.assertAlmostEqual(clipped[side]['volume'], exact[side]['volume'])
            self.assertLess(math.dist(clipped[side]['position'], exact[side]['position']), 1e-12)
            measured = polyhedron_inertia(clipped[side]['shape'], 1.)
            reference = prism_inertia(exact[side]['shape'], 1.)
            for row, expected in zip(measured, reference):
                self.assertLess(math.dist(row, expected), 1e-12)
        with self.assertRaisesRegex(ValueError, 'rim'):
            oblique_cut(shape, center, (0., 0., 0., 1.), bar.A, bar.B, 2., 1.)


@unittest.skipUnless(find_spec('_destiny_portal_probe'), 'requires the native clock bridge')
class TestNativeObliqueCut(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run31 = bar.simulate(spin=True, close_tick=31)

    def test_current_pose_and_actual_three_axis_plane(self):
        previous = bar.simulate(spin=True)
        data = self.run31
        self.assertEqual(data['frames'][:31], previous['frames'][:31])
        self.assertEqual(data['closeEvent']['parent'], previous['frames'][31]['balls'][0])
        self.assertEqual(data['frames'][31]['t'], 1.24)
        halves = data['frames'][31]['balls']
        self.assertNotEqual(halves[0]['bubble'], halves[1]['bubble'])
        self.assertEqual([b['id'] for b in halves], [bar.SOURCE, bar.EXIT])
        n = data['closeEvent']['planeNormalLocal']
        self.assertAlmostEqual(math.hypot(*n), 1.)
        self.assertGreater(min(map(abs, n)), .25)
        self.assertEqual(data['closeEvent']['cutCellIds'], [0, 1, 2, 3, 5, 6, 7])
        self.assertAlmostEqual(halves[0]['mass']/bar.CELL_MASS, 12.30194632450931)
        self.assertAlmostEqual(halves[1]['mass']/bar.CELL_MASS, 3.69805367549069)
        self.assertConserved(data)

    def test_closed_outward_faces_are_complementary_and_inside_original_cells(self):
        run = self.run31
        parent = run['closeEvent']['parent']
        seams = {'A': {}, 'B': {}}
        total = Counter()
        for body in run['frames'][31]['balls']:
            side = body['side']
            com = bar.sub(body['position'], run[side])
            source = bar.turn if side == 'B' else tuple
            for cell in run['shapes'][str(body['id'])]:
                center = dict(bar.CELLS)[cell['id']]
                edges = Counter()
                signed_volume = 0.
                for face in cell['faces']:
                    loop = face['vertices']
                    edges.update(zip(loop, loop[1:]+loop[:1]))
                    for v in loop:
                        self.assertLessEqual(math.hypot(*v), body['radius'])
                        p = bar.add(com, v)
                        self.assertGreaterEqual(p[2], -1e-12)
                        x, y, z = rotate(conjugate(parent['rotation']),
                                         bar.sub(source(p), parent['position']))
                        local = ((x-z)/math.sqrt(2.), y, (x+z)/math.sqrt(2.))
                        self.assertLessEqual(max(map(abs, bar.sub(local, center))), .5+1e-8)
                    for p, q in zip(loop[1:], loop[2:]):
                        normal = cross(bar.sub(p, loop[0]), bar.sub(q, loop[0]))
                        self.assertGreater(dot(normal, bar.sub(loop[0], cell['offset'])), 0.)
                        # Integrate from the body origin, independently of the
                        # cutter's interior-point tetrahedral decomposition.
                        signed_volume += dot(loop[0], cross(p, q))/6.
                    if face['seam']:
                        self.assertTrue(all(abs(com[2]+p[2]) < 1e-12 for p in loop))
                        seams[side][cell['id']] = [source(bar.add(com, p)) for p in loop]
                self.assertTrue(all(count == 1 and edges[q, p] == 1 for (p, q), count in edges.items()))
                self.assertAlmostEqual(signed_volume, cell['volume'], places=12)
                total[cell['id']] += signed_volume
        self.assertEqual(set(total), set(range(16)))
        for volume in total.values():
            self.assertAlmostEqual(volume, 1., places=12)
        self.assertEqual(set(seams['A']), set(seams['B']))
        self.assertEqual({len(f) for f in seams['A'].values()}, {3, 4, 5})
        for ident, points in seams['A'].items():
            for point in points:
                self.assertLess(min(math.dist(point, p) for p in seams['B'][ident]), 1e-8)

    def assertConserved(self, data):
        parent = data['closeEvent']['parent']
        mass, v, l, e = invariants(data, [parent])
        for frame in data['frames']:
            measured, velocity, momentum, energy = invariants(data, frame['balls'])
            self.assertAlmostEqual(measured/mass, 1., places=12)
            self.assertLess(math.dist(velocity, v), 1e-9)
            self.assertLess(math.dist(momentum, l)/math.hypot(*l), 1e-7)
            self.assertLess(abs(energy-e)/e, 1e-9)

    def test_moving_the_close_across_the_center_handoff_and_slivers(self):
        for tick in (9, 13, 40, 45, 46, 63, 75):
            with self.subTest(tick=tick):
                data = bar.simulate(spin=True, close_tick=tick)
                self.assertEqual(data['closeEvent']['tick'], tick)
                self.assertEqual(data['frames'][tick-1]['closed'], False)
                self.assertEqual(data['frames'][tick]['closed'], True)
                if tick >= 46:
                    self.assertEqual(data['closeEvent']['parent']['nativeSide'], 'B')
                self.assertConserved(data)
        for tick in (8, 76):
            with self.assertRaisesRegex(ValueError, 'occupied volume on both sides'):
                bar.simulate(spin=True, close_tick=tick)

    def test_tumbling_is_independent_without_retargeting_earlier_frames(self):
        data = self.run31
        control = bar.simulate(spin=True, close_tick=31, spin_control=True)
        self.assertEqual(data['frames'][:60], control['frames'][:60])
        for f, g in zip(data['frames'][60:], control['frames'][60:]):
            a, b = f['balls']
            a2, b2 = g['balls']
            self.assertEqual(a, a2)
            self.assertEqual(b['position'], b2['position'])
            self.assertEqual(b['velocity'], b2['velocity'])
        other = (*bar.turn(b['rotation'][:3]), b['rotation'][3])
        self.assertGreater(relative_angle(a['rotation'], other), math.radians(110.))
        self.assertGreater(relative_angle(b['rotation'], b2['rotation']), math.radians(100.))
