"""Run under probe.py --hook. Only this scratch host prefers unstaged artifacts."""
from pathlib import Path
import sys
import math

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parents[1] / "build/frontier3767371/Release"


def validate(blue, destiny, report, probe, module):
    require = probe.require
    pair = (0., 0., 0., 100., 0., 60., 10.)
    results = report["crossings"] = {}

    def case(name, expected, xyz=(1., .5, 8.), reverse=False, goto=False, other=None,
             free=False, disabled=False, wrong_stamp=False, manual=False):
        park, control = destiny.Ballpark(), destiny.Ballpark()
        try:
            for p in (park, control):
                probe.add_ship(p, x=xyz[0], y=xyz[1], z=xyz[2], vx=2.)
                p.SetBallRotation(23, .6, 0., 0., .8)
                p.SetBallAngularVelocity(23, .12, -.08, .17)
                if goto:
                    p.GotoDirection(23, 0., 0., -1.)
                if manual:
                    p.SetHeading(23, (.5, 0., -.5))
                    p.SetStrafingThrust(23, (.25, -.125, .0625))
                    p.SetRollRate(23, .5)
                    p.SetBrakeFraction(23, .7)
                if other is not None:
                    probe.add_ship(p, 24, *other, vz=0.)
                    if not free:
                        p.SetBallFree(24, False)
            b = park.balls[23]
            require(module.configure(park, 23, *pair), "Cannot configure pair")
            require(not module.configure(park, 23, *pair[:-1], 0.), "Invalid radius accepted")
            require(not module.configure(park, 23, 0, 0, 0, 1, 0, 0, 2.), "Overlap accepted")
            require(module.get_pair(park) == (23, pair[:3], pair[3:6], pair[-1]), "Pair was lost")
            if disabled:
                module.clear(park)
            start = park.time
            module.before_tick(park, park.currentTime)
            park.Evolve()
            control.Evolve()
            hit = module.after_tick(park, park.currentTime + int(wrong_stamp))
            ref = control.balls[23]
            results[name] = dict(hit=hit, sourceEnd=[ref.x,ref.y,ref.z], position=[b.x,b.y,b.z],
                                 fromTime=start, toTime=park.time, mode=b.mode)
            require(hit == expected, f"{name} unexpected result {results[name]}")
            require(not module.after_tick(park, park.currentTime), "Double application")
            if expected:
                target = (100.-ref.x, ref.y, 60.-ref.z, -ref.vx, ref.vy, -ref.vz,
                          -ref.wx, ref.wy, -ref.wz)
                actual = (b.x,b.y,b.z,b.vx,b.vy,b.vz,b.wx,b.wy,b.wz)
                require(math.dist(target,actual)<1.e-6, f"{name} motion {actual} != {target}")
                basis = (ref.rz,ref.rw,-ref.rx,-ref.ry)
                dot = sum(a*b for a,b in zip(basis,(b.rx,b.ry,b.rz,b.rw)))
                require(abs(abs(dot)-1.)<1.e-6, f"Wrong quaternion {basis} {(b.rx,b.ry,b.rz,b.rw)}")
                entry = "B" if reverse else "A"
                for time, side in ((start, entry), (park.time, "A" if reverse else "B")):
                    sample = module.get_traversal(park,23,time)
                    require(sample and sample[:2] == (entry,side), f"Bad traversal sample {sample}")
                require(module.get_traversal(park,23,park.time+1) is None, "Stale traversal")
                module.clear(park)
                require(module.get_traversal(park,23,start) is None, "Stale pair after clear")
            else:
                require(probe.state(blue,park)==probe.state(blue,control), f"{name} changed stock state")
                if manual:
                    require(b.mode == destiny.DSTBALL_MANUAL and b.z < 0. and b.rollRate == .5
                            and b.brakeFraction == .7 and b.strafingThrustX == .25,
                            "Expected unmodified Frontier manual flight across the plane")
        finally:
            module.release(park)
            park.ClearAll()
            control.ClearAll()

    case("forward",True)
    case("reverse",True, (101.,.5,68.),reverse=True)
    case("goto",True,goto=True)
    case("inset",False,(8.,.5,8.))
    case("startOnPlane",False,(0.,0.,0.))
    case("entryOccupied",False,other=(1.,.5,1.))
    case("exitOccupied",False,other=(98.,.5,60.))
    case("exitSweep",False,other=(98.,.5,66.))
    case("emptyGap",True,other=(50.,0.,30.))
    case("secondFree",False,other=(50.,0.,30.),free=True)
    case("manualFlight",False,manual=True)
    case("disabled",False,disabled=True)
    case("staleTick",False,wrong_stamp=True)


