import destiny
from destiny.test import helpers


class _FixedPortalChecks(object):
    a = (0.0, 0.0, 0.0)
    b = (1000.0, 50.0, 300.0)
    aperture_radius = 10.0

    def setUp(self):
        super(_FixedPortalChecks, self).setUp()
        original = destiny.settings.Get()
        config = destiny.settings.GetDefault()
        config.useIterativeCollision = self.iterative
        destiny.settings.Apply(config)
        self.addCleanup(destiny.settings.Apply, original)

    def ship(self, x=0.0, y=0.0, z=8.0, vx=0.0, vz=-24.0, park=None):
        return helpers.create_space_ball(
            self.park if park is None else park, x=x, y=y, z=z,
            vx=vx, vz=vz, max_velocity=100.0)

    def configure(self, ship):
        self.assertIs(self.park.ConfigureFixedPortalPair(
            ship.id, *(self.a + self.b + (self.aperture_radius,))), True)

    def solid(self, x, y, z):
        ball = helpers.create_space_ball(self.park, x=x, y=y, z=z)
        self.park.SetBallFree(ball.id, False)
        return ball

    def check_unobstructed(self, reverse, goto=False):
        entry, exit_ = (self.b, self.a) if reverse else (self.a, self.b)
        reference = destiny.Ballpark()
        self.addCleanup(reference.ClearAll)
        # Distinct x/y offsets expose sign or handedness errors. A second
        # ballpark gives the exact normal-friction trajectory for this mode.
        args = (entry[0] + 2, entry[1] + 1, entry[2] + 8, 2.0, -24.0)
        ship = self.ship(*args)
        control = self.ship(*args, park=reference)
        if goto:
            self.park.GotoDirection(ship.id, 0, 0, -1)
            reference.GotoDirection(control.id, 0, 0, -1)
        self.configure(ship)
        self.park.Evolve()
        reference.Evolve()
        self.assertLess(control.z, entry[2])
        self.assertAlmostEqual(ship.x, exit_[0] - (control.x - entry[0]), places=4)
        self.assertAlmostEqual(ship.y, exit_[1] + (control.y - entry[1]), places=4)
        self.assertAlmostEqual(ship.z, exit_[2] - (control.z - entry[2]), places=4)
        self.assertAlmostEqual(ship.vx, -control.vx, places=4)
        self.assertAlmostEqual(ship.vy, control.vy, places=4)
        self.assertAlmostEqual(ship.vz, -control.vz, places=4)

    def test_remaining_motion_and_velocity(self):
        self.check_unobstructed(False)

    def test_reverse_link(self):
        self.check_unobstructed(True)

    def test_goto_crossing(self):
        self.check_unobstructed(False, goto=True)

    def test_dynamic_ship_basis_and_angular_velocity_turn_with_link(self):
        from destiny.test.net.server.helpers import add_ball_to_park

        config = destiny.settings.Get()
        config.useDynamicalOrientation = True
        destiny.settings.Apply(config)
        reference = destiny.Ballpark()
        self.addCleanup(reference.ClearAll)

        def oriented_ship(park):
            ship = add_ball_to_park(
                park, ball_id=23, mass=13000000.0, radius=2.0, max_velocity=100,
                z=8.0, vz=-24.0, agility=0.9)
            # Tilt about X, then give all three world angular components a value.
            park.SetBallRotation(ship.id, 0.6, 0.0, 0.0, 0.8)
            park.SetBallAngularVelocity(ship.id, 0.12, -0.08, 0.17)
            return ship

        ship = oriented_ship(self.park)
        control = oriented_ship(reference)
        self.configure(ship)
        self.park.Evolve()
        reference.Evolve()
        self.assertGreater(ship.z, self.b[2])
        self.assertAlmostEqual(ship.wx, -control.wx, places=4)
        self.assertAlmostEqual(ship.wy, control.wy, places=4)
        self.assertAlmostEqual(ship.wz, -control.wz, places=4)
        # Rotated axes also work for the equivalent quaternion with opposite sign.
        for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
            actual = ship.GetRotatedVector(list(axis))
            original = control.GetRotatedVector(list(axis))
            for got, expected in zip(actual, (-original[0], original[1], -original[2])):
                self.assertAlmostEqual(got, expected, places=4)

    def test_clear_restores_ordinary_motion(self):
        ship = self.ship()
        self.configure(ship)
        self.assertIsNone(self.park.ClearFixedPortalPair())
        self.park.ClearFixedPortalPair()
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)
        self.assertLess(ship.z, 0.0)

    def test_ship_surface_fails_clearance_even_when_center_is_inside(self):
        # The center fits, but a ship of radius 2 overlaps the outer rim.
        ship = self.ship(x=9.0)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 9.0)
        self.assertLess(ship.z, 0.0)

    def check_swept_rim(self, x, vx):
        reference = destiny.Ballpark()
        self.addCleanup(reference.ClearAll)
        ship = self.ship(x=x, vx=vx)
        control = self.ship(x=x, vx=vx, park=reference)
        self.configure(ship)
        self.park.Evolve()
        reference.Evolve()
        self.assertLess(control.z, 0.0)
        for component in ('x', 'y', 'z', 'vx', 'vy', 'vz'):
            self.assertAlmostEqual(getattr(ship, component), getattr(control, component), places=4)

    def test_oblique_approach_leading_hemisphere_clips_rim(self):
        # The center passes x=7 on the plane, but at z=1 the center is
        # already at x=10 and the leading hemisphere intersects the rim.
        self.check_swept_rim(31, -72)

    def test_oblique_departure_trailing_hemisphere_clips_rim(self):
        # Entry clearance holds. After mapping, the center would reach
        # exit-local x=-10 at z=1 while the sphere still straddles the plane.
        self.check_swept_rim(-17, 72)

    def test_back_side_is_inactive(self):
        ship = self.ship(z=-8.0, vz=24.0)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)
        self.assertGreater(ship.z, 0.0)

    def test_nonmassive_ship_does_not_cross(self):
        ship = self.ship()
        self.configure(ship)
        self.park.SetBallMassive(ship.id, False)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)
        self.assertLess(ship.z, 0.0)

    def test_second_free_ship_leaves_ballpark_on_ordinary_solver(self):
        ship = self.ship()
        self.configure(ship)
        self.ship(x=250, vz=0)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)
        self.assertLess(ship.z, 0.0)

    def test_invalid_endpoints_are_rejected(self):
        ship = self.ship()
        self.assertFalse(self.park.ConfigureFixedPortalPair(
            ship.id, *(self.a + self.a + (self.aperture_radius,))))
        self.assertFalse(self.park.ConfigureFixedPortalPair(
            ship.id, *(self.a + self.b + (float('nan'),))))
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)
        self.assertLess(ship.z, 0.0)

    def test_solid_before_entry_wins(self):
        ship = self.ship()
        self.solid(0, 0, 1)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)

    def test_solid_at_entry_time_wins(self):
        ship = self.ship()
        # The sum of radii is 4. First sphere contact is exactly at z=0.
        self.solid(0, 0, -4)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)

    def test_solid_on_abandoned_source_path_cannot_stop_crossing(self):
        ship = self.ship()
        self.solid(0, 0, -10)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, self.b[0], places=4)
        self.assertGreater(ship.z, self.b[2])

    def test_blocked_exit_suppresses_crossing(self):
        ship = self.ship()
        self.solid(*self.b)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, 0.0)

    def test_solid_after_exit_stops_remaining_motion_at_contact(self):
        ship = self.ship()
        self.solid(self.b[0], self.b[1], self.b[2] + 10)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, self.b[0], places=4)
        self.assertAlmostEqual(ship.z, self.b[2] + 6, places=4)
        self.assertAlmostEqual(ship.vz, 0.0, places=4)

    def test_capsule_at_exit_is_not_missed_by_source_partition(self):
        ship = self.ship()
        # This non-massive parent contributes only its static capsule.
        parent = helpers.add_ball_to_park(
            self.park, x=self.b[0], y=self.b[1], z=self.b[2])
        parent.AddMiniCapsule(-5, 0, 9, 5, 0, 9, 1)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, self.b[0], places=4)
        self.assertAlmostEqual(ship.z, self.b[2] + 6, places=4)
        self.assertAlmostEqual(ship.vz, 0.0, places=4)

    def test_exit_box_surface_stops_hull_before_its_center_reaches_face(self):
        ship = self.ship()
        parent = helpers.add_ball_to_park(
            self.park, x=self.b[0], y=self.b[1], z=self.b[2])
        parent.AddMiniBox(-5, -5, 8, 10, 0, 0, 0, 10, 0, 0, 0, 2)
        self.configure(ship)
        self.park.Evolve()
        self.assertAlmostEqual(ship.x, self.b[0], places=4)
        self.assertAlmostEqual(ship.z, self.b[2] + 6, places=4)
        self.assertAlmostEqual(ship.vz, 0.0, places=4)


class TestFixedPortalSimpleCollision(_FixedPortalChecks, helpers.BallparkTestCase):
    iterative = False


class TestFixedPortalIterativeCollision(_FixedPortalChecks, helpers.BallparkTestCase):
    iterative = True
