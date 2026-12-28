"""Exercise client steering through a simulated Michelle release and rebind."""
import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
from types import CodeType, FunctionType, SimpleNamespace
import unittest
from unittest import mock
import zipfile


ROOT = Path(__file__).resolve().parents[2]
CLIENTS = ROOT.parents[1] / "clientbuilds"
ARCHIVE = CLIENTS / "EF-3767371_e6c7_final1/EVE Frontier/stillness/code.ccp"
if not ARCHIVE.is_file():
    ARCHIVE = CLIENTS / "3767371/EVE Frontier/stillness/code.ccp"
E6C8_ARCHIVE = CLIENTS / "EF-3876833-e6c8/EVE Frontier/stillness/code.ccp"
MODULE = ROOT / "python/frontier_portal_input.py"


def rotate(v):
    return -v[0], v[1], -v[2]


def point(v):
    return 100 - v[0], v[1], 60 - v[2]


class TestPortalInput(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("frontier_portal_input", MODULE)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        self.tasks = []
        modules = mock.patch.dict(sys.modules, {
            "uthread2": SimpleNamespace(StartTasklet=self.tasks.append),
            "destiny": SimpleNamespace(DSTBALL_STOP=2),
        })
        modules.start()
        self.addCleanup(modules.stop)
        self.stock = []

        def original(owner, *args, **kwargs):
            self.stock.append((args, kwargs))
            return "stock"

        class Flight:
            _strafe_to_native_thrust = staticmethod(lambda axes: (-axes[1]*4, axes[0]*4, 0))
            CmdStopShip = SetSpeed = SetMaxSpeed = original
        for name in self.api._NAV:
            setattr(Flight, name, original)
        self.api.install_navigation(Flight)
        self.api.install_commands(Flight)
        self.api.install_hud(Flight)
        self.flight = Flight()
        self.remote = mock.Mock()
        self.ball = SimpleNamespace(id=23, isMoribund=False, mode=0, rx=0, ry=1, rz=0, rw=0)
        self.park = SimpleNamespace(ego=23, solarsystemID=200, balls={23:self.ball}, validState=True,
                                    released=False, remoteBallpark=self.remote)
        self.args = ("ab", 23, 100, 200, point, rotate)

    def begin(self):
        self.assertTrue(self.api.begin(*self.args))

    def replay(self):
        self.assertTrue(self.api.ready("ab", self.park))
        self.assertTrue(self.api.ready("ab", self.park))
        self.assertEqual(len(self.tasks), 1)
        self.assertEqual(self.remote.method_calls, [])
        self.tasks.pop()()

    def test_capture_before_park_release_and_replay_only_once(self):
        self.assertEqual(self.flight._handle_pitch_request(.1), "stock")
        self.begin()
        self.flight._handle_speed_fraction_request(fraction=.3)
        self.flight._handle_heading_request((.6, 0., -.8))
        self.flight._handle_strafe_request((.25, .5))
        self.flight._handle_pitch_request(.2)
        self.flight._handle_pitch_rate_request(.5)
        self.flight._handle_yaw_rate_request(-.25)
        self.flight._handle_roll_rate_request(.4)
        self.flight._handle_brake_request(.1)
        self.begin()  # duplicate commit cannot reset the queued inputs
        self.assertFalse(self.api.ready("other", self.park))
        for key, value in (("ego", 99), ("solarsystemID", 100), ("validState", False),
                           ("released", True), ("remoteBallpark", None), ("balls", {})):
            with mock.patch.object(self.park, key, value):
                self.assertFalse(self.api.ready("ab", self.park))
        self.assertEqual(self.tasks, [])
        self.replay()
        self.assertEqual(self.remote.method_calls, [
            mock.call.CmdSetSpeedFraction(.3), mock.call.CmdSetHeading((-.6, 0., .8)),
            mock.call.CmdSetStrafingThrust((-2., 1., 0.)), mock.call.CmdSetPitch(.2),
            mock.call.CmdSetPitchRate(.5), mock.call.CmdSetYawRate(-.25),
            mock.call.CmdSetRollRate(.4), mock.call.CmdSetBrakeFraction(.1),
        ])
        self.assertFalse(self.api.ready("ab", self.park))
        self.assertFalse(self.api.begin(*self.args))
        self.assertEqual(self.flight._handle_pitch_request(.1), "stock")
        self.assertEqual(len(self.stock), 2)

    def test_stop_barrier_and_latest_axis_including_neutral(self):
        self.begin()
        self.flight.SetMaxSpeed()
        self.flight._handle_roll_rate_request(.8)
        self.flight.CmdStopShip()
        for i in range(500):
            self.flight._handle_yaw_rate_request(i / 500)
            self.flight._handle_speed_fraction_request(i / 500)
        self.flight._handle_yaw_rate_request(0.)
        self.flight.SetSpeed(.7, initing=True)
        self.replay()
        self.assertEqual(self.remote.method_calls, [
            mock.call.CmdStop(), mock.call.CmdSetSpeedFraction(.998), mock.call.CmdSetYawRate(0.),
        ])

    def test_hud_uses_forward_of_already_rotated_destination_ship(self):
        self.begin()
        self.ball.mode = 2
        self.flight.SetSpeed(speedRatio=.4)
        self.flight.SetMaxSpeed()
        self.replay()
        self.assertEqual(self.remote.method_calls,
                         [mock.call.CmdGotoDirection(0., 0., -1.), mock.call.CmdSetSpeedFraction(1.)])

    def test_source_and_destination_coordinates_are_distinct(self):
        self.begin()
        self.assertTrue(self.api.buffer_goto(1., 2., 3., point=True))
        self.api.eye_crossed("ab")
        self.flight._handle_heading_request((0, 0, 1))
        self.replay()
        self.assertEqual(self.remote.method_calls, [
            mock.call.CmdGotoPoint(99., 2., 57.), mock.call.CmdSetHeading((0, 0, 1)),
        ])
        self.assertFalse(self.api.buffer_goto(1., 2., 3.))

    def test_cancel_replacement_and_timeout_never_replay_stale_commands(self):
        with mock.patch.object(self.api.time, "monotonic", return_value=1) as now:
            self.begin()
            self.flight.SetSpeed(.2)
            self.assertTrue(self.api.ready("ab", self.park))
            self.api.cancel("ab")
            self.assertTrue(self.api.begin("bc", *self.args[1:]))
            self.flight.SetSpeed(.3)
            self.tasks.pop()()
            self.assertEqual(self.remote.method_calls, [])
            now.return_value = 7
            with self.assertLogs("evejs.portals", level="WARNING"):
                self.assertEqual(self.flight.SetMaxSpeed(), "stock")
            self.assertFalse(self.api.ready("bc", self.park))

    def test_denial_and_unknown_delivery_do_not_repeat_or_block_later_requests(self):
        self.begin()
        self.remote.CmdSetPitch.side_effect = RuntimeError("reply lost")
        self.remote.CmdSetYawRate.return_value = False
        self.flight._handle_pitch_request(.2)
        self.flight._handle_yaw_rate_request(.4)
        self.flight._handle_roll_rate_request(.6)
        with self.assertLogs("evejs.portals", level="WARNING") as log:
            self.replay()
        self.assertEqual(len(log.output), 2)
        self.remote.CmdSetRollRate.assert_called_once_with(.6)
        self.remote.CmdSetPitch.assert_called_once_with(.2)
        self.assertFalse(self.api.ready("ab", self.park))

    def test_yielding_request_cannot_resume_on_replaced_park(self):
        self.begin()
        self.remote.CmdSetPitch.side_effect = lambda _: setattr(self.park, "released", True)
        self.flight._handle_pitch_request(.2)
        self.flight._handle_yaw_rate_request(.4)
        self.replay()
        self.remote.CmdSetYawRate.assert_not_called()
        self.api.cancel("ab")
        self.assertEqual(self.flight.CmdStopShip(), "stock")

    def test_failed_capture_preserves_stock_handler_and_other_controls(self):
        self.begin()
        with self.assertLogs("evejs.portals", level="ERROR"):
            self.assertEqual(self.flight._handle_heading_request((float("nan"),0,0)), "stock")
        self.flight._handle_yaw_rate_request(.2)
        self.replay()
        self.remote.CmdSetYawRate.assert_called_once_with(.2)

    def test_new_pilot_session_cannot_feed_or_drain_the_old_buffer(self):
        self.begin()
        self.flight.SetMaxSpeed()
        with mock.patch("builtins.session", SimpleNamespace(shipid=99, solarsystemid=200), create=True):
            self.assertEqual(self.flight.CmdStopShip(), "stock")
        self.assertFalse(self.api.ready("ab", self.park))
        self.assertEqual(self.remote.method_calls, [])

    def test_rescheduling_after_release_cannot_resend_an_attempted_request(self):
        self.begin()
        self.remote.CmdSetPitch.side_effect = lambda _: setattr(self.park, "remoteBallpark", None)
        self.flight._handle_pitch_request(.2)
        self.flight._handle_yaw_rate_request(.4)
        self.replay()
        self.park.remoteBallpark = rebound = mock.Mock()
        self.assertTrue(self.api.ready("ab", self.park))
        self.tasks.pop()()
        self.assertEqual(self.remote.method_calls, [mock.call.CmdSetPitch(.2)])
        self.assertEqual(rebound.method_calls, [mock.call.CmdSetYawRate(.4)])

    @unittest.skipUnless(E6C8_ARCHIVE.is_file() and sys.version_info[:2] == (3, 12), "stock 3876833 archive")
    def test_real_cycle8_controls_keep_ship_coordinates_across_rebind(self):
        with zipfile.ZipFile(E6C8_ARCHIVE) as archive:
            data = archive.read("frontier/navigation/client/integration.pyc")
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "50ca7e5f979a172ae5fa42e88942a9c96cad3c1624a7055ec3597af134dd6177")
        module = marshal.loads(data[16:])
        cls = next(c for c in module.co_consts if isinstance(c, CodeType) and c.co_name == "ShipNavigationIntegration")
        names = set(self.api._NAV) | {"request_axis_rate", "request_ship_frame_thrust",
                                      "_handle_strafe_limit_request", "_strafe_to_native_thrust"}
        methods = {c.co_name: FunctionType(c, {}) for c in cls.co_consts
                   if isinstance(c, CodeType) and c.co_name in names}
        self.assertEqual(methods.keys(), names)
        nav = type(cls.co_name, (), methods)
        self.api.install_navigation(nav)
        pilot = nav()
        self.begin()
        pilot._handle_strafe_request((.2, .3))
        pilot.request_ship_frame_thrust(thrust=(1., 2., -4.))
        pilot.request_axis_rate(((1., 0., 0.), .2, None))
        pilot.request_axis_rate(axis_rate=((0., 1., 0.), -.2, (2., 0., 1.)))
        pilot._handle_strafe_limit_request(ball_id=23, limit=.4)
        self.replay()
        self.assertEqual(self.remote.method_calls, [
            mock.call.CmdSetStrafingThrust((1., 2., -4.)),
            mock.call.CmdSetAxisRate((0., 1., 0.), -.2, (2., 0., 1.)),
            mock.call.CmdSetStrafeLimit(.4),
        ])
        self.assertFalse(self.api.ready("ab", self.park))

    @unittest.skipUnless(ARCHIVE.exists() and sys.version_info[:2] == (3, 12), "stock 3767371 archive")
    def test_real_3767371_handlers_capture_before_any_service_or_remote_access(self):
        classes = [
            ("frontier/navigation/client/integration.pyc", "ShipNavigationIntegration",
             self.api.install_navigation, list(self.api._NAV) + ["_strafe_to_native_thrust"]),
            ("eve/client/script/ui/eveCommands.pyc", "EveCommandService", self.api.install_commands, ["CmdStopShip"]),
            ("eve/client/script/ui/inflight/shipHud/activeShipController.pyc", "ActiveShipController",
             self.api.install_hud, ["SetSpeed", "SetMaxSpeed"]),
        ]
        instances = []
        with zipfile.ZipFile(ARCHIVE) as archive:
            for path, name, install, methods in classes:
                module = marshal.loads(archive.read(path)[16:])
                cls = next(c for c in module.co_consts if isinstance(c, CodeType) and c.co_name == name)
                code = {c.co_name: FunctionType(c, {}) for c in cls.co_consts
                        if isinstance(c, CodeType) and c.co_name in methods}
                self.assertCountEqual(code, methods)
                wrapper = type(name, (), code)
                install(wrapper)
                instances.append(wrapper())
        nav, cmd, hud = instances
        self.begin()
        cmd.CmdStopShip()
        nav._get_strafe_acceleration = lambda: 20
        nav._handle_strafe_request((.25, .5))
        nav._handle_heading_request((1.,0.,0.))
        hud.SetSpeed(.7)
        self.replay()
        self.assertEqual(self.remote.method_calls, [
            mock.call.CmdStop(), mock.call.CmdSetStrafingThrust((-10.,5.,0.)),
            mock.call.CmdSetHeading((-1.,0.,0.)), mock.call.CmdSetSpeedFraction(.7),
        ])


if __name__ == "__main__":
    unittest.main()
