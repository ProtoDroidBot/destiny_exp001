"""Clip solid convex cells at a fixed portal and integrate full 3-D moments."""

import math

from .portal_rotation import conjugate, cross, rotate


def _sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def _mean(points):
    return tuple(math.fsum(p[k] for p in points)/len(points) for k in range(3))


def prism_faces(prism):
    """Convert a CCW XZ prism to six outward loops for a reference cube."""
    low, high = ([(x, y, z) for x, z in prism['polygonXZ']]
                 for y in (prism['yMin'], prism['yMax']))
    loops = [low, high[::-1]]
    for i in range(len(low)):
        j = (i+1) % len(low)
        loops.append([low[i], high[i], high[j], low[j]])
    return dict(id=prism['id'], offset=prism['offset'], volume=prism['volume'], seam=False,
                faces=[dict(vertices=v, seam=False) for v in loops])


def _intersection(p, q):
    # Visit a shared edge in the same direction from both neighboring faces.
    if p[2] > q[2]:
        p, q = q, p
    t = -p[2]/(q[2]-p[2])
    return (p[0]+t*(q[0]-p[0]), p[1]+t*(q[1]-p[1]), 0.)


def _clip(loops, sign, radius):
    """Keep sign*z >= 0. A zero-volume touch does not create a child."""
    if not any(sign*p[2] > 0 for loop in loops for p in loop):
        return []
    faces, section = [], set()
    for loop in loops:
        polygon = []
        for p, q in zip(loop, loop[1:]+loop[:1]):
            if sign*p[2] >= 0:
                polygon.append(p)
            if p[2]*q[2] < 0:
                polygon.append(_intersection(p, q))
        section.update(p for p in polygon if p[2] == 0.)
        # Replace a wholly coplanar face by the cap below, exactly once.
        if len(polygon) >= 3 and any(p[2] != 0. for p in polygon):
            faces.append(dict(vertices=polygon, seam=False))
    if len(section) >= 3:
        if any(math.hypot(x, y) >= radius for x, y, _ in section):
            raise ValueError('The oblique section touches or exceeds the circular rim')
        x, y, _ = _mean(section)
        # A's cap points toward -Z, B's points toward +Z before the half-turn.
        cap = sorted(section, key=lambda v: math.atan2(v[1]-y, v[0]-x), reverse=sign > 0)
        faces.append(dict(vertices=cap, seam=True))
    return faces


def _tetrahedra(faces):
    # Fan from an interior point to each boundary triangle. This avoids
    # cancellation when the part of a voxel at the rim is a small tetrahedron.
    origin = _mean([p for face in faces for p in face['vertices']])
    for face in faces:
        a, *rest = face['vertices']
        da = _sub(a, origin)
        for b, c in zip(rest, rest[1:]):
            normal = cross(_sub(b, origin), _sub(c, origin))
            volume = sum(x*y for x, y in zip(da, normal))/6.
            if volume < -1e-14:
                raise ValueError('Inward face in a clipped cell')
            if volume > 0:
                yield volume, (origin, a, b, c)


def polyhedron_inertia(shape, density):
    """Integrate I = density * (trace(M) Id - M) with M = integral of r r^T."""
    moments = [[0.]*3 for _ in range(3)]
    for cell in shape:
        for volume, points in _tetrahedra(cell['faces']):
            sums = tuple(map(sum, zip(*points)))
            for i in range(3):
                for j in range(i, 3):
                    # Uniform tetrahedron barycentric moments are 1/10 on
                    # the diagonal and 1/20 on each product of distinct axes.
                    value = sums[i]*sums[j] + sum(p[i]*p[j] for p in points)
                    moments[i][j] += volume*value/20.
                    moments[j][i] = moments[i][j]
    trace = sum(moments[i][i] for i in range(3))
    return tuple(tuple(density*((trace if i == j else 0.) - moments[i][j]) for j in range(3))
                 for i in range(3))


