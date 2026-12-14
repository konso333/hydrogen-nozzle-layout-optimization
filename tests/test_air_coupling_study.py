"""Offline tests. No native process, license checkout, or local study ledger."""
import json
import sys
from types import SimpleNamespace

import pytest

from nozzle_platform import air_coupling_study as trial
from nozzle_platform import air_model as air


def synthetic_run():
    history, rows = [], {}
    for end in range(25, 101, 25):
        for i in range(end - 24, end + 1):
            rows[i] = dict.fromkeys(air.EQUATIONS, 4e-5)
        rows[end - 3]["z-velocity"] = 2e-4 if end == 50 else 1e-4
        history.append(dict(
            iteration=end, block_steps=25, residuals=rows[end],
            block_maximum_residuals=rows[end - 3],
            mass_flow_kg_s=dict(fuel_inlet=1., oxidizer_inlet=2., outlet=-3., wall=0.),
            relative_mass_imbalance=0., relative_pressure_drop_change=None if end == 25 else 0.,
            area_weighted_total_pressure_Pa=dict(fuel_inlet=10., oxidizer_inlet=9., outlet=1.),
            area_weighted_total_pressure_drop_Pa=dict(fuel_inlet=9., oxidizer_inlet=8.),
            criteria_met=end >= 75,
        ))
    return dict(history=history, convergence_criteria=air.CRITERIA, convergence_assessment=air.assessment(history),
                iterations_completed=100, numerical_criteria_met=True), rows


def test_verifies_maxima_not_just_final_values():
    report, rows = synthetic_run()
    result = trial.check_blocks(report, rows)
    assert result["numerical_criteria_met"] and result["consecutive_passing_blocks"] == 2
    rows[80]["z-velocity"] = 1.001e-4
    with pytest.raises(ValueError, match="残差"):
        trial.check_blocks(report, rows)


@pytest.mark.parametrize("key,wrong", [
    ("relative_mass_imbalance", 1e-8), ("relative_pressure_drop_change", .001),
    ("criteria_met", True), ("iteration", 49),
    ("area_weighted_total_pressure_drop_Pa", {"fuel_inlet": 9., "oxidizer_inlet": 9.}),
    ("mass_flow_kg_s", dict(fuel_inlet=1., oxidizer_inlet=2., outlet=-4., wall=1.)),
])
def test_reject_inconsistent_intermediate_blocks(key, wrong):
    report, rows = synthetic_run()
    report["history"][1][key] = wrong
    with pytest.raises(ValueError):
        trial.check_blocks(report, rows)


def test_align_only_identical_complete_blocks_and_mesh():
    history = synthetic_run()[0]["history"]
    baseline = dict(mesh_fingerprint="a", blocks=history)
    other = dict(mesh_fingerprint="a", blocks=[*history[:2], {"iteration": 55, "block_steps": 5}])
    pairs = trial.aligned_blocks(baseline, other)
    assert [p["iteration"] for p in pairs] == [25, 50]
    assert pairs[0]["SIMPLE"] == pairs[0]["Coupled"] == history[0]
    with pytest.raises(ValueError, match="网格"):
        trial.aligned_blocks(baseline, dict(other, mesh_fingerprint="b"))


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "BUDGET", tmp_path / "m47.json")
    monkeypatch.setattr(trial, "SETUP_BUDGET", tmp_path / "m47_setup.json")
    monkeypatch.setattr(trial, "RETRY_BUDGET", tmp_path / "m47_retry.json")
    mesh = tmp_path / "workflows" / ("mesh_" + trial.MESH)
    mesh.mkdir(parents=True)
    (mesh / "flow.msh").write_bytes(b"offline test mesh")
    monkeypatch.setattr(trial, "MESH_SHA256", trial.sha256(mesh / "flow.msh"))
    return tmp_path


def test_failed_launch_keeps_lower_bound_and_forbids_unaudited_retry(isolated, monkeypatch):
    def fail(payload, directory):
        (directory / "partial.json").write_text('{"iterations_completed": 25}', encoding="utf-8")
        raise TimeoutError("offline")

    monkeypatch.setattr(trial, "preflight", lambda *a, **kw: {})
    monkeypatch.setattr(trial.study, "run_bounded", fail)
    with pytest.raises(TimeoutError):
        trial.execute(isolated, dict(fluent={}, config={}, implementation_sha256={}), {}, isolated)
    state = json.loads(trial.BUDGET.read_text(encoding="utf-8"))
    assert state["gpu_iterations_used"] == 25 and state["runs"][0]["status"] == "failed"
    with pytest.raises(ValueError, match="已有启动记录"):
        trial.execute(isolated, {}, {}, isolated)
    assert not trial.RETRY_BUDGET.exists()


def test_busy_or_missing_licensing_daemon_blocks_before_reservation(isolated, monkeypatch):
    import psutil
    fluent = dict(python=sys.executable, executable=sys.executable, product_version="25.2.0")
    monkeypatch.setattr(trial.study, "check_local_resources", lambda *_: {})
    monkeypatch.setattr(psutil, "process_iter", lambda *_: [SimpleNamespace(pid=42, info={"name": "fl2520.exe"})])
    with pytest.raises(ValueError, match="并行"):
        trial.preflight(isolated, fluent)
    monkeypatch.setattr(psutil, "process_iter", lambda *_: [])
    service = SimpleNamespace(status=lambda: "running", pid=lambda: 123)
    monkeypatch.setattr(psutil, "win_service_get", lambda *_: service, raising=False)
    with pytest.raises(ValueError, match="许可"):
        trial.preflight(isolated, fluent)
    assert not trial.BUDGET.exists() and not trial.RETRY_BUDGET.exists()


