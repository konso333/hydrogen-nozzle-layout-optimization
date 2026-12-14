"""Offline M48 diagnostics for matched B0 polyhedral case/data files.

Three distinct measurements: piecewise constant W on geometric sections,
oriented flux across a partition of whole cells, and actual outlet flux.
"""
from dataclasses import dataclass

import h5py
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from nozzle_platform.field_profiles import cell_centres
from nozzle_platform.volume_mesh import nozzle_metal_end_zmax, require


@dataclass
class Mesh:
    xyz: np.ndarray  # mm
    nodes: np.ndarray
    offsets: np.ndarray
    c0: np.ndarray
    c1: np.ndarray  # interior faces first, no boundary padding
    zones: dict
    zc: np.ndarray

    def face_nodes(self, faces):
        start, end = self.offsets[faces.start], self.offsets[faces.stop]
        return self.xyz[self.nodes[start:end]]


def common_mesh(first, second):
    """Require identical coordinates, face indices and ownership before sharing cuts."""
    with h5py.File(first, "r") as a, h5py.File(second, "r") as b:
        def shared(name):
            key = "meshes/1/" + name
            data = a[key][()]
            require(np.array_equal(data, b[key][()]), f"两份网格不一致 {name}")
            return data

        names = shared("faces/zoneTopology/name")[0].decode().split(";")
        starts = shared("faces/zoneTopology/minId").astype(int) - 1
        ends = shared("faces/zoneTopology/maxId").astype(int)
        types = shared("faces/zoneTopology/zoneType")
        require(names == ["interior", "oxidizer_inlet", "fuel_inlet", "outlet", "wall"]
                and list(types) == [2, 10, 10, 5, 3] and starts[0] == 0
                and np.array_equal(starts[1:], ends[:-1]), "不支持的边界类型或面编号。")
        zones = {name: slice(i, j) for name, i, j in zip(names, starts, ends)}
        xyz = shared("nodes/coords/1") * 1000
        nodes = shared("faces/nodes/1/nodes").astype(np.int32) - 1
        counts = shared("faces/nodes/1/nnodes")
        offsets = np.r_[0, np.cumsum(counts, dtype=np.int64)]
        c0 = shared("faces/c0/1").astype(np.int32) - 1
        c1 = shared("faces/c1/1").astype(np.int32) - 1
        size = int(shared("cells/zoneTopology/maxId").max())
        require(np.isfinite(xyz).all() and nodes.min() >= 0 and nodes.max() < len(xyz)
                and counts.min() >= 3 and offsets[-1] == len(nodes)
                and len(c0) == len(counts) == ends[-1] and len(c1) == ends[0]
                and min(c0.min(), c1.min()) >= 0 and max(c0.max(), c1.max()) < size,
                "网格索引无效。")
    centres, _ = cell_centres(first)
    return Mesh(xyz, nodes, offsets, c0, c1, zones, centres[:, 2] * 1000)


def polygon_metrics(xy):
    """Unsigned area and signed-moment centroid, independent of face winding."""
    other = np.roll(xy, -1, axis=0)
    cross = xy[:, 0] * other[:, 1] - xy[:, 1] * other[:, 0]
    twice = cross.sum()
    require(abs(twice) > 1e-12, "退化出口面。")
    return abs(twice) / 2, (cross @ (xy + other)) / (3 * twice)


def geometry(mesh, domain):
    cfg = domain["config"]
    z, r = cfg["outlet_z_mm"], cfg["chamber_radius_mm"]
    z0 = cfg["chamber_start_z_mm"]
    end = round(nozzle_metal_end_zmax(domain), 5)
    outlet = mesh.zones["outlet"]
    points = mesh.face_nodes(outlet)
    wall = mesh.face_nodes(mesh.zones["wall"])
    inside = np.linalg.norm(wall[:, :2], axis=1) < r / 2
    tip = float(wall[inside, 2].max())
    require(domain["coordinates_mm"] == [[0., 0.]] and abs(z0 + cfg["chamber_length_mm"] - z) < 1e-6
            and abs(tip - end) < 1e-5 and z > end and np.max(abs(points[:, 2] - z)) < 1e-6,
            "单喷嘴金属端点或出口位置与原始几何不符。")
    polygons = [mesh.xyz[mesh.nodes[i:j], :2] for i, j in
                zip(mesh.offsets[outlet], mesh.offsets[outlet.start+1:outlet.stop+1])]
    areas, centres = zip(*(polygon_metrics(poly) for poly in polygons))
    areas = np.asarray(areas)
    radii = np.linalg.norm(centres, axis=1)
    require(abs(areas.sum() / cfg["outlet_area_mm2"] - 1) < .01 and radii.max() <= r,
            "出口面积或半径异常。")
    info = dict(chamber_start_z_mm=z0, chamber_length_mm=cfg["chamber_length_mm"],
                diameter_mm=2*r, metal_end_z_mm=end, mesh_inner_wall_end_z_mm=tip,
                outlet_z_mm=z, clear_length_mm=z-end, clear_over_diameter=(z-end)/(2*r),
                outlet_cad_mm2=cfg["outlet_area_mm2"], outlet_mesh_mm2=float(areas.sum()),
                mesh_outlet_z_range_mm=[float(points[:, 2].min()), float(points[:, 2].max())],
                owner_z_range_mm=[float(f(mesh.zc[mesh.c0[outlet]])) for f in (np.min, np.max)])
    return info, polygons, areas, radii


