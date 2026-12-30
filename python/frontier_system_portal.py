"""3767371 portal presentation. Detached scenes never own Destiny balls."""
import base64
import builtins
from collections import deque
import json
import logging
import math
import struct
import time

import frontier_portal_input as controls

_log = logging.getLogger("evejs.portals")
_TIMEOUT = 4.0
_ZERO = (0., 0., 0.)
_IDENTITY = ("v", "token", "linkID", "revision", "shipID", "from", "to", "side", "shape", "a", "b", "radius")
_active = None
_deferred = None
_settling = None
_retired = deque(maxlen=32)
_split_events = deque(maxlen=128)
_SPLIT_MAX_PAYLOAD = 512 * 1024
_SPLIT_MAX_FRAGMENTS = 128
_SPLIT_CUBE = "res:/dx9/model/ui/creation/module_placeholder/unit_cube_1m.cmf"
_SPLIT_EFFECT = "res:/Graphics/Effect/Managed/Space/System/PortalSplit.fx"


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def scale(v, k):
    return tuple(x * k for x in v)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def smooth(u):
    u = max(0., min(1., u))
    return u * u * (3 - 2 * u)


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def vector(v):
    return isinstance(v, list) and len(v) == 3 and all(number(x) for x in v)


def valid(p):
    return (p["v"] == 1 and p["shape"] in ("disk", "sphere") and p["side"] in (0, 1)
            and all(isinstance(p[k], str) and p[k] for k in ("linkID", "token"))
            and all(type(p[k]) is int and p[k] > 0 for k in ("shipID", "from", "to", "revision"))
            and p["from"] != p["to"] and vector(p["a"]) and vector(p["b"])
            and number(p["radius"]) and p["radius"] > 0)


def matches(park, system, ship):
    return (park is not None and not park.released and park.validState and park.solarsystemID == system
            and park.ego == ship and park.remoteBallpark is not None and ship in park.balls
            and getattr(park.remoteBallpark, "boundObject", True) is not None
            and not park.balls[ship].isMoribund)


def start(func, *args):
    import uthread2
    uthread2.StartTasklet(func, *args)


def service(name):
    return builtins.sm.GetService(name)


def load_scene(system, center, landmarks):
    # Load private resources. SceneManager.ApplyScene would attach Michelle's
    # live park and overwrite the primary registration and shared starfield.
    import trinity
    manager, catalog = service("sceneManager"), service("map")
    scene = trinity.Load(manager.GetSceneForSystem(system))
    if scene is None or scene.ballpark is not None:
        raise ValueError("Expected detached portal backdrop")
    scene.backgroundRenderingEnabled = True
    stars = trinity.Load("res:/dx9/scene/starfield/spritestars.red")
    stars.seed = int(catalog.GetConstellationForSolarSystem(system) or 0)
    stars.minDist, stars.maxDist = 40, 80
    stars.numStars = 500 + int(250 * catalog.GetSecurityStatus(system))
    scene.starfield = stars
    if landmarks:
        mesh = trinity.Tr2Mesh()
        mesh.geometryResPath = "res:/graphics/generic/unit_sphere.cmf"
        area = trinity.Tr2MeshArea()
        area.index, area.count = 0, 1
        area.effect = trinity.Tr2Effect()
        area.effect.effectFilePath = "res:/Graphics/Effect/Managed/Space/Visualizer/White.fx"
        mesh.opaqueAreas.append(area)
        for body in landmarks:
            try:
                obj = trinity.EveRootTransform()
                obj.mesh = mesh
                obj.translation = sub(body["position"], center)
                obj.scaling = (body["radius"],) * 3
                obj.boundingSphereRadius = body["radius"]
                scene.objects.append(obj)
            except Exception:
                _log.warning("Could not draw portal landmark %s", body.get("itemID"), exc_info=True)
    return scene


