"""Integration hook for probe.py. Exercise the adapter code embedded in the staged archive."""
import hashlib
import json
import marshal
import math
import os
from pathlib import Path
import sys
import zipfile

import portal_checks


def installed_hook(stage, member, installer):
    # Only load the installed hooks. The original modules need a logged-in
    # client service environment, so provide their minimal lifecycle here.
    with zipfile.ZipFile(stage / "code.ccp") as archive:
        code = marshal.loads(archive.read(member)[16:])
    blobs = [v for v in code.co_consts if isinstance(v, bytes) and installer.encode() in v]
    if len(blobs) != 1:
        raise RuntimeError(f"Missing {installer} bootstrap")
    ns = {}
    exec(marshal.loads(blobs[0]), ns)
    return ns


def run(blue, destiny, report, probe):
    require = probe.require
    stage = Path(report["loaded"]["_destiny.pyd"]).parents[1]
    park_ns = installed_hook(stage, "eve/client/script/remote/michelle.pyc", "install_park")
    render_ns = installed_hook(stage, "trinity/sceneRenderJobSpace.pyc", "install_scene")

    class Park(destiny.Ballpark):
        released = False
        validState = False

        def DoPreTick(self, stamp, *args): pass
        def DoPostTick(self, stamp): pass
        def Release(self): pass
        def SetState(self, bag): pass
        def RemoveBall(self, ballID, terminal=False):
            return self._parent_RemoveBall(ballID)
        def RemoveBalls(self, ids):
            for ident in ids:
                self.RemoveBall(ident)

    park_ns["install_park"](Park)
    park = Park()
    require(park.GetFixedPortalPair() is None and not park_ns["_reported"], "Adapter did not load")
    module = park_ns["_sidecar"]
    require(Path(module.__file__).resolve() == stage/"bin64/frontier_portal.py", "Wrong portal adapter")
    path = probe.module_path("_frontier_portal.pyd")
    require(path == stage/"bin64/_frontier_portal.pyd", "Wrong portal module")
    report["loaded"][path.name] = str(path)
    report["portalSHA256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    portal_checks.validate(blue, destiny, report, probe, module)
    if "PORTAL_TEST_ACTIONS" in os.environ:
        portal_checks.check_sphere_motion(Park(), json.loads(os.environ["PORTAL_TEST_ACTIONS"]), probe, report)

    # Evolve does not dispatch Blue's timer signals. Model the timer explicitly
    # here for deterministic parity checks and use the actual timer separately.
    class Wrapped:
        def __getattr__(self, name):
            return getattr(park, name)

        def Evolve(self):
            park.DoPreTick(park.currentTime)
            park.Evolve()
            park.DoPostTick(park.currentTime)

    try:
        probe.read(blue, park, Path("set.bin").read_bytes())
        Wrapped().Evolve()
        trace = probe.movement_trace(blue, destiny, Wrapped())
        for a, b in zip(trace, report["trace"], strict=True):
            require(all(a[k] == b[k] for k in a if k != "rotation"), "Disabled portal changed stock motion")
            require(math.dist(a["rotation"], b["rotation"]) < 2.e-7, "Changed orientation")
        report["identicalMovementTicks"] = len(trace)
        park.ClearAll()
        probe.add_ship(park)
        require(park.ConfigureFixedPortalPair(23, 0.,0.,0.,100.,0.,60.,10.), "Park configuration failed")
        Wrapped().Evolve()
        require(park.GetFixedPortalTraversal(23, park.time)[:2] == ("A","B"), "No wrapped traversal")
        park.SetState(None)
        require(park.GetFixedPortalPair() is None, "Reconnection kept a stale pair")
        require(park.ConfigureFixedPortalPair(23, 0.,0.,0.,100.,0.,60.,10.), "Cannot reconfigure")
        park.RemoveBall(23)
        require(park.GetFixedPortalPair() is None, "Removal kept a stale pair")
        report["lifecycle"] = True
    finally:
        park.Release()
        park.ClearAll()

    from clock_checks import check
    check(blue, destiny, report, probe, Park)
    api = os.environ.get("PORTAL_TEST_API", "dx11")
    require(api in ("dx11","dx12"), "Unexpected backend")
    sys.path.insert(0,str(probe.HERE.parents[2] / "build/frontier-3767371/portal"))
    import validate
    import smoke
    tri = blue.LoadExtension("_trinity_" + api)
    path = probe.module_path("_trinity_" + api + ".pyd")
    require(path == stage/"bin64"/path.name, "Renderer came from another directory")
    report["loaded"][path.name] = str(path)
    report["rendererSHA256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    # The scratch mount supplies only indexed assets. The six custom effects
    # must be found via the stage's loose res mount added by the installed hook.
    mount = Path.cwd() / "res"
    smoke.stage_cmf(mount)
    validate.stage_effects(mount, api, True)
    blue.paths.SetSearchPath("res", str(mount) + os.sep)
    jobs, device = tri.Tr2RenderJobs(), tri.TriDevice()
    device.SetRenderJobs(jobs)
    device.deviceType = tri.TriDeviceType.HARDWARE
    device.CreateWindowedDevice(smoke.hidden_hwnd(), 384, 256)
    info = tri.Tr2VideoAdapters().GetAdapterInfo(device.adapter)
    report["graphics"] = {"backend":api,"adapter":str(info.description)}

    class Job:
        def __init__(self):
            self.renderDriver = tri.EveSpaceSceneRenderDriver()
        def _SetScene(self, scene):
            self.renderDriver.scene = scene
        def PropagateSettings(self): pass
        def DoPrepareResources(self): pass
        def DoReleaseResources(self, level): pass

    render_ns["install_scene"](Job)
    job = Job()
    driver = job.renderDriver
    scene, park = tri.EveSpaceScene(), Park()
    scene.ballpark = park
    probe.add_ship(park, x=0., y=0., z=0., vz=0.)
    park.ego = 23
    job._SetScene(scene)
    require(not render_ns["_reported"], "Stage mount or driver binding failed")
    require(Path(blue.paths.GetSearchPath("res").split(";")[0]).resolve() == stage/"res", "Wrong stage mount")
    view, projection = tri.TriView(), tri.TriProjection()
    view.SetLookAtPosition((0.,0.,10.), (0.,0.,0.), (0.,1.,0.))
    projection.PerspectiveFov(math.radians(60.), 1.5, .1, 700.)
    driver.view, driver.projection = view, projection
    driver.enableUpscaling, driver.enableDistortion, driver.antiAliasingQuality = False, False, 0
    driver.depthPassTechnique = "Main"
    obj, mesh, area = tri.EveRootTransform(), tri.Tr2Mesh(), tri.Tr2MeshArea()
    mesh.geometryResPath = "res:/" + smoke.CMFS["cube"][0]
    area.effect = tri.Tr2Effect()
    area.effect.effectFilePath = "res:/Graphics/Effect/Managed/Space/Visualizer/White.fx"
    area.index, area.count = 0, 1
    mesh.opaqueAreas.append(area)
    obj.mesh, obj.translation, obj.boundingSphereRadius = mesh, (99.,.5,69.50148282148682), 1.
    scene.objects.append(obj)
    rt = tri.Tr2RenderTarget(384,256,1,tri.PIXEL_FORMAT.B8G8R8A8_UNORM)
    step = tri.Tr2StepExecuteRenderNode()
    step.node, step.destinationTarget = driver, rt
    render = tri.TriRenderJob()
    render.steps.append(step)
    jobs.recurring.append(render)

    def read(name):
        for _ in range(5):
            blue.resMan.Wait()
            device.Render()
        bitmap = tri.Tr2HostBitmap(rt)
        require(bitmap.isValid and bitmap.Save(str(Path.cwd() / f"{name}.png")), "No readback")
        data, width, height, stride = bitmap.GetRawData()
        require((width, height) == (384, 256), "Unexpected portal readback size")
        return b"".join(bytes(data[i*stride:i*stride+width*4]) for i in range(height))

    try:
        off = read("off")
        require(park.ConfigureFixedPortalPair(23, 0.,0.,0.,100.,0.,60.,4.), "Pair declined")
        on = read("on")
        park.ClearFixedPortalPair()
        require(off == read("cleared"), "Clearing the park failed to restore the original frame")
        bright = sum(min(on[i:i+3]) > 140 and min(off[i:i+3]) < 100 for i in range(0,len(on),4))
        report["linkedMarkerPixels"] = bright
        require(bright == 132, f"Expected a 132-pixel marker, got {bright}")
        portal_checks.check_sphere_render(tri, driver, park, view, obj, read, report, require)
        module = render_ns["_modules"]["frontier_system_portal"]
        scene.backgroundRenderingEnabled = False
        view.SetLookAtPosition((0., 0., 10.), (0., 0., 0.), (0., 1., 0.))
        mesh = module.split_mesh(tri, [((-2., -1., 0., 1.), (0., -1., 0.), (-1., 1., 0.)),
                                        ((0., -1., 0., 0.), (2., -1., 0.), (1., 1., 0.))], (0., 0., 0., 1.))
        scene.objects.append(mesh)
        try:
            split = read("ship-split")
            center = (128 * 384 + 169) * 4
            blue_channel, green, red = split[center:center+3]
            require(red > 120 and 1.6 * green < red and green > blue_channel,
                    f"Expected orange capped geometry, got {(red, green, blue_channel)}")
            center = (128 * 384 + 214) * 4
            blue_channel, green, red = split[center:center+3]
            require(blue_channel > 25 and blue_channel > green > red,
                    f"Expected exterior geometry, got {(red, green, blue_channel)}")
            report["shipSplitRender"] = True
        finally:
            scene.objects.remove(mesh)
        require(not render_ns["_reported"] and not park_ns["_reported"], "Adapter logged exceptions")
    finally:
        jobs.recurring.remove(render)
        job.DoReleaseResources(0)
        scene.ballpark = None
        park.Release()
        park.ClearAll()