def check_sphere_motion(park, actions, probe, report):
    """Apply decoded EveJS actions through the installed Park on stock Destiny."""
    require = probe.require
    require([name for name, _ in actions] == [
        "SetSphericalPortalPair", "ApplyFixedPortalCrossing", "RemoveFixedPortalPair"],
        f"Unexpected server actions: {actions}")
    require(all(name in park.localActions for name, _ in actions), "Missing sphere dispatcher registration")
    (_, pair), (_, hit), (_, clear) = actions
    try:
        # Stock motion has reached the unported end of the one-second tick.
        probe.add_ship(park, x=1., y=2., z=3., vx=-4., vy=-8., vz=-6.)
        park.ego = 23
        park.SetBallRotation(23, 0., 0., 0., 1.)
        park.SetBallAngularVelocity(23, .09, -.18, .27)
        ship = park.balls[23]
        require(park.SetSphericalPortalPair(*pair), "Rejected server sphere")
        require(park.GetFixedPortalPair() is None and park.GetSphericalPortalPair() ==
                (23, (0., 0., 0.), (100., 200., 300.), 9.), "Sphere geometry became a disk")
        require(not park.ApplyFixedPortalCrossing(*hit[:7]), "Applied disk fallback to missing sphere pose")
        require((ship.x, ship.y, ship.z) == (1., 2., 3.), "Incomplete sphere action moved the ship")
        require(park.ApplyFixedPortalCrossing(*hit), f"Rejected server motion: {hit}")
        require(not park.ApplyFixedPortalCrossing(*hit), "Reapplied a duplicate crossing")
        # Contact at t=1/2, p=(3,6,6), n=(1,2,2)/3. The exit point is
        # (97,206,306). Continue half a tick with Qv, Q=M(I-2nn^T).
        position = (ship.x, ship.y, ship.z)
        velocity = (ship.vx, ship.vy, ship.vz)
        rotation = (ship.rx, ship.ry, ship.rz, ship.rw)
        spin = (ship.wx, ship.wy, ship.wz)
        require(hit[3] == 0 and math.isclose(hit[4], .5), f"Unexpected entry: {hit}")
        require(math.dist(position, (859/9, 1882/9, 2791/9)) < 1.e-6, f"Wrong sphere exit: {position}")
        require(math.dist(velocity, (-28/9, 56/9, 74/9)) < 1.e-6, f"Wrong sphere velocity: {velocity}")
        require(min(math.dist(rotation, (0., 2*s/3, -2*s/3, s/3)) for s in (-1, 1)) < 1.e-6,
                f"Wrong sphere rotation: {rotation}")
        require(math.dist(spin, (-.03, -.3, .15)) < 1.e-6, f"Wrong sphere angular velocity: {spin}")
        require(park.GetFixedPortalTraversal(23, park.time) is None and
                park.GetSphericalPortalTraversal(23, park.time)[:2] == ("A", "B"), "Wrong traversal shape")
        require(park.RemoveFixedPortalPair(*clear) and park.GetSphericalPortalPair() is None,
                "Server failed to clear sphere")
        report["sphereMotion"] = dict(fraction=hit[4], position=position, velocity=velocity,
                                      rotation=rotation, spin=spin)
    finally:
        park.Release()
        park.ClearAll()