class Path:
    """Use the server's contact frame for both the camera and command replay."""
    def __init__(self, c):
        if (not isinstance(c["id"], str) or not c["id"]
                or not all(vector(c[k]) for k in ("start", "end", "entry", "exit", "startVelocity",
                                                  "endVelocity", "position", "velocity"))
                or len(c["rotation"]) != 4 or not all(number(x) for x in c["rotation"])
                or not number(c["seconds"]) or not 0 < c["seconds"] <= _TIMEOUT
                or not number(c["fraction"]) or not 0 <= c["fraction"] <= 1):
            raise ValueError("Invalid portal trajectory")
        self.c = c
        self.normal = (0., 0., 1.)
        if c["shape"] == "sphere":
            radial = sub(c["entry"], c["a"])
            self.normal = scale(radial, 1. / math.hypot(*radial))

    def rotate(self, v):
        x, y, z = sub(v, scale(self.normal, 2 * dot(v, self.normal)))
        return -x, y, z

    def point(self, p):
        return add(self.c["exit"], self.rotate(sub(p, self.c["entry"])))

    def sample(self, t):
        # Keep interpolation local at astronomical coordinates. The residual
        # after contact is already included in the authoritative endpoint.
        c = self.c
        dt = c["seconds"]
        if t >= dt:
            return add(sub(c["end"], c["a"]), scale(c["endVelocity"], t - dt))
        u = max(0., t / dt)
        base = sub(c["start"], c["a"])
        delta = scale(sub(c["end"], c["start"]), smooth(u))
        v0 = scale(c["startVelocity"], dt * u * (1 - u)**2)
        v1 = scale(c["endVelocity"], dt * u * u * (u - 1))
        return add(add(base, delta), add(v0, v1))

    def through(self, local):
        c = self.c
        return add(sub(c["exit"], c["b"]), self.rotate(sub(local, sub(c["entry"], c["a"]))))


