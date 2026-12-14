"""Fixed B0 M47 experiment. One fresh Coupled session against the saved M46 run."""

import csv
from datetime import datetime
import json
import math
from pathlib import Path
import uuid

from coldflow_trial.solver import mesh_fingerprint, require
from nozzle_platform import air_convergence_study as study
from nozzle_platform import air_model as air
from nozzle_platform import air_solver
from nozzle_platform.mesh_reuse import compatibility
from nozzle_platform.pipeline_air_checks import _assessment
from nozzle_platform.workflows import IMPLEMENTATION, ROOT, sha256


BASELINE = "m46_air_20261201_161103_34018b2f"
MESH = "3ee2cc1c12c44f31b72c4530401e5aaf"
MESH_SHA256 = "4f11ab252bc2efe56e509ee25b84fb239664e11fbcc01c32ba53344b2d693a73"
BASELINE_REPORT_SHA256 = "db1faf47ceac508062e6c1ef09fd87388f1d36b042e283e17ccdd43a83d39797"
ITERATIONS = 500
TIME_LIMIT = 600
REVIEW = ROOT / "outputs/platform_m47_air_coupling_review"
BUDGET = ROOT / ".local/m47_air_coupling_budget.json"
SETUP_BUDGET = ROOT / ".local/m47_air_coupling_retry_budget.json"
RETRY_BUDGET = ROOT / ".local/m47_air_coupling_fixed_budget.json"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_blocks(report, rows):
    """Recompute block maxima and the integral checks from their component values."""
    assessment = _assessment(report)
    start = 0
    previous = None
    for point in report["history"]:
        end = point["iteration"]
        maxima = {eq: max(rows[i][eq] for i in range(start + 1, end + 1)) for eq in air.EQUATIONS}
        require(point["block_maximum_residuals"] == maxima and point["residuals"] == rows[end],
                f"第 {end} 步末值或批次最大残差与原生日志不一致。")
        mass = point["mass_flow_kg_s"]
        require(set(mass) == set(air.ROLES) and mass["outlet"] < 0 and abs(mass["wall"]) <= 1e-12
                and min(mass["fuel_inlet"], mass["oxidizer_inlet"]) > 0, "边界质量流量无效。")
        imbalance = abs(sum(mass.values())) / (mass["fuel_inlet"] + mass["oxidizer_inlet"])
        pressure = point["area_weighted_total_pressure_Pa"]
        drops = {name: pressure[name] - pressure["outlet"] for name in ("fuel_inlet", "oxidizer_inlet")}
        delta = None if previous is None else max(
            abs(value - previous[name]) / max(abs(value), 1.) for name, value in drops.items())
        require(imbalance == point["relative_mass_imbalance"] and all(map(math.isfinite, drops.values()))
                and drops == point["area_weighted_total_pressure_drop_Pa"]
                and delta == point["relative_pressure_drop_change"], f"第 {end} 步质量或压降记录不一致。")
        require(point["criteria_met"] is all(c["passed"] for c in air.assessment([point])["checks"]),
                f"第 {end} 步批次判定不一致。")
        previous, start = drops, end
    return assessment


