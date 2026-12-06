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


def run(blue, destiny, report, probe):
    sys.path.insert(0,str(RELEASE))
    import frontier_portal as module
    probe.require(probe.module_path("_frontier_portal.pyd") == RELEASE / "_frontier_portal.pyd", "Wrong binary")
    validate(blue,destiny,report,probe,module)