class View:
    def __init__(self, park, p):
        self.p, self.source, self.remote = p, park, park.remoteBallpark
        self.target = self.front = self.back = None
        self.driver = self.original = self.link = self.settings = None
        self.camera = self.path = self.live = None
        self.hulls = None
        self.ready = self.crossed = False
        self.retry_at = 0.
        self.seen = self.first_live = None

    def prepare(self):
        try:
            p = self.p
            self.front = load_scene(p["from"], p["a"], ())
            if self is _active:
                self.copy_hull()
                self.back = load_scene(p["to"], p["b"], p["landmarks"])
        except Exception:
            _log.exception("Could not prepare destination scene")
            if self is _active:
                self.ack(False)
                finish(self, retire=False)

    def copy_hull(self):
        # Blue's copy keeps the mesh resources. Replace the live Destiny
        # curves before either private scene can tick a render instance.
        import trinity
        try:
            model = getattr(self.source.balls[self.p["shipID"]], "model", None)
            if model is None:
                return
            copies = (model.CopyTo(), model.CopyTo())
            for hull in copies:
                hull.translationCurve = trinity.Tr2CurveConstant()
                hull.rotationCurve = trinity.Tr2CurveConstant()
            self.hulls = copies
        except Exception:
            _log.warning("Ship preview unavailable", exc_info=True)

    def move_hull(self, ship):
        if self.hulls is None:
            return
        try:
            a, b = self.hulls
            if not self.hulls_added:
                a.rotationCurve.value = self.source_rotation
                b.rotationCurve.value = tuple(self.path.c["rotation"])
                self.front.objects.append(a)
                self.back.objects.append(b)
                self.hulls_added = True
            a.translationCurve.value = (*ship, 0.)
            b.translationCurve.value = (*self.path.through(ship), 0.)
        except Exception:
            self.hulls = None
            _log.warning("Could not update portal hull instances", exc_info=True)

    def ack(self, value):
        self.ready = value

        def send():
            if self.path or self.ready != value or (value and self is not _active):
                return
            try:
                if not self.remote.CmdSystemPortalReady(self.p["token"], value):
                    self.ready = False
                    self.retry_at = time.monotonic() + 1.
            except Exception:
                self.ready = False
                self.retry_at = time.monotonic() + 1.
                _log.exception("Could not report portal readiness")
        start(send)

    def detach(self):
        d = self.driver
        if d is None:
            return
        self.driver = self.link = self.seen = self.first_live = None
        try:
            d.ClearFixedPortalPair()
        finally:
            if d.scene is self.front or d.scene is self.back:
                d.scene = self.original
            d.antiAliasingQuality, d.enableUpscaling = self.settings
            self.original = None

    def attach(self, d):
        if self.driver is not d:
            self.detach()
            self.driver, self.original = d, d.scene
            self.settings = d.antiAliasingQuality, d.enableUpscaling
        d.antiAliasingQuality, d.enableUpscaling = 0, False

    def draw(self, main, linked, a, b):
        d = self.driver
        if d.scene is not main:
            d.scene = main
            self.link = None
        if self.link is linked:
            return
        self.seen = d.GetSystemPortalRenderCount()
        if not d.ConfigureSystemPortal(linked, *a, *b, self.p["radius"], self.p["shape"] == "sphere"):
            raise RuntimeError("Trinity declined cross-system rendering")
        self.link = linked

    def preview(self, camera, d):
        p = self.p
        if (not matches(self.source, p["from"], p["shipID"]) or self.source.remoteBallpark is not self.remote
                or getattr(d.scene, "ballpark", None) is not self.source
                or getattr(camera.lookAtBall, "id", None) != p["shipID"]):
            if self.ready:
                self.ack(False)
            self.detach()
            return
        self.camera = camera
        self.attach(d)
        self.draw(d.scene, self.back, p["a"], p["b"])
        if not self.ready and time.monotonic() >= self.retry_at and d.GetSystemPortalRenderCount() > self.seen:
            self.ack(True)

    def commit(self, c):
        global _settling
        camera = self.camera
        if camera is None:
            return False
        path = Path(c)
        self.eye, self.at = tuple(camera.eyePosition), tuple(camera.atPosition)
        self.up, self.fov = tuple(camera.GetUpDirection()), camera.fov
        if self.hulls is not None:
            ball = self.source.balls[c["shipID"]]
            self.source_rotation = (ball.rx, ball.ry, ball.rz, ball.rw)
            self.hulls_added = False
        # Estimate the displayed sample, not B's wall clock. The two Destiny
        # clocks can have different offsets, even for a one-second interval.
        delta = sub(c["end"], c["start"])
        shown = sub(self.source.GetCurrentEgoPos(), c["start"])
        u = dot(shown, delta) / max(1.e-12, dot(delta, delta))
        self.epoch = time.monotonic() - min(1., max(0., u)) * c["seconds"]
        if not controls.begin(c["id"], c["shipID"], c["from"], c["to"], path.point, path.rotate):
            return False
        self.path = path
        _settling = None
        self.deadline = time.monotonic() + _TIMEOUT
        start(self.watch)
        return True

    def watch(self):
        import blue
        blue.synchro.SleepWallclock(int(_TIMEOUT * 1000))
        if self is _active:
            _log.warning("Portal presentation expired, resuming stock camera")
            finish(self, replay=True)

    def bridge(self, camera, d):
        global _settling
        path, p = self.path, self.p
        now = time.monotonic()
        if now >= self.deadline:
            finish(self, replay=True)
            return False
        self.attach(d)
        t = now - self.epoch
        ship = path.sample(t)
        self.move_hull(ship)
        eye, at, up = add(ship, self.eye), add(ship, self.at), self.up
        contact = sub(path.c["entry"], p["a"])
        # Give a trailing eye time to cross naturally. For a distant orbit,
        # glide the whole rig through the aperture and ease back to its offset.
        late = t - path.c["seconds"]
        if not self.crossed:
            if p["shape"] == "sphere":
                inside = math.hypot(*eye) <= p["radius"]
            else:
                inside = eye[2] <= 0 and math.hypot(*eye[:2]) <= p["radius"]
            if late > 0 and not inside:
                shift = scale(sub(contact, eye), smooth(late / .45))
                eye, at = add(eye, shift), add(at, shift)
            if inside or late >= .45:
                self.crossed = True
                self.cross_time, self.shift = now, sub(eye, add(ship, self.eye))
                controls.eye_crossed(path.c["id"])
        if not self.crossed:
            self.draw(self.front, self.back, _ZERO, p["b"])
        else:
            blend = smooth((now - self.cross_time) / .3)
            shift = scale(self.shift, 1 - blend)
            offset = add(path.through(ship), path.rotate(shift))
            eye, at, up = path.rotate(self.eye), path.rotate(self.at), path.rotate(self.up)
            live = (self.live is not None and self.live.ballpark is self.target
                    and matches(self.target, p["to"], p["shipID"]))
            if live and late >= 0:
                self.draw(self.live, self.front, p["b"], p["a"])
                if self.first_live is None:
                    self.first_live = now
                    self.live_count = d.GetSceneRenderCount()
                relative = sub(offset, sub(self.target.GetCurrentEgoPos(), p["b"]))
                weight = smooth((now - self.first_live) / .2)
                offset = scale(relative, 1 - weight)
                if weight == 1 and blend == 1 and d.GetSceneRenderCount() > self.live_count:
                    camera.StopEyeAndAtAnimation()
                    if camera.lookAtBall is not self.target.balls[p["shipID"]]:
                        camera._SetLookAtBall(p["shipID"], allow_large_delta_transit=False)
                    camera._eyeOffset = camera._atOffset = camera._eyeAndAtOffset = None
                    camera.SetAtPosition(at)
                    camera.SetEyePosition(eye)
                    camera.SetUpDirection(up)
                    camera.SetFov(self.fov)
                    _settling = (camera, now, up)
                    finish(self, replay=True)
            else:
                self.first_live = None
                self.draw(self.back, self.front, _ZERO, p["a"])
            eye, at = add(eye, offset), add(at, offset)
        camera.SetFov(self.fov)
        camera.UpdateProjection()
        camera.viewMatrix.SetLookAtPosition(eye, at, up)
        return True


