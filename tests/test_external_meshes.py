"""外部 Fluent HDF5 网格只读导入、核验与边界对应自动化测试。"""

from __future__ import annotations

import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import h5py
import numpy as np
import pytest

from nozzle_platform.external_meshes import ExternalMeshStore, SCOPE_NOTICE, inspect_fluent_hdf5
from nozzle_platform.server import PlatformServer


REAL_115_DIR = Path(r"D:\项目\大创赛\模型\11.5")
REAL_115_MSH = REAL_115_DIR / "fluid-modified.msh.h5"
REAL_115_CAS = REAL_115_DIR / "fluid-modified.cas.h5"


def _create_synthetic_fluent_h5(
    target: Path,
    *,
    origin: str = "ANSYS FLUENT MESHING 2022 R1",
    version: str = "22.1",
    coord_scale: float = 1.0,
) -> Path:
    """构造最小合法 Fluent HDF5 网格/算例结构，用于离线单元测试。"""
    with h5py.File(target, "w") as f:
        settings = f.create_group("settings")
        settings.create_dataset("Origin", data=np.array([origin.encode("utf-8")]))
        settings.create_dataset("Version", data=np.array([version.encode("utf-8")]))

        m = f.create_group("meshes").create_group("1")
        czt = m.create_group("cells").create_group("zoneTopology")
        czt.create_dataset("id", data=np.array([100], dtype=np.int64))
        czt.create_dataset("minId", data=np.array([1], dtype=np.int64))
        czt.create_dataset("maxId", data=np.array([500], dtype=np.int64))
        czt.create_dataset("name", data=np.array([b"fluid-domain"]))

        fzt = m.create_group("faces").create_group("zoneTopology")
        fzt.create_dataset("id", data=np.array([10, 11, 12, 13, 200], dtype=np.int64))
        # 3=wall, 10=velocity-inlet, 10=velocity-inlet, 5=pressure-outlet, 2=interior
        fzt.create_dataset("zoneType", data=np.array([3, 10, 10, 5, 2], dtype=np.int64))
        fzt.create_dataset("minId", data=np.array([1, 101, 121, 141, 161], dtype=np.int64))
        fzt.create_dataset("maxId", data=np.array([100, 120, 140, 160, 1200], dtype=np.int64))
        fzt.create_dataset(
            "name",
            data=np.array([b"chamber-wall;inlet-air;inlet-fuel;outlet-main;interior-fluid"]),
        )

        coords = m.create_group("nodes").create_group("coords")
        pts = np.array(
            [
                [-10.0, -5.0, 0.0],
                [10.0, 5.0, 100.0],
            ],
            dtype=np.float64,
        ) * coord_scale
        coords.create_dataset("1", data=pts)
    return target