def audit_run(directory, payload, scheme):
    """Read native evidence independently of the study's rendered summary."""
    config = payload["config"]
    report = _read(directory / "report.json")
    actual_job = _read(directory / "job.json")
    require(all(actual_job[name] == payload[name] for name in ("config", "mesh", "domain")),
            "对照输入与原始任务不一致。")
    device = _read(directory / "device_evidence.json")
    require(device["precision"] == "double" and device["compute_device"] == report["compute_device"] == "gpu"
            and device["cpu_fallback"] is report["cpu_fallback"] is False
            and report["fluent_executed"] is True and report["residual_scaling"] == "local"
            and report["fluent_version"] == "Ansys Fluent 2025 R2"
            and report["physical_model"] == air.MODEL and report["mesh_quality_accepted"] is True
            and report["solver_cell_count"] == payload["mesh"]["cells"] == 851424
            and report["initialization"] == "fresh hybrid initialization"
            and report["cleanup"]["all_tracked_processes_exited"] is True
            and report["cleanup"] == _read(directory / "cleanup.json"), "GPU、物理模型、网格或退出证据不完整。")
    configured = _read(directory / "configured.json")
    air_solver.verify(configured, config)
    air_solver.verify_study_methods(configured, scheme)
    case, data = directory / "final.cas.h5", directory / "final.dat.h5"
    native = air_solver.saved_study_methods(case, scheme)
    fingerprint = mesh_fingerprint(case)
    initial = directory / "configured.cas.h5"
    require(air_solver.saved_study_methods(initial, scheme) == native and mesh_fingerprint(initial) == fingerprint,
            "保存算例与初始网格或方法不一致。")
    if scheme == "Coupled":
        require(fingerprint == payload["baseline_mesh_fingerprint"] and report["native_methods"] == native
                and all(p["native_methods"] == native for p in report["history"]), "批次原生方法或网格不一致。")
    end = air.iteration_count(data)
    require(end == report["iterations_completed"] <= config["iterations"], "保存场与报告迭代计数不同。")
    transcript = (directory / "fluent.trn").read_text(encoding="utf-8", errors="replace")
    require("Preparing GPU solver" in transcript and "NVIDIA" in transcript, "缺少原生 GPU 初始化证据。")
    rows = air.residuals(transcript, 0, end)
    with (directory / "residuals.csv").open(encoding="utf-8", newline="") as stream:
        records = list(csv.DictReader(stream))
    require(len(records) == end and all(int(row["iteration"]) == i and
            all(float(row[eq]) == rows[i][eq] for eq in air.EQUATIONS)
            for i, row in enumerate(records, 1)), "逐步残差 CSV 与原生日志不同。")
    assessment = check_blocks(report, rows)
    history = report["history"]
    saved = air.saved_point(case, data, config, history[-2] if len(history) > 1 else None)
    require(all(history[-1][k] == v for k, v in saved.items()) and report["field_health"]["passed"] is True
            and report["saved_data_crosscheck"]["checked"] is True, "保存场复算未通过。")
    hashes = {name: sha256(directory / name) for name in (
        "job.json", "configured.json", "configured.cas.h5", "final.cas.h5", "final.dat.h5",
        "flow.msh", "fluent.trn", "report.json", "residuals.csv", "device_evidence.json", "cleanup.json")}
    require(hashes["flow.msh"] == MESH_SHA256, "实际输入网格与锁定的 B0 网格不同。")
    keys = ("iteration", "block_steps", "block_maximum_residuals", "relative_mass_imbalance",
            "relative_pressure_drop_change", "area_weighted_total_pressure_drop_Pa", "criteria_met")
    return dict(scheme=scheme, native=native, mesh_fingerprint=fingerprint, artifact_sha256=hashes,
                iterations=end, assessment=assessment, final_step_residuals=rows[end],
                blocks=[{k: p[k] for k in keys} for p in history],
                iteration_seconds=sum(i["seconds"] for i in report["execution_profile"]["iteration_wall_seconds"]),
                saved_inlet_max_error=max(r["relative_error"] for r in saved["inlet_mass_crosscheck"].values()),
                cleanup=report["cleanup"], solver_controls=configured["controls"])


def prepare(root, fluent):
    context = study.load_verified_mesh_context(root, MESH)
    require(context["flow_msh_sha256"] == MESH_SHA256, "不是 M46 的原始网格。")
    sources = {name: sha256(ROOT / name) for name in IMPLEMENTATION}
    reuse = compatibility(context["mesh_report"]["implementation_sha256"], sources)
    require(reuse["compatible"], "生成网格的实现发生变化，停止对照。")
    payload = study.build_air_payload(context, fluent, iterations=ITERATIONS, time_budget_seconds=TIME_LIMIT)
    directory = root / "workflows" / ("flow_" + BASELINE)
    require(sha256(directory / "report.json") == BASELINE_REPORT_SHA256, "M46 原始报告已变化。")
    baseline = audit_run(directory, payload, "SIMPLE")
    require(baseline["iterations"] == ITERATIONS, "M46 基线步数不完整。")
    for name in ("nozzle_platform/air_coupling_study.py", "nozzle_platform/air_convergence_study.py",
                 "scripts/run_m47_air_coupling.py"):
        sources[name] = sha256(ROOT / name)
    payload.update(study="M47", baseline_run_id=BASELINE, baseline_mesh_fingerprint=baseline["mesh_fingerprint"],
                   implementation_sha256=sources)
    return payload, baseline


