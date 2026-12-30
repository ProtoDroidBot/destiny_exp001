"""Verify both installed hardware renderers and the portal companion with the shipped host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import probe


def sphere_actions(out):
    """Pass the server's marshalled fixture to both isolated Blue hosts."""
    env = dict(os.environ, EVEJS_LOG_DIR=str(out))
    env.pop("EVEJS_FIXED_PORTAL", None)
    try:
        result = subprocess.run(["node", str(HERE / "sphere_actions.cjs")], env=env,
                                check=True, text=True, stdout=subprocess.PIPE)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise SystemExit("Cannot generate the EveJS sphere fixture. Install Node and run npm run build:server "
                         "in 3767371custom3_portals. Use --skip-server for standalone client checks.") from exc
    actions, = (line.removeprefix("SPHERE_ACTIONS=") for line in result.stdout.splitlines()
                if line.startswith("SPHERE_ACTIONS="))
    return actions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, default=probe.STAGE)
    parser.add_argument("--skip-server", action="store_true", help="Run client checks without Node or EveJS")
    args = parser.parse_args()
    stage = args.stage.resolve(strict=True)
    marker = json.loads((stage / ".evejs-frontier-stage.json").read_text(encoding="utf-8-sig"))
    receipt = marker["portalPatch"]
    for name, digest in receipt["installedHashes"].items():
        path = (stage / name).resolve(strict=True)
        probe.require(path.is_relative_to(stage) and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
                      f"Installed portal file changed: {name}")
    out = HERE.parents[1] / "build/frontier3767371/validation"
    out.mkdir(parents=True, exist_ok=True)
    summary = {"stage": str(stage), "transaction": receipt["transaction"], "backends": {},
               "serverFixture": not args.skip_server}
    env = os.environ.copy()
    env.pop("PORTAL_TEST_ACTIONS", None)
    if not args.skip_server:
        env["PORTAL_TEST_ACTIONS"] = sphere_actions(out)
    for api in ("dx11", "dx12"):
        child = subprocess.run([sys.executable, "-I", "-B", str(HERE / "probe.py"), "--stage", str(stage),
                                "--hook", str(HERE / "staged_checks.py")],
                               env=dict(env, PORTAL_TEST_API=api), text=True, stdout=subprocess.PIPE)
        if child.returncode:
            raise RuntimeError(child.stdout)
        work = Path(child.stdout.splitlines()[0]).resolve(strict=True)
        probe.require(work.is_relative_to(HERE / "runs"), "Unexpected worker path")
        raw = (work / "report.json").read_bytes()
        r = json.loads(raw)
        probe.require(r["passed"] and r["hostExitCode"] == 0 and r["graphics"]["backend"] == api,
                      "Unexpected worker outcome")
        probe.require(r["timerCrossing"]["crossings"] == 1 and r["linkedMarkerPixels"] == 132 and r["shipSplitRender"]
                      and set(r["sphereViews"]) == {"px", "nx", "py", "ny", "pz", "nz",
                                                    "seam", "corner", "near", "moved", "small", "large"},
                      "Incomplete staged coverage")
        (out / (api + ".json")).write_bytes(raw)
        for name in ("off", "on", "cleared", "ship-split", "sphere-off", "sphere-cleared", "sphere-behind",
                     "sphere-front", "sphere-sky", "sphere-sky-off", *("sphere-" + face for face in r["sphereViews"])):
            shutil.copyfile(work / (name + ".png"), out / f"{api}-{name}.png")
        summary["backends"][api] = {k: r[k] for k in (
            "passed", "graphics", "sha256", "rendererSHA256", "portalSHA256", "set", "add",
            "replayedTicks", "identicalMovementTicks", "timerCrossing", "linkedMarkerPixels", "sphereViews", "sphereSky",
            "shipSplitRender", "hostExitCode")}
        summary["backends"][api]["cases"] = list(r["crossings"])
        if not args.skip_server:
            summary["backends"][api]["sphereMotion"] = r["sphereMotion"]
        print(f'{api} passed on {r["graphics"]["adapter"]}, {len(r["crossings"])} cases, {work}', flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
