"""Tick-aligned voxel cuts in a single native Destiny master ballpark.

This game-host fixture owns the solid's unit-cell occupancy and optional rigid
rotation. Destiny owns translation, mass, bounding spheres, spatial membership
and the fixed pair. Solid rotation is independent of sphere steering attitude.
The closing plane is perpendicular to world Z and its cross section must clear
the circular opening. A selectable spin tick clips each oriented cell in 3-D.
The U fixture splits adjacent material into a base and two free exit arms.
"""

import argparse
import json
import math
from pathlib import Path
import struct

import destiny
from destiny._util.settings import is_dynamical_orientation_enabled
from destiny._util.portal_rotation import FreeRotation, cross, prism_inertia
from destiny._util.portal_polyhedra import cut_components, oblique_cut, polyhedron_inertia, prism_faces


A, B = (0., 0., 0.), (50_000_000., 0., 0.)
RADIUS = 4.
CELL_MASS = 1_000_000.
PARENT, SOURCE, EXIT = 100, 101, 102
SECOND_ARM = 103
TICK_MS = 40
CLOSE, KICK, LAST = 40, 60, 100
TOL = 1e-9
INV_SQRT2 = 1. / math.sqrt(2.)
CONTROL_DELTA = (.55, -.35, .75)
# Ordered by increasing source Z. The leading column has IDs 0..3.
CELLS = tuple((4*z + 2*y + x, (x-.5, y-.5, z-1.5))
              for z in range(4) for y in range(2) for x in range(2))
# The U occupies two Y layers. Center its original lattice on its material
# centroid, not the center of its overall bounds. Its arms point toward -Z.
U_GRID = tuple((x, y-.5, z) for z in range(6) for y in range(2)
               for x in range(-3, 4) if abs(x) == 3 or z == 5)
U_CENTER_Z = sum(p[2] for p in U_GRID)/len(U_GRID)
U_CELLS = tuple((i, (x, y, z-U_CENTER_Z)) for i, (x, y, z) in enumerate(U_GRID))


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def turn(v):
    return (-v[0], v[1], -v[2])


def axis_cut(center, a, b, radius, partial=True):
    """Intersect each occupied unit cell with both half-spaces in entrance coordinates."""
    relative = sub(center, a)
    # Only remove integration roundoff within a nanometer of the canonical
    # grid/half-grid. Other fractional positions are clipped at their measured Z.
    nearest = round(2. * relative[2]) / 2.
    if abs(relative[2] - nearest) <= TOL:
        relative = (relative[0], relative[1], nearest)
    straddles = abs(relative[2]) < 2.
    groups = {'A': [], 'B': []}
    for ident, offset in CELLS:
        x, y, z = add(relative, offset)
        lo, hi = z - .5, z + .5
        if not partial and lo < 0 < hi:
            raise ValueError('The closing plane cuts a unit cell; this fixture requires a grid face')
        if lo <= 0 <= hi and math.hypot(abs(x) + .5, abs(y) + .5) >= radius:
            raise ValueError('The cross section touches or exceeds the circular rim')
        for side, low, high in (('A', max(lo, 0.), hi), ('B', lo, min(hi, 0.))):
            if high <= low:
                continue
            size = (1., 1., high - low)
            midpoint = (x, y, (low + high) / 2.)
            seam = straddles and (low == 0. or high == 0.)
            groups[side].append((ident, midpoint, size, math.prod(size), seam))
    result = {}
    for side, cells in groups.items():
        if not cells:
            continue
        total = sum(c[3] for c in cells)
        com = tuple(sum(c[1][k]*c[3] for c in cells) / total for k in range(3))
        orient = turn if side == 'B' else tuple
        outline = [dict(id=ident, offset=orient(sub(point, com)), size=size, volume=volume, seam=seam)
                   for ident, point, size, volume, seam in cells]
        radius_from_com = max(math.sqrt(sum((abs(v) + d/2.)**2 for v, d in zip(c['offset'], c['size'])))
                              for c in outline)
        if not partial:  # Preserve the original whole-cell shape payload for v1.
            outline = [dict(id=c['id'], offset=c['offset']) for c in outline]
        result[side] = dict(
            position=add(b if side == 'B' else a, orient(com)),
            shape=outline, volume=total, mass=total * CELL_MASS, radius=radius_from_com)
    return result