def test_inspect_and_store_synthetic_pair_and_mapping(tmp_path: Path):
    msh = _create_synthetic_fluent_h5(tmp_path / "demo.msh.h5", coord_scale=1.0)
    cas = _create_synthetic_fluent_h5(
        tmp_path / "demo.cas.h5",
        origin="ANSYS_FLUENT 22.1 Build 10213",
        coord_scale=0.001,
    )
    store = ExternalMeshStore(tmp_path / "store")

    rec_msh = store.import_file(msh, name="示例网格", notes="合成单元测试")
    assert rec_msh["file_kind"] == "msh"
    assert rec_msh["cell_count"] == 500
    assert rec_msh["face_count"] == 1200
    assert rec_msh["companion_dat_exists"] is False
    assert rec_msh["reused_existing"] is False
    assert rec_msh["scope_notice"] == SCOPE_NOTICE
    # wall 自动默认 wall，但入口和出口必须默认 unassigned，不替用户猜测
    assert rec_msh["mappings"]["10"]["role"] == "wall"
    assert rec_msh["mappings"]["11"]["role"] == "unassigned"
    assert rec_msh["mappings"]["12"]["role"] == "unassigned"
    assert rec_msh["mappings"]["13"]["role"] == "unassigned"
    assert "200" not in rec_msh["mappings"]
    assert rec_msh["mapping_summary"]["ready_for_boundary_binding"] is False
    assert rec_msh["mapping_summary"]["unassigned_inlet_count"] == 2
    assert rec_msh["mapping_summary"]["unassigned_outlet_count"] == 1

    # 同拓扑 .cas.h5 导入后应自动匹配 topology_fingerprint
    rec_cas = store.import_file(cas)
    assert rec_cas["file_kind"] == "cas"
    assert rec_cas["topology_fingerprint"] == rec_msh["topology_fingerprint"]
    assert rec_msh["mesh_id"] in rec_cas["matching_topology_ids"]

    # 更新边界对应
    updated = store.save_mapping(
        rec_msh["mesh_id"],
        {
            "11": {"role": "air_inlet", "note": "外环空气"},
            "12": {"role": "fuel_inlet", "note": "中心氢喷嘴"},
            "13": {"role": "outlet", "note": "主出口"},
        },
        notes="已完成边界确认",
    )
    assert updated["mapping_summary"]["ready_for_boundary_binding"] is True
    assert updated["mapping_summary"]["air_inlet_count"] == 1
    assert updated["mapping_summary"]["fuel_inlet_count"] == 1
    assert updated["mapping_summary"]["outlet_count"] == 1
    assert updated["notes"] == "已完成边界确认"

    # 重复导入同 SHA-256 幂等保留已有边界映射
    reimported = store.import_file(msh, name="示例网格-重命名")
    assert reimported["reused_existing"] is True
    assert reimported["name"] == "示例网格-重命名"
    assert reimported["mappings"]["11"]["role"] == "air_inlet"
    assert reimported["mappings"]["12"]["role"] == "fuel_inlet"


def test_validation_guards_and_corruption_isolation(tmp_path: Path):
    msh = _create_synthetic_fluent_h5(tmp_path / "guard.msh.h5")
    store = ExternalMeshStore(tmp_path / "store")
    rec = store.import_file(msh)

    # 拒绝内部面区、未知面区、非法角色、超长备注
    with pytest.raises(ValueError, match="不属于该网格的有效边界面区"):
        store.save_mapping(rec["mesh_id"], {"200": {"role": "wall"}})
    with pytest.raises(ValueError, match="不属于该网格的有效边界面区"):
        store.save_mapping(rec["mesh_id"], {"999": {"role": "outlet"}})
    with pytest.raises(ValueError, match="边界角色无效"):
        store.save_mapping(rec["mesh_id"], {"11": {"role": "magic_inlet"}})
    with pytest.raises(ValueError, match="长度不能超过"):
        store.save_mapping(rec["mesh_id"], {"11": {"role": "air_inlet", "note": "x" * 121}})

    # 拒绝非绝对路径、非 .msh.h5/.cas.h5 后缀、损坏 HDF5
    with pytest.raises(ValueError, match="绝对路径"):
        inspect_fluent_hdf5("relative/path.msh.h5")
    bad_ext = tmp_path / "wrong.step"
    bad_ext.write_text("dummy", encoding="utf-8")
    with pytest.raises(ValueError, match="仅支持"):
        inspect_fluent_hdf5(bad_ext)
    bad_h5 = tmp_path / "broken.msh.h5"
    bad_h5.write_bytes(b"not an hdf5 file")
    with pytest.raises(ValueError, match="无法读取 Fluent HDF5"):
        inspect_fluent_hdf5(bad_h5)

    # 写入一个损坏的 record.json 目录，验证 catalog 隔离且不影响正常记录
    corrupt_dir = tmp_path / "store" / ("a" * 24)
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "record.json").write_text("{broken json", encoding="utf-8")
    entries = store.catalog()
    by_id = {e["mesh_id"]: e for e in entries}
    assert by_id[rec["mesh_id"]]["available"] is True
    assert by_id["a" * 24]["available"] is False

    # 源文件缺失时拒绝更新映射
    msh.unlink()
    live = store.get(rec["mesh_id"])
    assert live["source_exists"] is False
    with pytest.raises(ValueError, match="源网格文件已缺失"):
        store.save_mapping(rec["mesh_id"], {"11": {"role": "air_inlet"}})


