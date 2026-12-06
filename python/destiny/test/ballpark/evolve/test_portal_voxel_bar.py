import math
import unittest
from importlib.util import find_spec

import destiny
from destiny import portal_voxel_bar as demo


class TestVoxelCutGeometry(unittest.TestCase):
    def plan(self, center, radius=demo.RADIUS):
        return demo.grid_face_cut(center, demo.A, demo.B, radius)

    def test_grid_face_cut_maps_each_original_cell_exactly_once(self):
        parent = (0., 0., 1.)
        plan = self.plan(parent)
        ids = set()
        for side, n in [('A', 12), ('B', 4)]:
            piece = plan[side]
            self.assertEqual(len(piece['shape']), n)
            self.assertEqual(piece['mass'], n * demo.CELL_MASS)
            for cell in piece['shape']:
                ident, offset = cell['id'], cell['offset']
                self.assertNotIn(ident, ids)
                ids.add(ident)
                # Read a child's cell center in world coordinates, unfold the
                # exit, and require that its physical source location survived.
                world = demo.add(piece['position'], offset)
                if side == 'B':
                    world = demo.add(demo.A, demo.turn(demo.sub(world, demo.B)))
                self.assertEqual(world, demo.add(parent, dict(demo.CELLS)[ident]))
        self.assertEqual(ids, set(range(16)))
        self.assertEqual({c['id'] for c in plan['B']['shape']}, {0, 1, 2, 3})

    def test_tangent_end_faces_have_just_one_owner(self):
        self.assertEqual(set(self.plan((0., 0., 2.))), {'A'})
        self.assertEqual(set(self.plan((0., 0., -2.))), {'B'})

    def test_subcell_and_rim_contacts_reject_before_mutation(self):
        with self.assertRaisesRegex(ValueError, 'unit cell'):
            self.plan((0., 0., 1.01))
        for radius in (math.sqrt(2.), 1.):
            with self.assertRaisesRegex(ValueError, 'rim'):
                self.plan((0., 0., 1.), radius)

    def test_fractional_cut_reassembles_every_original_cell_with_no_gap_or_overlap(self):
        originals = dict(demo.CELLS)
        for depth in (.25, .5, .75, 1., 1.25):
            with self.subTest(depth=depth):
                center = (.125, -.25, 2. - depth)
                plan = demo.axis_cut(center, demo.A, demo.B, demo.RADIUS)
                intervals = {ident: [] for ident in originals}
                for side, expected in [('A', 16. - 4.*depth), ('B', 4.*depth)]:
                    piece = plan[side]
                    self.assertEqual(sum(c['volume'] for c in piece['shape']), expected)
                    self.assertEqual(piece['mass'], expected * demo.CELL_MASS)
                    for axis in range(3):
                        weighted = sum(c['offset'][axis]*c['volume'] for c in piece['shape'])
                        self.assertAlmostEqual(weighted, 0., places=13)
                    for cell in piece['shape']:
                        dx, dy, dz = cell['size']
                        self.assertEqual((dx, dy), (1., 1.))
                        self.assertGreater(dz, 0.)
                        self.assertEqual(dx*dy*dz, cell['volume'])
                        world = demo.add(piece['position'], cell['offset'])
                        if side == 'B':
                            world = demo.add(demo.A, demo.turn(demo.sub(world, demo.B)))
                        original = demo.add(center, originals[cell['id']])
                        self.assertEqual(world[:2], original[:2])
                        lo, hi = world[2] - dz/2., world[2] + dz/2.
                        self.assertEqual(cell['seam'], lo == 0. or hi == 0.)
                        intervals[cell['id']].append((lo, hi))
                for ident, ranges in intervals.items():
                    ranges.sort()
                    orig_z = originals[ident][2] + center[2]
                    self.assertEqual(ranges[0][0], orig_z - .5)
                    self.assertEqual(ranges[-1][1], orig_z + .5)
                    if len(ranges) == 2:
                        self.assertEqual(ranges[0][1], ranges[1][0])
                        self.assertEqual(ranges[0][1], 0.)
                    else:
                        self.assertEqual(len(ranges), 1)

    def test_fractional_cut_respects_circular_aperture(self):
        with self.assertRaisesRegex(ValueError, 'rim'):
            demo.axis_cut((0., 0., 1.5), demo.A, demo.B, math.sqrt(2.))

    def test_diagonal_prisms_reconstruct_each_original_and_share_the_cut_surface(self):
        # x - z = .5 in bar coordinates. A has height 2.5 - x at each x,
        # so integrating from x=-1 to 1 over both y layers gives 10 m³.
        center = (0., 0., .5/math.sqrt(2.))
        plan = demo.diagonal_cut(center, demo.A, demo.B, demo.RADIUS)
        original = dict(demo.CELLS)
        volumes = {ident: [] for ident in original}
        seams = {'A': {}, 'B': {}}
        for side, expected, origin, sign in [('A', 10., demo.A, 1), ('B', 6., demo.B, -1)]:
            piece = plan[side]
            com = demo.sub(piece['position'], origin)
            measured = 0.
            for cell in piece['shape']:
                points = cell['polygonXZ']
                x0, y0, z0 = original[cell['id']]
                self.assertEqual((cell['yMin'], cell['yMax']), (y0-.5, y0+.5))
                # Independently integrate a triangle fan. The vertices must
                # map inside the original unit cell and the correct half-space.
                first_x, first_z = points[0]
                area = 0.
                moment_x = moment_z = 0.
                for (x, z), (u, w) in zip(points[1:], points[2:]):
                    triangle = ((x-first_x)*(w-first_z) - (z-first_z)*(u-first_x))/2.
                    self.assertGreater(triangle, 0.)
                    area += triangle
                    moment_x += triangle * (first_x+x+u)/3.
                    moment_z += triangle * (first_z+z+w)/3.
                self.assertAlmostEqual(moment_x/area, cell['offset'][0])
                self.assertAlmostEqual(moment_z/area, cell['offset'][2])
                volume = area * (cell['yMax']-cell['yMin'])
                self.assertAlmostEqual(volume, cell['volume'])
                volumes[cell['id']].append(volume)
                measured += volume
                for x, z in points:
                    self.assertGreaterEqual(com[2] + z, -1e-12)
                    wx, wz = sign * (com[0]+x), sign * (com[2]+z) - center[2]
                    self.assertLessEqual(abs((wx-wz)/math.sqrt(2.) - x0), .5 + 1e-8)
                    self.assertLessEqual(abs((wx+wz)/math.sqrt(2.) - z0), .5 + 1e-8)
                if cell['seam']:
                    i = cell['seamEdge']
                    p, q = points[i], points[(i+1) % len(points)]
                    self.assertAlmostEqual(com[2] + p[1], 0.)
                    self.assertAlmostEqual(com[2] + q[1], 0.)
                    self.assertGreater(q[0], p[0])  # Both caps face -Z.
                    seams[side][cell['id']] = sorted(sign * (com[0]+v[0]) for v in (p, q))
                else:
                    self.assertIsNone(cell['seamEdge'])
                    self.assertEqual(len(points), 4)
            self.assertAlmostEqual(measured, expected)
            self.assertEqual(piece['volume'], expected)
            self.assertEqual(piece['mass'], expected*demo.CELL_MASS)
        self.assertEqual(set(seams['A']), {0, 2, 4, 5, 6, 7, 9, 11})
        self.assertEqual(set(seams['A']), set(seams['B']))
        for ident, parts in volumes.items():
            self.assertAlmostEqual(sum(parts), 1.)
            if ident in seams['A']:
                self.assertEqual(len(parts), 2)
                self.assertAlmostEqual(min(parts), .125)
                self.assertAlmostEqual(max(parts), .875)
                for a, b in zip(seams['A'][ident], seams['B'][ident]):
                    self.assertAlmostEqual(a, b)
            else:
                self.assertEqual(len(parts), 1)
        self.assertAlmostEqual(sum(hi-lo for lo, hi in seams['A'].values()), 4.*math.sqrt(2.))

    def test_diagonal_aperture_checks_extreme_corner_of_the_seam(self):
        center = (0., 0., .5/math.sqrt(2.))
        # At x=-1, z=-1.5, y=+/-1 the most distant rim point has r²=4.125.
        with self.assertRaisesRegex(ValueError, 'rim'):
            demo.diagonal_cut(center, demo.A, demo.B, 2.03)
        self.assertEqual(set(demo.diagonal_cut(center, demo.A, demo.B, 2.04)), {'A', 'B'})


