"""Server notification fixture -> detached views -> real input queue -> live B."""
import base64
import builtins
import importlib.util
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
WIRE = ROOT.parent / "3767371custom3_portals/server/tests/fixtures/systemPortalWire.json"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "python" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Driver:
    def __init__(self, scene):
        self.scene = scene
        self.antiAliasingQuality, self.enableUpscaling = 3, True
        self.passes = self.frames = 0
        self.link = None

    def ConfigureSystemPortal(self, scene, *args):
        self.link, self.args = scene, args
        return True

    def GetSystemPortalRenderCount(self):
        return self.passes

    def GetSceneRenderCount(self):
        return self.frames

    def ClearFixedPortalPair(self):
        self.link = None


class Transition(unittest.TestCase):
    def setUp(self):
        self.wire = json.loads(Path(__file__).with_name("systemPortalWire.json").read_text())
        if WIRE.exists():
            self.assertEqual(self.wire, json.loads(WIRE.read_text()))
        c = self.c = self.wire["commit"]
        self.tasks = []
        self.enterContext(mock.patch.dict(sys.modules, {
            "uthread2": Obj(StartTasklet=lambda f, *args: self.tasks.append(lambda: f(*args))),
            "trinity": Obj(Load=lambda path: Obj(path=path, ballpark=None, objects=[]),
                           Tr2Mesh=lambda: Obj(opaqueAreas=[]), Tr2MeshArea=Obj, Tr2Effect=Obj,
                           EveRootTransform=Obj, Tr2CurveConstant=Obj),
        }))
        self.input = load("frontier_portal_input")
        self.api = load("frontier_system_portal")
        self.clock = 100.
        self.api.time = Obj(monotonic=lambda: self.clock)
        self.a = self.park(c["from"], c["start"])
        self.b = self.park(c["to"], c["position"])
        self.source = Obj(ballpark=self.a)
        self.live = Obj(ballpark=self.b)
        self.d = Driver(self.source)
        self.cam = mock.Mock(eyePosition=(0., 1., 4.), atPosition=(0., 1., 0.),
                             lookAtBall=self.a.balls[c["shipID"]], fov=.8)
        self.cam.GetUpDirection.return_value = (0., 1., 0.)
        self.manager = mock.Mock()
        self.manager.GetSceneForSystem.side_effect = lambda i: "system/%s" % i
        self.manager.GetActiveSpaceCamera.return_value = self.cam
        self.manager.GetActiveCamera.return_value = self.cam
        self.manager.GetFisRenderJob.return_value = Obj(renderDriver=self.d)
        self.manager.GetRegisteredScene.return_value = self.source
        catalog = Obj(GetConstellationForSolarSystem=lambda i: i + 100, GetSecurityStatus=lambda i: .5)
        self.enterContext(mock.patch.object(builtins, "sm", Obj(GetService={
            "sceneManager": self.manager, "map": catalog}.__getitem__), create=True))

    def park(self, system, xyz):
        ship = self.c["shipID"]
        return Obj(ego=ship, solarsystemID=system, validState=True, released=False, remoteBallpark=mock.Mock(),
                   balls={ship: Obj(id=ship, isMoribund=False)}, GetCurrentEgoPos=lambda: xyz)

    def event(self, name, park=None, **kwargs):
        p = dict(self.wire[name], **kwargs)
        return self.api.notify(name.title(), park or self.a, json.dumps(p).encode())

    def arm(self):
        self.api.announce(self.a)
        self.tasks.pop(0)()
        self.a.remoteBallpark.CmdEnableSystemPortals.assert_called_once_with(1)
        self.assertTrue(self.event("prepare"))
        self.assertTrue(self.event("prepare"))
        self.assertEqual(len(self.tasks), 1)
        self.tasks.pop(0)()
        self.assertFalse(self.api.frame(self.cam))
        self.assertIs(self.d.scene, self.source)
        self.assertEqual(self.d.args, (*self.c["a"], *self.c["b"], 500, False))
        self.assertEqual(self.d.link.path, "system/30000005")
        self.assertIsNone(self.d.link.ballpark)
        self.assertEqual(len(self.d.link.objects), 2)
        self.assertEqual(self.d.link.objects[0].translation, (0, 0, 500000000))
        self.a.remoteBallpark.CmdSystemPortalReady.assert_not_called()
        self.d.passes += 1
        self.api.frame(self.cam)
        self.tasks.pop(0)()
        self.a.remoteBallpark.CmdSystemPortalReady.assert_called_once_with(self.c["token"], True)
        self.assertFalse(self.d.enableUpscaling)

    def commit(self):
        self.arm()
        self.assertTrue(self.event("commit"))
        self.assertFalse(self.event("commit"))
        self.assertFalse(self.event("cancel"))
        self.assertTrue(self.api.holding(self.cam, self.c["shipID"]))
        self.api.release(self.a)
        self.a.released = True
        self.source.ballpark = None
        self.watch = self.tasks.pop(0)

    def tick(self, t):
        self.clock = 100. + t
        self.assertTrue(self.api.frame(self.cam))
        return self.cam.viewMatrix.SetLookAtPosition.call_args.args

    def arrival(self):
        self.api.announce(self.b)
        self.tasks.pop(0)()
        self.manager.GetRegisteredScene.return_value = self.d.scene = self.live
        self.api.bind(self.d, self.live)

    def test_chase_and_commands_survive_park_release_and_wait_for_live_render(self):
        self.commit()
        self.assertTrue(self.input.buffer_goto(*self.c["end"], point=True))
        eye, at, up = self.tick(.375)
        self.assertEqual(eye, (3., 5., 3.))
        self.assertEqual(at, (3., 5., -1.))
        self.assertEqual(self.d.scene.path, "system/30000004")  # Hull through, eye still in A.
        self.assertEqual(self.d.link.path, "system/30000005")
        self.assertFalse(self.api._active.crossed)
        eye, at, up = self.tick(.625)
        self.assertEqual((eye, at, up), ((-3., 5., 3.), (-3., 5., 7.), (0., 1., 0.)))
        self.assertEqual(self.d.scene.path, "system/30000005")
        self.assertEqual(self.d.link.path, "system/30000004")
        self.assertTrue(self.input._current.in_destination)
        self.arrival()
        self.tick(1.)
        self.tick(1.3)
        self.assertTrue(self.api.holding(self.cam, self.c["shipID"]))
        self.assertEqual(self.b.remoteBallpark.CmdGotoPoint.call_count, 0)
        self.assertIs(self.d.scene, self.live)
        self.d.frames += 1
        self.assertEqual(self.tick(1.31)[0], (0., 1., -4.))
        self.assertIsNone(self.api._active)
        self.cam._SetLookAtBall.assert_called_once_with(self.c["shipID"], allow_large_delta_transit=False)
        self.cam.SetEyePosition.assert_called_once_with((0., 1., -4.))
        self.cam.SetFov.assert_called_with(.8)
        self.assertIsNone(self.d.link)
        self.assertEqual((self.d.antiAliasingQuality, self.d.enableUpscaling), (3, True))
        self.tasks.pop(0)()
        self.b.remoteBallpark.CmdGotoPoint.assert_called_once_with(*self.c["position"])
        self.assertFalse(self.api.frame(self.cam))
        self.assertFalse(self.event("commit"))

    def test_reverse_prepare_is_deferred_and_late_cancel_ignored(self):
        self.commit()
        self.arrival()
        self.assertTrue(self.event("prepare", self.b, token="reverse", side=1, a=self.c["b"], b=self.c["a"],
                                   **{"from": self.c["to"], "to": self.c["from"]}))
        self.assertEqual(self.tasks, [])
        self.tick(1.)
        self.d.frames += 1
        self.tick(1.4)
        self.assertEqual(self.api._active.p["token"], "reverse")
        self.assertTrue(self.event("cancel"))
        self.tasks.pop(0)()
        self.assertEqual(self.api._active.back.path, "system/30000004")

    def test_distant_orbit_glides_and_recovers_distance(self):
        self.cam.eyePosition = (0., 1., 400.)
        self.commit()
        self.arrival()
        self.tick(1.1)
        self.assertFalse(self.api._active.crossed)
        self.tick(1.46)
        self.assertTrue(self.api._active.crossed)
        self.d.frames += 1
        self.assertEqual(self.tick(1.8)[0], (0., 1., -400.))

    def test_delayed_timeout_never_flushes_the_wrong_pilot(self):
        self.commit()
        self.input.buffer_goto(1, 2, 3)
        self.tick(.25)
        self.b.ego = 44
        self.b.balls[44] = Obj(isMoribund=False)
        self.api.announce(self.b)
        self.assertIsNone(self.input._current)
        self.assertIsNone(self.api._active)
        self.assertIs(self.d.scene, self.source)
        self.b.remoteBallpark.CmdGotoDirection.assert_not_called()

    def test_timeout_restores_the_driver_and_controls(self):
        self.commit()
        self.tick(.4)
        self.clock += 5
        self.assertFalse(self.api.frame(self.cam))
        self.assertIsNone(self.api._active)
        self.assertIsNone(self.input._current)
        self.assertIsNone(self.d.link)
        self.assertIs(self.d.scene, self.source)

    def test_release_before_prepare_finishes_does_not_resurrect_it(self):
        self.assertTrue(self.event("prepare"))
        self.assertTrue(self.event("cancel"))
        self.tasks.pop(0)()
        self.assertIsNone(self.api._active)
        self.assertFalse(self.event("prepare"))
        self.assertEqual(self.tasks, [])

    def test_resources_lost_revoke_readiness_and_require_new_render(self):
        self.arm()
        self.api.unbind(self.d)
        self.tasks.pop(0)()
        self.a.remoteBallpark.CmdSystemPortalReady.assert_called_with(self.c["token"], False)
        self.assertTrue(self.d.enableUpscaling)
        self.api.frame(self.cam)
        self.assertEqual(self.tasks, [])
        self.d.passes += 1
        self.api.frame(self.cam)
        self.tasks.pop(0)()
        self.a.remoteBallpark.CmdSystemPortalReady.assert_called_with(self.c["token"], True)
        self.assertTrue(self.event("cancel"))
        self.assertTrue(self.d.enableUpscaling)

    def split_payload(self):
        triangle = base64.b64encode(struct.pack("<9f", 0, 0, 0, 0, 0, 1, 0, 1, 0)).decode()
        fragment = {"position": [2, 3, 4], "origin": [1, 2, 3], "rotation": [0, 0, 0, 1],
                    "volume": 27, "triangles": triangle, "capTriangles": triangle}
        return {"v": 1, "id": "portal-cut", "systemID": self.a.solarsystemID, "shipID": self.a.ego,
                "typeID": 5, "fragments": [fragment]}

    def test_split_dispatch_accepts_each_local_fragment_once_and_keeps_other_pilot_view(self):
        self.arm()
        self.source.objects = []
        payload = self.split_payload()
        payload.update(shipID=7, fragments=payload["fragments"] * 2)
        self.assertTrue(self.api.ship_split(self.a, json.dumps(payload)))
        self.assertFalse(self.api.ship_split(self.a, json.dumps(payload)))
        self.assertFalse(self.api.ship_split(self.b, json.dumps(payload)))
        self.assertIsNotNone(self.api._active)
        self.assertEqual(len(self.tasks), 2)

    def test_split_victim_drops_buffer_without_replay(self):
        self.arm()
        self.assertTrue(self.event("commit"))
        self.assertTrue(self.input.buffer_goto(*self.c["end"], point=True))
        self.assertTrue(self.api.ship_split(self.a, json.dumps(self.split_payload())))
        self.assertIsNone(self.api._active)
        self.assertIsNone(self.input._current)
        self.a.remoteBallpark.CmdGotoPoint.assert_not_called()

    def test_split_in_destination_cancels_handoff_before_michelle_attaches(self):
        self.commit()
        self.assertTrue(self.input.buffer_goto(*self.c["end"], point=True))
        payload = dict(self.split_payload(), systemID=self.b.solarsystemID)
        self.assertTrue(self.api.ship_split(None, json.dumps(payload)))
        self.assertIsNone(self.api._active)
        self.assertIsNone(self.input._current)
        self.assertEqual(self.tasks, [])

    def test_split_mesh_cleans_up_and_each_fragment_explodes_at_its_centroid(self):
        self.source.objects = []
        model, ball = Obj(), Obj(id=-40)
        self.a.AddClientSideBall = mock.Mock(return_value=ball)
        self.a.RemoveBall = mock.Mock()
        fragment, = self.split_payload()["fragments"]
        sleeper = mock.Mock(side_effect=lambda *_: self.assertEqual(self.source.objects, [model]))
        with (mock.patch.dict(sys.modules, blue=Obj(synchro=Obj(SleepWallclock=sleeper))),
              mock.patch.object(self.api, "split_mesh", return_value=model) as mesh,
              mock.patch.object(self.api, "explode_fragment") as boom):
            self.api.render_ship_fragment(self.a, self.source, fragment)
        self.assertEqual(mesh.call_args.args[1], [((0, 0, 0, 0), (0, 0, 1), (0, 1, 0)),
                                                 ((0, 0, 0, 1), (0, 0, 1), (0, 1, 0))])
        self.a.AddClientSideBall.assert_called_once_with((1, 2, 3))
        self.a.RemoveBall.assert_called_once_with(-40)
        boom.assert_called_once_with(self.source, (2, 3, 4), 27)
        self.assertEqual(self.source.objects, [])

    def test_split_gpu_failure_still_plays_the_explosion(self):
        fragment, = self.split_payload()["fragments"]
        with (mock.patch.dict(sys.modules, blue=Obj()),
              mock.patch.object(self.api, "split_mesh", side_effect=RuntimeError("device lost")),
              mock.patch.object(self.api, "explode_fragment") as boom,
              self.assertLogs("evejs.portals", "WARNING")):
            self.api.render_ship_fragment(self.a, self.source, fragment)
        boom.assert_called_once_with(self.source, (2, 3, 4), 27)

    def test_failure_and_untrusted_or_stale_messages(self):
        self.assertFalse(self.event("prepare", landmarks=[{"kind":"ship"}]))
        self.assertFalse(self.event("prepare", landmarks=self.wire["prepare"]["landmarks"] * 33))
        self.assertFalse(self.event("prepare", radius=float("nan")))
        self.assertFalse(self.event("prepare", self.b))
        self.arm()
        self.assertFalse(self.event("commit", revision=2))
        self.assertFalse(self.event("commit", token="old"))
        self.assertFalse(self.event("commit", fraction=2))
        self.assertIsNone(self.input._current)
        self.api.unbind(self.d)
        self.d.ConfigureSystemPortal = lambda *args: False
        with self.assertLogs("evejs.portals", level="ERROR"):
            self.assertFalse(self.api.frame(self.cam))
        self.assertTrue(self.d.enableUpscaling)

    def test_sphere_rotation_uses_contact_normal(self):
        c = dict(self.c, shape="sphere", a=[0, 0, 0], b=[100, 0, 0], entry=[3, 4, 0], exit=[97, 4, 0], radius=5)
        path = self.api.Path(c)
        self.assertEqual(path.point(c["entry"]), tuple(c["exit"]))
        for actual, expected in zip(path.rotate((-3, -4, 0)), (-3, 4, 0)):
            self.assertAlmostEqual(actual, expected)
        self.assertAlmostEqual(self.api.dot(path.rotate((2, 3, 4)), path.rotate((2, 3, 4))), 29)

    def test_render_hulls_use_separate_curves_and_never_own_the_live_ship(self):
        ball = self.a.balls[self.c["shipID"]]
        ball.model = Obj(CopyTo=Obj, translationCurve=ball)
        ball.rx, ball.ry, ball.rz, ball.rw = 0., 0., 0., 1.
        self.commit()
        self.tick(.375)
        a, b = self.d.scene.objects[-1], self.d.link.objects[-1]
        self.assertIsNot(a, b)
        self.assertIs(ball.model.translationCurve, ball)
        self.assertEqual(a.translationCurve.value, (3., 4., -1., 0.))
        self.assertEqual(b.translationCurve.value, (-3., 4., 1., 0.))
        self.assertEqual(b.rotationCurve.value, tuple(self.c["rotation"]))
        self.assertIsNone(self.d.link.ballpark)

    def test_camera_switch_before_and_after_commit(self):
        self.arm()
        self.api.deactivate(self.cam)
        self.tasks.pop(0)()
        self.a.remoteBallpark.CmdSystemPortalReady.assert_called_with(self.c["token"], False)
        self.api.frame(self.cam)
        self.d.passes += 1
        self.api.frame(self.cam)
        self.tasks.pop(0)()
        self.assertTrue(self.event("commit"))
        self.tasks.pop(0)
        self.input.buffer_goto(1, 2, 3)
        self.api.deactivate(self.cam)
        self.api.announce(self.b)
        self.assertIsNone(self.api._active)
        self.tasks.pop(0)()
        self.b.remoteBallpark.CmdGotoDirection.assert_called_once_with(-1, 2, -3)

    def test_retry_after_unavailable_renderer_and_reordered_cancellation(self):
        self.assertTrue(self.event("cancel", token="obsolete"))
        self.assertFalse(self.event("prepare", token="obsolete"))
        self.arm()
        self.api.unbind(self.d)
        self.d.ConfigureSystemPortal = lambda *args: False
        with self.assertLogs("evejs.portals", level="ERROR"):
            self.api.frame(self.cam)
        self.assertTrue(self.event("prepare"))

    def test_no_announcement_before_remote_bind(self):
        self.b.remoteBallpark.boundObject = None
        self.api.announce(self.b)
        self.assertFalse(self.tasks)
        self.b.remoteBallpark.boundObject = object()
        self.api.announce(self.b)
        self.tasks.pop(0)()
        self.b.remoteBallpark.CmdEnableSystemPortals.assert_called_once_with(1)

    def test_preserve_mapped_roll_while_normal_camera_resumes(self):
        self.api._settling = (self.cam, self.clock, (1., 0., 0.))
        self.api.settle(self.cam)
        up = self.cam.viewMatrix.SetLookAtPosition.call_args.args[-1]
        self.assertAlmostEqual(up[0], 1.)
        self.assertAlmostEqual(up[1], 0.)
        self.clock += .15
        self.api.settle(self.cam)
        up = self.cam.viewMatrix.SetLookAtPosition.call_args.args[-1]
        self.assertAlmostEqual(up[0], up[1])
        self.clock += .2
        self.api.settle(self.cam)
        self.assertIsNone(self.api._settling)


if __name__ == "__main__":
    unittest.main()