def finish(view, replay=False, retire=True):
    global _active, _deferred
    if view is not _active:
        return
    _active = None
    if retire:
        _retired.append(view.p["token"])
    pending, _deferred = _deferred, None
    try:
        view.detach()
    finally:
        if view.path:
            ident = view.path.c["id"]
            if not replay or not controls.ready(ident, view.target):
                controls.cancel(ident)
        if pending is not None:
            prepare(*pending)


def prepare(park, p):
    global _active, _deferred
    if not matches(park, p["from"], p["shipID"]) or p["token"] in _retired:
        return False
    bodies = p["landmarks"]
    if (not isinstance(bodies, list) or len(bodies) > 64
            or not all(b["kind"] in ("moon", "sun", "planet") and vector(b["position"])
                       and number(b["radius"]) and b["radius"] > 0 for b in bodies)):
        return False
    if _active:
        if p["token"] == _active.p["token"]:
            if _active.p != p or _active.source is not park or _active.path:
                return False
            if _active.ready:
                _active.ack(True)
            return True
        if _active.path:
            if park is _active.target:
                _deferred = (park, p)
                return True
            return False
        finish(_active)
    _active = View(park, p)
    start(_active.prepare)
    return True


def notify(event, park, payload):
    global _deferred
    try:
        if not isinstance(payload, (str, bytes)) or len(payload) > 65536:
            return False
        p = json.loads(payload)
        if not valid(p):
            return False
        if event == "Prepare":
            return prepare(park, p)
        v = _active
        if event == "Cancel" and (not v or v.p["token"] != p["token"]):
            if _deferred and _deferred[1]["token"] == p["token"]:
                _deferred = None
            _retired.append(p["token"])
            return True
        if not v or any(p[k] != v.p[k] for k in _IDENTITY):
            return False
        if event == "Cancel" and not v.path:
            finish(v)
            return True
        if event == "Commit" and park is v.source and not v.path and v.back is not None:
            return v.commit(p)
    except (KeyError, ValueError, TypeError, OverflowError, ZeroDivisionError):
        _log.warning("Invalid system portal notification")
    return False


def split_triangles(fragment):
    records = []
    for key, cap in (("triangles", 0.), ("capTriangles", 1.)):
        data = base64.b64decode(fragment[key], validate=True)
        for t in struct.iter_unpack("<9f", data):
            if not all(math.isfinite(p) for p in t):
                raise ValueError("Invalid portal fragment triangle")
            records.append(((*t[:3], cap), t[3:6], t[6:]))
    return records


