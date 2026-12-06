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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, default=probe.STAGE)
    stage = parser.parse_args().stage.resolve(strict=True)
    marker = json.loads((stage / ".evejs-frontier-stage.json").read_text(encoding="utf-8-sig"))
    receipt = marker["portalPatch"]
    for name, digest in receipt["installedHashes"].items():
        path = (stage / name).resolve(strict=True)
        probe.require(path.is_relative_to(stage) and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
                      f"Installed portal file changed: {name}")
    out = HERE.parents[1] / "build/frontier3767371/validation"
    out.mkdir(parents=True, exist_ok=True)
    summary = {"stage": str(stage), "transaction": receipt["transaction"], "backends": {}}
    for api in ("dx11", "dx12"):
        child = subprocess.run([sys.executable, "-I", "-B", str(HERE / "probe.py"), "--stage", str(stage),
                                "--hook", str(HERE / "staged_checks.py")],
                               env=dict(os.environ, PORTAL_TEST_API=api), text=True, stdout=subprocess.PIPE)
        if child.returncode:
            raise RuntimeError(child.stdout)
        work = Path(child.stdout.splitlines()[0]).resolve(strict=True)
        probe.require(work.is_relative_to(HERE / "runs"), "Unexpected worker path")
        raw = (work / "report.json").read_bytes()
        r = json.loads(raw)
        probe.require(r["passed"] and r["hostExitCode"] == 0 and r["graphics"]["backend"] == api,
                      "Unexpected worker outcome")
        probe.require(r["timerCrossing"]["crossings"] == 1 and r["linkedMarkerPixels"] == 132,
                      "Incomplete staged coverage")
        (out / (api + ".json")).write_bytes(raw)
        for name in ("off", "on", "cleared"):
            shutil.copyfile(work / (name + ".png"), out / f"{api}-{name}.png")
        summary["backends"][api] = {k: r[k] for k in (
            "passed", "graphics", "sha256", "rendererSHA256", "portalSHA256", "set", "add",
            "replayedTicks", "identicalMovementTicks", "timerCrossing", "linkedMarkerPixels", "hostExitCode")}
        summary["backends"][api]["cases"] = list(r["crossings"])
        print(f'{api} passed on {r["graphics"]["adapter"]}, {len(r["crossings"])} cases, {work}', flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
