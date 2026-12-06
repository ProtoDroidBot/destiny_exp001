"""Offline stock Frontier Destiny probe. Run with 64-bit Python 3.12 and -I -B."""
import argparse
import configparser
import ctypes
from ctypes import wintypes as w
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
SERVER = HERE.parents[2] / "3767371custom3_portals"
STAGE = SERVER / "_local/frontier-windows-stage/3767371"
DESTINY_SHA256 = "ec617b7499a4eefd271f84e862610092d3205e341adbd79dd8c79163f78fe619"
SHIP = 9988400000001
STATION = 64000001


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


def module_path(name):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.argtypes = [w.LPCWSTR]
    kernel.GetModuleHandleW.restype = w.HMODULE
    kernel.GetModuleFileNameW.argtypes = [w.HMODULE, w.LPWSTR, w.DWORD]
    kernel.GetModuleFileNameW.restype = w.DWORD
    handle = kernel.GetModuleHandleW(name)
    require(handle, f"{name} is not loaded")
    buf = ctypes.create_unicode_buffer(32768)
    require(0 < kernel.GetModuleFileNameW(handle, buf, len(buf)) < len(buf), name)
    return Path(buf.value).resolve()


def configure(destiny):
    # The interpreter host defaults both fields to False. Frontier configures
    # these before Michelle consumes the first SetState packet.
    config = destiny.settings.Get()
    config.useDynamicalOrientation = True
    config.useIndividualWarpFactors = True
    destiny.settings.Apply(config)


def read(blue, park, data, mode=0):
    stream = blue.MemStream()
    stream.Write(data)
    park.ReadFullStateFromStream(stream, mode)


def state(blue, park):
    stream = blue.MemStream()
    park.WriteFullStateToStream(stream)
    return stream.Read()


def add_ship(park, ident=23, x=1., y=.5, z=8., vx=0., vy=0., vz=-24.):
    return park.AddBall(ident, 50000., 2., 150., True, False, True, True, False,
                        x, y, z, vx, vy, vz, 20., 0., 1., .9)


def movement_trace(blue, destiny, park):
    """Retain the native command state, angular motion and serialized bytes per tick."""
    ball = park.balls[SHIP]
    commands = [
        ("GotoDirection", (0., 0., -1.)),
        ("SetHeading", ((.5, 0., -.5),)),
        ("SetStrafingThrust", ((.25, -.125, .0625),)),
        ("SetRollRate", (.5,)),
        ("SetBrakeFraction", (.7,)),
        ("SetBrakeFraction", (0.,)),
        ("SetRollRate", (0.,)),
        ("SetStrafingThrust", ((0., 0., 0.),)),
        ("SetHeading", ((0., 0., 0.),)),
    ]
    trace = []
    for name, args in commands:
        stamp, t = park.currentTime, park.time
        getattr(park, name)(SHIP, *args)
        park.Evolve()
        require(park.currentTime == stamp + 1 and park.time == t + park.tickInterval * 10000,
                f"Incorrect native time step on {name}")
        if name == "SetHeading" and args[0][0]:
            require(math.isclose(ball.headingX, math.sqrt(.5)) and ball.mode == destiny.DSTBALL_MANUAL,
                    "Missing normalized manual heading")
        if name == "SetStrafingThrust":
            require((ball.strafingThrustX, ball.strafingThrustY, ball.strafingThrustZ) == args[0],
                    "Strafing input mismatch")
        if name == "SetBrakeFraction":
            require(ball.brakeFraction == args[0] and ball.appliedBrakeFraction == args[0], "Brake mismatch")
        if name == "SetRollRate":
            require(ball.rollRate == args[0], "Roll rate mismatch")
        trace.append({
            "command": name, "stamp": park.currentTime, "time": park.time, "mode": ball.mode,
            "position": [ball.x, ball.y, ball.z], "velocity": [ball.vx, ball.vy, ball.vz],
            "rotation": list(ball.GetRotationAt(park.time)), "angularVelocity": [ball.wx, ball.wy, ball.wz],
            "appliedStrafe": [ball.appliedStrafingThrustX, ball.appliedStrafingThrustY, ball.appliedStrafingThrustZ],
            "brake": ball.appliedBrakeFraction, "bank": ball.appliedBankFraction, "roll": ball.rollRate,
            "sha256": hashlib.sha256(state(blue, park)).hexdigest(),
        })
    return trace


def check_callbacks(blue, destiny):
    events = []

    class ClockPark(destiny.Ballpark):
        def DoPreTick(self, stamp):
            events.append(("pre", stamp, self.currentTime, self.time))

        def DoPostTick(self, stamp):
            events.append(("post", stamp, self.currentTime, self.time))

    park = ClockPark()
    try:
        add_ship(park)
        park.SetTickInterval(50)
        park.Evolve()
        require(not events, "Explicit Evolve unexpectedly emitted timer callbacks")
        park.Start()
        deadline = time.monotonic() + 4
        while len(events) < 4 and time.monotonic() < deadline:
            blue.pyos.synchro.SleepWallclock(25)
        require(len(events) >= 4, "Missing Blue timer callbacks")
        for pre, post in zip(events[::2], events[1::2]):
            require(pre[0] == "pre" and post[0] == "post" and pre[1] == pre[2] == post[1] - 1
                    and post[1] == post[2] and post[3] == pre[3] + 500000, "Unexpected callback timeline")
        return {"preStamp": events[0][1], "postStamp": events[1][1], "intervalMs": park.tickInterval}
    finally:
        park.Pause()
        park.ClearAll()


