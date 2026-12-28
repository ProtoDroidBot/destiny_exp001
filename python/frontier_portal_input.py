"""Flight controls between an authoritative portal commit and the new park.

The 3767371 navigation integration survives Park.Release. Its request handlers
normally return early when the remote is absent, so intercept them before
prediction and network dispatch. Only unsent controls enter this queue.
"""
from collections import deque
from functools import wraps
import builtins
import logging
import math
import time


_log = logging.getLogger("evejs.portals")
_current = None
_retired = deque(maxlen=64)
_TIMEOUT = 5.0

# Each field is an absolute demand. Replacing it (including with zero) avoids
# running a whole burst of stale joystick samples at the destination.
_NAV = {
    "_handle_speed_fraction_request": ("CmdSetSpeedFraction", "fraction"),
    "_handle_pitch_request": ("CmdSetPitch", "pitch"),
    "_handle_pitch_rate_request": ("CmdSetPitchRate", "pitch_rate"),
    "_handle_yaw_rate_request": ("CmdSetYawRate", "yaw_rate"),
    "_handle_roll_rate_request": ("CmdSetRollRate", "roll_rate"),
    "_handle_brake_request": ("CmdSetBrakeFraction", "demand"),
    "_handle_strafe_request": ("CmdSetStrafingThrust", "strafe"),
    "_handle_heading_request": ("CmdSetHeading", "heading"),
}


class _Transfer:
    def __init__(self, ident, ship, source, destination, point, vector):
        self.ident, self.ship = ident, ship
        self.source, self.destination = source, destination
        self.point, self.vector = point, vector
        self.expires = time.monotonic() + _TIMEOUT
        self.in_destination = self.running = False
        self.pending = {}

    def put(self, command, *args, strafe=None, hud=False):
        if command == "CmdStop":
            self.pending.clear()
        # Reinsertion keeps the order of the most recent demand per axis.
        self.pending.pop(command, None)
        self.pending[command] = (args, strafe, hud)


def cancel(transfer_id):
    global _current
    if _current is not None and _current.ident == transfer_id:
        _retired.append(transfer_id)
        _current = None


def _active():
    if _current is not None and time.monotonic() >= _current.expires:
        cancel(_current.ident)
        _log.warning("Portal input buffer expired before rebind")
    if _current is not None:
        # The controls are service singletons. Never capture another ship's
        # input during a session change, even if the old park still looks live.
        session = getattr(builtins, "session", None)
        ship = getattr(session, "shipid", None)
        system = getattr(session, "solarsystemid", None)
        if ((ship and ship != _current.ship) or
                (system and system not in (_current.source, _current.destination))):
            cancel(_current.ident)
    return _current


def begin(transfer_id, ship_id, source_id, destination_id, map_point, map_vector):
    global _current
    if (not transfer_id or not ship_id or not source_id or not destination_id or
            source_id == destination_id or not callable(map_point) or not callable(map_vector)):
        return False
    old = _active()
    if transfer_id in _retired:
        return False
    if old is not None:
        if old.ident == transfer_id:
            return (old.ship, old.source, old.destination) == (ship_id, source_id, destination_id)
        cancel(old.ident)
    _current = _Transfer(transfer_id, ship_id, source_id, destination_id, map_point, map_vector)
    return True


def eye_crossed(transfer_id):
    state = _active()
    if state is not None and state.ident == transfer_id:
        state.in_destination = True


def _vector(value, size=3):
    result = tuple(value)
    if len(result) != size or not all(math.isfinite(v) for v in result):
        raise ValueError("Invalid flight input")
    return result


def _capture(state, command, owner, args, kwargs, keyword):
    if command == "CmdStop":
        state.put(command)
        return
    if command == "SetMaxSpeed":
        state.put("CmdSetSpeedFraction", 1.0, hud=True)
        return
    if command == "CmdSetStrafeLimit":
        ball = args[0] if args else kwargs["ball_id"]
        limit = args[1] if len(args) > 1 else kwargs["limit"]
        if ball != state.ship or not math.isfinite(limit):
            raise ValueError("Invalid strafe limit")
        state.put(command, limit)
        return
    value = args[0] if args else kwargs[keyword]
    if command == "CmdSetAxisRate":
        axis, rate, pivot = value
        if not math.isfinite(rate):
            raise ValueError("Invalid axis rate")
        state.put(command, _vector(axis), rate, None if pivot is None else _vector(pivot))
        return
    if command == "SetSpeed":
        if (args[1] if len(args) > 1 else kwargs.get("initing", False)):
            # Discard the HUD's initialization echo. It is not pilot intent.
            return
        if value <= 0:
            state.put("CmdStop")
            return
    if command == "CmdSetHeading":
        direction = _vector(value)
        # The zero vector releases heading control and has no orientation.
        state.put(command, direction if state.in_destination or not any(direction)
                  else _vector(state.vector(direction)))
    elif command == "CmdSetStrafingThrust" and keyword == "thrust":
        # E6C8 supplies a physical XYZ vector already in the hull frame. It
        # replaces the older two-axis demand without another conversion.
        state.put(command, _vector(value))
    elif command == "CmdSetStrafingThrust":
        # Strafe is body-relative. Acceleration comes from the receiving ball.
        state.put(command, _vector(value, 2), strafe=owner._strafe_to_native_thrust)
    elif math.isfinite(value):
        hud = command == "SetSpeed"
        state.put("CmdSetSpeedFraction" if hud else command, value, hud=hud)
    else:
        raise ValueError("Non-finite flight input")


