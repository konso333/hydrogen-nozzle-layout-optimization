"""外部 Fluent HDF5 网格/算例（.msh.h5 / .cas.h5）只读核验、登记与边界对应。"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import uuid

import h5py
import numpy as np


SCHEMA_VERSION = 1
DISPLAY_LIMIT = 100
MAX_NAME_LENGTH = 80
MAX_RECORD_NOTES_LENGTH = 400
MAX_ZONE_NOTE_LENGTH = 120
HASH_CHUNK_BYTES = 4 * 1024 * 1024
COORD_CHUNK_ROWS = 500_000
MESH_ID_PATTERN = re.compile(r"^[0-9a-f]{24}$")

SCOPE_NOTICE = (
    "仅完成外部网格只读结构核验与边界角色登记，不代表 Fluent 2025 R2 原生求解兼容性、"
    "数值收敛或网格独立性已通过。"
)
BOUNDS_UNIT_NOTE = (
    "原始坐标范围未做自动单位换算（.msh.h5 常为 mm，.cas.h5 常为 m，请结合原几何模型核对）。"
)

# Fluent HDF5 面区 zoneType 整数编码映射
FLUENT_ZONE_TYPES: dict[int, str] = {
    2: "interior",
    3: "wall",
    4: "pressure-inlet",
    5: "pressure-outlet",
    7: "symmetry",
    8: "periodic-shadow",
    9: "pressure-far-field",
    10: "velocity-inlet",
    12: "periodic",
    14: "fan",
    20: "mass-flow-inlet",
    24: "interface",
    31: "parent",
    36: "outflow",
    37: "axis",
}

INTERNAL_ZONE_TYPES = frozenset({"interior", "parent"})
INLET_ZONE_TYPES = frozenset(
    {"velocity-inlet", "mass-flow-inlet", "pressure-inlet", "pressure-far-field"}
)
OUTLET_ZONE_TYPES = frozenset({"pressure-outlet", "outflow"})

BOUNDARY_ROLES: tuple[str, ...] = (
    "unassigned",
    "air_inlet",
    "fuel_inlet",
    "outlet",
    "wall",
    "symmetry",
    "interface",
    "ignored",
)
BOUNDARY_ROLE_SET = frozenset(BOUNDARY_ROLES)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _decode_scalar(raw) -> str:
    """将 HDF5 标量或单元素数组安全解码为字符串。"""
    if raw is None:
        return ""
    if isinstance(raw, np.ndarray):
        if raw.size == 0:
            return ""
        raw = raw.flat[0]
    if isinstance(raw, (bytes, bytearray, np.bytes_)):
        return bytes(raw).decode("utf-8", errors="replace").strip("\x00").strip()
    return str(raw).strip()


def _decode_zone_names(raw) -> list[str]:
    """解析 Fluent HDF5 zoneTopology/name（常见为分号分隔的单字节串）。"""
    text = _decode_scalar(raw)
    if not text:
        return []
    return [part.strip() for part in text.split(";")]


def _detect_file_kind(path: Path) -> str:
    lower = path.name.lower()
    if lower.endswith(".msh.h5"):
        return "msh"
    if lower.endswith(".cas.h5"):
        return "cas"
    raise ValueError("仅支持 Fluent HDF5 网格或算例文件（.msh.h5 / .cas.h5）。")


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _default_role_for_zone_type(zone_type_name: str) -> str:
    """仅对壁面/对称面/交界面给默认角色；入口与出口一律保持待确认，不替用户猜测。"""
    if zone_type_name == "wall":
        return "wall"
    if zone_type_name == "symmetry":
        return "symmetry"
    if zone_type_name == "interface":
        return "interface"
    return "unassigned"


def _compute_bounds(nodes_group) -> dict | None:
    """分块遍历节点坐标数据集，计算原始 XYZ 包围盒。"""
    if "coords" not in nodes_group:
        return None
    coords_group = nodes_group["coords"]
    mins = np.array([math.inf, math.inf, math.inf], dtype=np.float64)
    maxs = np.array([-math.inf, -math.inf, -math.inf], dtype=np.float64)
    total_nodes = 0
    for key in sorted(coords_group.keys()):
        dataset = coords_group[key]
        if not isinstance(dataset, h5py.Dataset) or dataset.ndim != 2 or dataset.shape[1] < 3:
            continue
        rows = int(dataset.shape[0])
        if rows <= 0:
            continue
        total_nodes += rows
        for start in range(0, rows, COORD_CHUNK_ROWS):
            block = np.asarray(dataset[start : start + COORD_CHUNK_ROWS, :3], dtype=np.float64)
            if not np.all(np.isfinite(block)):
                raise ValueError("网格节点坐标包含非有限数值（NaN 或 Inf）。")
            mins = np.minimum(mins, block.min(axis=0))
            maxs = np.maximum(maxs, block.max(axis=0))
    if total_nodes == 0:
        return None
    return {
        "node_count": total_nodes,
        "min": [round(float(v), 6) for v in mins],
        "max": [round(float(v), 6) for v in maxs],
        "span": [round(float(maxs[i] - mins[i]), 6) for i in range(3)],
        "unit_note": BOUNDS_UNIT_NOTE,
    }


def inspect_fluent_hdf5(path: str | Path) -> dict:
    """只读核验本机 Fluent .msh.h5 / .cas.h5 文件，返回结构与拓扑摘要。"""
    source = Path(path)
    if not str(path).strip():
        raise ValueError("请提供本机 .msh.h5 或 .cas.h5 文件路径。")
    if not source.is_absolute():
        raise ValueError("请提供完整的本机绝对路径（例如 D:\\...\\mesh.msh.h5）。")
    if not source.exists() or not source.is_file():
        raise ValueError(f"找不到指定的外部网格文件：{source}")
    resolved = source.resolve()
    file_kind = _detect_file_kind(resolved)
    sha256, file_size = _sha256_file(resolved)

    try:
        with h5py.File(resolved, "r") as handle:
            if "meshes" not in handle or "1" not in handle["meshes"]:
                raise ValueError("HDF5 文件缺少 meshes/1 结构，不是受支持的 Fluent 网格/算例文件。")
            mesh = handle["meshes"]["1"]
            if "faces" not in mesh or "zoneTopology" not in mesh["faces"]:
                raise ValueError("HDF5 文件缺少面区拓扑（meshes/1/faces/zoneTopology）。")
            if "cells" not in mesh or "zoneTopology" not in mesh["cells"]:
                raise ValueError("HDF5 文件缺少单元区拓扑（meshes/1/cells/zoneTopology）。")

            origin = ""
            fluent_version = ""
            if "settings" in handle:
                settings = handle["settings"]
                if "Origin" in settings:
                    origin = _decode_scalar(settings["Origin"][()])
                if "Version" in settings:
                    fluent_version = _decode_scalar(settings["Version"][()])

            # 解析体单元区
            czt = mesh["cells"]["zoneTopology"]
            cell_ids = [int(v) for v in np.atleast_1d(czt["id"][()]).tolist()]
            cell_mins = [int(v) for v in np.atleast_1d(czt["minId"][()]).tolist()]
            cell_maxs = [int(v) for v in np.atleast_1d(czt["maxId"][()]).tolist()]
            cell_names = _decode_zone_names(czt["name"][()]) if "name" in czt else []
            if not (len(cell_ids) == len(cell_mins) == len(cell_maxs)):
                raise ValueError("单元区拓扑数组长度不一致。")
            cell_zones = []
            cell_count = 0
            for idx, zone_id in enumerate(cell_ids):
                count = cell_maxs[idx] - cell_mins[idx] + 1
                if count <= 0:
                    raise ValueError(f"单元区 {zone_id} 范围无效。")
                cell_count += count
                name = cell_names[idx] if idx < len(cell_names) and cell_names[idx] else f"cell-zone-{zone_id}"
                cell_zones.append(
                    {
                        "zone_id": zone_id,
                        "name": name,
                        "min_id": cell_mins[idx],
                        "max_id": cell_maxs[idx],
                        "cell_count": count,
                    }
                )

            # 解析面区
            fzt = mesh["faces"]["zoneTopology"]
            face_ids = [int(v) for v in np.atleast_1d(fzt["id"][()]).tolist()]
            face_types = [int(v) for v in np.atleast_1d(fzt["zoneType"][()]).tolist()]
            face_mins = [int(v) for v in np.atleast_1d(fzt["minId"][()]).tolist()]
            face_maxs = [int(v) for v in np.atleast_1d(fzt["maxId"][()]).tolist()]
            face_names = _decode_zone_names(fzt["name"][()]) if "name" in fzt else []
            if not (len(face_ids) == len(face_types) == len(face_mins) == len(face_maxs)):
                raise ValueError("面区拓扑数组长度不一致。")
            if not face_ids:
                raise ValueError("未检测到任何面区。")

            zones = []
            for idx, zone_id in enumerate(face_ids):
                count = face_maxs[idx] - face_mins[idx] + 1
                if count <= 0:
                    raise ValueError(f"面区 {zone_id} 的面范围无效。")
                type_code = face_types[idx]
                type_name = FLUENT_ZONE_TYPES.get(type_code, f"unknown-{type_code}")
                name = face_names[idx] if idx < len(face_names) and face_names[idx] else f"zone-{zone_id}"
                zones.append(
                    {
                        "zone_id": zone_id,
                        "name": name,
                        "zone_type_code": type_code,
                        "zone_type_name": type_name,
                        "min_id": face_mins[idx],
                        "max_id": face_maxs[idx],
                        "face_count": count,
                        "is_internal": type_name in INTERNAL_ZONE_TYPES,
                    }
                )

            face_count = max(face_maxs)
            bounds = _compute_bounds(mesh["nodes"]) if "nodes" in mesh else None
    except ValueError:
        raise
    except (OSError, KeyError, TypeError) as exc:
        raise ValueError(f"无法读取 Fluent HDF5 文件（文件可能损坏或格式不受支持）：{exc}") from exc

    # 检查是否存在同名 .dat.h5
    stem = resolved.name[:-7]  # 去掉 .msh.h5 或 .cas.h5
    companion_dat = resolved.with_name(f"{stem}.dat.h5")
    companion_dat_exists = companion_dat.is_file()

    # 计算跨 .msh.h5 / .cas.h5 稳定一致的拓扑指纹
    signature_payload = {
        "cell_count": cell_count,
        "face_count": face_count,
        "zones": sorted(
            [
                [z["name"], z["zone_type_name"], z["face_count"]]
                for z in zones
            ]
        ),
    }
    topology_fingerprint = hashlib.sha256(
        json.dumps(signature_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "mesh_id": sha256[:24],
        "sha256": sha256,
        "file_size_bytes": file_size,
        "file_kind": file_kind,
        "source_path": str(resolved),
        "source_filename": resolved.name,
        "origin": origin,
        "fluent_version": fluent_version,
        "cell_count": cell_count,
        "cell_zones": cell_zones,
        "face_count": face_count,
        "zones": zones,
        "bounds": bounds,
        "companion_dat_exists": companion_dat_exists,
        "topology_fingerprint": topology_fingerprint,
    }


def _summarize_mapping(zones: list[dict], mappings: dict[str, dict]) -> dict:
    boundary_zones = [z for z in zones if not z["is_internal"]]
    mapped_count = 0
    unassigned_inlet_count = 0
    unassigned_outlet_count = 0
    air_inlet_count = 0
    fuel_inlet_count = 0
    outlet_count = 0
    wall_count = 0
    other_assigned_count = 0

    for zone in boundary_zones:
        key = str(zone["zone_id"])
        entry = mappings.get(key, {"role": "unassigned", "note": ""})
        role = entry.get("role", "unassigned")
        if role != "unassigned":
            mapped_count += 1
        if role == "air_inlet":
            air_inlet_count += 1
        elif role == "fuel_inlet":
            fuel_inlet_count += 1
        elif role == "outlet":
            outlet_count += 1
        elif role == "wall":
            wall_count += 1
        elif role in {"symmetry", "interface", "ignored"}:
            other_assigned_count += 1

        if role == "unassigned":
            if zone["zone_type_name"] in INLET_ZONE_TYPES:
                unassigned_inlet_count += 1
            elif zone["zone_type_name"] in OUTLET_ZONE_TYPES:
                unassigned_outlet_count += 1

    ready = (
        unassigned_inlet_count == 0
        and unassigned_outlet_count == 0
        and (air_inlet_count + fuel_inlet_count) > 0
        and outlet_count > 0
    )
    return {
        "boundary_zone_count": len(boundary_zones),
        "mapped_count": mapped_count,
        "unassigned_count": len(boundary_zones) - mapped_count,
        "unassigned_inlet_count": unassigned_inlet_count,
        "unassigned_outlet_count": unassigned_outlet_count,
        "air_inlet_count": air_inlet_count,
        "fuel_inlet_count": fuel_inlet_count,
        "outlet_count": outlet_count,
        "wall_count": wall_count,
        "other_assigned_count": other_assigned_count,
        "ready_for_boundary_binding": ready,
        "status": "mapped" if ready else "pending_mapping",
    }


def _clean_text(value, *, max_length: int, field_label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field_label}必须是文本。")
    text = value.strip()
    if len(text) > max_length:
        raise ValueError(f"{field_label}长度不能超过 {max_length} 个字符。")
    return text


def _validate_mesh_id(mesh_id) -> str:
    if not isinstance(mesh_id, str) or not MESH_ID_PATTERN.match(mesh_id):
        raise ValueError("外部网格编号无效。")
    return mesh_id


def _atomic_write_json(target: Path, payload: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    try:
        with tmp.open("wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


class ExternalMeshStore:
    """管理已登记外部 Fluent 网格记录与边界角色映射的本地存储。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    def _record_path(self, mesh_id: str) -> Path:
        return self.root / mesh_id / "record.json"

    def _check_source_live(self, record: dict, *, verify_hash: bool = False) -> dict:
        source = Path(record["source_path"])
        exists = source.is_file()
        size_match = False
        hash_match = None
        if exists:
            try:
                size_match = source.stat().st_size == int(record["file_size_bytes"])
                if verify_hash and size_match:
                    digest, _ = _sha256_file(source)
                    hash_match = digest == record["sha256"]
            except OSError:
                exists = False
                size_match = False
        return {
            "source_exists": exists,
            "source_size_match": size_match,
            "source_hash_match": hash_match,
        }

    def _load_raw_record(self, mesh_id: str) -> dict:
        path = self._record_path(mesh_id)
        if not path.is_file():
            raise ValueError(f"未找到外部网格记录：{mesh_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"外部网格记录文件损坏：{exc}") from exc
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("外部网格记录格式无效或版本不兼容。")
        required = {
            "mesh_id",
            "name",
            "sha256",
            "file_size_bytes",
            "file_kind",
            "source_path",
            "cell_count",
            "face_count",
            "zones",
            "mappings",
            "topology_fingerprint",
        }
        if not required.issubset(data.keys()) or data["mesh_id"] != mesh_id:
            raise ValueError("外部网格记录缺少必要字段或编号不匹配。")
        return data

    def _decorate_record(self, record: dict, all_records: dict[str, dict] | None = None, *, verify_hash: bool = False) -> dict:
        live = self._check_source_live(record, verify_hash=verify_hash)
        matching_ids = []
        if all_records is not None:
            fp = record["topology_fingerprint"]
            matching_ids = sorted(
                other_id
                for other_id, other in all_records.items()
                if other_id != record["mesh_id"] and other.get("topology_fingerprint") == fp
            )
        summary = _summarize_mapping(record["zones"], record["mappings"])
        enriched = dict(record)
        enriched.update(live)
        enriched["available"] = True
        enriched["matching_topology_ids"] = matching_ids
        enriched["mapping_summary"] = summary
        enriched["scope_notice"] = SCOPE_NOTICE
        enriched["allowed_roles"] = list(BOUNDARY_ROLES)
        return enriched

    def _scan_valid_records(self) -> tuple[dict[str, dict], list[dict]]:
        valid: dict[str, dict] = {}
        corrupted: list[dict] = []
        if not self.root.exists():
            return valid, corrupted
        for child in sorted(self.root.iterdir()):
            if not child.is_dir():
                continue
            mesh_id = child.name
            if not MESH_ID_PATTERN.match(mesh_id):
                continue
            try:
                valid[mesh_id] = self._load_raw_record(mesh_id)
            except ValueError as exc:
                corrupted.append(
                    {
                        "mesh_id": mesh_id,
                        "name": f"损坏记录 ({mesh_id[:8]})",
                        "available": False,
                        "error": str(exc),
                        "updated_at": "",
                    }
                )
        return valid, corrupted

    def catalog(self) -> list[dict]:
        """返回全部已登记外部网格摘要（含同拓扑匹配与源文件状态），按更新时间倒序。"""
        with self.lock:
            valid, corrupted = self._scan_valid_records()
            entries = []
            for record in valid.values():
                full = self._decorate_record(record, valid, verify_hash=False)
                entries.append(
                    {
                        "mesh_id": full["mesh_id"],
                        "name": full["name"],
                        "available": True,
                        "file_kind": full["file_kind"],
                        "source_path": full["source_path"],
                        "source_filename": full["source_filename"],
                        "source_exists": full["source_exists"],
                        "source_size_match": full["source_size_match"],
                        "file_size_bytes": full["file_size_bytes"],
                        "sha256_short": full["sha256"][:12],
                        "origin": full["origin"],
                        "fluent_version": full["fluent_version"],
                        "cell_count": full["cell_count"],
                        "face_count": full["face_count"],
                        "topology_fingerprint": full["topology_fingerprint"],
                        "matching_topology_ids": full["matching_topology_ids"],
                        "companion_dat_exists": full["companion_dat_exists"],
                        "mapping_summary": full["mapping_summary"],
                        "notes": full["notes"],
                        "created_at": full["created_at"],
                        "updated_at": full["updated_at"],
                    }
                )
            entries.sort(key=lambda item: (item["updated_at"], item["mesh_id"]), reverse=True)
            entries.extend(corrupted)
            return entries[:DISPLAY_LIMIT]

    def get(self, mesh_id: str, *, verify_hash: bool = False) -> dict:
        """获取单条外部网格完整记录与实时源文件状态。"""
        clean_id = _validate_mesh_id(mesh_id)
        with self.lock:
            valid, _ = self._scan_valid_records()
            if clean_id not in valid:
                # 触发精确错误提示（缺失或损坏）
                self._load_raw_record(clean_id)
            return self._decorate_record(valid[clean_id], valid, verify_hash=verify_hash)

    def import_file(self, path: str | Path, *, name: str | None = None, notes: str | None = None) -> dict:
        """只读核验本机 .msh.h5 / .cas.h5 并原子登记；同 SHA-256 幂等保留已有边界映射。"""
        clean_name = _clean_text(name, max_length=MAX_NAME_LENGTH, field_label="记录名称")
        clean_notes = _clean_text(notes, max_length=MAX_RECORD_NOTES_LENGTH, field_label="备注")
        inspected = inspect_fluent_hdf5(path)
        mesh_id = inspected["mesh_id"]
        now = _utc_now()

        with self.lock:
            existing = None
            record_path = self._record_path(mesh_id)
            if record_path.is_file():
                # 若同哈希目录已损坏，拒绝静默覆盖，提示用户先核查
                existing = self._load_raw_record(mesh_id)

            if existing is not None:
                mappings = existing["mappings"]
                final_name = clean_name or existing["name"]
                final_notes = clean_notes if notes is not None else existing.get("notes", "")
                created_at = existing.get("created_at", now)
                reused_existing = True
            else:
                mappings = {
                    str(zone["zone_id"]): {
                        "role": _default_role_for_zone_type(zone["zone_type_name"]),
                        "note": "",
                    }
                    for zone in inspected["zones"]
                    if not zone["is_internal"]
                }
                final_name = clean_name or inspected["source_filename"]
                final_notes = clean_notes
                created_at = now
                reused_existing = False

            record = {
                "schema_version": SCHEMA_VERSION,
                "mesh_id": mesh_id,
                "name": final_name,
                "notes": final_notes,
                "created_at": created_at,
                "updated_at": now,
                "sha256": inspected["sha256"],
                "file_size_bytes": inspected["file_size_bytes"],
                "file_kind": inspected["file_kind"],
                "source_path": inspected["source_path"],
                "source_filename": inspected["source_filename"],
                "origin": inspected["origin"],
                "fluent_version": inspected["fluent_version"],
                "cell_count": inspected["cell_count"],
                "cell_zones": inspected["cell_zones"],
                "face_count": inspected["face_count"],
                "zones": inspected["zones"],
                "bounds": inspected["bounds"],
                "companion_dat_exists": inspected["companion_dat_exists"],
                "topology_fingerprint": inspected["topology_fingerprint"],
                "mappings": mappings,
            }
            _atomic_write_json(record_path, record)
            valid, _ = self._scan_valid_records()
            decorated = self._decorate_record(record, valid, verify_hash=False)
            decorated["reused_existing"] = reused_existing
            return decorated

    def save_mapping(self, mesh_id: str, mappings: dict, *, notes: str | None = None) -> dict:
        """校验并原子保存外部网格的边界角色对应。"""
        clean_id = _validate_mesh_id(mesh_id)
        if not isinstance(mappings, dict) or not mappings:
            raise ValueError("请提供非空的边界对应映射（mappings）。")
        clean_notes = None
        if notes is not None:
            clean_notes = _clean_text(notes, max_length=MAX_RECORD_NOTES_LENGTH, field_label="备注")

        with self.lock:
            record = self._load_raw_record(clean_id)
            live = self._check_source_live(record, verify_hash=False)
            if not live["source_exists"]:
                raise ValueError("源网格文件已缺失，无法更新边界对应；请先恢复源文件位置。")
            if not live["source_size_match"]:
                raise ValueError("源网格文件大小已发生变化，请重新导入核验后再更新边界对应。")

            allowed_zone_ids = {
                str(zone["zone_id"]) for zone in record["zones"] if not zone["is_internal"]
            }
            updated_mappings = {k: dict(v) for k, v in record["mappings"].items()}

            for raw_zone_id, entry in mappings.items():
                zone_key = str(raw_zone_id).strip()
                if zone_key not in allowed_zone_ids:
                    raise ValueError(f"面区 ID {zone_key} 不属于该网格的有效边界面区（内部面区不可映射）。")
                if not isinstance(entry, dict):
                    raise ValueError(f"面区 {zone_key} 的映射必须是对象。")
                unknown_keys = set(entry.keys()) - {"role", "note"}
                if unknown_keys:
                    raise ValueError(f"面区 {zone_key} 包含不支持的字段：{sorted(unknown_keys)}")
                role = entry.get("role")
                if not isinstance(role, str) or role not in BOUNDARY_ROLE_SET:
                    raise ValueError(f"面区 {zone_key} 的边界角色无效：{role}")
                note = _clean_text(entry.get("note", ""), max_length=MAX_ZONE_NOTE_LENGTH, field_label=f"面区 {zone_key} 备注")
                updated_mappings[zone_key] = {"role": role, "note": note}

            record["mappings"] = updated_mappings
            if clean_notes is not None:
                record["notes"] = clean_notes
            record["updated_at"] = _utc_now()
            _atomic_write_json(self._record_path(clean_id), record)
            valid, _ = self._scan_valid_records()
            return self._decorate_record(record, valid, verify_hash=False)
