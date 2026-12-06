"""Offline tests for authority, lifecycle, RPC negotiation and renderer restoration."""
import hashlib
import importlib.util
import json
import marshal
import math
from pathlib import Path
import sys
import tempfile
from types import CodeType, FunctionType, SimpleNamespace
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
STOCK_ARCHIVE = ROOT.parents[1] / "clientbuilds/3767371/EVE Frontier/stillness/code.ccp"
PAIR = (23, 4, 0., 0., 0., 100., 0., 60., 10.)
HIT = (23, 4, 1, 0, .3, (99., .5, 65.), (0., 0., 15.), (0., 1., 0., 0.), (1., 2., 3.), None)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePark:
    localActions = {"RemoveBalls"}

    def __init__(self):
        self.ego = 23
        self.currentTime, self.time, self.tickInterval = 20, 200000000, 1000
        self.solarsystemID = 1091
        self.balls = {23: SimpleNamespace(id=23, x=1., y=.5, z=-5., vx=0., vy=0., vz=-15.,
                                        rx=0., ry=0., rz=0., rw=1., wx=.5, wy=1., wz=1.5,
                                        gotoX=1., gotoY=2., gotoZ=-100., mode=2, isMoribund=False)}
        self.validState = True
        self.released = False
        self.remoteBallpark = None
        self.effects = []

    def DoPreTick(self, stamp, *args): pass
    def DoPostTick(self, stamp): pass
    def InitializeRemoteBallpark(self): return "bound"
    def SetState(self, bag): return "base"
    def Release(self): self.released = True
    def RemoveBall(self, ident): self.balls.pop(ident)
    def RemoveBalls(self, ids):
        for ident in ids:
            self.RemoveBall(ident)

    def update(self, ident, names, values):
        self.effects.append((ident, names, values))
        for name, value in zip(names.split(), values, strict=True):
            setattr(self.balls[ident], name, value)

    def SetBallPosition(self, ident, *v): self.update(ident, "x y z", v)
    def SetBallVelocity(self, ident, *v): self.update(ident, "vx vy vz", v)
    def SetBallRotation(self, ident, *v): self.update(ident, "rx ry rz rw", v)
    def SetBallAngularVelocity(self, ident, *v): self.update(ident, "wx wy wz", v)
    def GotoPoint(self, ident, *v): self.update(ident, "gotoX gotoY gotoZ", v)


