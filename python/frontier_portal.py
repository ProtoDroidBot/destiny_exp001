"""Fixed portals alongside stock Destiny on 3767371 and 3876833.

Michelle dispatches server-owned transforms at the synchronized event stamp.
The offline, explicitly configured pair retains the original one-ship solver.
"""
import logging
import math
import os
import weakref

import _frontier_portal as native

_states = {}
_drivers = {}
_render_settings = {}
_revisions = {}
_tested_ships = set()
_LOCAL_GOAL = object()
_log = logging.getLogger("evejs.portals")


class _Pair:
    def __init__(self, park, ship, geometry, revision=None, shape="disk"):
        self.park = park
        self.ship = ship
        self.geometry = geometry
        self.shape = shape
        self.pending = None
        self.completed = None
        self.revision = revision
        self.sequence = 0
        self.stamp = None
        self.bound = 0


def _flag(name):
    try:
        import blue
        return any(str(a).lower() == name for a in blue.pyos.GetArg())
    except Exception:
        return False


def diagnostic(event, **fields):
    if not _flag("/evejsportaldiagnostics"):
        return
    try:
        import blue
        import json
        directory = os.environ.get("JSONL-LOGPATH") or blue.paths.ResolvePathForWriting("cache:/")
        with open(os.path.join(directory, "evejs-fixed-portals.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(event=event, **fields), allow_nan=False) + "\n")
    except Exception:
        _log.exception("Portal diagnostics unavailable")


def _capability(park):
    if getattr(park, "_evejs_portal_build", None) != 3876833:
        return 2
    # The overlay is lazy. A registered marker alone does not guarantee the
    # spatial-rift template resolved and the Fracture is available.
    try:
        import evetypes
        ident = evetypes._evejs_stillness_fracture_type_id
        if ident == 190000007 and evetypes.GetTypes()[ident].typeID == ident:
            return 3
    except Exception:
        _log.exception("Could not resolve the Stillness Fracture type")
    return 2


def announce(park):
    """Request only the current pilot's server-owned state outside the tick."""
    remote = getattr(park, "remoteBallpark", None)
    if not remote or not getattr(park, "validState", False) or getattr(park, "released", False):
        return
    ship_id = park.ego
    system = park.solarsystemID
    if not ship_id or _lookup(park, ship_id) is None:
        return

    def current():
        return (not getattr(park, "released", False) and park.remoteBallpark is remote
                and park.validState and park.ego == ship_id and park.solarsystemID == system)

    def negotiate():
        try:
            if not current():
                return
            # Downgrade only on a definite refusal from the same ballpark.
            for version in range(_capability(park), 0, -1):
                if not current():
                    return
                accepted = bool(remote.CmdEnableFixedPortals(version))
                if accepted:
                    break
            diagnostic("ready", accepted=accepted, version=version, ship=ship_id, system=system)
            if not accepted or not current():
                return
        except Exception:
            diagnostic("negotiation-failed", ship=ship_id, system=system)
            _log.exception("Portal capability request failed")
            return
        key = (system, ship_id)
        if _flag("/evejsportaltest") and key not in _tested_ships:
            _tested_ships.add(key)
            try:
                accepted = bool(remote.CmdTestFixedPortal())
                diagnostic("test", accepted=accepted, ship=ship_id, system=system)
            except Exception:
                diagnostic("test-failed", ship=ship_id, system=system)
                _log.exception("Server portal test request failed")

    import uthread2
    uthread2.StartTasklet(negotiate)


def _lookup(park, ident):
    try:
        return park.balls[ident]
    except KeyError:
        return None


def _active(park):
    s = _states.get(id(park))
    if s is not None and _lookup(park, s.ship.id) is not s.ship:
        clear(park)
        return None
    return s


def configure(park, ship_id, ax, ay, az, bx, by, bz, radius):
    if id(park) in _revisions:
        return False
    pair = ((float(ax), float(ay), float(az)), (float(bx), float(by), float(bz)), float(radius))
    if not native.valid(*pair):
        return False
    ship = _lookup(park, ship_id)
    if ship is None or ship.isMoribund:
        return False
    s = _states.get(id(park))
    if s is None or s.geometry != pair or s.ship is not ship:
        _states[id(park)] = _Pair(park, ship, pair)
    _sync(park)
    return True


def clear(park):
    if _states.pop(id(park), None) is not None:
        _sync(park)


def release(park):
    reset_authority(park)
    for key, ref in list(_drivers.items()):
        driver = ref()
        if driver is None or driver.scene is None or driver.scene.ballpark is park:
            if driver is not None:
                unbind(driver)
            else:
                _drivers.pop(key, None)
                _render_settings.pop(key, None)


def reset_authority(park):
    clear(park)
    _revisions.pop(id(park), None)


def _positive(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**63


def _vector(value, count=3):
    if (not isinstance(value, (tuple, list)) or len(value) != count or
            not all(type(x) in (float, int) and math.isfinite(x) for x in value)):
        raise ValueError("Invalid authoritative portal vector")
    return tuple(map(float, value))


def server_spherical_pair(park, *args):
    return server_pair(park, *args, shape="sphere")


def server_pair(park, ship_id, revision, ax, ay, az, bx, by, bz, radius, *, shape="disk"):
    if (not _positive(ship_id) or not _positive(revision) or ship_id != park.ego or
            revision < _revisions.get(id(park), 0) or type(radius) not in (float, int)):
        return False
    geometry = (_vector((ax, ay, az)), _vector((bx, by, bz)), float(radius))
    ship = _lookup(park, ship_id)
    if ship is None or ship.isMoribund or not native.valid(*geometry):
        return False
    # The companion's disk validator checks finite coordinates, float range
    # and coplanar overlap. Spheres must also be disjoint at different Z.
    if shape == "sphere" and math.dist(geometry[0], geometry[1]) <= 2 * geometry[2]:
        return False
    if revision == _revisions.get(id(park)):
        s = _active(park)
        return bool(s and s.ship is ship and s.geometry == geometry and s.revision == revision
                    and s.shape == shape)
    _revisions[id(park)] = revision
    _states[id(park)] = _Pair(park, ship, geometry, revision, shape)
    bound = _sync(park)
    diagnostic("pair", ship=ship_id, revision=revision, shape=shape, geometry=geometry, bound=bound,
               stamp=park.currentTime, position=_position(ship))
    return True


def server_clear(park, ship_id, revision):
    if (not _positive(ship_id) or ship_id != park.ego or not _positive(revision) or
            revision < _revisions.get(id(park), 0)):
        return False
    _revisions[id(park)] = revision
    clear(park)
    diagnostic("clear", ship=ship_id, revision=revision, stamp=park.currentTime)
    return True


def server_crossing(park, ship_id, revision, sequence, side, fraction, position, velocity,
                    rotation=None, omega=None, goal=None):
    # Michelle has already synchronized the park to the event stamp.
    s = _active(park)
    if (not s or not _positive(revision) or s.revision != revision or not _positive(sequence)
            or sequence <= s.sequence or ship_id != park.ego or ship_id != s.ship.id
            or type(side) is not int or side not in (0, 1) or not 0 <= fraction <= 1
            or (s.stamp is not None and park.currentTime < s.stamp)):
        return False
    end, speed = _vector(position), _vector(velocity)
    rot = _vector(rotation, 4) if rotation is not None else None
    if rot is not None and not math.isclose(math.hypot(*rot), 1., abs_tol=.001):
        return False
    spin = _vector(omega) if omega is not None else None
    target = _vector(goal) if goal is not None else None
    # The sphere's rotation depends on the contact normal. There is no
    # disk-style half-turn fallback for a missing orientation or spin.
    if s.shape == "sphere" and (rot is None or spin is None):
        return False
    if not _apply(park, s.ship, s.geometry, side, end, speed, rot, spin, target):
        return False
    s.sequence, s.stamp = sequence, park.currentTime
    s.completed = (park.time - park.tickInterval*10000, park.time, side, fraction)
    diagnostic("crossing", ship=ship_id, revision=revision, shape=s.shape, sequence=sequence,
               stamp=s.stamp, side=side, fraction=fraction, position=_position(s.ship),
               velocity=_velocity(s.ship), bound=_sync(park))
    return True


def get_pair(park, shape="disk"):
    state = _active(park)
    if state and (shape is None or shape == state.shape):
        return (state.ship.id, *state.geometry)
    return None


def get_traversal(park, ship_id, sample_time, shape="disk"):
    state = _active(park)
    if (not state or shape != state.shape or ship_id != state.ship.id
            or not state.completed or sample_time < 0):
        return None
    start, end, side, fraction = state.completed
    if not start <= sample_time <= end or end != park.time:
        return None
    after = (sample_time - start) >= fraction * (end - start)
    return ("AB"[side], "AB"[side ^ int(after)], *state.geometry)


def unbind(driver):
    _drivers.pop(id(driver), None)
    _restore_driver(driver)


def _restore_driver(driver):
    settings = _render_settings.pop(id(driver), None)
    if settings is not None:
        try:
            driver.ClearFixedPortalPair()
        finally:
            driver.antiAliasingQuality, driver.enableUpscaling = settings


def _forget(key):
    _drivers.pop(key, None)
    _render_settings.pop(key, None)


def bind_driver(driver, scene):
    if driver is None:
        return
    if scene is None:
        unbind(driver)
        return
    key = id(driver)
    try:
        _drivers[key] = weakref.ref(driver, lambda ref: _forget(key))
    except TypeError:
        # Some Blue wrappers only expose native reference counting.
        _drivers[key] = lambda: driver
    park = scene.ballpark
    s = _active(park) if park is not None else None
    if s is None or s.revision is None:
        _restore_driver(driver)
    if s is not None:
        bound = _sync(park)
        diagnostic("bound", ship=s.ship.id, revision=s.revision, bound=bound)


def _sync(park):
    state = _states.get(id(park))
    bound = 0
    for key, ref in list(_drivers.items()):
        driver = ref()
        try:
            if driver is None:
                _forget(key)
            elif driver.scene is None:
                unbind(driver)
            elif driver.scene.ballpark is park:
                if state is None:
                    if key in _render_settings:
                        _restore_driver(driver)
                    else:
                        driver.ClearFixedPortalPair()
                else:
                    a, b, radius = state.geometry
                    if state.revision is not None:
                        _render_settings.setdefault(key, (driver.antiAliasingQuality, driver.enableUpscaling))
                        driver.antiAliasingQuality = 0
                        driver.enableUpscaling = False
                    configure_pair = (driver.ConfigureSphericalPortalPair if state.shape == "sphere"
                                      else driver.ConfigureFixedPortalPair)
                    if not configure_pair(*a, *b, radius):
                        driver.ClearFixedPortalPair()
                        _restore_driver(driver)
                        _log.warning("Trinity declined the active Destiny portal geometry")
                    else:
                        bound += 1
        except Exception:
            _log.exception("Could not update a portal render driver")
            try:
                _restore_driver(driver)
            except Exception:
                _log.exception("Could not restore portal render settings")
    if state is not None:
        state.bound = bound
    return bound


def _position(ball):
    return ball.x, ball.y, ball.z


def _velocity(ball):
    return ball.vx, ball.vy, ball.vz


def _eligible(ball):
    return (ball.mode in (0, 2) and ball.isFree and ball.isMassive and not ball.isMoribund
            and not ball.isCloaked and not ball.convexCollisionID
            and not (ball.miniBalls or ball.miniBoxes or ball.miniCapsules))


def before_tick(park, stamp):
    s = _active(park)
    if s is None:
        return
    if s.revision is not None:
        # Never apply the offline curve solver to a networked pair.
        if s.ship.id != park.ego:
            clear(park)
        elif s.bound == 0:
            # A scene can be created before its ballpark is attached.
            if _sync(park):
                diagnostic("bound", ship=s.ship.id, revision=s.revision, bound=s.bound)
        return
    s.pending = s.completed = None
    ball = s.ship
    if (getattr(park, "is_synchronizing_simulation", False) or not _eligible(ball)
            or stamp != park.currentTime or park.tickInterval <= 0):
        return
    s.pending = (stamp, park.time, park.tickInterval, _position(ball), _velocity(ball), ball.mode)
    _sync(park)


def _obstacles(park, ball):
    solids = []
    for ident in park.balls:
        other = park.balls[ident]
        if ident == ball.id or other.isMoribund:
            continue
        # Unknown moving or compound obstacles cannot be bounded by a single
        # stationary sphere. Let stock Destiny complete the entire tick.
        if other.isFree or other.convexCollisionID or other.miniBalls or other.miniBoxes or other.miniCapsules:
            return None
        if other.isMassive and not other.isCloaked:
            solids.append((*_position(other), other.radius))
    return tuple(solids)


def _apply(park, ball, geometry, side, position, velocity, rotation=None, omega=None, mapped_goal=_LOCAL_GOAL):
    # Sphere corrections always supply the transformed XYZW and spin.
    # Only disks may fall back to a half turn (0,1,0,0) about world Y.
    x, y, z, w = ball.rx, ball.ry, ball.rz, ball.rw
    changes = [
        (park.SetBallPosition, _position(ball), position),
        (park.SetBallVelocity, _velocity(ball), velocity),
        (park.SetBallRotation, (x, y, z, w), rotation or (z, w, -x, -y)),
        (park.SetBallAngularVelocity, (ball.wx, ball.wy, ball.wz), omega or (-ball.wx, ball.wy, -ball.wz)),
    ]
    if ball.mode == 0 and mapped_goal is not None:
        goal = (ball.gotoX, ball.gotoY, ball.gotoZ)
        if mapped_goal is _LOCAL_GOAL:
            src, dst = geometry[side], geometry[1-side]
            mapped_goal = (dst[0] - (goal[0]-src[0]), dst[1] + (goal[1]-src[1]), dst[2] - (goal[2]-src[2]))
        changes.append((park.GotoPoint, goal, mapped_goal))
    if not all(math.isfinite(v) for _, old, new in changes for v in (*old, *new)):
        return False
    done = []
    try:
        for setter, old, new in changes:
            done.append((setter, old))
            setter(ball.id, *new)
        if _position(ball) != position or _velocity(ball) != velocity:
            raise RuntimeError("Destiny did not accept the mapped motion")
    except Exception:
        for setter, old in reversed(done):
            try:
                setter(ball.id, *old)
            except Exception:
                _log.exception("Could not restore %s on ship %s", setter, ball.id)
        raise
    return True


def after_tick(park, stamp):
    s = _active(park)
    if not s or s.pending is None:
        return False
    tick, start, interval, position, velocity, mode = s.pending
    s.pending = None
    ball = s.ship
    if (stamp != tick+1 or park.currentTime != stamp or park.time-start != interval*10000
            or park.tickInterval != interval or mode != ball.mode or not _eligible(ball)
            or getattr(park, "is_synchronizing_simulation", False)):
        return False
    solids = _obstacles(park, ball)
    if solids is None:
        return False
    hit = native.trace(s.geometry, ball.radius, interval/1000., position, velocity,
                       _position(ball), _velocity(ball), solids)
    if hit is None:
        return False
    side, fraction, end, speed = hit
    if not _apply(park, ball, s.geometry, side, end, speed):
        return False
    s.completed = (start, park.time, side, fraction)
    return True
