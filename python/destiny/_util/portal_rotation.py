"""Rigid rotation for the portal demo's solid polygonal prisms, in SI units."""

import math


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y*w-z*v, z*u-x*w, x*v-y*u)


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def matvec(matrix, vector):
    return tuple(_dot(row, vector) for row in matrix)


def _inverse(matrix):
    a, b, c = matrix
    columns = cross(b, c), cross(c, a), cross(a, b)
    det = _dot(a, columns[0])
    if det <= 0.:
        raise ValueError('Expected a nonsingular positive inertia tensor')
    return tuple(tuple(x/det for x in row) for row in zip(*columns))


def prism_inertia(shape, density):
    """Integrate density * (|r|² Id - r rᵀ) over each prism about the body COM.

    Each oriented polygon edge bounds a signed triangle with XZ origin. Its
    moments separate from the Y integral, including the products of inertia.
    """
    xx = yy = zz = xy = xz = yz = 0.
    for cell in shape:
        points = cell['polygonXZ']
        low, high = cell['yMin'], cell['yMax']
        h, first_y, second_y = high-low, (high**2-low**2)/2., (high**3-low**3)/3.
        for (x, z), (u, w) in zip(points, points[1:] + points[:1]):
            twice_area = x*w-z*u
            xx += h*twice_area*(x*x+x*u+u*u)/12.
            zz += h*twice_area*(z*z+z*w+w*w)/12.
            xz += h*twice_area*(2*x*z+x*w+u*z+2*u*w)/24.
            yy += second_y*twice_area/2.
            xy += first_y*twice_area*(x+u)/6.
            yz += first_y*twice_area*(z+w)/6.
    tensor = ((yy+zz, -xy, -xz), (-xy, xx+zz, -yz), (-xz, -yz, xx+yy))
    return tuple(tuple(density*x for x in row) for row in tensor)


def _unit(q):
    norm = math.hypot(*q)
    return tuple(v/norm for v in q)


def conjugate(q):
    return (-q[0], -q[1], -q[2], q[3])


def rotate(q, v):
    """Active unit quaternion, XYZW, rotating reference coordinates to world."""
    u = q[:3]
    t = cross(u, v)
    return tuple(x+2.*(q[3]*y+z) for x, y, z in zip(v, t, cross(u, t)))


def _step(q, rate, dt):
    return tuple(x+dt*y for x, y in zip(q, rate))


class FreeRotation:
    """A single torque-free body. L stays fixed in world space between inputs."""

    def __init__(self, inertia, omega, orientation=None):
        self.inertia = inertia
        self.inverse = _inverse(inertia)
        self.q = (0., 0., 0., 1.)
        self.momentum = matvec(inertia, omega)
        if orientation is not None:
            self.q = _unit(orientation)
            self.momentum = rotate(self.q, matvec(inertia, rotate(conjugate(self.q), omega)))

    def omega(self, q=None):
        q = self.q if q is None else q
        local_l = rotate(conjugate(q), self.momentum)
        return rotate(q, matvec(self.inverse, local_l))

    def change_omega(self, delta):
        """Apply the deliberate single-body input in the separate control run."""
        change = rotate(self.q, matvec(self.inertia, rotate(conjugate(self.q), delta)))
        self.momentum = tuple(x+y for x, y in zip(self.momentum, change))

    def _derivative(self, q):
        # q' = 1/2 (omega_world, 0) q
        q = _unit(q)
        omega = self.omega(q)
        xyz = tuple(.5*(q[3]*x + y) for x, y in zip(omega, cross(omega, q[:3])))
        return (*xyz, -.5*_dot(omega, q[:3]))

    def advance(self, seconds):
        # RK4 with a maximum 5 ms internal step. A negative interval plans the
        # starting pose that evolves to the prescribed orientation at closure.
        count = max(1, math.ceil(abs(seconds)/.005))
        dt = seconds/count
        for _ in range(count):
            q = self.q
            a = self._derivative(q)
            b = self._derivative(_step(q, a, dt/2.))
            c = self._derivative(_step(q, b, dt/2.))
            d = self._derivative(_step(q, c, dt))
            self.q = _unit(tuple(x + dt*(u+2*v+2*w+t)/6. for x, u, v, w, t in zip(q, a, b, c, d)))
