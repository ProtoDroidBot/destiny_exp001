"""Exercise one linked crossing using real timer callbacks in the Frontier host."""
from pathlib import Path
import math
import sys
import time


def check(blue, destiny, report, probe, Park):
    """Park must be a decorated Frontier Ballpark with the portal adapter installed."""
    samples = []

    class ObservedPark(Park):
        def DoPostTick(self, stamp):
            ship = self.balls[23]
            before = (ship.x, ship.y, ship.z, ship.vx, ship.vy, ship.vz)
            result = Park.DoPostTick(self, stamp)
            after = (ship.x, ship.y, ship.z, ship.vx, ship.vy, ship.vz)
            if before != after:
                sample = self.GetFixedPortalTraversal(23, self.time)
                samples.append((stamp, self.currentTime, before, after, sample))
            return result

    park = ObservedPark()
    try:
        probe.add_ship(park)
        park.SetTickInterval(50)
        # Commit the requested interval before the timer starts. Stock Destiny
        # advances once at startup before dispatching regular pre/post events.
        park.Evolve()
        probe.require(park.ConfigureFixedPortalPair(23, 0., 0., 0., 100., 0., 60., 10.),
                      "Timer test could not configure the pair")
        park.Start()
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and (not samples or park.currentTime <= samples[0][0]):
            blue.pyos.synchro.SleepWallclock(15)
        park.Pause()
        probe.require(len(samples) == 1, f"Expected one timer crossing, got {samples}")
        stamp, tick, before, after, sample = samples[0]
        expected = (100. - before[0], before[1], 60. - before[2], -before[3], before[4], -before[5])
        probe.require(stamp == tick and tick < park.currentTime, "Crossing did not advance to the next tick")
        probe.require(before[2] < 0 and math.dist(expected, after) < 1.e-6, "Bad timer crossing pose")
        probe.require(sample and sample[:2] == ("A", "B"), "Missing same-tick traversal")
        probe.require(park.GetFixedPortalTraversal(23, park.time) is None, "Stale traversal on the next tick")
        report["timerCrossing"] = {"stamp": tick, "intervalMs": park.tickInterval, "sourceEnd": before,
                                   "mappedEnd": after, "crossings": len(samples)}
    finally:
        park.Pause()
        park.ClearFixedPortalPair()
        park.ClearAll()
        park.Release()


def run(blue, destiny, report, probe):
    """Run standalone with local Release artifacts and the patcher's adapter source."""
    import runpy
    release = Path(__file__).resolve().parents[2] / "build/frontier3767371/Release"
    sys.path.insert(0, str(release))
    import frontier_portal
    probe.require(probe.module_path("_frontier_portal.pyd") == release / "_frontier_portal.pyd",
                  "Unexpected sidecar")
    adapter = runpy.run_path(str(probe.SERVER / "tools/frontier-client/portal_3767371_adapter.py"))

    class Park(destiny.Ballpark):
        def DoPreTick(self, stamp):
            pass

        def DoPostTick(self, stamp):
            pass

        def Release(self):
            pass

        def SetState(self, bag):
            raise AssertionError("Unexpected replacement")

        def RemoveBall(self, ident):
            raise AssertionError("Unexpected removal")

        def RemoveBalls(self, ids):
            raise AssertionError("Unexpected removal")

    adapter["install_park"](Park)
    check(blue, destiny, report, probe, Park)