def test_m47_default_does_not_start_solver(isolated, monkeypatch):
    from scripts import run_m47_air_coupling as cli
    monkeypatch.setattr(sys, "argv", ["m47"])
    monkeypatch.setattr(trial, "REVIEW", isolated)
    monkeypatch.setattr(cli, "_load_platform_defaults", lambda: (isolated, {}))
    baseline = dict(assessment={"numerical_criteria_met": False}, iterations=500)
    monkeypatch.setattr(trial, "prepare", lambda *_: (dict(config={}), baseline))
    monkeypatch.setattr(trial, "preflight", lambda *a, **kw: {})
    monkeypatch.setattr(trial, "execute", lambda *a, **kw: pytest.fail("unexpected execution"))
    cli.main()
    result = next(isolated.glob("preflight_*/result.json"))
    assert json.loads(result.read_text(encoding="utf-8"))["status"] == "preflight_passed"
    assert not trial.BUDGET.exists()


@pytest.mark.parametrize("name", ["BUDGET", "SETUP_BUDGET", "RETRY_BUDGET"])
def test_any_historical_budget_blocks_launch_even_if_broken(isolated, name):
    path = getattr(trial, name)
    path.write_bytes(b"incomplete")
    with pytest.raises(ValueError, match="已有启动记录"):
        trial.preflight(isolated, {})
    with pytest.raises(ValueError, match="已有启动记录"):
        trial.execute(isolated, {}, {}, isolated)
    assert path.read_bytes() == b"incomplete"
    assert not list((isolated / "workflows").glob("flow_*"))


@pytest.mark.parametrize("flag", ["--e", "--retry-startup"])
def test_no_ambiguous_launch_switch_or_historical_override(monkeypatch, isolated, flag):
    from scripts import run_m47_air_coupling as cli
    monkeypatch.setattr(trial, "REVIEW", isolated)
    monkeypatch.setattr(sys, "argv", ["m47", flag])
    with pytest.raises(SystemExit):
        cli.main()
    assert not trial.has_launch_record()


def test_outlet_distinguishes_reverse_face_area_and_mass():
    from scripts.review_m47_air_coupling import outlet_balance
    result = outlet_balance([5., -1., -2., 0.], [2., 1., 2., 5.], 2.)
    assert result == dict(faces=4, reverse_faces=2, reverse_area_fraction=.3, outward_kg_s=5.,
                          inward_kg_s=3., net_outward_kg_s=2., inward_over_outward=.6)
    assert outlet_balance([5.], [1.], 5.)["inward_over_outward"] == 0.


@pytest.mark.parametrize("flux,area,expected", [
    ([5., -2.], [1., 1.], 4.), ([5., -2.], [1.], 3.), ([1.], [0.], 1.),
    ([float("nan")], [1.], 1.), ([-5.], [1.], -5.),
])
def test_reject_invalid_or_unbalanced_outlet_evidence(flux, area, expected):
    from scripts.review_m47_air_coupling import outlet_balance
    with pytest.raises(ValueError):
        outlet_balance(flux, area, expected)


def test_export_preserves_missing_first_change_and_reports_maxima():
    from scripts.review_m47_air_coupling import paired_rows
    run = dict(mesh_fingerprint="a", blocks=synthetic_run()[0]["history"])
    rows = list(paired_rows(trial.aligned_blocks(run, run)))
    assert len(rows) == 8 and [p["method"] for p in rows[:2]] == ["SIMPLE", "Coupled"]
    assert rows[0]["pressure_drop_change_fraction"] is None
    assert rows[3]["iteration"] == 50 and rows[3]["z-velocity_max"] == 2e-4
    assert rows[3]["passed"] is False


def test_saved_residuals_match_transcript_at_printed_precision(tmp_path):
    import h5py
    from scripts.review_m47_air_coupling import check_saved_residuals
    (tmp_path / "fluent.trn").write_text(
        "iter continuity x-velocity y-velocity z-velocity time/iter\n"
        "1 2.3456e-4 2.3456e-4 2.3456e-4 2.3456e-4 0:01:00 0\n", encoding="utf-8")
    with h5py.File(tmp_path / "final.dat.h5", "w") as data:
        for eq in air.EQUATIONS:
            group = data.create_group("results/residuals/phase-1/" + eq)
            group["iterations"] = [1]
            group["data"] = [[2.34561e-4, 1., 2.34561e-4, 0.]]
    assert check_saved_residuals(tmp_path, 1) == 4
    with h5py.File(tmp_path / "final.dat.h5", "r+") as data:
        data["results/residuals/phase-1/z-velocity/data"][0, :] = [2.3457e-4, 1., 2.3457e-4, 0.]
    with pytest.raises(ValueError, match="z-velocity"):
        check_saved_residuals(tmp_path, 1)