def _install(cls, name, command, keyword=None):
    try:
        original = getattr(cls, name)
        if getattr(original, "_evejs_input", False):
            return

        @wraps(original)
        def handle(self, *args, **kwargs):
            try:
                state = _active()
                if state is not None:
                    _capture(state, command, self, args, kwargs, keyword)
                    return None
            except Exception:
                _log.exception("Portal input capture failed for %s", name)
            return original(self, *args, **kwargs)

        handle._evejs_input = True
        setattr(cls, name, handle)
    except Exception:
        _log.exception("Could not wrap flight handler %s", name)


def install_navigation(cls):
    for name, (command, keyword) in _NAV.items():
        _install(cls, name, command, keyword)
    if hasattr(cls, "request_ship_frame_thrust"):
        _install(cls, "request_ship_frame_thrust", "CmdSetStrafingThrust", "thrust")
    if hasattr(cls, "request_axis_rate"):
        _install(cls, "request_axis_rate", "CmdSetAxisRate", "axis_rate")
    if hasattr(cls, "_handle_strafe_limit_request"):
        _install(cls, "_handle_strafe_limit_request", "CmdSetStrafeLimit")


def install_commands(cls):
    _install(cls, "CmdStopShip", "CmdStop")


def install_hud(cls):
    _install(cls, "SetSpeed", "SetSpeed", "speedRatio")
    _install(cls, "SetMaxSpeed", "SetMaxSpeed")


def buffer_goto(x, y, z, *, point=False):
    """Optional GOTO entry point for a navigation producer with world coordinates."""
    state = _active()
    if state is None:
        return False
    try:
        value = _vector((x, y, z))
        if not state.in_destination:
            value = _vector((state.point if point else state.vector)(value))
        state.pending.pop("CmdGotoPoint" if not point else "CmdGotoDirection", None)
        state.put("CmdGotoPoint" if point else "CmdGotoDirection", *value)
        return True
    except Exception:
        _log.exception("Portal GOTO capture failed")
        return False


def _bound(state, park, remote):
    try:
        return (_active() is state and not park.released and park.validState and
                park.ego == state.ship and park.solarsystemID == state.destination and
                remote is not None and park.remoteBallpark is remote and
                getattr(remote, "boundObject", True) is not None and
                not park.balls[state.ship].isMoribund)
    except (AttributeError, KeyError):
        return False


def _start_stopped_ship(ball, remote):
    # Same forward vector as ActiveShipController.SetSpeed. Read it from B,
    # where the server already rotated the ship through the portal.
    import destiny
    if ball.mode == destiny.DSTBALL_STOP:
        x, y, z, w = ball.rx, ball.ry, ball.rz, ball.rw
        return remote.CmdGotoDirection(*_vector((2*(x*z + w*y), 2*(y*z - w*x), 1-2*(x*x + y*y))))


def _flush(state, park, remote):
    try:
        while _bound(state, park, remote):
            if not state.pending:
                cancel(state.ident)
                break
            command = next(iter(state.pending))
            # Consume before any yielding call, even if its reply is lost.
            args, strafe, hud = state.pending.pop(command)
            if hud:
                try:
                    if _start_stopped_ship(park.balls[state.ship], remote) is False:
                        _log.warning("Destination rejected portal HUD direction")
                        continue
                except Exception:
                    _log.exception("Could not restore portal HUD direction")
            try:
                if strafe is not None:
                    args = (_vector(strafe(*args)),)
                if not _bound(state, park, remote):
                    break
                if getattr(remote, command)(*args) is False:
                    _log.warning("Destination rejected buffered %s", command)
            except Exception:
                _log.exception("Portal flight request failed for %s", command)
    except Exception:
        cancel(state.ident)
        _log.exception("Portal input replay lost its destination binding")
    finally:
        state.running = False


def ready(transfer_id, park):
    state = _active()
    if state is None or state.ident != transfer_id:
        return False
    try:
        remote = getattr(park, "remoteBallpark", None)
        if not _bound(state, park, remote):
            return False
        if state.running:
            return True
        if not state.pending:
            cancel(transfer_id)
            return True
        import uthread2
        state.running = True
        uthread2.StartTasklet(lambda: _flush(state, park, remote))
        return True
    except Exception:
        state.running = False
        cancel(transfer_id)
        _log.exception("Could not schedule portal input replay")
        return False