def grid_face_cut(center, a, b, radius):
    return axis_cut(center, a, b, radius, partial=False)


def _unit_square(x, z):
    return [(x-.5, z-.5), (x+.5, z-.5), (x+.5, z+.5), (x-.5, z+.5)]


def _clip_square(square, h, sign):
    """Clip in original bar coordinates, where world Z has sign z - x + h."""
    out = []
    for p, q in zip(square, square[1:] + square[:1]):
        dp = sign * (p[1] - p[0] + h)
        dq = sign * (q[1] - q[0] + h)
        if dp >= 0:
            out.append(p)
        if dp * dq < 0:
            u = dp / (dp - dq)
            out.append((p[0] + u*(q[0]-p[0]), p[1] + u*(q[1]-p[1])))
    return out


def _yaw(x, z):
    return ((x + z)*INV_SQRT2, (z - x)*INV_SQRT2)


def _prism(ident, y, polygon, h=None):
    """Area and centroid by oriented edge sums before applying the rigid yaw."""
    edges = list(zip(polygon, polygon[1:] + polygon[:1]))
    cross = [x*w - z*u for (x, z), (u, w) in edges]
    twice_area = sum(cross)
    if twice_area <= 0:
        raise ValueError('Degenerate or reversed cell section')
    centroid = [sum((p[k]+q[k])*c for (p, q), c in zip(edges, cross)) / (3.*twice_area)
                for k in (0, 1)]
    cx, cz = _yaw(*centroid)
    seam_edge = None
    if h is not None:
        for i, ((x, z), (u, w)) in enumerate(edges):
            if abs(z-x+h) <= TOL and abs(w-u+h) <= TOL:
                seam_edge = i
                break
    # Unit extrusion height. XZ vertices use positive signed area throughout.
    return dict(id=ident, offset=(cx, y, cz), polygonXZ=[_yaw(*p) for p in polygon],
                yMin=y-.5, yMax=y+.5, volume=twice_area/2.,
                seam=seam_edge is not None, seamEdge=seam_edge)


def diagonal_cut(center, a, b, radius):
    """Return convex prisms around the measured COM of each 45-degree fragment."""
    relative = sub(center, a)
    h = relative[2] / INV_SQRT2
    # Correct only integration roundoff at the designed half-unit intercept.
    if abs(h - .5) <= TOL:
        h = .5
        relative = (relative[0], relative[1], h * INV_SQRT2)
    result = {}
    for side, sign, origin in (('A', 1, a), ('B', -1, b)):
        shape = []
        for ident, (x, y, z) in CELLS:
            polygon = _clip_square(_unit_square(x, z), h, sign)
            if len(polygon) < 3:
                continue
            piece = _prism(ident, y, polygon, h)
            # The disk is convex. Test every seam rectangle corner at the rim.
            if piece['seam']:
                i = piece['seamEdge']
                for j in (i, (i+1) % len(polygon)):
                    px = relative[0] + piece['polygonXZ'][j][0]
                    if math.hypot(px, abs(relative[1] + y) + .5) >= radius:
                        raise ValueError('The diagonal section touches or exceeds the circular rim')
            shape.append(piece)
        if not shape:
            continue
        total = sum(c['volume'] for c in shape)
        com = tuple(math.fsum(c['volume'] * c['offset'][k] for c in shape) / total
                    for k in range(3))
        position = add(relative, com)
        if side == 'B':
            position = turn(position)
        # Transform in aperture-relative coordinates first to avoid subtracting
        # the 50,000 km endpoint distance back out of small cell dimensions.
        for c in shape:
            offset = sub(c['offset'], com)
            c['offset'] = turn(offset) if side == 'B' else offset
            c['polygonXZ'] = [(sign*(x-com[0]), sign*(z-com[2])) for x, z in c['polygonXZ']]
            c['yMin'] -= com[1]
            c['yMax'] -= com[1]
        bound = max(math.hypot(x, y, z) for c in shape for x, z in c['polygonXZ']
                    for y in (c['yMin'], c['yMax']))
        result[side] = dict(position=add(origin, position), sourceOffset=com, shape=shape, volume=total,
                            mass=total*CELL_MASS, radius=bound)
    return result