def exercise(blue, destiny, report):
    park = destiny.Ballpark()
    try:
        for name, mode in (("set", 0), ("add", 2)):
            park.ClearAll()
            sample = Path(name + ".bin").read_bytes()
            require(len(sample) == 476 and sample[0] == (name == "add"), "Bad packet")
            read(blue, park, sample, mode)
            require(sorted(park.balls) == [STATION, SHIP], "Bad IDs")
            require(park.currentTime == 1794491688 and park.time == 134389651277720000
                    and park.tickInterval == 1000 and park.autoBankEnabled, "Misread native state preamble")
            require(park.balls[SHIP].brakeForce == 2.5 and park.balls[SHIP].vz == -24., "Bad ship data")
            require(state(blue, park) == bytes([0]) + sample[1:], "Native roundtrip failed")
            report[name] = {"length": len(sample), "sha256": hashlib.sha256(sample).hexdigest()}
        require(park.CheckObstruction((450., 1., 1.), (550., 1., 1.)) == STATION, "Missed solid")
        park.Evolve()
        report["stopZ"] = park.balls[SHIP].z
        require(math.isclose(report["stopZ"], -7.170893411885384), "Changed STOP integration")
        saved = state(blue, park)
        trace = movement_trace(blue, destiny, park)
        read(blue, park, saved, 1)
        require(state(blue, park) == saved, "Native restore altered the state stream")
        replay = movement_trace(blue, destiny, park)
        for before, after in zip(trace, replay, strict=True):
            # GetRotationAt may interpolate a single-precision quaternion.
            # Keep serialized bytes and all other observed fields exact.
            require(all(math.isclose(a, b, rel_tol=0., abs_tol=1e-7)
                        for a, b in zip(before["rotation"], after["rotation"], strict=True)),
                    "Restored rotation curve changed")
            require(all(before[k] == after[k] for k in before if k != "rotation"),
                    f"Native replay changed during {before['command']}")
        report["trace"] = trace
        report["replayedTicks"] = len(replay)
        report["callbacks"] = check_callbacks(blue, destiny)
    finally:
        park.ClearAll()


def worker(stage):
    ctypes.windll.kernel32.SetErrorMode(0x8003)
    bin64 = stage / "bin64"
    report = {"passed": False, "loaded": {}}
    with os.add_dll_directory(str(bin64)):
        try:
            import blue
            if blue.paths.IsFileSystemRegistered("Remote"):
                blue.paths.UnregisterFileSystem("Remote")
            import destiny
            for name in ("blue.pyd", "python312.dll", "CcpCore.dll", "_destiny.pyd"):
                actual = module_path(name)
                require(actual == (bin64 / name).resolve(), f"{name} loaded from {actual}")
                report["loaded"][name] = str(actual)
            report["sha256"] = hashlib.sha256((bin64 / "_destiny.pyd").read_bytes()).hexdigest()
            require(report["sha256"] == DESTINY_SHA256, "Expected the shipped 3767371 Destiny binary")

            def run():
                try:
                    configure(destiny)
                    exercise(blue, destiny, report)
                    if len(sys.argv) > 3:
                        import runpy
                        hook = Path(sys.argv[3])
                        sys.path.insert(0, str(hook.parent))
                        runpy.run_path(str(hook))["run"](blue, destiny, report, sys.modules[__name__])
                    report["passed"] = True
                except BaseException:
                    report["error"] = traceback.format_exc()
            task = blue.pyos.CreateTasklet(run, (), {})
            end = time.monotonic() + 30
            while task.alive:
                require(time.monotonic() < end, "Task timeout")
                blue.os.Pump()
        except BaseException:
            report.update(error=traceback.format_exc(), passed=False)
    Path("worker.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return int(not report["passed"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, default=STAGE)
    parser.add_argument("--hook", type=Path, help="Python file defining run(blue, destiny, report, probe)")
    args = parser.parse_args()
    require(sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32, "Use x64 CPython 3.12")
    stage = args.stage.resolve(strict=True)
    ini = configparser.ConfigParser()
    ini.read(stage / "start.ini", encoding="utf-8-sig")
    require(all(ini.get("main", k, fallback="") == "3767371" for k in ("build", "sync")), "Wrong stage")
    bin64 = stage / "bin64"
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=runs))
    print(work, flush=True)
    subprocess.run(["node", str(HERE / "packets.cjs"), str(SERVER)], cwd=work, check=True)
    cache = work / "cache"
    cache.mkdir()
    host = work / "host/bin64/exefile.exe"
    host.parent.mkdir(parents=True)
    shutil.copyfile(bin64 / "exefile.exe", host)
    home = Path(sys.base_prefix)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "TRINITY", "BLUE_", "EVEJS"))}
    env.update(PYTHONHOME=str(home), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(map(str, (home / "Lib", bin64, home / "DLLs", stage / "code.ccp"))),
               TEMP=str(cache), TMP=str(cache), LOCALAPPDATA=str(cache), APPDATA=str(cache),
               PATH=os.pathsep.join((str(bin64), os.path.join(env["SYSTEMROOT"], "System32"), env["SYSTEMROOT"])))
    command = [str(host), "/inherit", "/nocrashreportupload", "/buildflavor=release",
               f"/root={work}", f"/bin={bin64}", f"/path:cache={cache}", f"/path:settings={cache}",
               "/py", "-B", "-S", str(Path(__file__).resolve()), "--worker", str(stage)]
    if args.hook:
        command.append(str(args.hook.resolve(strict=True)))
    with (work / "host.log").open("wb") as out:
        result = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, timeout=50, creationflags=subprocess.CREATE_NO_WINDOW)
    path = work / "worker.json"
    report = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    report["hostExitCode"] = result.returncode
    report["passed"] = bool(report.get("passed") and result.returncode == 0)
    (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "trace"}, indent=2))
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(worker(Path(sys.argv[2])) if sys.argv[1:2] == ["--worker"] else main())
