"""M46 真实 B0 单喷嘴空气冷流 GPU 收敛验证命令行入口。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nozzle_platform.air_convergence_study import (
    DEFAULT_M46_MAX_ITERATIONS,
    DEFAULT_M46_TIME_BUDGET_SECONDS,
    execute_m46_study,
)
from nozzle_platform.workflows import detect_fluent


DEFAULT_SINGLE_NOZZLE_MESH_ID = "3ee2cc1c12c44f31b72c4530401e5aaf"
M46_BUDGET_FILE = ROOT / ".local" / "m46_air_convergence_budget.json"


def _load_platform_defaults() -> tuple[Path, dict]:
    cfg_path = ROOT / ".local" / "platform.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig")) if cfg_path.is_file() else {}
    output_dir = Path(cfg.get("output_dir") or (ROOT / "outputs" / "platform"))
    fluent_cfg = detect_fluent(cfg.get("fluent"))
    fluent_cfg.setdefault("preferred_compute_device", "gpu")
    return output_dir, fluent_cfg


def main() -> int:
    default_root, fluent_cfg = _load_platform_defaults()
    parser = argparse.ArgumentParser(description="M46 空气冷流独立有界 GPU 收敛验证", allow_abbrev=False)
    parser.add_argument("--platform-root", type=Path, default=default_root)
    parser.add_argument("--mesh-id", type=str, default=DEFAULT_SINGLE_NOZZLE_MESH_ID)
    parser.add_argument("--iterations", type=int, default=DEFAULT_M46_MAX_ITERATIONS)
    parser.add_argument("--time-budget", type=int, default=DEFAULT_M46_TIME_BUDGET_SECONDS)
    parser.add_argument(
        "--baseline-history",
        type=Path,
        default=None,
        help="可选历史基线 history.csv 路径（例如 M28 单喷嘴 75 步历史）",
    )
    parser.add_argument(
        "--audit-dir",
        type=Path,
        default=ROOT / "outputs" / "platform_m46_air_convergence_review",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="仅预检并查看预算（默认），不启动 Fluent")
    mode.add_argument("--execute", action="store_true", help="使用固定 M46 账本执行，已有记录时禁止重启")
    args = parser.parse_args()

    result = execute_m46_study(
        platform_root=args.platform_root,
        mesh_id=args.mesh_id,
        fluent_config=fluent_cfg,
        budget_file=M46_BUDGET_FILE,
        audit_dir=args.audit_dir,
        iterations=args.iterations,
        time_budget_seconds=args.time_budget,
        baseline_history_csv=args.baseline_history,
        dry_run=not args.execute,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
