"""The U is one solid until closing the aperture disconnects its two arms."""

from collections import Counter
from importlib.util import find_spec
import math
import unittest

import destiny
from destiny import portal_voxel_bar as bar
from destiny._util.portal_polyhedra import connected_components, cut_components, prism_faces
from .test_portal_spin import invariants, relative_angle


def cube(ident, x, y, z):
    return prism_faces(dict(id=ident, offset=(x, y, z), polygonXZ=bar._unit_square(x, z),
                            yMin=y-.5, yMax=y+.5, volume=1.))


class TestMaterialConnectivity(unittest.TestCase):
    def test_only_a_shared_material_face_connects_cells(self):
        for xyz, count in [((1, 0, 0), 1),   # face
                           ((1, 1, 0), 2),   # edge
                           ((1, 1, 1), 2),   # corner
                           ((2, 0, 0), 2)]:  # separated
            with self.subTest(relative_center=xyz):
                cells = [cube(0, 0, 0, 0), cube(1, *xyz)]
                self.assertEqual(len(connected_components(cells)), count)
        # Coincident artificial caps are not original structural connections.
        left, right = cube(0, 0, 0, 0), cube(1, 1, 0, 0)
        for cell in (left, right):
            for face in cell['faces']:
                if all(p[0] == .5 for p in face['vertices']):
                    face['seam'] = True
        self.assertEqual(len(connected_components([left, right])), 2)

    def test_clipped_neighbors_connect_via_the_surviving_partial_face(self):
        cells = [cube(1, 1, 0, 0), cube(0, 0, 0, 0)]
        plan, _ = cut_components(cells, (0., 0., .25), (0., 0., 0., 1.),
                                 bar.A, bar.B, 4., 1.)
        for side, volume in [('A', 1.5), ('B', .5)]:
            self.assertEqual(len(plan[side]), 1)
            self.assertAlmostEqual(plan[side][0]['volume'], volume)
            self.assertEqual([c['id'] for c in plan[side][0]['shape']], [0, 1])


