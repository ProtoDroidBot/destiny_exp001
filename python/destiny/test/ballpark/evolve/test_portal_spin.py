"""Conservation tests in one unfolded frame. The exit is a rigid half-turn."""

from importlib.util import find_spec
import math
import unittest

import destiny
from destiny import portal_voxel_bar as bar
from destiny._util.portal_rotation import conjugate, cross, matvec, prism_inertia, rotate


def scale(v, factor):
    return tuple(x*factor for x in v)


def relative_angle(a, b):
    dot = sum(x*y for x, y in zip(a, b))
    return 2.*math.acos(min(1., abs(dot)))


def invariants(data, bodies):
    # Evaluate R I R^T omega from the published pose, not integrator state.
    unpacked = []
    for body in bodies:
        q, w = body['rotation'], body['angularVelocity']
        inertia = data['inertiaById'][str(body['id'])]
        spin = rotate(q, matvec(inertia, rotate(conjugate(q), w)))
        p, v = bar.sub(body['position'], data[body['side']]), body['velocity']
        if body['side'] == 'B':
            p, v, w, spin = map(bar.turn, (p, v, w, spin))
        unpacked.append((p, v, w, spin, body['mass']))
    mass = sum(a[4] for a in unpacked)
    center, velocity = (tuple(sum(a[k][i]*a[4] for a in unpacked)/mass for i in range(3))
                        for k in (0, 1))
    angular_momentum = (0., 0., 0.)
    energy = 0.
    for p, v, w, spin, m in unpacked:
        dv = bar.sub(v, velocity)
        orbital = scale(cross(bar.sub(p, center), dv), m)
        angular_momentum = bar.add(angular_momentum, bar.add(spin, orbital))
        energy += .5*(sum(x*y for x, y in zip(w, spin)) + m*math.hypot(*dv)**2)
    return mass, velocity, angular_momentum, energy


class TestPrismInertia(unittest.TestCase):
    def test_tensor_matches_a_solid_yawed_bar_including_product_of_inertia(self):
        parent = [bar._prism(i, y, bar._unit_square(x, z)) for i, (x, y, z) in bar.CELLS]
        matrix = prism_inertia(parent, 1.)
        # Principal moments of a uniform 2x2x4 solid, rotated 45 degrees about Y.
        transverse, axial = 16.*20./12., 16.*8./12.
        d, m = (transverse+axial)/2., (axial-transverse)/2.
        for row, expected in zip(matrix, ((d, 0., m), (0., transverse, 0.), (m, 0., d))):
            self.assertLess(math.dist(row, expected), 1e-12)

    def test_offset_unit_cube_has_three_nonzero_products_of_inertia(self):
        cell = dict(polygonXZ=[(1., 2.), (2., 2.), (2., 3.), (1., 3.)], yMin=-3., yMax=-2.)
        matrix = prism_inertia([cell], 1.)
        r = (1.5, -2.5, 2.5)
        for i in range(3):
            for j in range(3):
                expected = (1./6. + sum(x*x for x in r) if i == j else 0.) - r[i]*r[j]
                self.assertAlmostEqual(matrix[i][j], expected)


@unittest.skipUnless(find_spec('_destiny_portal_probe'), 'requires the native clock bridge')
class TestNativePortalSpin(unittest.TestCase):
    def test_rigid_velocity_field_at_separation_and_unforced_coast(self):
        data = bar.simulate(spin=True)
        self.assertFalse(data['kickEnabled'])
        self.assertFalse(data['spinControl'])
        self.assertEqual(data['closeEvent']['volumeBySide'], {'A': 10., 'B': 6.})
        parent = data['closeEvent']['parent']
        self.assertLess(math.dist(parent['rotation'], (0., 0., 0., 1.)), 1e-11)
        self.assertGreater(relative_angle(data['frames'][0]['balls'][0]['rotation'],
                                          parent['rotation']), 1.)
        previous = data['frames'][bar.CLOSE-1]['balls'][0]
        self.assertLess(relative_angle(previous['rotation'], parent['rotation']), .07)
        first = data['frames'][bar.CLOSE]['balls']
        self.assertNotEqual(first[0]['bubble'], first[1]['bubble'])
        for child in first:
            p, v, w = child['position'], child['velocity'], child['angularVelocity']
            if child['side'] == 'B':
                p, v, w = bar.turn(bar.sub(p, bar.B)), bar.turn(v), bar.turn(w)
            inherited = bar.add(parent['velocity'], cross(parent['angularVelocity'],
                                                          bar.sub(p, parent['position'])))
            self.assertLess(math.dist(v, inherited), 1e-8)
            self.assertLess(math.dist(w, parent['angularVelocity']), 1e-12)
            self.assertGreater(abs(v[1]), .4)
        mass, velocity, reference, energy = invariants(data, [parent])
        for frame in data['frames']:
            for body in frame['balls']:
                self.assertAlmostEqual(math.hypot(*body['rotation']), 1., places=12)
            m, v, momentum, e = invariants(data, frame['balls'])
            self.assertEqual(m, mass)
            self.assertLess(math.dist(v, velocity), 1e-10)
            self.assertLess(math.dist(momentum, reference)/math.hypot(*reference), 1e-8)
            self.assertLess(abs(e-energy)/energy, 1e-9)
            if frame['closed']:
                for child, start in zip(frame['balls'], first):
                    # Specifically catch legacy EvolveStop's extraneous vertical damping.
                    self.assertAlmostEqual(child['velocity'][1], start['velocity'][1], places=10)
        a, b = data['frames'][-1]['balls']
        unfolded = (*bar.turn(b['rotation'][:3]), b['rotation'][3])
        self.assertGreater(relative_angle(a['rotation'], unfolded), math.radians(35.))

    def test_secondary_run_changes_only_exit_spin(self):
        main = bar.simulate(spin=True)
        control = bar.simulate(spin=True, spin_control=True)
        self.assertEqual(main['frames'][:bar.KICK], control['frames'][:bar.KICK])
        for f, g in zip(main['frames'][bar.KICK:], control['frames'][bar.KICK:]):
            self.assertEqual(f['balls'][0], g['balls'][0])
            b, ref = f['balls'][1], g['balls'][1]
            self.assertEqual(b['position'], ref['position'])
            self.assertEqual(b['velocity'], ref['velocity'])
            if f['tick'] == bar.KICK:
                self.assertEqual(b['rotation'], ref['rotation'])
                self.assertLess(math.dist(bar.sub(ref['angularVelocity'], b['angularVelocity']),
                                          bar.CONTROL_DELTA), 1e-12)
        self.assertGreater(relative_angle(b['rotation'], ref['rotation']), math.radians(90.))

    def test_host_settings_restored_after_success_and_error(self):
        def snapshot():
            cfg = destiny.settings.Get()
            return (cfg.collisionMaxIterations, cfg.useIterativeCollision, cfg.useDynamicalOrientation,
                    cfg.disableDynamicalOrientationForMissiles, cfg.useNewOrbit)

        self.addCleanup(destiny.settings.Apply, destiny.settings.Get())
        for dynamic in (False, True):
            cfg = destiny.settings.Get()
            cfg.useDynamicalOrientation = dynamic
            cfg.useNewOrbit = not dynamic
            destiny.settings.Apply(cfg)
            original = snapshot()
            bar.simulate(spin=True)
            self.assertEqual(snapshot(), original)
            with self.assertRaisesRegex(ValueError, 'fixed intercept'):
                bar.simulate(spin=True, nose_depth=.5)
            self.assertEqual(snapshot(), original)
