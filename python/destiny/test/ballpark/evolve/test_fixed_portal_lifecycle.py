import destiny
from destiny.test import helpers
from destiny.test.net.server.helpers import add_ball_to_park


class _PortalLifecycleChecks(object):
    entrance = (0.0, 0.0, 0.0)
    exit = (50000000.0, 50.0, 300.0)

    def setUp(self):
        super(_PortalLifecycleChecks, self).setUp()
        before = destiny.settings.Get()
        config = destiny.settings.GetDefault()
        config.useIterativeCollision = self.iterative
        destiny.settings.Apply(config)
        self.addCleanup(destiny.settings.Apply, before)
        self.park.isMaster = True

    def ship(self, park, ball_id=23):
        # An interactive ball keeps its bubble live on the master park.
        return add_ball_to_park(park, ball_id=ball_id, is_interactive=True,
                                mass=13000000.0, agility=0.9, radius=2.0,
                                max_velocity=100.0, z=8.0, vz=-24.0)

    def link(self, ship):
        self.assertTrue(self.park.ConfigureFixedPortalPair(
            ship.id, *(self.entrance + self.exit + (10.0,))))

    def test_reinsert_in_exit_bubble_and_continue_toward_mapped_goto(self):
        ship = self.ship(self.park)
        # Master parks assign membership when AddBall inserts the ship.
        old_bubble = ship.newBubbleId
        self.assertGreaterEqual(old_bubble, 0)
        self.assertIn(ship.id, self.park.GetBallIdsInRange(*(self.entrance + (100.,))))
        self.assertNotIn(ship.id, self.park.GetBallIdsInRange(*(self.exit + (100.,))))
        self.park.GotoPoint(ship.id, 1., 3., -2500.)
        self.link(ship)

        self.park.Evolve()
        self.assertGreaterEqual(ship.newBubbleId, 0)
        self.assertNotEqual(ship.newBubbleId, old_bubble)
        self.assertNotIn(ship.id, self.park.GetBallIdsInRange(*(self.entrance + (100.,))))
        self.assertIn(ship.id, self.park.GetBallIdsInRange(*(self.exit + (100.,))))
        target = (self.exit[0] - 1., self.exit[1] + 3., self.exit[2] + 2500.)
        self.assertEqual((ship.gotoX, ship.gotoY, ship.gotoZ), target)
        first_z = ship.z
        self.assertGreater(first_z, self.exit[2])

        self.park.Evolve()
        self.assertGreater(ship.z, first_z)
        self.assertGreater(ship.vz, 0.)
        self.assertEqual((ship.gotoX, ship.gotoY, ship.gotoZ), target)
        self.assertIn(ship.id, self.park.GetBallIdsInRange(ship.x, ship.y, ship.z, 1.))

    def test_removed_ship_id_does_not_inherit_link_or_cached_step(self):
        ship = self.ship(self.park)
        self.link(ship)
        self.park.Evolve()
        self.assertGreater(ship.z, self.exit[2])
        ball_id = ship.id
        self.park.RemoveBall(ball_id)
        self.assertTrue(ship.isMoribund)
        self.assertIsNone(self.park.GetFixedPortalPair())

        replacement = self.ship(self.park, ball_id)
        self.assertIsNone(self.park.GetFixedPortalPair())
        self.assertEqual(replacement.id, ball_id)
        self.assertFalse(replacement.isMoribund)
        self.park.Evolve()
        self.assertAlmostEqual(replacement.x, 0.)
        self.assertLess(replacement.z, 0.)
        self.assertLess(replacement.vz, 0.)

    def test_read_only_geometry_follows_configuration(self):
        self.assertIsNone(self.park.GetFixedPortalPair())
        # Preserve a fractional absolute position and an ID larger than 32 bits.
        ship = self.ship(self.park, 2**40 + 23)
        a = (2.0**43 + 0.125, -3.75, 7.5)
        b = (-2.0**43 - 0.0625, 12.5, -18.125)
        self.assertTrue(self.park.ConfigureFixedPortalPair(ship.id, *(a + b + (5.5,))))
        snapshot = self.park.GetFixedPortalPair()
        self.assertEqual(snapshot, (ship.id, a, b, 5.5))
        self.assertFalse(self.park.ConfigureFixedPortalPair(ship.id, *(a + b + (-1.,))))
        self.assertEqual(self.park.GetFixedPortalPair(), snapshot)
        self.link(ship)
        self.assertEqual(self.park.GetFixedPortalPair(),
                         (ship.id, self.entrance, self.exit, 10.))
        self.park.ClearFixedPortalPair()
        self.assertIsNone(self.park.GetFixedPortalPair())
        self.assertEqual(snapshot, (ship.id, a, b, 5.5))
        self.link(ship)
        self.park.ClearAll()
        self.assertIsNone(self.park.GetFixedPortalPair())

    def test_fixed_body_in_space_between_apertures_is_never_hit(self):
        ship = self.ship(self.park)
        # This sphere covers the middle of the straight chord between the
        # pre-cross and post-cross positions. Neither physical motion segment
        # approaches it.
        add_ball_to_park(self.park, ball_id=99, is_free=False, is_massive=True,
                         x=self.exit[0]*.5, y=self.exit[1]*.5, z=self.exit[2]*.5,
                         radius=64., vx=0., vy=0., vz=0.)
        reference = destiny.Ballpark()
        self.addCleanup(reference.ClearAll)
        reference.isMaster = True
        control = self.ship(reference)
        self.link(ship)
        self.park.Evolve()
        reference.Evolve()
        self.assertLess(control.z, 0.)
        self.assertAlmostEqual(ship.x, self.exit[0], places=4)
        self.assertAlmostEqual(ship.z, self.exit[2] - control.z, places=4)
        self.assertAlmostEqual(ship.vz, -control.vz, places=4)


class TestPortalLifecycleLegacy(_PortalLifecycleChecks, helpers.BallparkTestCase):
    iterative = False


class TestPortalLifecycleIterative(_PortalLifecycleChecks, helpers.BallparkTestCase):
    iterative = True