@unittest.skipUnless(find_spec('_destiny_portal_probe'), 'requires the native clock bridge')
class TestNativeVoxelBar(unittest.TestCase):
    def test_diagonal_close_replaces_the_parent_before_its_center_crosses(self):
        park = destiny.Ballpark()
        self.addCleanup(park.ClearAll)
        run = demo.BarTransfer(park, diagonal=True)
        for _ in range(demo.CLOSE-1):
            run.advance()
        self.assertEqual(set(park.balls), {demo.PARENT})
        self.assertGreater(run.parent.z, .5/math.sqrt(2.))
        run.advance()
        self.assertEqual(run.tick, 40)
        self.assertEqual(run.event['volumeBySide'], {'A': 10., 'B': 6.})
        self.assertEqual(len(run.event['cutCellIds']), 8)
        self.assertEqual(set(park.balls), {demo.SOURCE, demo.EXIT})
        self.assertTrue(run.parent.isMoribund)
        self.assertIsNone(park.GetFixedPortalPair())
        parent = run.event['parent']
        self.assertAlmostEqual(parent['position'][2], .5/math.sqrt(2.), delta=demo.TOL)
        near, far = run.sample()['balls']
        self.assertNotEqual(near['bubble'], far['bubble'])
        self.assertEqual(near['velocity'], parent['velocity'])
        self.assertEqual(demo.turn(far['velocity']), parent['velocity'])
        self.assertEqual(near['mass'] + far['mass'], parent['mass'])
        # Integrating x*(2.5-x) and (4-(x-.5)^2)/2 on [-1,1] gives
        # the A centroid (-2/15, 0, 41/60) in the unrotated bar.
        self.assertAlmostEqual(near['position'][0], (41/60. - 2/15.)/math.sqrt(2.))
        self.assertAlmostEqual(near['position'][2], (.5 + 41/60. + 2/15.)/math.sqrt(2.))
        for body, endpoint, expected in [(near, demo.A, 10.), (far, demo.B, 6.)]:
            self.assertEqual(park.GetBallIdsInRange(*endpoint, 10.), [body['id']])
            self.assertEqual(body['mass'], expected*demo.CELL_MASS)
            shape = run.shapes[str(body['id'])]
            required = max(math.hypot(x, y, z) for cell in shape for x, z in cell['polygonXZ']
                           for y in (cell['yMin'], cell['yMax']))
            self.assertGreaterEqual(body['radius'], required)
            self.assertLess(body['radius'] - required, 1e-6)
        run.advance()
        new_near, new_far = run.sample()['balls']
        self.assertLess(new_near['position'][2], near['position'][2])
        self.assertGreater(new_far['position'][2], far['position'][2])

    def test_half_cell_close_produces_two_native_bodies_with_weighted_mass_and_bounds(self):
        park = destiny.Ballpark()
        self.addCleanup(park.ClearAll)
        run = demo.BarTransfer(park, nose_depth=.5)
        for _ in range(demo.CLOSE - 1):
            run.advance()
        self.assertFalse(run.closed)
        self.assertEqual(set(park.balls), {demo.PARENT})
        self.assertGreater(run.parent.z, 1.5)
        self.assertLess(run.parent.z, 2.)  # Nose already through; center still at A.
        run.advance()
        self.assertTrue(run.closed)
        self.assertIsNone(park.GetFixedPortalPair())
        self.assertEqual(set(park.balls), {demo.SOURCE, demo.EXIT})
        self.assertTrue(run.parent.isMoribund)
        self.assertEqual(park.GetBallIdsInRange(*demo.A, 10.), [demo.SOURCE])
        self.assertEqual(park.GetBallIdsInRange(*demo.B, 10.), [demo.EXIT])
        source, dest = run.sample()['balls']
        self.assertEqual(source['position'], (0., 0., 1.75))
        self.assertEqual(dest['position'], (50_000_000., 0., .25))
        self.assertNotEqual(source['bubble'], dest['bubble'])
        self.assertEqual(run.event['volumeBySide'], {'A': 14., 'B': 2.})
        self.assertEqual(run.event['cutCellIds'], [0, 1, 2, 3])
        for ball, volume, radius in [(source, 14., 2.25), (dest, 2., math.sqrt(2.0625))]:
            self.assertEqual(ball['mass'], volume*demo.CELL_MASS)
            self.assertGreaterEqual(ball['radius'], radius)
            self.assertLess(ball['radius'] - radius, 1e-6)
            shape = run.shapes[str(ball['id'])]
            cut = [c for c in shape if c['seam']]
            self.assertEqual([c['id'] for c in cut], [0, 1, 2, 3])
            for cell in cut:
                self.assertEqual(cell['size'], (1., 1., .5))
                self.assertEqual(ball['position'][2]+cell['offset'][2]-.25, 0.)
            self.assertEqual(len([c for c in shape if c['volume'] == 1.]), 12 if ball is source else 0)
        parent = run.event['parent']
        self.assertAlmostEqual(parent['position'][2], 1.5, delta=demo.TOL)
        self.assertEqual(source['mass']+dest['mass'], parent['mass'])
        self.assertEqual(source['velocity'], parent['velocity'])
        self.assertEqual(demo.turn(dest['velocity']), parent['velocity'])
        run.advance()
        next_source, next_dest = run.sample()['balls']
        self.assertLess(next_source['position'][2], source['position'][2])
        self.assertGreater(next_dest['position'][2], dest['position'][2])

    def test_close_replaces_one_body_between_ticks_in_one_master_park(self):
        park = destiny.Ballpark()
        self.addCleanup(park.ClearAll)
        run = demo.BarTransfer(park)
        for _ in range(demo.CLOSE - 1):
            run.advance()
        self.assertFalse(run.sample()['closed'])
        self.assertEqual(set(park.balls), {demo.PARENT})
        self.assertIsNotNone(park.GetFixedPortalPair())
        self.assertGreater(run.parent.z, 1.)
        with self.assertRaisesRegex(ValueError, 'unit cell'):
            run.close()
        self.assertEqual(set(park.balls), {demo.PARENT})
        self.assertIsNotNone(park.GetFixedPortalPair())
        run.advance()
        self.assertEqual(run.tick, 40)
        parent = run.event['parent']
        self.assertAlmostEqual(parent['position'][2], 1., delta=demo.TOL)
        self.assertTrue(run.parent.isMoribund)
        self.assertIsNone(park.GetFixedPortalPair())
        self.assertEqual(set(park.balls), {demo.SOURCE, demo.EXIT})
        self.assertEqual(park.GetBallIdsInRange(*demo.A, 10.), [demo.SOURCE])
        self.assertEqual(park.GetBallIdsInRange(*demo.B, 10.), [demo.EXIT])
        self.assertEqual(park.GetBallIdsInRange(25_000_000., 0., 0., 10.), [])
        near, far = run.sample()['balls']
        self.assertNotEqual(near['bubble'], far['bubble'])
        self.assertEqual(near['position'], (0., 0., 1.5))
        self.assertEqual(far['position'], (50_000_000., 0., .5))
        self.assertEqual(near['mass'], 12*demo.CELL_MASS)
        self.assertEqual(far['mass'], 4*demo.CELL_MASS)
        self.assertEqual(near['mass']+far['mass'], parent['mass'])
        self.assertEqual(near['velocity'], parent['velocity'])
        self.assertEqual(demo.turn(far['velocity']), parent['velocity'])
        for body in (near, far):
            self.assertTrue(park.balls[body['id']].isFree)
            self.assertTrue(park.balls[body['id']].isMassive)
            offsets = [c['offset'] for c in run.shapes[str(body['id'])]]
            self.assertEqual(min(body['position'][2] + p[2] - .5 for p in offsets), 0.)
            required = max(math.sqrt(sum((abs(v)+.5)**2 for v in p)) for p in offsets)
            self.assertGreaterEqual(body['radius'], required)
            self.assertLess(body['radius'] - required, 1e-6)
        run.close()  # A duplicate close has no effect.
        self.assertEqual(run.sample()['balls'], [near, far])
        run.advance()
        new_near, new_far = run.sample()['balls']
        self.assertLess(new_near['position'][2], near['position'][2])
        self.assertGreater(new_far['position'][2], far['position'][2])

    def check_independence(self, depth, min_deflection, diagonal=False):
        kicked, control = demo.simulate(True, depth, diagonal), demo.simulate(False, depth, diagonal)
        self.assertEqual(kicked['frames'][:demo.KICK], control['frames'][:demo.KICK])
        for i in range(demo.KICK, demo.LAST + 1):
            a, b = kicked['frames'][i]['balls']
            ref_a, ref_b = control['frames'][i]['balls']
            self.assertEqual(a, ref_a)
            self.assertEqual(b['velocity'][1:], ref_b['velocity'][1:])
            self.assertEqual(b['position'][1:], ref_b['position'][1:])
            self.assertGreater(b['velocity'][0], ref_b['velocity'][0])
            if i == demo.KICK:
                self.assertEqual(b['position'], ref_b['position'])
            else:
                self.assertGreater(b['position'][0], ref_b['position'][0])
        self.assertGreater(b['position'][0] - ref_b['position'][0], min_deflection)

    def test_exit_only_input_and_control_are_independent_at_every_native_sample(self):
        self.check_independence(1., 2.6)

    def test_half_cell_exit_only_input_does_not_change_the_source_body(self):
        self.check_independence(.5, 2.2)

    def test_diagonal_exit_only_input_does_not_change_the_source_body(self):
        self.check_independence(1., 2.8, diagonal=True)