def connected_components(cells):
    """Group clipped voxels by shared positive-area material faces.

    Neighbors of the original lattice have congruent face polygons after
    clipping. Match their vertices before recentering, independent of winding.
    Point and edge contacts do not form a structural connection.
    """
    links = [set() for _ in cells]
    owners = {}
    for i, cell in enumerate(cells):
        for face in cell['faces']:
            if face['seam']:
                continue
            # Only the adjacency key is quantized. All geometry stays double.
            key = frozenset(tuple(round(x, 10) for x in p) for p in face['vertices'])
            if len(key) < 3:
                continue
            a, b, *rest = key
            if not any(math.hypot(*cross(_sub(b, a), _sub(c, a))) > 0. for c in rest):
                continue
            if key in owners:
                j = owners[key]
                links[i].add(j)
                links[j].add(i)
            else:
                owners[key] = i
    unseen = set(range(len(cells)))
    components = []
    while unseen:
        pending, members = [min(unseen)], []
        while pending:
            index = pending.pop()
            if index in unseen:
                unseen.remove(index)
                members.append(cells[index])
                pending.extend(links[index] & unseen)
        components.append(sorted(members, key=lambda c: c['id']))
    return sorted(components, key=lambda group: group[0]['id'])


def cut_components(shape, center, q, a, b, radius, density, reference_yaw=False):
    """Classify the sampled, rotated cells once in a common entrance frame."""
    delta = _sub(center, a)
    nx, ny, nz = rotate(conjugate(q), (0., 0., 1.))
    # Undo the fixed reference yaw as well, for the plane in original grid axes.
    normal = ((nx-nz)/math.sqrt(2.), ny, (nx+nz)/math.sqrt(2.)) if reference_yaw else (nx, ny, nz)

    def place(v):
        x, y, z = (u+w for u, w in zip(rotate(q, v), delta))
        return (x, y, 0. if abs(z) < 1e-12 else z)

    groups = {'A': [], 'B': []}
    for cell in shape:
        loops = [[place(v) for v in face['vertices']] for face in cell['faces']]
        for side, sign in (('A', 1), ('B', -1)):
            faces = _clip(loops, sign, radius)
            if not faces:
                continue
            parts = [(v, _mean(points)) for v, points in _tetrahedra(faces)]
            volume = math.fsum(v for v, _ in parts)
            if volume <= 0.:
                raise ValueError('Degenerate cell after clipping')
            centroid = tuple(math.fsum(v*p[k] for v, p in parts)/volume for k in range(3))
            groups[side].append(dict(id=cell['id'], volume=volume, offset=centroid,
                                     seam=any(f['seam'] for f in faces), faces=faces))
    plan = {'A': [], 'B': []}
    for side, sign, endpoint in (('A', 1, a), ('B', -1, b)):
        for cells in connected_components(groups[side]):
            plan[side].append(_component_body(cells, sign, endpoint, delta, density))
    return plan, dict(planeNormalLocal=normal, planeOffset=delta[2])


def _component_body(cells, sign, endpoint, delta, density):
    total = math.fsum(c['volume'] for c in cells)
    com = tuple(math.fsum(c['volume']*c['offset'][k] for c in cells)/total for k in range(3))

    def recenter(p):
        x, y, z = _sub(p, com)
        return (sign*x, y, sign*z)

    for cell in cells:
        cell['offset'] = recenter(cell['offset'])
        for face in cell['faces']:
            face['vertices'] = [recenter(v) for v in face['vertices']]
    radius_bound = max(math.hypot(*v) for c in cells for f in c['faces'] for v in f['vertices'])
    position = (endpoint[0]+sign*com[0], endpoint[1]+com[1], endpoint[2]+sign*com[2])
    return dict(position=position, sourceOffset=_sub(com, delta), shape=cells,
                volume=total, mass=total*density, radius=radius_bound)


def oblique_cut(shape, center, q, a, b, radius, density):
    """The original yawed solid bar has at most one component per side."""
    components, plane = cut_components(shape, center, q, a, b, radius, density, reference_yaw=True)
    if any(len(parts) > 1 for parts in components.values()):
        raise ValueError('Disconnected solid requires the multi-component fixture')
    return {side: parts[0] for side, parts in components.items() if parts}, plane