@unittest.skipUnless(find_spec('_destiny_portal_probe'), 'requires the native clock bridge')
class TestNativeTumblingU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = bar.simulate(u_shape=True)

    def test_three_park_members_and_distinct_exit_islands(self):
        original = destiny.settings.Get()
        self.addCleanup(destiny.settings.Apply, original)
        cfg = destiny.settings.Get()
        cfg.useDynamicalOrientation = True
        destiny.settings.Apply(cfg)
        park = destiny.Ballpark()
        self.addCleanup(park.ClearAll)
        run = bar.BarTransfer(park, u_shape=True)
        self.assertEqual(len(connected_components(run.shapes['100'])), 1)
        for _ in range(bar.CLOSE-1):
            run.advance()
        self.assertEqual(set(park.balls), {100})
        self.assertIsNotNone(park.GetFixedPortalPair())
        run.advance()
        self.assertTrue(run.parent.isMoribund)
        self.assertIsNone(park.GetFixedPortalPair())
        self.assertEqual(set(park.balls), {101, 102, 103})
        self.assertEqual(set(park.GetBallIdsInRange(*bar.A, 20.)), {101})
        self.assertEqual(set(park.GetBallIdsInRange(*bar.B, 20.)), {102, 103})
        for child in park.balls.values():
            self.assertTrue(child.isFree and child.isMassive)
            self.assertEqual(len(connected_components(run.shapes[str(child.id)])), 1)
        base, first, second = run.sample()['balls']
        self.assertNotEqual(base['bubble'], first['bubble'])
        self.assertEqual(first['bubble'], second['bubble'])
        # The ID order follows original cell IDs, independent of clipping order.
        for child, x in [(first, -3), (second, 3)]:
            cells = run.shapes[str(child['id'])]
            self.assertEqual({dict(bar.U_CELLS)[c['id']][0] for c in cells}, {x})
        run.close()
        self.assertEqual(set(park.balls), {101, 102, 103})

    def test_components_conserve_material_and_unfolded_momentum(self):
        data, volumes = self.main, Counter()
        self.assertIsNone(data['controlId'])
        self.assertFalse(data['spinControl'] or data['kickEnabled'])
        event = data['closeEvent']
        self.assertEqual(len(data['cells']), 34)
        self.assertEqual(event['cutCellIds'], [7, 9, 11, 12, 14, 16, 18])
        self.assertAlmostEqual(sum(event['volumeBySide'].values()), 34.)
        self.assertAlmostEqual(sum(event['volumeById'].values()), 34.)
        for piece in data['frames'][bar.CLOSE]['balls']:
            ident = str(piece['id'])
            shape = data['shapes'][ident]
            for cell in shape:
                volumes[cell['id']] += cell['volume']
            volume = math.fsum(c['volume'] for c in shape)
            self.assertAlmostEqual(volume, event['volumeById'][ident])
            self.assertAlmostEqual(volume, piece['mass']/bar.CELL_MASS)
            radius = max(math.hypot(*p) for c in shape for f in c['faces'] for p in f['vertices'])
            self.assertGreaterEqual(piece['radius'], radius)
            self.assertLess(piece['radius']-radius, 1e-6)
        self.assertEqual(set(volumes), set(range(34)))
        for volume in volumes.values():
            self.assertAlmostEqual(volume, 1., places=12)
        mass, velocity, momentum, energy = invariants(data, [event['parent']])
        for frame in data['frames']:
            m, v, l, e = invariants(data, frame['balls'])
            self.assertAlmostEqual(m/mass, 1., places=12)
            self.assertLess(math.dist(v, velocity), 1e-9)
            self.assertLess(math.dist(l, momentum)/math.hypot(*momentum), 1e-7)
            self.assertLess(abs(e/energy-1.), 1e-9)

    def test_exit_spheres_stay_disjoint_even_between_ticks(self):
        data = self.main
        for frame in data['frames'][bar.CLOSE:]:
            _, left, right = frame['balls']
            clearance = math.dist(left['position'], right['position']) - left['radius'] - right['radius']
            self.assertGreater(clearance, 1.78)
            # With no thrust, neither body can cover more than v_start * dt.
            # Even worst-case head-on motion leaves both enclosing balls apart.
            travel = (math.hypot(*left['velocity']) + math.hypot(*right['velocity']))/data['fps']
            self.assertGreater(clearance-travel, 1.45)

    def test_three_distinct_free_rotations_and_three_single_body_controls(self):
        data = self.main
        last = data['frames'][-1]['balls']
        a, b, c = [body['rotation'] for body in last]
        unfolded = (*bar.turn(a[:3]), a[3])
        for x, y in [(unfolded, b), (unfolded, c), (b, c)]:
            self.assertGreater(relative_angle(x, y), math.radians(23.))
        for ident in (101, 102, 103):
            control = bar.simulate(u_shape=True, control_id=ident)
            self.assertEqual(data['frames'][:bar.KICK], control['frames'][:bar.KICK])
            for f, g in zip(data['frames'][bar.KICK:], control['frames'][bar.KICK:]):
                for main, ref in zip(f['balls'], g['balls']):
                    if main['id'] != ident:
                        self.assertEqual(main, ref)
                        continue
                    self.assertEqual(main['position'], ref['position'])
                    self.assertEqual(main['velocity'], ref['velocity'])
                    if f['tick'] == bar.KICK:
                        self.assertEqual(main['rotation'], ref['rotation'])
                        self.assertLess(math.dist(bar.sub(ref['angularVelocity'], main['angularVelocity']),
                                                  bar.CONTROL_DELTA), 1e-12)
                    if f['tick'] == bar.LAST:
                        self.assertGreater(relative_angle(main['rotation'], ref['rotation']),
                                           math.radians(75.))
