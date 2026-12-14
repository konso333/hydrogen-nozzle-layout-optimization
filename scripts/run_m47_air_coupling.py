"""Review M46 by default. A native launch always requires an explicit switch."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nozzle_platform import air_coupling_study as coupling
from nozzle_platform.air_convergence_study import _atomic_write_json
from scripts.run_m46_air_convergence import _load_platform_defaults


def main():
    parser = argparse.ArgumentParser(description="核验 M46 原始基线，预检 M47 独立 Coupled GPU 对照",
                                     allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="复核基线和本机资源（默认），不启动 Fluent")
    mode.add_argument("--execute", action="store_true", help="预检通过后独占一次 M47 启动，失败不重试")
    args = parser.parse_args()
    root, fluent = _load_platform_defaults()
    prefix = "run" if args.execute else "preflight"
    folder = coupling.REVIEW / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    print(folder, flush=True)
    summary = {"mode": prefix, "baseline_id": coupling.BASELINE}
    try:
        payload, baseline = coupling.prepare(root, fluent)
        _atomic_write_json(folder / "simple.json", baseline)
        summary.update(baseline_verified=True, baseline_met=baseline["assessment"]["numerical_criteria_met"],
                       baseline_steps=baseline["iterations"], config=payload["config"])
        summary["budget_available"] = not coupling.has_launch_record()
        if summary["budget_available"] or args.execute:
            summary["resources"] = coupling.preflight(root, fluent)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        if args.execute:
            result = coupling.execute(root, payload, baseline, folder)
            summary.update(run_id=result["run_id"], assessment=result["coupled"]["assessment"],
                           iterations=result["coupled"]["iterations"], budget_available=False)
            summary["status"] = "completed"
        else:
            summary["status"] = "preflight_passed" if summary["budget_available"] else "budget_closed"
    except BaseException as exc:
        summary.update(status="failed" if (folder / "launch.json").exists() else "blocked",
                       error=str(exc) or type(exc).__name__, budget_available=not coupling.has_launch_record())
        raise
    finally:
        _atomic_write_json(folder / "result.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