def add_body(park, ident, mass, radius, position, velocity):
    # AddBall accepts a float radius. Round outward when narrowing from double.
    packed = struct.pack('!f', radius)
    native_radius, = struct.unpack('!f', packed)
    if native_radius < radius:
        bits, = struct.unpack('!I', packed)
        native_radius, = struct.unpack('!f', struct.pack('!I', bits + 1))
    args = (ident, mass, native_radius, 4., True, False, True, True, False,
            *position, *velocity, 1., 1.)
    if is_dynamical_orientation_enabled():
        args += (1., .9)
    return park.AddBall(*args)


def read_body(ball, side, rotation=None):
    body = dict(id=ball.id, side=side, position=(ball.x, ball.y, ball.z),
                velocity=(ball.vx, ball.vy, ball.vz), mass=ball.mass, radius=ball.radius,
                bubble=ball.newBubbleId)
    if rotation is not None:
        body.update(rotation=rotation.q, angularVelocity=rotation.omega())
    return body


class BarTransfer:
    """Controller for a dedicated demo ballpark, stepped outside native Evolve."""

    def __init__(self, park, kick=True, nose_depth=1., diagonal=False, spin=False, spin_control=False,
                 close_tick=None, u_shape=False, control_id=None):
        if control_id is not None and (not u_shape or control_id not in (SOURCE, EXIT, SECOND_ARM)):
            raise ValueError('Choose one of the three U fragment IDs for a control')
        if u_shape and (close_tick is not None or spin_control or diagonal or nose_depth != 1.):
            raise ValueError('The U fixture has its own cut geometry and control selector')
        self.u_shape = u_shape
        self.control_id = control_id if u_shape else EXIT
        self.cells = U_CELLS if u_shape else CELLS
        self.radius = 6.5 if u_shape else RADIUS
        spin = spin or u_shape
        if close_tick is not None and (not spin or not isinstance(close_tick, int) or
                                       not 1 <= close_tick < LAST):
            raise ValueError('Select a spin closure tick inside the recorded interval')
        self.oblique = close_tick is not None or u_shape
        self.close_tick = close_tick if close_tick is not None else CLOSE
        self.control_tick = max(KICK, self.close_tick+1)
        if spin_control and not spin:
            raise ValueError('The angular control requires spin')
        if spin and not is_dynamical_orientation_enabled():
            raise ValueError('Spin requires dynamical orientation to disable legacy STOP vertical damping')
        diagonal = diagonal or spin
        if nose_depth not in (1., .5):
            raise ValueError('Supported nose depths are 1.0 and 0.5 cells')
        if diagonal and nose_depth != 1.:
            raise ValueError('The diagonal demo has a fixed intercept')
        # The test-host bridge calls Ballpark::OnTick with an explicit Blue time.
        import _destiny_portal_probe
        self.clock = _destiny_portal_probe.tick
        self.park = park
        self.park.isMaster = True
        self.park.tickInterval = TICK_MS
        if spin:
            # Positive, in the native integrator's low-drag Taylor branch. Even
            # the lighter child loses under 1e-12 of its speed in four seconds.
            self.park.friction = 2.**-20
        self.clock(park, TICK_MS * 10_000)  # Prime native dt before AddBall caches drag.
        self.tick, self.closed, self.kick = 0, False, kick and not spin
        self.spin, self.spin_control = spin, spin_control or control_id is not None
        self.rotations = {}
        self.nose_depth = nose_depth
        self.diagonal = diagonal
        self.event = None
        self.mass = len(self.cells) * CELL_MASS
        if u_shape:
            self._start_u()
            return
        self.shapes = {str(PARENT): [dict(id=i, offset=v) for i, v in CELLS]}
        if diagonal:
            self.shapes[str(PARENT)] = [_prism(i, y, _unit_square(x, z)) for i, (x, y, z) in CELLS]
        elif self.nose_depth != 1.:
            for cell in self.shapes[str(PARENT)]:
                cell.update(size=(1., 1., 1.), volume=1., seam=False)
        vz = -1.6
        # CLOSE always defines the original reference trajectory, even if a
        # different close_tick samples it earlier or later. Never retarget it.
        rate = park.friction / self.mass
        displacement = vz * (-math.expm1(-rate * CLOSE*TICK_MS/1000.)) / rate
        target_z = .5*INV_SQRT2 if diagonal else 2. - nose_depth
        if spin:
            # Non-principal rotation. Select the Y component so the exit COM's
            # lateral step is 1/32 m, exactly representable even at x=50,000 km.
            reference = diagonal_cut((0., 0., target_z), A, B, RADIUS)
            lever_z = -reference['B']['sourceOffset'][2]
            omega = (.95, 1./(32.*lever_z*TICK_MS/1000.), .35)
            parent = FreeRotation(prism_inertia(self.shapes[str(PARENT)], CELL_MASS), omega)
            parent.advance(-CLOSE*TICK_MS/1000.)
            self.rotations[PARENT] = parent
            if self.oblique:
                self.shapes[str(PARENT)] = [prism_faces(c) for c in self.shapes[str(PARENT)]]
        self.parent = add_body(park, PARENT, self.mass, math.sqrt(6.),
                               (0., 0., target_z - displacement), (0., 0., vz))
        if not park.ConfigureFixedPortalPair(PARENT, *A, *B, RADIUS):
            raise RuntimeError('Native Destiny rejected the fixed pair')

    def _start_u(self):
        shape = [prism_faces(dict(id=i, offset=(x, y, z), polygonXZ=_unit_square(x, z),
                                  yMin=y-.5, yMax=y+.5, volume=1.))
                 for i, (x, y, z) in self.cells]
        self.shapes = {str(PARENT): shape}
        bound = max(math.hypot(*p) for c in shape for f in c['faces'] for p in f['vertices'])
        # Close with the arm ends at unequal depths. Compose pitch then yaw.
        pitch, yaw = math.radians(9.)/2., math.radians(-16.)/2.
        sx, cx, sy, cy = math.sin(pitch), math.cos(pitch), math.sin(yaw), math.cos(yaw)
        attitude = (sx*cy, cx*sy, -sx*sy, cx*cy)
        rotation = FreeRotation(polyhedron_inertia(shape, CELL_MASS), (.74, .37, -.48), attitude)
        elapsed = self.close_tick*TICK_MS/1000.
        rotation.advance(-elapsed)
        self.rotations[PARENT] = rotation
        vz = -2.65
        rate = self.park.friction/self.mass
        z = .66 + vz*math.expm1(-rate*elapsed)/rate
        self.parent = add_body(self.park, PARENT, self.mass, bound, (0., 0., z), (0., 0., vz))
        if not self.park.ConfigureFixedPortalPair(PARENT, *A, *B, self.radius):
            raise RuntimeError('Native Destiny rejected the U aperture')

    def parent_sample(self):
        body = read_body(self.parent, 'A', self.rotations.get(PARENT))
        # Later cuts can follow the native center handoff. Keep the uncut
        # geometry and its angular state in one continuous entrance frame.
        if self.oblique and math.dist(body['position'], B) < math.dist(body['position'], A):
            body.update(nativeSide='B', nativePosition=body['position'], nativeVelocity=body['velocity'])
            body['position'] = add(A, turn(sub(body['position'], B)))
            body['velocity'] = turn(body['velocity'])
        return body

    def close(self):
        if self.closed:
            return
        ident, a, b, radius = self.park.GetFixedPortalPair()
        if ident != PARENT:
            raise RuntimeError('Configured portal belongs to a different object')
        parent = self.parent_sample()
        plane = {}
        if self.u_shape:
            components, plane = cut_components(self.shapes[str(PARENT)], parent['position'],
                                               parent['rotation'], a, b, radius, CELL_MASS)
            if (len(components['A']), len(components['B'])) != (1, 2):
                raise ValueError('The U cut must leave one base and two disconnected arms')
            plan = {'A': components['A'][0], 'B': components['B'][0], 'B2': components['B'][1]}
        elif self.oblique:
            plan, plane = oblique_cut(self.shapes[str(PARENT)], parent['position'], parent['rotation'],
                                      a, b, radius, CELL_MASS)
        elif self.diagonal:
            if self.spin and math.dist(parent['rotation'], (0., 0., 0., 1.)) > TOL:
                raise ValueError('The rotating bar is not at the planned diagonal attitude')
            plan = diagonal_cut(parent['position'], a, b, radius)
        else:
            plan = axis_cut(parent['position'], a, b, radius, partial=self.nose_depth != 1.)
        if not {'A', 'B'}.issubset(plan):
            raise ValueError('This close requires occupied volume on both sides')
        # Keep a distinct native identity for each island, including islands
        # that share the same endpoint and spatial bubble.
        pieces = [(SOURCE, 'A', plan['A']), (EXIT, 'B', plan['B'])]
        if self.u_shape:
            pieces.append((SECOND_ARM, 'B', plan['B2']))
        # Allocate all fragments while the unchanged parent is recoverable. No other
        # simulation step or renderer runs during this synchronous operation.
        children = {}
        child_rotations = {}
        previous_friction = self.park.friction
        try:
            if self.oblique:
                # The native small-drag Taylor branch depends on mass. Keep
                # even a grazing sliver below its k < 1e-10*m*dt threshold,
                # avoiding cancellation when evaluating 1 - exp(-k*dt/m).
                lightest = min(p['mass'] for p in plan.values())
                self.park.friction = min(previous_friction, 1e-11*lightest*TICK_MS/1000.)
            for child_id, side, data in pieces:
                vel = parent['velocity']
                if self.spin:
                    # Preserve the velocity field at the cut. Both r and omega
                    # must be in the same entrance frame before mapping B.
                    omega = parent['angularVelocity']
                    vel = add(vel, cross(omega, data['sourceOffset']))
                    inertia = polyhedron_inertia if self.oblique else prism_inertia
                    child_rotations[child_id] = FreeRotation(
                        inertia(data['shape'], CELL_MASS), turn(omega) if side == 'B' else omega)
                if side == 'B':
                    vel = turn(vel)
                children[child_id] = add_body(self.park, child_id, data['mass'], data['radius'],
                                              data['position'], vel)
        except Exception:
            self.park.friction = previous_friction
            for child in children.values():
                self.park.RemoveBall(child.id)
            raise
        self.park.ClearFixedPortalPair()
        self.park.RemoveBall(PARENT)
        self.children = children
        self.sides = {i: side for i, side, _ in pieces}
        self.rotations.update(child_rotations)
        self.shapes.update({str(i): part['shape'] for i, _, part in pieces})
        self.event = dict(tick=self.tick, parent=parent, sourceId=SOURCE, exitId=EXIT, **plane)
        if self.diagonal or self.nose_depth != 1.:
            side_ids = [{c['id'] for _, side, part in pieces if side == s for c in part['shape']}
                        for s in ('A', 'B')]
            self.event.update(volumeBySide={s: sum(p['volume'] for _, side, p in pieces if side == s)
                                            for s in ('A', 'B')},
                              cutCellIds=sorted(side_ids[0] & side_ids[1]))
        if self.u_shape:
            self.event.update(exitIds=[EXIT, SECOND_ARM],
                              volumeById={str(i): p['volume'] for i, _, p in pieces})
        self.closed = True

    def advance(self):
        self.tick += 1
        self.clock(self.park, (1 + self.tick) * TICK_MS * 10_000)
        if self.spin:
            for ident in (self.children if self.closed else (PARENT,)):
                self.rotations[ident].advance(TICK_MS/1000.)
        if self.tick == self.close_tick:
            self.close()
        if self.spin_control and self.tick == self.control_tick:
            self.rotations[self.control_id].change_omega(CONTROL_DELTA)
        if self.kick and self.tick == KICK:
            child = self.children[EXIT]
            self.park.SetBallVelocity(child.id, child.vx + 2., child.vy, child.vz)

    def sample(self):
        balls = ([read_body(ball, self.sides[i], self.rotations.get(i))
                  for i, ball in self.children.items()] if self.closed else [self.parent_sample()])
        return dict(tick=self.tick, t=self.tick*TICK_MS/1000., closed=self.closed, balls=balls)