def plane_areas(mesh, faces, z):
    """Accumulate oriented polygon edge integrals from intersections of face fans.

    Classify points on the plane with the lower half. A common interior face
    contributes opposite signed edges to its two cells. Check closure per cell.
    """
    ntri = mesh.offsets[faces+1] - mesh.offsets[faces] - 2
    face = np.repeat(faces, ntri)
    anchor = mesh.offsets[face]
    j = anchor + 1 + np.arange(len(face)) - np.repeat(ntri.cumsum() - ntri, ntri)
    tri = mesh.xyz[mesh.nodes[np.column_stack((anchor, j, j+1))]]
    high = tri[:, :, 2] > z
    cut = high.any(axis=1) & ~high.all(axis=1)
    tri, face, high = tri[cut], face[cut], high[cut].astype(int)
    require(len(face), "截面没有与网格相交。")
    steps = np.roll(high, -1, axis=1) - high

    def hit(edge):
        rows = np.arange(len(edge))
        start = tri[rows, edge]
        delta = tri[rows, (edge + 1) % 3] - start
        t = (z - start[:, 2]) / delta[:, 2]
        return start[:, :2] + t[:, None] * delta[:, :2]

    a, b = hit(steps.argmax(axis=1)), hit(steps.argmin(axis=1))
    inner = face < len(mesh.c1)
    ids = np.r_[mesh.c0[face], mesh.c1[face[inner]]]
    cells, index = np.unique(ids, return_inverse=True)

    def integrate(values):
        return np.bincount(index, weights=np.r_[values, -values[inner]])

    error = max(np.max(abs(integrate(d))) for d in (b - a).T)
    area = integrate(.5 * (a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0]))
    require(error < 1e-7 and min(area.max(), -area.min()) < 1e-7, "截面未闭合或面方向异常。")
    take = abs(area) > 1e-12
    return cells[take], abs(area[take]), float(error)


def flux_cut(mesh, z):
    """Outward from the upstream set. Include outlet faces it already owns."""
    left = mesh.zc <= z
    a, b = left[mesh.c0[:len(mesh.c1)]], left[mesh.c1]
    interior = np.flatnonzero(a != b)
    outlet = mesh.zones["outlet"]
    extra = np.flatnonzero(left[mesh.c0[outlet]]) + outlet.start
    return np.r_[interior, extra], np.r_[np.where(a[interior], 1, -1), np.ones(len(extra))], len(extra)


def linked_to_outlet(mesh, w, flux, end):
    """Face-connected W<0 cells downstream of metal, seeded by inward outlet flux."""
    negative = (w < 0) & (mesh.zc >= end)
    a, b = mesh.c0[:len(mesh.c1)], mesh.c1
    keep = negative[a] & negative[b]
    graph = coo_matrix((np.ones(keep.sum(), dtype=np.int8), (a[keep], b[keep])),
                       shape=(len(w), len(w)))
    _, labels = connected_components(graph, directed=False)
    outlet = mesh.zones["outlet"]
    owners = mesh.c0[outlet][flux[outlet] < 0]
    seeds = np.unique(labels[owners[negative[owners]]])
    return negative & np.isin(labels, seeds)


def field(group, name, span):
    ds = group["SV_" + name + "/1"]
    offset = int(ds.attrs["minId"][0]) - 1
    require(offset <= span.start < span.stop <= offset + len(ds) == int(ds.attrs["maxId"][0]),
            f"保存场编号缺失 {name}")
    values = ds[span.start-offset:span.stop-offset]
    require(values.ndim == 1 and np.isfinite(values).all(), f"非有限或非标量场 {name}")
    return values