def split_mesh(trinity, records, rotation):
    instance_data = trinity.Tr2RuntimeInstanceData()
    custom = trinity.PARTICLE_ELEMENT_TYPE.CUSTOM
    instance_data.SetElementLayout([(custom, 0, 4), (custom, 1, 3), (custom, 2, 3)])
    instance_data.SetData(records)
    instance_data.UpdateData()
    mesh = trinity.Tr2InstancedMesh()
    mesh.geometryResPath = _SPLIT_CUBE
    mesh.instanceGeometryResource = instance_data
    mesh.boundsMethod = trinity.Tr2InstanceMeshBoundsMethod.STATIC
    points = [p[:3] for triangle in records for p in triangle]
    axes = tuple(zip(*points))
    mesh.minBounds = tuple(min(axis) for axis in axes)
    mesh.maxBounds = tuple(max(axis) for axis in axes)
    area = trinity.Tr2MeshArea()
    area.effect = trinity.Tr2Effect()
    area.effect.effectFilePath = _SPLIT_EFFECT
    area.index, area.count = 0, 1
    mesh.opaqueAreas.append(area)
    model = trinity.EveRootTransform()
    model.name = "PortalShipFragment"
    model.mesh = mesh
    model.rotation = rotation
    model.boundingSphereRadius = max(.1, max(math.hypot(*p) for p in points))
    return model


def explode_fragment(scene, position, volume):
    from evegraphics.explosions.spaceObjectExplosionManager import SpaceObjectExplosionManager
    from fsdBuiltData.client.explosionBuckets import GetDefaultExplosionBucketIDForRadius

    radius = (volume * (.75 / math.pi)) ** (1. / 3.)
    bucket = GetDefaultExplosionBucketIDForRadius(radius)
    SpaceObjectExplosionManager.PlayExplosionAtPosition(bucket, "default", position, scene)


def render_ship_fragment(park, scene, fragment):
    try:
        position, origin, rotation, volume = (fragment[k] for k in ("position", "origin", "rotation", "volume"))
        if (not vector(position) or not vector(origin) or not isinstance(rotation, list)
                or len(rotation) != 4 or not all(number(x) for x in rotation)
                or not math.isclose(math.hypot(*rotation), 1., abs_tol=1.e-4)
                or not number(volume) or volume <= 0):
            return
    except (KeyError, TypeError, ValueError, OverflowError):
        return
    if getattr(scene, "ballpark", None) is not park or park.released:
        return
    ball = model = None
    try:
        import blue
        import trinity
        records = split_triangles(fragment)
        if records:
            model = split_mesh(trinity, records, tuple(rotation))
            # The stock client-side ball provides the live relative-origin
            # translation curve even at astronomical system coordinates.
            ball = park.AddClientSideBall(tuple(origin))
            if ball is not None:
                model.translationCurve = ball
                scene.objects.append(model)
                blue.synchro.SleepWallclock(225)
    except Exception:
        _log.warning("Could not draw portal ship fragment", exc_info=True)
    finally:
        if model is not None:
            try:
                scene.objects.remove(model)
            except ValueError:
                pass
            except Exception:
                _log.warning("Could not remove portal ship fragment", exc_info=True)
        if ball is not None and not park.released:
            try:
                park.RemoveBall(ball.id)
            except Exception:
                _log.warning("Could not remove portal fragment curve", exc_info=True)
    if getattr(scene, "ballpark", None) is park and not park.released:
        try:
            explode_fragment(scene, tuple(position), volume)
        except Exception:
            _log.warning("Could not play portal fragment explosion", exc_info=True)


def ship_split(park, payload):
    global _deferred
    if not isinstance(payload, (str, bytes)) or len(payload) > _SPLIT_MAX_PAYLOAD:
        return False
    try:
        p = json.loads(payload)
        fragments = p["fragments"]
        if (type(p["v"]) is not int or p["v"] != 1 or not isinstance(p["id"], str)
                or not 0 < len(p["id"]) <= 200
                or not all(type(p[k]) is int and p[k] > 0 for k in ("systemID", "shipID", "typeID"))
                or not isinstance(fragments, list) or not 0 < len(fragments) <= _SPLIT_MAX_FRAGMENTS):
            return False
    except (KeyError, TypeError, ValueError):
        return False
    view = _active
    victim = (view is not None and p["shipID"] == view.p["shipID"]
              and p["systemID"] in (view.p["from"], view.p["to"])
              and (park is None or park is view.source or park is view.target or park.ego == p["shipID"]))
    local = park is not None and not park.released and park.validState and p["systemID"] == park.solarsystemID
    if not local and not victim:
        return False
    key = (p["systemID"], p["id"])
    if key in _split_events:
        return False
    _split_events.append(key)
    if victim:
        _deferred = None
        try:
            finish(view)
        except Exception:
            _log.warning("Could not release the split ship's portal camera", exc_info=True)

    # The owner can be notified during handoff before Michelle attaches the
    # destination scene. Drop the pilot's view immediately in that case.
    if not local:
        return victim

    try:
        scene = service("sceneManager").GetRegisteredScene("default", allowBlocking=False)
    except Exception:
        _log.warning("Could not resolve the scene for a portal split", exc_info=True)
        return victim
    if getattr(scene, "ballpark", None) is not park:
        return victim
    for fragment in fragments:
        start(render_ship_fragment, park, scene, fragment)
    return True