def test_http_api_and_workflow_lock(tmp_path: Path):
    msh = _create_synthetic_fluent_h5(tmp_path / "api_test.msh.h5")
    server = PlatformServer(("127.0.0.1", 0), tmp_path / "platform")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        def request_json(method: str, path: str, body: dict | None = None):
            headers = {"Origin": base}
            data = None
            if body is not None:
                headers["Content-Type"] = "application/json"
                data = json.dumps(body).encode("utf-8")
            req = Request(base + path, data=data, headers=headers, method=method)
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))

        # 静态资源可访问
        with urlopen(base + "/external_meshes.js", timeout=10) as resp:
            assert resp.status == 200
        with urlopen(base + "/external_meshes.css", timeout=10) as resp:
            assert resp.status == 200

        status, empty = request_json("GET", "/api/external-meshes")
        assert status == 200 and empty["entries"] == []

        status, imported = request_json(
            "POST",
            "/api/external-mesh-import",
            {"path": str(msh), "name": "API导入测试"},
        )
        assert status == 200
        mesh_id = imported["mesh_id"]

        status, detail = request_json("GET", f"/api/external-meshes/{mesh_id}")
        assert status == 200 and detail["name"] == "API导入测试"

        status, mapped = request_json(
            "POST",
            "/api/external-mesh-mapping",
            {
                "mesh_id": mesh_id,
                "mappings": {
                    "11": {"role": "air_inlet", "note": "空气"},
                    "12": {"role": "fuel_inlet", "note": "氢气"},
                    "13": {"role": "outlet", "note": "出口"},
                },
            },
        )
        assert status == 200 and mapped["mapping_summary"]["ready_for_boundary_binding"] is True

        # 模拟本机任务锁定时应拒绝导入和修改
        with server.workflows.lock:
            server.workflows.reservation = "fake-lock"
        try:
            with pytest.raises(HTTPError) as exc_info:
                request_json("POST", "/api/external-mesh-import", {"path": str(msh)})
            assert exc_info.value.code == 400
        finally:
            with server.workflows.lock:
                server.workflows.reservation = None
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.skipif(
    not (REAL_115_MSH.is_file() and REAL_115_CAS.is_file()),
    reason="本机不存在 11.5 真实网格文件，跳过只读集成核验。",
)
def test_real_115_meshes_readonly_integration(tmp_path: Path):
    """使用隔离临时目录只读核验 11.5 同学真实提供的 .msh.h5 与 .cas.h5。"""
    store = ExternalMeshStore(tmp_path / "real_115_store")
    rec_msh = store.import_file(REAL_115_MSH, name="11.5 同学网格 (msh)")
    rec_cas = store.import_file(REAL_115_CAS, name="11.5 同学算例 (cas)")

    assert rec_msh["cell_count"] == 1_189_110
    assert rec_msh["face_count"] == 5_869_550
    assert rec_cas["cell_count"] == 1_189_110
    assert rec_cas["face_count"] == 5_869_550
    assert rec_msh["topology_fingerprint"] == rec_cas["topology_fingerprint"]
    assert rec_msh["mesh_id"] in rec_cas["matching_topology_ids"]
    assert rec_msh["companion_dat_exists"] is False
    assert rec_cas["companion_dat_exists"] is False

    # 18 个入口面区 + 3 个出口面区默认全部为待确认
    assert rec_msh["mapping_summary"]["unassigned_inlet_count"] == 18
    assert rec_msh["mapping_summary"]["unassigned_outlet_count"] == 3
    assert rec_msh["mapping_summary"]["ready_for_boundary_binding"] is False