def read_fields(path, mesh, rho):
    with h5py.File(path, "r") as data:
        g = data["results/1/phase-1"]
        cells = slice(0, len(mesh.zc))
        require(np.allclose(field(g["cells"], "DENSITY", cells), rho, rtol=1e-10, atol=0),
                "空气密度与报告不符。")
        w, p = (field(g["cells"], k, cells) for k in ("W", "P"))
        outlet = {k: field(g["faces"], k, mesh.zones["outlet"]) for k in ("U", "V", "W", "P")}
        flux = field(g["faces"], "FLUX", slice(0, len(mesh.c0)))
        require(not np.any(flux[mesh.zones["wall"]]), "壁面存在质量通量。")
        return w, p, outlet, flux


def split_flux(values):
    return float(values[values > 0].sum()), float(-values[values < 0].sum())


def outlet_metrics(flux, area, radius, rho, face, owner_w, first_id):
    forward, reverse = flux > 0, flux < 0
    out, back = split_flux(flux)
    require(out > back > 0 and (area > 0).all(), "这两份末态应同时有回流和净出流。")
    velocity = flux / (rho * area * 1e-6)
    total = face["P"] + .5*rho*sum(face[k]**2 for k in ("U", "V", "W"))
    strong = velocity < -.001
    rings = []
    for lo in range(0, 42, 5):
        hi = min(lo+5, 42)
        mask = (radius >= lo) & (radius < hi)
        pos, neg = split_flux(flux[mask])
        rings.append(dict(r_min_mm=lo, r_max_mm=hi, faces=int(mask.sum()),
                          reverse_faces=int((mask & reverse).sum()), area_mm2=float(area[mask].sum()),
                          outward_kg_s=pos, inward_kg_s=neg))
    require(sum(row["faces"] for row in rings) == len(area), "径向分组未覆盖全部面。")
    wrong = np.flatnonzero(np.sign(flux) != np.sign(face["W"]))
    return dict(faces=len(area), reverse_faces=int(reverse.sum()), outward_kg_s=out,
                inward_kg_s=back, net_kg_s=out-back, inward_over_outward=back/out,
                reverse_area_fraction=float(area[reverse].sum()/area.sum()),
                strong_reverse_area_fraction=float(area[strong].sum()/area.sum()),
                strong_inward_fraction=float(-flux[strong].sum()/back),
                core_outward_fraction=float(flux[forward & (radius < 10)].sum()/out),
                outer_inward_fraction=float(-flux[reverse & (radius >= 15)].sum()/back),
                w_estimated_net_kg_s=float(rho*1e-6*np.dot(area, face["W"])),
                w_sign_mismatch_ids=(wrong+first_id).tolist(),
                max_face_owner_w_delta_m_s=float(abs(face["W"]-owner_w).max()),
                area_static_Pa=float(np.average(face["P"], weights=area)),
                area_total_Pa=float(np.average(total, weights=area)),
                outward_area_total_Pa=float(np.average(total[forward], weights=area[forward])),
                outward_mass_total_Pa=float(np.average(total[forward], weights=flux[forward])),
                rings=rings), velocity


def sections(mesh, fields, geometry_info, stations):
    """Share cut geometry across both fields. Never use cell W for mass closure."""
    node_z = mesh.xyz[mesh.nodes, 2]
    low = np.minimum.reduceat(node_z, mesh.offsets[:-1])
    high = np.maximum.reduceat(node_z, mesh.offsets[:-1])
    del node_z
    for role in ("oxidizer_inlet", "fuel_inlet"):
        require(mesh.zc[mesh.c0[mesh.zones[role]]].max() < min(stations), "截面上游未包含所有入口。")
    for z in stations:
        faces = np.flatnonzero((low <= z) & (high > z))
        ids, area, error = plane_areas(mesh, faces, z)
        require(abs(area.sum()/geometry_info["outlet_cad_mm2"]-1) < .01, "截面面积异常。")
        crossing, sign, extra = flux_cut(mesh, z)
        for method, (w, p, flux, linked) in fields.items():
            out, back = split_flux(flux[crossing]*sign)
            yield method, dict(z_mm=z, cells=len(ids), area_mm2=float(area.sum()),
                               closure_mm=error,
                               reverse_area_fraction=float(area[w[ids] < 0].sum()/area.sum()),
                               linked_reverse_area_fraction=float(area[linked[ids]].sum()/area.sum()),
                               strong_reverse_area_fraction=float(area[w[ids] < -.001].sum()/area.sum()),
                               min_w_m_s=float(w[ids].min()), max_w_m_s=float(w[ids].max()),
                               area_static_Pa=float(np.average(p[ids], weights=area)),
                               cut_faces=len(crossing), outlet_faces_in_cut=extra,
                               cut_outward_kg_s=out, cut_inward_kg_s=back, cut_net_kg_s=out-back)