def announce(park):
    if not matches(park, park.solarsystemID, park.ego):
        return
    ship, system, remote = park.ego, park.solarsystemID, park.remoteBallpark
    v = _active
    if v and v.path:
        if ship == v.p["shipID"] and system == v.p["to"]:
            v.target = park
            if v.camera is None:
                finish(v, replay=True)
        elif park is not v.source:
            finish(v)
    elif v and (park is not v.source or ship != v.p["shipID"] or v.remote is not remote):
        finish(v)

    def negotiate():
        if matches(park, system, ship) and park.remoteBallpark is remote:
            try:
                remote.CmdEnableSystemPortals(1)
            except Exception:
                _log.warning("System portal negotiation unavailable", exc_info=True)
    start(negotiate)


def release(park):
    v = _active
    if v and (park is v.target or (park is v.source and not v.path)):
        finish(v)


def bind(driver, scene):
    v = _active
    if not v or driver is not v.driver:
        return
    if scene is not v.front and scene is not v.back:
        v.original = scene
        v.link = None
        if v.path and scene is not None and scene.ballpark is v.target:
            v.live = scene
        elif not v.path and getattr(scene, "ballpark", None) is not v.source:
            unbind(driver)


def unbind(driver):
    v = _active
    if v and driver is v.driver:
        if not v.path and v.ready:
            v.ack(False)
        v.detach()


def holding(camera, ship):
    v = _active
    return bool(v and v.path and v.camera is camera and ship == v.p["shipID"])


def deactivate(camera):
    global _settling
    if _settling and _settling[0] is camera:
        _settling = None
    v = _active
    if not v or v.camera is not camera:
        return
    if v.ready and not v.path:
        v.ack(False)
    v.camera = None
    v.detach()
    if v.path and v.target is not None:
        finish(v, replay=True)


def cross(a, b):
    x, y, z = a
    i, j, k = b
    return y*k - z*j, z*i - x*k, x*j - y*i


def settle(camera):
    """Ease the contact-frame roll into the orbit camera's own up vector."""
    global _settling
    if not _settling or camera is not _settling[0]:
        return
    _, since, initial = _settling
    fraction = smooth((time.monotonic() - since) / .3)
    if fraction >= 1:
        _settling = None
        return
    eye, at, up = camera.eyePosition, camera.atPosition, camera.GetUpDirection()
    axis = sub(at, eye)
    axis = scale(axis, 1. / max(1.e-9, math.hypot(*axis)))
    right = cross(axis, up)
    angle = math.atan2(dot(initial, right), dot(initial, cross(right, axis))) * (1 - fraction)
    camera.viewMatrix.SetLookAtPosition(eye, at, add(scale(up, math.cos(angle)), scale(right, math.sin(angle))))


def frame(camera):
    v = _active
    if not v or v.back is None:
        return False
    try:
        manager = service("sceneManager")
        if manager.GetActiveSpaceCamera() is not camera or manager.GetActiveCamera() is not camera:
            deactivate(camera)
            return False
        d = manager.GetFisRenderJob().renderDriver
        if not v.path:
            v.preview(camera, d)
            return False
        if v.target is not None:
            # The scene may have been registered before SetState, or bound
            # to a replacement render job during resource recreation.
            scene = manager.GetRegisteredScene("default", allowBlocking=False)
            if getattr(scene, "ballpark", None) is v.target:
                v.live = scene
                if v.driver is d:
                    v.original = scene
        v.camera = camera
        return v.bridge(camera, d)
    except Exception:
        _log.exception("Portal presentation unavailable, resuming stock camera")
        if not v.path:
            v.ack(False)
        finish(v, replay=True, retire=bool(v.path))
        return False
