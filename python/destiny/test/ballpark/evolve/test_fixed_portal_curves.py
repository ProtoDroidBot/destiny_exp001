import math
import unittest
from importlib.util import find_spec

import destiny
from destiny.test import helpers
from destiny.test.net.server.helpers import add_ball_to_park


# Only the native test build supplies this bridge. A broken dependency in an
# existing bridge should fail loudly instead of silently skipping the tests.
probe = None
if find_spec('_destiny_portal_probe') is not None:
    import _destiny_portal_probe as probe


@unittest.skipIf(probe is None, 'build the optional destiny_portal_probe native test target')
class TestFixedPortalClientCurves(helpers.BallparkTestCase):
    def check_curves(self, iterative, dynamic, fractions=(0.2, 0.3, 0.4, 0.7, 1.0),
                     skip_emergence=False):
        original = destiny.settings.Get()
        self.addCleanup(destiny.settings.Apply, original)
        config = destiny.settings.GetDefault()
        config.useIterativeCollision = iterative
        config.useDynamicalOrientation = dynamic
        destiny.settings.Apply(config)
        control_park = destiny.Ballpark()
        self.addCleanup(control_park.ClearAll)

        def setup_park(park):
            # The vector curve is ego-relative. A distinct fixed, non-massive
            # ego at the origin keeps the reference frame still.
            ego = add_ball_to_park(park, ball_id=4, is_free=False, is_massive=False)
            park.ego = ego.id
            ship = add_ball_to_park(park, ball_id=5, mass=13000000, radius=2,
                                    max_velocity=100, x=1, z=8, vx=2, vz=-24, agility=0.9)
            if dynamic:
                park.SetBallRotation(ship.id, 0.6, 0.0, 0.0, 0.8)
                park.SetBallAngularVelocity(ship.id, 0.12, -0.08, 0.17)
            return ship

        second = 10000000
        if skip_emergence:
            # Consume the special first OnTick before creating either ship.
            # Subsequent ticks stamp Evolve at the start of their interval.
            probe.tick(self.park, second)
            probe.tick(control_park, second)
        ship = setup_park(self.park)
        control = setup_park(control_park)
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, 0, 0, 0, 1000, 50, 300, 10))
        # First tick ends at 1 s. The client samples two ticks behind the
        # supplied clock. Use increasing times on either side of the crossing.
        first_tick = 2 * second if skip_emergence else second
        probe.tick(self.park, first_tick)
        probe.tick(control_park, first_tick)
        for fraction in fractions:
            if skip_emergence and fraction > 1.0:
                # Retire the portal step without the client ever sampling an
                # emerged transform. Read the next ordinary tick's curves.
                probe.tick(self.park, first_tick + second)
                probe.tick(control_park, first_tick + second)
            when = 2 * second + int(fraction * second)
            p, q = probe.sample(ship, when)
            p0, q0 = probe.sample(control, when)
            self.assertTrue(all(math.isfinite(v) for v in p + q + p0 + q0))
            if fraction < 0.4:
                self.assertGreater(p0[2], 0)
                expected_pos, expected_rot = p0, q0
            else:
                self.assertLess(p0[2], 0)
                expected_pos = (1000-p0[0], 50+p0[1], 300-p0[2])
                # Hamilton product of the world-space Y half-turn and q0.
                expected_rot = (q0[2], q0[3], -q0[0], -q0[1])
            for got, expected in zip(p, expected_pos):
                self.assertAlmostEqual(got, expected, places=3)
            # q and -q represent the same orientation.
            dot = abs(sum(a*b for a, b in zip(q, expected_rot)))
            self.assertAlmostEqual(dot, 1.0, places=4)
            self.assertEqual(probe.sample(ship, when), (p, q))

    def test_simple_solver_legacy_heading(self):
        self.check_curves(False, False)

    def test_iterative_solver_legacy_heading(self):
        self.check_curves(True, False)

    def test_simple_solver_dynamic_orientation(self):
        self.check_curves(False, True)

    def test_iterative_solver_dynamic_orientation(self):
        self.check_curves(True, True)

    def test_first_visible_frame_already_beyond_portal(self):
        self.check_curves(False, False, (0.7, 1.0))

    def test_next_tick_after_client_skips_emergence(self):
        self.check_curves(False, False, (0.2, 1.7), skip_emergence=True)

    def test_accepted_traversal_snapshot_and_retirement(self):
        second = 10000000
        probe.tick(self.park, second)
        ego = add_ball_to_park(self.park, ball_id=4, is_free=False, is_massive=False)
        self.park.ego = ego.id
        ship = add_ball_to_park(self.park, ball_id=5, mass=13000000, radius=2,
                                max_velocity=100, x=1001, y=50, z=308, vz=-24, agility=0.9)
        a, b = (0., 0., 0.), (1000., 50., 300.)
        observed = self.park.GetFixedPortalTraversal
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, *a, *b, 10))
        self.assertIsNone(observed(ship.id, 22000000))
        probe.tick(self.park, 2*second)
        self.assertEqual(observed(ship.id, 22000000), ('B', 'B', a, b, 10))
        self.assertEqual(observed(ship.id, 27000000), ('B', 'A', a, b, 10))
        self.assertIsNone(observed(ego.id, 22000000))
        self.assertIsNone(observed(ship.id, 2*second-1))
        self.assertIsNone(observed(ship.id, 3*second+1))
        self.park.ClearFixedPortalPair()
        self.assertIsNone(observed(ship.id, 22000000))
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, *a, *b, 11))
        self.assertIsNone(observed(ship.id, 22000000))
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, *a, *b, 10))
        self.assertEqual(observed(ship.id, 22000000), ('B', 'B', a, b, 10))
        probe.tick(self.park, 3*second)
        self.assertIsNone(observed(ship.id, 27000000))
        self.assertIsNone(observed(ship.id, 32000000))

    def test_rejected_clearance_has_no_accepted_sample(self):
        probe.tick(self.park, 10000000)
        ship = add_ball_to_park(self.park, ball_id=5, mass=13000000, radius=2,
                                max_velocity=100, x=8.5, z=8, vz=-24, agility=0.9)
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, 0, 0, 0, 1000, 50, 300, 10))
        probe.tick(self.park, 20000000)
        self.assertIsNone(self.park.GetFixedPortalTraversal(ship.id, 22000000))
        self.assertIsNone(self.park.GetFixedPortalTraversal(ship.id, 27000000))