def check_sphere_render(tri, driver, park, view, marker, read, report, require):
    """Exercise the installed Park action and all six live views in the native host."""
    origin = (0., 0., 0.)
    exit_center = (100., 100., 100.)
    require(not driver.ConfigureSphericalPortalPair(*origin, 0., 0., 8., 4.),
            "Touching spheres accepted")
    require(not driver.ConfigureSphericalPortalPair(*origin, 3., 0., 4., 4.),
            "Intersecting spheres accepted")
    require(not driver.ConfigureSphericalPortalPair(*origin, *exit_center, 0.),
            "Zero-radius sphere accepted")

    # All six direct views miss B. At normal incidence M = diag(-1,1,1)
    # maps the near surface normal at A to an outward sightline at B.
    def aim(n):
        x, y, z = n
        view.SetLookAtPosition((10.*x, 10.*y, 10.*z), origin,
                               (0., 0., 1.) if y else (0., 1., 0.))
        marker.translation = (100. - 12.*x, 100. + 12.*y, 100. + 12.*z)

    def measure(label):
        data = read("sphere-" + label)
        # Restrict to the central field to exclude highlights along the rim.
        hits = []
        for y in range(80, 176):
            for x in range(144, 240):
                i = 4 * (y*384 + x)
                if min(data[i:i+3]) > 140:
                    hits.append((x + .5, y + .5))
        center = [sum(p[k] for p in hits)/len(hits) for k in (0, 1)] if hits else None
        result = {"pixels": len(hits), "centroid": center}
        metrics[label] = result
        return result

    metrics = report["sphereViews"] = {}
    marker.scaling, marker.boundingSphereRadius = (2., 2., 2.), 2.
    aim((0, 0, 1))
    off = read("sphere-off")
    require(park.SetSphericalPortalPair(23, 1, *origin, *exit_center, 4.),
            "Installed sphere action rejected")
    for label, normal in (("px", (1, 0, 0)), ("nx", (-1, 0, 0)), ("py", (0, 1, 0)),
                          ("ny", (0, -1, 0)), ("nz", (0, 0, -1)),
                          ("seam", (math.sqrt(.5), 0., math.sqrt(.5))),
                          ("corner", (1./math.sqrt(3.),)*3), ("pz", (0, 0, 1))):
        aim(normal)
        result = measure(label)
        require(8 <= result["pixels"] < 1024 and math.dist(result["centroid"], (192., 128.)) < 3.,
                f"Missing or displaced sphere marker {label}: {result}")

    # Keep the eye and portal still. A stale capture or a painted shell cannot
    # follow a moving destination marker through the X reflection.
    marker.translation = (104., 100., 112.)
    moved = measure("moved")
    require(moved["pixels"] >= 8 and moved["centroid"][0] < 186.
            and abs(moved["centroid"][1] - 128.) < 3., f"Stale sphere view: {moved}")
    aim((0, 0, 1))

    # Just outside the physical surface, inside the inflated proxy mesh and
    # closer than the camera near plane, the exit must remain visible.
    view.SetLookAtPosition((0., 0., 4.01), origin, (0., 1., 0.))
    close = measure("near")
    require(close["pixels"] > metrics["pz"]["pixels"] and
            math.dist(close["centroid"], (192., 128.)) < 3., f"Near-plane hole: {close}")
    aim((0, 0, 1))

    # The same local cube should be behind the near surface (z=4) at z=2
    # and cover the center at z=7. This distinguishes sphere and disk depth.
    blocker = tri.EveRootTransform()
    blocker.mesh = tri.Tr2Mesh()
    blocker.mesh.geometryResPath = marker.mesh.geometryResPath
    area = tri.Tr2MeshArea()
    area.effect = tri.Tr2Effect()
    area.effect.effectFilePath = "res:/Graphics/Effect/Managed/Space/Visualizer/GreenScreen.fx"
    area.index, area.count = 0, 1
    blocker.mesh.opaqueAreas.append(area)
    blocker.scaling, blocker.boundingSphereRadius = (.6, .6, .6), 1.
    blocker.translation = (0., 0., 2.)
    driver.scene.objects.append(blocker)
    try:
        behind = read("sphere-behind")
        blocker.translation = (0., 0., 7.)
        front = read("sphere-front")
        center = [4*(384*y + x) for y in range(126, 130) for x in range(190, 194)]
        require(all(min(behind[i:i+3]) > 140 for i in center), "Sphere wrote flat or missing depth")
        require(all(front[i+1] > 100 and max(front[i], front[i+2]) < 20 for i in center),
                "Sphere overwrote a local foreground object")
    finally:
        driver.scene.objects.remove(blocker)
    # A revised radius must reach the same active driver without recreating
    # the scene. With a fixed eye, the smaller sphere minifies the marker.
    require(park.SetSphericalPortalPair(23, 2, *origin, *exit_center, 3.), "Cannot shrink sphere")
    small = measure("small")
    require(park.SetSphericalPortalPair(23, 3, *origin, *exit_center, 6.), "Cannot enlarge sphere")
    large = measure("large")
    require(0 < small["pixels"] < metrics["pz"]["pixels"] < large["pixels"],
            f"Sphere radius did not change the live image as expected: {metrics}")
    require(park.RemoveFixedPortalPair(23, 4), "Cannot clear server sphere")
    require(read("sphere-cleared") == off, "Clearing sphere left stale pixels")


    # Also exercise the actual Frontier sky. Each capture uses the same
    # stationary camera. The shell should change only its projected interior.
    import blue
    scene = driver.scene
    scene.objects.remove(marker)
    scene.backgroundRenderingEnabled = True
    scene.backgroundEffect = blue.resMan.LoadObject("res:/dx9/scene/starfield/starfieldnebula.black")
    scene.starfield = blue.resMan.LoadObject("res:/dx9/scene/starfield/spritestars.black")
    scene.starfield.minFlashRate = scene.starfield.maxFlashRate = 0.
    sky = read("sphere-sky-off")
    require(park.SetSphericalPortalPair(23, 5, *origin, *exit_center, 4.), "Cannot show linked sky")
    linked = read("sphere-sky")
    projected = 128 / math.tan(math.radians(30)) * 4 / math.sqrt(10**2 - 4**2)
    inside = outside = 0
    for y in range(256):
        for x in range(384):
            i = 4*(384*y + x)
            if max(abs(sky[i+c] - linked[i+c]) for c in range(3)) <= 4:
                continue
            d = math.hypot(x + .5 - 192, y + .5 - 128)
            inside += d < projected - 5
            outside += d > projected + 2
    report["sphereSky"] = dict(changedInterior=inside, changedExterior=outside)
    require(inside > 5000 and outside == 0, f"Incorrect linked sky coverage: {inside}, {outside}")
    require(park.RemoveFixedPortalPair(23, 6), "Cannot remove linked sky")
    require(read("sphere-sky-cleared") == sky, "Clearing linked sky left a stale capture")


def run(blue, destiny, report, probe):
    sys.path.insert(0,str(RELEASE))
    import frontier_portal as module
    probe.require(probe.module_path("_frontier_portal.pyd") == RELEASE / "_frontier_portal.pyd", "Wrong binary")
    validate(blue,destiny,report,probe,module)