def simulate(kick=True, nose_depth=1., diagonal=False, spin=False, spin_control=False, close_tick=None,
             u_shape=False, control_id=None):
    park = destiny.Ballpark()
    spin = spin or u_shape
    previous_settings = None
    try:
        if spin and not is_dynamical_orientation_enabled():
            # EvolveStop applies an additional Y-only velocity decay in legacy
            # steering mode. This fixture needs an unforced three-axis coast.
            previous_settings = destiny.settings.Get()
            config = destiny.settings.Get()
            config.useDynamicalOrientation = True
            destiny.settings.Apply(config)
        run = BarTransfer(park, kick=kick, nose_depth=nose_depth, diagonal=diagonal,
                          spin=spin, spin_control=spin_control, close_tick=close_tick,
                          u_shape=u_shape, control_id=control_id)
        frames = [run.sample()]
        for _ in range(LAST):
            run.advance()
            frames.append(run.sample())
        result = dict(schema='destiny.portal-voxel-bar.v1', A=A, B=B, radius=run.radius,
                      cellSize=1., cellMass=CELL_MASS, fps=1000//TICK_MS, closeTick=run.close_tick,
                      kickTick=KICK, kickEnabled=run.kick, parentId=PARENT, sourceId=SOURCE,
                      exitId=EXIT, cells=[dict(id=i, center=v) for i, v in run.cells],
                      shapes=run.shapes, closeEvent=run.event, frames=frames)
        if spin:
            result.update(schema='destiny.portal-voxel-bar.v5' if run.oblique else 'destiny.portal-voxel-bar.v4',
                          yawDegrees=45., spinControl=run.spin_control, controlTick=run.control_tick, friction=park.friction,
                          controlDeltaOmega=CONTROL_DELTA if run.spin_control else (0., 0., 0.),
                          inertiaById={str(i): r.inertia for i, r in run.rotations.items()})
            if u_shape:
                result.update(schema='destiny.portal-voxel-bar.v6', yawDegrees=0.,
                              exitIds=[EXIT, SECOND_ARM], controlId=control_id)
        elif diagonal:
            result.update(schema='destiny.portal-voxel-bar.v3', yawDegrees=45.)
        elif nose_depth != 1.:
            result.update(schema='destiny.portal-voxel-bar.v2', noseDepth=nose_depth)
        return result
    finally:
        try:
            park.ClearAll()
        finally:
            if previous_settings is not None:
                destiny.settings.Apply(previous_settings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--no-kick', action='store_true', help='omit the later exit-only input')
    geometry = parser.add_mutually_exclusive_group()
    geometry.add_argument('--nose-depth', type=float, choices=(.5, 1.), default=1.,
                          help='distance from the nose to the closing plane, in cells (default 1)')
    geometry.add_argument('--diagonal', action='store_true', help='yaw 45 degrees around the Y axis')
    geometry.add_argument('--spin', action='store_true', help='tumble freely through the diagonal cut')
    geometry.add_argument('--u-shape', action='store_true', help='separate the arms of a tumbling U')
    parser.add_argument('--control-id', type=int, choices=(SOURCE, EXIT, SECOND_ARM),
                        help='change only this U fragment’s angular velocity at tick 60')
    parser.add_argument('--close-tick', type=int,
                        help='clip the existing spin at any 40 ms tick with material on both sides')
    parser.add_argument('--spin-control', action='store_true',
                        help='change only the exit angular velocity at tick 60 or the first tick after a later cut')
    args = parser.parse_args()
    if (args.spin_control or args.close_tick is not None) and not args.spin:
        parser.error('--spin-control and --close-tick require --spin')
    if args.control_id is not None and not args.u_shape:
        parser.error('--control-id requires --u-shape')
    data = simulate(kick=not args.no_kick, nose_depth=args.nose_depth, diagonal=args.diagonal,
                    spin=args.spin, spin_control=args.spin_control, close_tick=args.close_tick,
                    u_shape=args.u_shape, control_id=args.control_id)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, allow_nan=False, separators=(',', ':')) + '\n',
                           encoding='utf-8')
    print('Saved %d native ballpark samples to %s' % (len(data['frames']), args.output))


if __name__ == '__main__':
    main()
