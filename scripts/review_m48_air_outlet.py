"""Read M46/M47 in place. Only export to a fresh offline M48 directory."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import sys
from uuid import uuid4

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nozzle_platform import air_outlet_sections as cuts
from nozzle_platform.air_model import iteration_count
from nozzle_platform.field_maps import section
from nozzle_platform.volume_mesh import require
from nozzle_platform.workflows import sha256


PREVIOUS = ROOT / "outputs/platform_m47_air_coupling_review"
MANIFEST = PREVIOUS / "milestone_review/review_manifest.json"
MANIFEST_SHA = "67ff5b3cc6be7b02dc72a579db67365b1ca65414db09004608203d2e69d5b0f9"
PAIR = "retry_20261213_195401_8ef92f10"
FILES = ("job.json", "configured.json", "report.json", "final.cas.h5", "final.dat.h5")
STATIONS = sorted({4.5, 5., 9.45, 25.8, 48.5, 53.5, 55.5, 56.5, 57.5, 58., 58.4,
                   *range(6, 57, 2)})


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_files(expected):
    for path, digest in expected.items():
        require(sha256(path) == digest, f"历史证据校验失败 {path.name}")


def inputs():
    check_files({MANIFEST: MANIFEST_SHA})
    pinned = read(MANIFEST)["evidence_sha256"]
    expected = {MANIFEST: MANIFEST_SHA}
    for name, digest in pinned.items():
        expected[(ROOT if name.startswith(".local/") else PREVIOUS) / name] = digest
    check_files(expected)
    pair = PREVIOUS / PAIR
    previous = read(pair / "outlet_review.json")["runs"]
    comparison = read(pair / "comparison.json")
    audits = {"SIMPLE": read(pair / "simple.json"), "Coupled": comparison["coupled"]}
    base = Path(read(ROOT / ".local/platform.json")["output_dir"]) / "workflows"
    folders, jobs, reports, boundaries = {}, {}, {}, {}
    for method, audit in audits.items():
        run_id = comparison["baseline_id" if method == "SIMPLE" else "run_id"]
        require(run_id == previous[method]["run_id"] and audit["scheme"] == method
                and audit["iterations"] == 500 and audit["assessment"]["numerical_criteria_met"] is False,
                "M47 对照记录不一致。")
        folder = folders[method] = base / ("flow_" + run_id)
        records = {folder / name: audit["artifact_sha256"][name] for name in FILES}
        check_files(records)
        expected.update(records)
        jobs[method] = read(folder / "job.json")
        config = read(folder / "configured.json")
        boundaries[method] = config["boundary_conditions"]
        report = reports[method] = read(folder / "report.json")
        require(config["methods"]["p_v_coupling"]["flow_scheme"] == method
                and report["iterations_completed"] == iteration_count(folder / "final.dat.h5") == 500
                and report["numerical_criteria_met"] is False, "算例与原报告不一致。")
    require(all(jobs["SIMPLE"][k] == jobs["Coupled"][k] for k in ("config", "domain", "mesh"))
            and audits["SIMPLE"]["mesh_fingerprint"] == audits["Coupled"]["mesh_fingerprint"]
            and reports["SIMPLE"]["air_properties"] == reports["Coupled"]["air_properties"]
            and boundaries["SIMPLE"] == boundaries["Coupled"], "对照工况不一致。")
    config = boundaries["SIMPLE"]["pressure_outlet"]["outlet"]["momentum"]
    return folders, reports, jobs["SIMPLE"]["domain"], config, previous, expected


def check_outlet(outlet, old, point, area, flux, mesh):
    for key in ("faces", "reverse_faces", "reverse_area_fraction", "inward_kg_s", "outward_kg_s"):
        require(math.isclose(old[key], outlet[key], rel_tol=1e-10), f"与 M47 出口诊断不符 {key}")
    require(math.isclose(area*1e-6, point["boundary_area_m2"]["outlet"], rel_tol=1e-10)
            and math.isclose(outlet["area_total_Pa"], point["area_weighted_total_pressure_Pa"]["outlet"],
                             rel_tol=1e-9, abs_tol=1e-12), "出口面积或总压与原报告不符。")
    for role, value in point["mass_flow_kg_s"].items():
        require(math.isclose(-flux[mesh.zones[role]].sum(), value, rel_tol=1e-9, abs_tol=1e-14),
                f"边界通量与原报告不符 {role}")


def analyse():
    folders, reports, domain, config, previous, expected = inputs()
    mesh = cuts.common_mesh(*(folder / "final.cas.h5" for folder in folders.values()))
    info, polygons, area, radius = cuts.geometry(mesh, domain)
    require(info["metal_end_z_mm"] < STATIONS[0] < STATIONS[-1] < info["outlet_z_mm"]
            and info["diameter_mm"] == 84., "截面范围与当前几何不匹配。")
    runs, fields, velocities = {}, {}, {}
    zone = mesh.zones["outlet"]
    for method, folder in folders.items():
        point = reports[method]["history"][-1]
        rho = reports[method]["air_properties"]["density_kg_m3"]
        w, p, face, flux = cuts.read_fields(folder / "final.dat.h5", mesh, rho)
        linked = cuts.linked_to_outlet(mesh, w, flux, info["metal_end_z_mm"])
        fields[method] = w, p, flux, linked
        outlet, velocities[method] = cuts.outlet_metrics(
            flux[zone], area, radius, rho, face, w[mesh.c0[zone]], int(zone.start)+1)
        outlet["z_mm"] = info["outlet_z_mm"]
        check_outlet(outlet, previous[method]["outlet"], point, area.sum(), flux, mesh)
        inlet = sum(value for name, value in point["mass_flow_kg_s"].items() if name.endswith("_inlet"))
        runs[method] = dict(run_id=previous[method]["run_id"], iterations=500,
                            numerical_criteria_met=False, inlet_kg_s=inlet,
                            reported_imbalance_fraction=point["relative_mass_imbalance"],
                            reported_drop_Pa=point["area_weighted_total_pressure_drop_Pa"],
                            linked_cells=int(linked.sum()), outlet=outlet, sections=[],
                            artifact_sha256={name: expected[folder/name] for name in FILES})
    for method, row in cuts.sections(mesh, fields, info, STATIONS):
        runs[method]["sections"].append(row)
    for run in runs.values():
        last = run["sections"][-1]
        require(last["outlet_faces_in_cut"] == last["cut_faces"] == run["outlet"]["faces"]
                and math.isclose(last["cut_net_kg_s"], run["outlet"]["net_kg_s"], rel_tol=1e-10),
                "最末阶梯面未还原完整出口。")
    changed = np.sign(velocities["SIMPLE"]) != np.sign(velocities["Coupled"])
    # Use the same ear-clipped XZ polygons for both fields on the matched mesh.
    source = folders["SIMPLE"]
    plane = section(source / "final.cas.h5", source / "final.dat.h5", physical_model="air-isothermal-v1")
    info["longitudinal_y_mm"] = plane["effective_position_mm"]
    info["longitudinal_polygons"] = len(plane["polygons"])
    axial = {name: w[plane["cell_ids"]-1] for name, (w, *_) in fields.items()}
    longitudinal = plane["polygons"], axial
    check_files(expected)
    result = dict(source_manifest_sha256=MANIFEST_SHA, input_hashes_rechecked=len(expected),
                  geometry=info, outlet_momentum=config, density_kg_m3=rho,
                  changed_face_ids=(np.flatnonzero(changed) + zone.start + 1).tolist(),
                  thresholds_m_s=dict(reverse=0., strong_reverse=-.001),
                  scope="Saved unconverged states only. Geometric W sections and whole-cell "
                        "flux cuts are separate diagnostics. No solver or length variation.",
                  runs=runs)
    return result, polygons, velocities, area, radius, int(zone.start)+1, longitudinal


def table(path, rows):
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    from nozzle_platform.air_outlet_plots import plot_review
    result, polygons, velocities, area, radius, first, longitudinal = analyse()
    runs = result["runs"]
    target = ROOT / "outputs/platform_m48_outlet_review" / (
        "saved_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8])
    target.mkdir(parents=True, exist_ok=False)
    table(target / "sections.csv", [dict(method=m, **r) for m, run in runs.items() for r in run["sections"]])
    table(target / "rings.csv", [dict(method=m, **r) for m, run in runs.items() for r in run["outlet"]["rings"]])
    table(target / "outlet_faces.csv", [dict(face_id=first+i, area_mm2=a, radius_mm=radius[i],
                                            SIMPLE_m_s=velocities["SIMPLE"][i], Coupled_m_s=velocities["Coupled"][i])
                                       for i, a in enumerate(area)])
    plot_review(target, runs, result["geometry"], (polygons, velocities), longitudinal)
    result["output_sha256"] = {p.name: sha256(p) for p in sorted(target.iterdir())}
    (target / "review.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
                                        encoding="utf-8")
    print(target)


if __name__ == "__main__":
    main()
