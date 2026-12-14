"""Read-only CFD review. Recheck the two saved runs, then export paired metrics."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coldflow_trial.solver import require
from nozzle_platform import air_coupling_study as trial
from nozzle_platform import air_model as air
from nozzle_platform.workflows import sha256
from scripts.run_m46_air_convergence import _load_platform_defaults


def outlet_balance(flux, areas, net_out):
    """SV_FLUX is positive outward. Report reverse mass separately from face counts."""
    import numpy as np
    flux, areas = np.asarray(flux), np.asarray(areas)
    require(flux.ndim == 1 and flux.size and flux.shape == areas.shape
            and np.isfinite(flux).all() and np.isfinite(areas).all() and (areas > 0).all(),
            "出口面通量或面积无效。")
    inward = flux < 0
    outflow = float(flux[flux > 0].sum())
    backflow = float(-flux[inward].sum())
    require(net_out > 0 and math.isclose(outflow - backflow, net_out, rel_tol=1e-10, abs_tol=1e-16),
            "进出流量差与已审计的净出口流量不一致。")
    return dict(faces=len(flux), reverse_faces=int(inward.sum()),
                reverse_area_fraction=float(areas[inward].sum() / areas.sum()),
                outward_kg_s=outflow, inward_kg_s=backflow, net_outward_kg_s=net_out,
                inward_over_outward=backflow / outflow)


def saved_outlet(folder):
    import h5py
    geometry = air.saved_geometry(folder / "final.cas.h5")
    a, b = geometry["ranges"]["outlet"]
    with h5py.File(folder / "final.dat.h5", "r") as data:
        flux = data["results/1/phase-1/faces/SV_FLUX/1"]
        offset = int(flux.attrs["minId"][0]) - 1
        require(0 <= offset <= a < b <= int(flux.attrs["maxId"][0]), "未保存全部出口面。")
        values = flux[a - offset:b - offset].reshape(-1)
    point = trial._read(folder / "report.json")["history"][-1]
    return outlet_balance(values, geometry["areas"][a:b], -point["mass_flow_kg_s"]["outlet"])


def check_saved_residuals(folder, end):
    """Match Fluent 25.2's saved local histories at the transcript's printed precision."""
    import h5py
    import numpy as np
    log = (folder / "fluent.trn").read_text(encoding="utf-8", errors="replace")
    rows = air.residuals(log, 0, end)
    with h5py.File(folder / "final.dat.h5", "r") as data:
        for name in air.EQUATIONS:
            group = data["results/residuals/phase-1/" + name]
            values = group["data"][()]
            require(np.array_equal(group["iterations"][()], np.arange(1, end + 1))
                    and values.shape == (end, 4) and np.array_equal(values[:, 0], values[:, 2])
                    and all(float(format(v, ".4e")) == rows[i][name]
                            for i, v in enumerate(values[:, 0], 1)), f"{name} 保存残差与原生日志不一致。")
    return end * len(air.EQUATIONS)


def paired_rows(blocks):
    for pair in blocks:
        for method in ("SIMPLE", "Coupled"):
            point = pair[method]
            yield dict(iteration=pair["iteration"], method=method,
                       **{eq + "_max": point["block_maximum_residuals"][eq] for eq in air.EQUATIONS},
                       mass_imbalance_fraction=point["relative_mass_imbalance"],
                       pressure_drop_change_fraction=point["relative_pressure_drop_change"],
                       **{role + "_drop_Pa": value
                          for role, value in point["area_weighted_total_pressure_drop_Pa"].items()},
                       passed=point["criteria_met"])


def plot_blocks(blocks, target):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.ticker import NullLocator
    from matplotlib.font_manager import fontManager

    use_zh = any(f.name == "Microsoft YaHei" for f in fontManager.ttflist)
    with plt.rc_context({"font.family": "Microsoft YaHei" if use_zh else "DejaVu Sans",
                         "font.size": 11, "axes.unicode_minus": False}):
        fig, panels = plt.subplots(2, 2, figsize=(12.4, 7.7), sharex=True)
        fig.subplots_adjust(top=.78, left=.082, right=.976, bottom=.14, hspace=.42, wspace=.18)
        ink = "#193544"
        fig.text(.045, .922, "B0 单喷嘴空气冷流  |  各批次最大残差" if use_zh else
                 "B0 isothermal air  |  Maximum residual per block", color=ink, size=20, weight="bold")
        fig.text(.045, .869, "每 25 步取一次最大值，纵轴为对数刻度。虚线为残差上限 1e-4。" if use_zh else
                 "25 iterations per block, logarithmic scale. Dashed line marks the 1e-4 limit.",
                 color="#476577", size=12)
        steps = [p["iteration"] for p in blocks]
        ticks = steps[::max(1, len(steps) // 5)]
        if steps[-1] - ticks[-1] < 50 and len(ticks) > 1:
            ticks[-1] = steps[-1]
        elif ticks[-1] != steps[-1]:
            ticks.append(steps[-1])
        for ax, eq in zip(panels.flat, air.EQUATIONS):
            ax.set_title(eq, loc="left", fontsize=13, weight="bold", color=ink, pad=8)
            ax.set_yscale("log")
            ax.set_xticks(ticks)
            ax.yaxis.set_minor_locator(NullLocator())
            ax.grid(axis="y", color="#dee7ec", linewidth=.8)
            ax.spines[:].set_visible(False)
            ax.tick_params(colors="#486471", length=0, pad=6)
            ax.axhline(air.CRITERIA["scaled_residuals"][eq], ls=(0, (4, 3)), lw=1.5, color="#ad4d26")
            for scheme, label, color, marker in (
                ("SIMPLE", "M46   SIMPLE", "#385a9a", "o"), ("Coupled", "M47   Coupled", "#008075", "s")
            ):
                values = [p[scheme]["block_maximum_residuals"][eq] for p in blocks]
                require(min(values) > 0, "对数坐标需要正残差。")
                ax.plot(steps, values, color=color, marker=marker, markersize=4, lw=2, label=label)
            ax.margins(y=.14, x=.035)
        handles, labels = panels[0, 0].get_legend_handles_labels()
        fig.legend(handles, labels, loc="upper right", bbox_to_anchor=(.98, .96), frameon=False)
        fig.text(.515, .065, "批次结束时的累计步数" if use_zh else "Iteration at block end",
                 color=ink, ha="center", fontsize=12)
        fig.text(.045, .017, "B0   /   851,424 cells    ·    300 K    ·    1 m/s    ·    GPU    ·    local scaling",
                 color="#527081", size=9)
        fig.savefig(target, dpi=155, facecolor="white")
        plt.close(fig)


def review(root, evidence):
    base = trial._read(evidence / "simple.json")
    comparison = trial._read(evidence / "comparison.json")
    candidate = comparison["coupled"]
    require(comparison["baseline_id"] == trial.BASELINE
            and re.fullmatch(r"m47_air_\d{8}_\d{6}_[0-9a-f]{8}", comparison["run_id"]),
            "审核编号与 M46/M47 不符。")
    results = {}
    for scheme, run_id, recorded in (("SIMPLE", trial.BASELINE, base),
                                      ("Coupled", comparison["run_id"], candidate)):
        folder = root / "workflows" / ("flow_" + run_id)
        job = trial._read(folder / "job.json")
        if scheme == "SIMPLE":
            reference = job
            require(sha256(folder / "report.json") == trial.BASELINE_REPORT_SHA256, "原始 M46 报告已变化。")
        else:
            require(job["study"] == "M47" and job["baseline_run_id"] == trial.BASELINE
                    and all(job[k] == reference[k] for k in ("config", "domain", "mesh")),
                    "M47 的网格或工况与 M46 不一致。")
        require(trial.audit_run(folder, job, scheme) == recorded, f"{scheme} 原始数据与审计记录不一致。")
        results[scheme] = dict(run_id=run_id, outlet=saved_outlet(folder),
                               residuals_verified=check_saved_residuals(folder, recorded["iterations"]))
    pairs = trial.aligned_blocks(base, candidate)
    require(pairs and pairs == comparison["common_blocks"], "没有可核实的完整配对批次。")
    rows = list(paired_rows(pairs))
    with (evidence / "paired_blocks.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    plot_blocks(pairs, evidence / "residuals.png")
    result = dict(runs=results, common_block_count=len(pairs), source_sha256={
        name: sha256(evidence / name) for name in ("simple.json", "comparison.json", "paired_blocks.csv", "residuals.png")})
    trial.study._atomic_write_json(evidence / "outlet_review.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读复核 M46 和 M47 已保存的求解结果，输出同批次数据和出口回流诊断")
    parser.add_argument("evidence", type=Path, help="含 simple.json 和 comparison.json 的 M47 审核子目录")
    args = parser.parse_args()
    print(json.dumps(review(_load_platform_defaults()[0], args.evidence), ensure_ascii=False, indent=2))