def aligned_blocks(baseline, candidate):
    """Compare the same complete 25-step intervals, including for early termination."""
    require(baseline["mesh_fingerprint"] == candidate["mesh_fingerprint"], "两次实际网格不同。")
    simple = {p["iteration"]: p for p in baseline["blocks"] if p["block_steps"] == 25}
    return [{"iteration": p["iteration"], "SIMPLE": simple[p["iteration"]], "Coupled": p}
            for p in candidate["blocks"] if p["block_steps"] == 25 and p["iteration"] in simple]


def has_launch_record():
    """The two historical startup exceptions are closed, including failed reservations."""
    return any(path.exists() for path in (BUDGET, SETUP_BUDGET, RETRY_BUDGET))


def preflight(root, fluent):
    import psutil
    require(not has_launch_record(), "M47 已有启动记录，不得重新启动。")
    resources = study.check_local_resources(root / "workflows")
    for key in ("python", "executable"):
        require(Path(fluent[key]).is_file(), f"Fluent 本机配置不可用，缺少 {key}。")
    require(fluent["product_version"] == "25.2.0", "本对照仅支持 Fluent 2025 R2。")
    processes = {p.pid: (p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
    busy = [pid for pid, name in processes.items() if
            name.startswith(("fluent", "cx2520", "cortex", "fl2520", "fl_mpi"))]
    require(not busy, f"发现现有 Fluent 进程 {busy}，不能并行启动。")
    if not fluent.get("license_server"):
        service = psutil.win_service_get("Ansys PLE Licensing 2025 R2")
        require(service.status() == "running" and service.pid() and "ansyslmd.exe" in processes.values(),
                "未核实本机 PLE 服务及许可守护进程。")
        resources["ple_pid"] = service.pid()
    study.BudgetLedger(BUDGET, milestone="M47").check_can_launch(ITERATIONS)
    return resources


def execute(root, payload, baseline, evidence):
    """Reserve once, after the private copy and the final resource check."""
    require(not has_launch_record(), "M47 已有启动记录，不得重新启动。")
    run_id = "m47_air_" + datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8]
    directory = root / "workflows" / ("flow_" + run_id)
    directory.mkdir(exist_ok=False)
    study._stage_flow_mesh(root / "workflows" / ("mesh_" + MESH) / "flow.msh", directory)
    require(sha256(directory / "flow.msh") == MESH_SHA256, "独立副本哈希错误。")
    resources = preflight(root, payload["fluent"])
    study._atomic_write_json(evidence / "launch.json", dict(run_id=run_id, resources=resources,
                              config=payload["config"], implementation_sha256=payload["implementation_sha256"]))
    ledger = study.BudgetLedger(BUDGET, milestone="M47")
    ledger.reserve_launch(run_id, ITERATIONS, MESH)
    completed = 0
    try:
        state = study.run_bounded(payload, directory)
        completed = state["iterations_completed"]
        study._atomic_write_json(directory / "report.json", state)
        result = audit_run(directory, payload, "Coupled")
        comparison = dict(run_id=run_id, baseline_id=BASELINE, coupled=result,
                          common_blocks=aligned_blocks(baseline, result), scope=study.SCOPE_NOTICE)
        study._atomic_write_json(evidence / "comparison.json", comparison)
    except BaseException as exc:
        if not completed:
            try:
                count = _read(directory / "partial.json")["iterations_completed"]
                if type(count) is int and 0 <= count <= ITERATIONS:
                    completed = count
            except (OSError, ValueError, KeyError, TypeError):
                pass
        ledger.record_completion(run_id, iterations_completed=completed, status="failed", error=str(exc))
        raise
    ledger.record_completion(run_id, iterations_completed=completed, status=state["status"])
    return comparison