class Authority(unittest.TestCase):
    def setUp(self):
        self.flags = []
        self.native = mock.Mock()
        self.native.valid.return_value = True
        self.blue = SimpleNamespace(pyos=SimpleNamespace(GetArg=lambda: self.flags),
                                    paths=SimpleNamespace(ResolvePath=lambda _: str(ROOT / "python")))
        self.threads = SimpleNamespace(StartTasklet=lambda task: task())
        self.enterContext(mock.patch.dict(sys.modules, blue=self.blue, _frontier_portal=self.native,
                                          uthread2=self.threads))
        self.portal = load("frontier_portal", ROOT / "python/frontier_portal.py")
        sys.modules["frontier_portal"] = self.portal
        adapter = load("adapter", ROOT.parent / "3767371custom3_portals/tools/frontier-client/portal_3767371_adapter.py")

        class Park(FakePark): pass

        adapter.install_park(Park)
        self.park = Park()
        self.ship = self.park.balls[23]
        self.driver = mock.Mock(scene=SimpleNamespace(ballpark=self.park), antiAliasingQuality=3,
                                enableUpscaling=True)
        self.portal.bind_driver(self.driver, self.driver.scene)

    def test_dispatch_gates_physics_and_restores_driver(self):
        p = self.park
        self.assertTrue({"SetFixedPortalPair", "ApplyFixedPortalCrossing", "RemoveFixedPortalPair",
                         "RemoveBalls"} <= p.localActions)
        self.assertFalse(p.SetFixedPortalPair(24, *PAIR[1:]))
        self.assertTrue(p.SetFixedPortalPair(*PAIR))
        self.assertFalse(p.ConfigureFixedPortalPair(23, *PAIR[2:]))
        self.assertEqual((self.driver.antiAliasingQuality, self.driver.enableUpscaling), (0, False))
        self.driver.ConfigureFixedPortalPair.assert_called_once_with(*PAIR[2:])
        p.DoPreTick(19)
        p.DoPostTick(20)
        self.assertEqual(p.effects, [])
        self.native.trace.assert_not_called()
        self.assertTrue(p.ApplyFixedPortalCrossing(*HIT))
        self.assertEqual((self.ship.x, self.ship.y, self.ship.z), HIT[5])
        self.assertEqual(self.ship.vz, 15.)
        self.assertEqual(self.ship.wx, 1.)
        self.assertEqual(p.GetFixedPortalTraversal(23, p.time)[:2], ("A", "B"))
        self.assertEqual(p.GetFixedPortalTraversal(23, p.time - 9000000)[:2], ("A", "A"))
        self.assertTrue(p.RemoveFixedPortalPair(23, 4))
        self.assertIsNone(p.GetFixedPortalPair())
        self.assertEqual((self.driver.antiAliasingQuality, self.driver.enableUpscaling), (3, True))
        self.driver.ClearFixedPortalPair.assert_called_once()

    @unittest.skipUnless(sys.version_info[:2] == (3, 12) and STOCK_ARCHIVE.is_file(),
                         "Optional offline comparison requires CPython 3.12 and the 3767371 retail archive")
    def test_original_michelle_dispatch_synchronizes_then_applies_actions(self):
        # Exercise exactly the verified pure Python dispatch method with fake
        # services. No native Blue host, launcher, remote or game client runs.
        with zipfile.ZipFile(STOCK_ARCHIVE) as archive:
            data = archive.read("eve/client/script/remote/michelle.pyc")
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "cf5a75d36a84d31aea33b77c5cc836b1a8a06b2d6f743fab46e4014dc9c96d85")
        code = marshal.loads(data[16:])
        for name in ("Park", "RealFlushState"):
            code = next(c for c in code.co_consts if isinstance(c, CodeType) and c.co_name == name)
        log = mock.Mock()
        flush = FunctionType(code, {"IsFullLogging": lambda: False, "stdlog": log})
        p = self.park
        p.broker = mock.Mock()
        p.nonDestinyCriticalFunctions = set()
        p.SynchroniseToSimulationTime = mock.Mock(return_value=True)
        flush(p, [(20, ("SetFixedPortalPair", PAIR)), (20, ("ApplyFixedPortalCrossing", HIT))])
        self.assertTrue(p.shouldRebase)
        p.SynchroniseToSimulationTime.assert_called_once_with(20)
        self.assertEqual(self.ship.z, 65.)
        flush(p, [(20, ("RemoveFixedPortalPair", (23, 4)))])
        self.assertIsNone(p.GetFixedPortalPair())
        log.error.assert_not_called()

    def test_sequence_revision_and_ship_lifetime(self):
        p = self.park
        self.assertFalse(p.ApplyFixedPortalCrossing(*HIT))
        self.assertTrue(p.SetFixedPortalPair(*PAIR))
        self.assertTrue(p.ApplyFixedPortalCrossing(*HIT))
        self.assertTrue(p.SetFixedPortalPair(*PAIR))
        for bad in [HIT, (23, 3, 2, *HIT[3:]), (23, 5, 2, *HIT[3:]), (24, 4, 2, *HIT[3:]),
                    (23, 4, 2, 1, math.nan, *HIT[5:])]:
            self.assertFalse(p.ApplyFixedPortalCrossing(*bad))
        self.assertEqual(len(p.effects), 4)
        self.assertFalse(p.RemoveFixedPortalPair(23, 3))
        p.RemoveBall(23)
        self.assertIsNone(p.GetFixedPortalPair())
        p.balls[23] = FakePark().balls[23]
        self.assertFalse(p.SetFixedPortalPair(*PAIR))
        self.assertTrue(p.SetFixedPortalPair(23, 5, *PAIR[2:]))
        self.assertFalse(p.RemoveFixedPortalPair(23, 4))
        self.assertEqual(p.SetState(None), "base")
        self.assertIsNone(p.GetFixedPortalPair())
        self.assertTrue(p.SetFixedPortalPair(23, 5, *PAIR[2:]))
        p.Release()
        self.assertFalse(self.portal._states or self.portal._revisions or self.portal._render_settings)

    def test_goal_and_optional_orientation(self):
        p = self.park
        self.ship.mode = 0
        self.assertTrue(p.SetFixedPortalPair(*PAIR))
        self.assertTrue(p.ApplyFixedPortalCrossing(*HIT[:7], None, None, (2., 3., 90.)))
        self.assertEqual((self.ship.gotoX, self.ship.gotoY, self.ship.gotoZ), (2., 3., 90.))
        self.assertEqual((self.ship.wx, self.ship.wy, self.ship.wz), (-.5, 1., -1.5))
        self.assertEqual((self.ship.rx, self.ship.ry, self.ship.rz, self.ship.rw), (0., 1., 0., 0.))

    def test_delayed_scene_attachment_and_no_unsolicited_steering(self):
        self.driver.scene.ballpark = None
        self.ship.mode = 0
        self.assertTrue(self.park.SetFixedPortalPair(*PAIR))
        self.driver.ConfigureFixedPortalPair.assert_not_called()
        self.driver.scene.ballpark = self.park
        self.park.DoPreTick(20)
        self.driver.ConfigureFixedPortalPair.assert_called_once_with(*PAIR[2:])
        self.assertTrue(self.park.ApplyFixedPortalCrossing(*HIT))
        self.assertEqual((self.ship.gotoX, self.ship.gotoY, self.ship.gotoZ), (1., 2., -100.))
        self.portal.unbind(self.driver)
        self.assertEqual((self.driver.antiAliasingQuality, self.driver.enableUpscaling), (3, True))

    def test_declined_setter_rolls_back_and_allows_retransmission(self):
        p = self.park
        original = vars(self.ship).copy()
        p.SetFixedPortalPair(*PAIR)
        setter = p.SetBallRotation
        p.SetBallRotation = mock.Mock(side_effect=[ValueError("failed"), None])
        with self.assertLogs("evejs.portals", level="ERROR"):
            self.assertFalse(p.ApplyFixedPortalCrossing(*HIT))
        self.assertEqual(vars(self.ship), original)
        p.SetBallRotation = setter
        self.assertTrue(p.ApplyFixedPortalCrossing(*HIT))

    def test_opt_in_flight_once_per_ship_and_authoritative_diagnostics(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict("os.environ", {"JSONL-LOGPATH": path}))
        self.flags.extend(["/evejsPortalTest", "/evejsPortalDiagnostics"])
        p = self.park
        remote = p.remoteBallpark = mock.Mock()
        remote.CmdEnableFixedPortals.return_value = False
        self.assertEqual(p.InitializeRemoteBallpark(), "bound")
        remote.CmdEnableFixedPortals.assert_called_once_with(1)
        remote.CmdTestFixedPortal.assert_not_called()
        remote.CmdEnableFixedPortals.return_value = True
        p.SetState(None)
        p.SetState(None)
        remote.CmdTestFixedPortal.assert_called_once_with()
        p.SetFixedPortalPair(*PAIR)
        p.ApplyFixedPortalCrossing(*HIT)
        p.RemoveFixedPortalPair(23, 4)
        log = [json.loads(row) for row in (Path(path) / "evejs-fixed-portals.jsonl").read_text().splitlines()]
        self.assertEqual([r["event"] for r in log][-3:], ["pair", "crossing", "clear"])
        self.assertEqual(log[-2]["position"], list(HIT[5]))
        self.assertEqual(log[-2]["bound"], 1)
        p.solarsystemID += 1
        p.SetState(None)
        self.assertEqual(remote.CmdTestFixedPortal.call_count, 2)

    def test_no_test_flight_without_explicit_opt_in_or_after_release(self):
        p = self.park
        remote = p.remoteBallpark = mock.Mock()
        p.SetState(None)
        remote.CmdEnableFixedPortals.assert_called_once_with(1)
        remote.CmdTestFixedPortal.assert_not_called()
        pending = []
        self.threads.StartTasklet = pending.append
        p.SetState(None)
        p.Release()
        pending[0]()
        self.assertEqual(remote.CmdEnableFixedPortals.call_count, 1)


if __name__ == "__main__":
    unittest.main()
