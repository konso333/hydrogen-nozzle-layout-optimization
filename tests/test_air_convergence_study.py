"""M46 独立有界空气冷流 GPU 收敛验证离线单元测试。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from nozzle_platform import air_model as air
from nozzle_platform import air_convergence_study as study
from nozzle_platform.air_convergence_study import (
    BudgetLedger,
    SCOPE_NOTICE,
    build_air_payload,
    check_local_resources,
    execute_m46_study,
    load_verified_mesh_context,
)


def _setup_fake_platform(tmp_path: Path) -> tuple[Path, str, Path]:
    root = tmp_path / "platform"
    mesh_id = "11112222333344445555666677778888"
    domain_id = "aaaa1111bbbb2222cccc3333dddd4444"
    scheme_id = "99998888777766665555444433332222"

    mdir = root / "workflows" / f"mesh_{mesh_id}"
    mdir.mkdir(parents=True)
    mesh = b"synthetic-msh-payload-for-m46"
    (mdir / "flow.msh").write_bytes(mesh)
    identity = {"domain_id": domain_id, "scheme_id": scheme_id, "source_sha256": "a" * 64}
    domain_hashes = {"fluid.brep": "b" * 64}
    (mdir / "report.json").write_text(
        json.dumps(dict(identity, kind="mesh", result_id=mesh_id, mesh_method="layered-polyhex",
                        artifact_sha256={"flow.msh": hashlib.sha256(mesh).hexdigest()},
                        domain_artifact_sha256=domain_hashes)),
        encoding="utf-8",
    )

    ddir = root / "domains" / f"domain_{domain_id}"
    ddir.mkdir(parents=True)
    (ddir / "report.json").write_text(
        json.dumps(dict(identity, volume_mm3=12345.0, artifact_sha256=domain_hashes)),
        encoding="utf-8",
    )

    baseline = tmp_path / "m28_history.csv"
    baseline.write_text(
        "iteration,continuity,x-velocity,y-velocity,z-velocity,relative_mass_imbalance,relative_pressure_drop_change\n"
        "75,2.9675e-05,0.0019265,0.0019122,0.0015719,0.0062028,0.0002907\n",
        encoding="utf-8",
    )
    return root, mesh_id, baseline


def _fake_fluent_cfg() -> dict:
    return {
        "python": sys.executable,
        "executable": sys.executable,  # Only a file-existence fixture. Native execution is stubbed.
        "processes": 2,
        "preferred_compute_device": "gpu",
    }


def _ok_disk(_path):
    return SimpleNamespace(free=20 * 1024**3)


def _mock_converged_runner(payload, run_dir: Path) -> dict:
    assert (run_dir / "flow.msh").is_file()
    history = []
    for step in (25, 50, 75, 100, 125, 150):
        res_v = 5e-5 if step >= 125 else 5e-4
        imbal = 0.001 if step >= 125 else 0.008
        dp = 0.002 if step >= 50 else None
        history.append(
            {
                "iteration": step,
                "block_steps": 25,
                "block_maximum_residuals": {eq: res_v for eq in air.EQUATIONS},
                "relative_mass_imbalance": imbal,
                "relative_pressure_drop_change": dp,
                "area_weighted_total_pressure_drop_Pa": {"fuel_inlet": 12.0, "oxidizer_inlet": 10.0},
                "criteria_met": step >= 125,
            }
        )
    assess = air.assessment(history)
    return {
        "status": "numerical_criteria_met",
        "iterations_completed": 150,
        "numerical_criteria_met": assess["numerical_criteria_met"],
        "convergence_assessment": assess,
        "history": history,
        "execution_profile": {"iteration_wall_seconds": [{"requested_iterations": 25, "seconds": 4.0}] * 6},
        "saved_data_crosscheck": {"checked": True, "maximum_inlet_relative_error": 1e-7},
        "field_health": {"passed": True},
        "cleanup": {"all_exited": True},
    }


def test_dry_run_and_converged_execution_and_budget_lock(tmp_path: Path):
    root, mesh_id, baseline = _setup_fake_platform(tmp_path)
    budget = tmp_path / "m46_budget.json"
    audit_dir = tmp_path / "audit"

    # 1. dry-run 不消耗预算、不创建运行目录
    dry = execute_m46_study(
        platform_root=root,
        mesh_id=mesh_id,
        fluent_config=_fake_fluent_cfg(),
        budget_file=budget,
        audit_dir=audit_dir,
        baseline_history_csv=baseline,
        dry_run=True,
        memory_probe=lambda: 8.0,
        disk_probe=_ok_disk,
    )
    assert dry["dry_run"] is True
    assert not budget.exists()
    assert dry["baseline_comparison"]["final_iteration"] == 75

    # 2. 正常收敛早停（150 步）
    audit = execute_m46_study(
        platform_root=root,
        mesh_id=mesh_id,
        fluent_config=_fake_fluent_cfg(),
        budget_file=budget,
        audit_dir=audit_dir,
        baseline_history_csv=baseline,
        dry_run=False,
        runner=_mock_converged_runner,
        memory_probe=lambda: 8.0,
        disk_probe=_ok_disk,
    )
    assert audit["numerical_criteria_met"] is True
    assert audit["iterations_completed"] == 150
    assert audit["total_iteration_wall_seconds"] == 24.0
    assert audit["scope_notice"] == SCOPE_NOTICE
    assert (audit_dir / "m46_convergence_audit.json").is_file()
    assert (audit_dir / "m46_convergence_report.md").is_file()
    report_md = (audit_dir / "m46_convergence_report.md").read_text(encoding="utf-8")
    assert "单步残差" in report_md and "批内最大值" in report_md
    assert "numerical_criteria_met" in report_md

    ledger_state = BudgetLedger(budget).read()
    assert ledger_state["launches_used"] == 1
    assert ledger_state["gpu_iterations_used"] == 150

    # 3. 预算耗尽后禁止第二次启动
    with pytest.raises(ValueError, match="启动次数已用尽"):
        execute_m46_study(
            platform_root=root,
            mesh_id=mesh_id,
            fluent_config=_fake_fluent_cfg(),
            budget_file=budget,
            audit_dir=audit_dir,
            dry_run=False,
            runner=_mock_converged_runner,
            memory_probe=lambda: 8.0,
            disk_probe=_ok_disk,
        )


def test_guards_against_old_budget_low_resources_and_cpu(tmp_path: Path):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    with pytest.raises(ValueError, match="禁止读取或复用旧节点 M28"):
        BudgetLedger(tmp_path / "m28_native_budget.json")

    with pytest.raises(ValueError, match="可用内存"):
        check_local_resources(root, memory_probe=lambda: 2.5, disk_probe=_ok_disk)

    with pytest.raises(ValueError, match="可用空间"):
        check_local_resources(root, memory_probe=lambda: 8.0, disk_probe=lambda _: SimpleNamespace(free=2 * 1024**3))

    ctx = load_verified_mesh_context(root, mesh_id)
    with pytest.raises(ValueError, match="仅允许使用 GPU"):
        build_air_payload(ctx, _fake_fluent_cfg(), compute_device="cpu")


@pytest.mark.parametrize("field", ["kind", "result_id", "domain_id", "scheme_id", "source_sha256",
                                   "domain_artifact_sha256", "artifact_sha256", "flow.msh"])
def test_rejects_mismatched_mesh_and_domain_before_launch(tmp_path, field):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    folder = root / "workflows" / f"mesh_{mesh_id}"
    if field == "flow.msh":
        (folder / field).write_bytes(b"changed")
    else:
        path = folder / "report.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        report[field] = "f" * 32
        path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError):
        load_verified_mesh_context(root, mesh_id)


def test_mesh_job_snapshot_and_independent_input_copy(tmp_path):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    folder = root / "workflows" / f"mesh_{mesh_id}"
    domain = next((root / "domains").glob("*/report.json"))
    (folder / "job.json").write_text(json.dumps({"domain": json.loads(domain.read_text())}), encoding="utf-8")
    domain.rename(domain.with_suffix(".old"))
    ctx = load_verified_mesh_context(root, mesh_id)
    raw = Path(ctx["flow_msh_path"])
    assert study._stage_flow_mesh(raw, tmp_path) == "copy"
    (tmp_path / "flow.msh").write_bytes(b"modified by worker")
    assert study._sha256_file(raw) == ctx["flow_msh_sha256"]


def test_atomic_one_shot_reservation(tmp_path, monkeypatch):
    path = tmp_path / "m47.json"
    ledger = BudgetLedger(path, milestone="M47", max_gpu_iterations=150)
    gate = threading.Barrier(2)
    check = ledger.check_can_launch

    def synchronized_check(iterations):
        state = check(iterations)
        gate.wait(timeout=5)
        return state

    def reserve(run):
        try:
            return ledger.reserve_launch(run, 150, "test")
        except ValueError:
            return None

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "check_can_launch", synchronized_check)
        with ThreadPoolExecutor(2) as pool:
            winners = [row for row in pool.map(reserve, ("first", "second")) if row]
    assert winners == [ledger.read()]
    winner = winners[0]["runs"][0]["run_id"]
    for run, count in [("unknown", 0), (winner, 151), (winner, -1)]:
        with pytest.raises(ValueError):
            ledger.record_completion(run, iterations_completed=count, status="failed")
    ledger.record_completion(winner, iterations_completed=25, status="failed", error="timeout")
    assert ledger.read()["gpu_iterations_used"] == 25
    assert ledger.read()["runs"][0]["iterations_are_lower_bound"] is True
    with pytest.raises(ValueError, match="已结算"):
        ledger.record_completion(winner, iterations_completed=25, status="failed")
    with pytest.raises(ValueError, match="启动次数已用尽"):
        ledger.check_can_launch(1)
    with pytest.raises(ValueError, match="M47"):
        BudgetLedger(path)


def test_bad_budget_limits_and_broken_ledger_stop(tmp_path):
    path = tmp_path / "ledger.json"
    for kwargs in ({"max_launches": 2}, {"max_gpu_iterations": 501}, {"max_gpu_iterations": False}):
        with pytest.raises(ValueError):
            BudgetLedger(path, **kwargs)
    for contents in ("", '{"milestone":"M46","launches_used":0,"max_launches":1}'):
        path.write_text(contents, encoding="utf-8")
        with pytest.raises(ValueError):
            BudgetLedger(path).reserve_launch("test", 100, "test")
        assert path.read_text(encoding="utf-8") == contents


def test_timeout_preserves_partial_and_prevents_relaunch(tmp_path, monkeypatch):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    ledger = tmp_path / "m46.json"
    settings = dict(platform_root=root, mesh_id=mesh_id, fluent_config=_fake_fluent_cfg(), budget_file=ledger,
                    audit_dir=tmp_path / "audit", time_budget_seconds=180, memory_probe=lambda: 8.0,
                    disk_probe=_ok_disk)
    cleaned = []

    def timeout(argv, *, timeout, **kwargs):
        assert timeout == 180
        folder = Path(argv[-1])
        (folder / "partial.json").write_text('{"iterations_completed": 25}', encoding="utf-8")
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(study, "run_process", timeout)
    monkeypatch.setattr(study, "_cleanup_worker", cleaned.append)
    with pytest.raises(TimeoutError, match="180"):
        execute_m46_study(**settings)
    assert len(cleaned) == 1
    assert BudgetLedger(ledger).read()["gpu_iterations_used"] == 25
    before = ledger.read_bytes()
    assert execute_m46_study(**settings, dry_run=True)["budget_available"] is False
    with pytest.raises(ValueError, match="已用尽"):
        execute_m46_study(**settings)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("outcome", ["ok", "cleanup_failed", "fallback", "failed", "stale", "mesh_changed"])
def test_worker_preserves_m47_payload_and_checks_outputs(tmp_path, monkeypatch, outcome):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    context = load_verified_mesh_context(root, mesh_id)
    payload = build_air_payload(context, _fake_fluent_cfg(), time_budget_seconds=420)
    payload["study"] = "M47"
    study._stage_flow_mesh(Path(context["flow_msh_path"]), tmp_path)
    if outcome == "stale":
        study._atomic_write_json(tmp_path / "job.json", dict(payload, study="M46"))
    if outcome == "mesh_changed":
        (tmp_path / "flow.msh").write_bytes(b"changed")
    calls = []

    def worker(argv, *, timeout, **kwargs):
        calls.append(argv)
        assert Path(argv[-2]).name == "workflow_worker.py"
        assert timeout == 420 and Path(argv[-1]) == tmp_path
        assert json.loads((tmp_path / "job.json").read_text(encoding="utf-8")) == payload
        state = dict(compute_device="gpu", cpu_fallback=outcome == "fallback", fluent_executed=True,
                     cleanup={"all_tracked_processes_exited": outcome != "cleanup_failed"}, iterations_completed=100)
        study._atomic_write_json(tmp_path / "result.json", {"ok": outcome != "failed", "result": state})
        return 0

    monkeypatch.setattr(study, "run_process", worker)
    if outcome == "ok":
        assert study.run_bounded(payload, tmp_path)["iterations_completed"] == 100
        with pytest.raises(ValueError, match="重复使用"):
            study.run_bounded(payload, tmp_path)
    else:
        with pytest.raises((ValueError, RuntimeError)):
            study.run_bounded(payload, tmp_path)
    assert len(calls) == (0 if outcome in ("stale", "mesh_changed") else 1)


def test_cli_has_fixed_ledger_and_defaults_to_preview(monkeypatch, tmp_path):
    from scripts import run_m46_air_convergence as cli

    calls = []
    monkeypatch.setattr(cli, "_load_platform_defaults", lambda: (tmp_path, _fake_fluent_cfg()))
    monkeypatch.setattr(cli, "execute_m46_study", lambda **kw: calls.append(kw))
    monkeypatch.setattr(sys, "argv", ["m46"])
    assert cli.main() == 0
    assert calls[0]["dry_run"] is True and calls[0]["budget_file"] == cli.M46_BUDGET_FILE
    monkeypatch.setattr(sys, "argv", ["m46", "--budget-file", "other.json", "--execute"])
    with pytest.raises(SystemExit):
        cli.main()
    assert len(calls) == 1


def test_audit_is_never_overwritten(tmp_path):
    root, mesh_id, _ = _setup_fake_platform(tmp_path)
    report = tmp_path / "m46_convergence_report.md"
    report.write_text("original", encoding="utf-8")
    with pytest.raises(ValueError, match="禁止覆盖"):
        execute_m46_study(platform_root=root, mesh_id=mesh_id, fluent_config=_fake_fluent_cfg(),
                          budget_file=tmp_path / "m46.json", audit_dir=tmp_path, runner=_mock_converged_runner,
                          memory_probe=lambda: 8.0, disk_probe=_ok_disk)
    assert report.read_text(encoding="utf-8") == "original"
    assert not (tmp_path / "m46.json").exists()
