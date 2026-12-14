"""M46 空气冷流 GPU 收敛验证及 M46/M47 共用的有界启动工具。

仅复用既有已核验网格（flow.msh），不修改任何物理模型、收敛门限或历史 M28 目录；
严格使用独立预算账本与资源门控，禁止自动回退 CPU 或恢复旧节点预算。
"""

from __future__ import annotations

import csv
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from fluent_execution.process import run_process
from nozzle_platform import air_model as air
from validation import require_count


DEFAULT_M46_MAX_ITERATIONS = 500
DEFAULT_M46_TIME_BUDGET_SECONDS = 600
DEFAULT_M46_MAX_LAUNCHES = 1
MIN_FREE_MEMORY_GIB = 4.0
MIN_FREE_DISK_GIB = 5.0
HASH_CHUNK_BYTES = 4 * 1024 * 1024

SCOPE_NOTICE = (
    "本验证仅覆盖单一空气、定温常物性、层流不可压缩连续性与动量方程（air-isothermal-v1）"
    "的数值收敛判据；通过数值收敛不代表网格独立性、湍流/组分/燃烧物理模型或工程优选已验证。"
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_json(target: Path, payload: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    raw = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    try:
        with tmp.open("wb") as stream:
            stream.write(raw)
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


def get_free_memory_gib() -> float:
    """获取当前系统可用物理内存（GiB），不依赖第三方库。"""
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            raise OSError("无法通过 GlobalMemoryStatusEx 读取本机可用内存。")
        return float(stat.ullAvailPhys) / (1024.0 ** 3)
    pages = os.sysconf("SC_AVPHYS_PAGES")
    page_size = os.sysconf("SC_PAGE_SIZE")
    return float(pages * page_size) / (1024.0 ** 3)


def check_local_resources(
    output_dir: str | Path,
    *,
    min_free_memory_gib: float = MIN_FREE_MEMORY_GIB,
    min_free_disk_gib: float = MIN_FREE_DISK_GIB,
    memory_probe=get_free_memory_gib,
    disk_probe=shutil.disk_usage,
) -> dict:
    """检查系统可用内存与输出盘可用空间，不满足门限时拒绝启动。"""
    target = Path(output_dir)
    probe_path = target
    while not probe_path.exists() and probe_path.parent != probe_path:
        probe_path = probe_path.parent
    if not probe_path.exists():
        raise ValueError(f"输出目录所在路径不存在：{target}")

    free_mem = float(memory_probe())
    free_disk = float(disk_probe(probe_path).free) / (1024.0 ** 3)
    if not math.isfinite(free_mem) or free_mem < min_free_memory_gib:
        raise ValueError(
            f"当前可用内存仅 {free_mem:.2f} GiB，低于门限 {min_free_memory_gib:.2f} GiB，已阻止启动。"
        )
    if not math.isfinite(free_disk) or free_disk < min_free_disk_gib:
        raise ValueError(
            f"输出盘可用空间仅 {free_disk:.2f} GiB，低于门限 {min_free_disk_gib:.2f} GiB，已阻止启动。"
        )
    return {
        "free_memory_gib": round(free_mem, 3),
        "free_disk_gib": round(free_disk, 3),
        "min_free_memory_gib": min_free_memory_gib,
        "min_free_disk_gib": min_free_disk_gib,
        "passed": True,
    }


def load_verified_mesh_context(platform_root: str | Path, mesh_id: str) -> dict:
    """只读加载并校验既有已验证的网格目录与对应流体域报告。"""
    root = Path(platform_root)
    clean_mesh_id = str(mesh_id).strip()
    if not re.fullmatch(r"[a-f0-9]{32}", clean_mesh_id):
        raise ValueError("必须提供有效的源 mesh_id。")
    mesh_dir = root / "workflows" / f"mesh_{clean_mesh_id}"
    mesh_report_path = mesh_dir / "report.json"
    flow_msh_path = mesh_dir / "flow.msh"
    if not mesh_report_path.is_file():
        raise ValueError(f"未找到源网格报告：{mesh_report_path}")
    if not flow_msh_path.is_file() or flow_msh_path.stat().st_size <= 0:
        raise ValueError(f"未找到有效的源网格文件 flow.msh：{flow_msh_path}")

    mesh_report = json.loads(mesh_report_path.read_text(encoding="utf-8"))
    if (not isinstance(mesh_report, dict) or mesh_report.get("kind") != "mesh"
            or mesh_report.get("result_id") != clean_mesh_id):
        raise ValueError("源网格报告类型或编号不匹配。")
    mesh_hash = _sha256_file(flow_msh_path)
    artifacts = mesh_report.get("artifact_sha256")
    if not isinstance(artifacts, dict) or artifacts.get("flow.msh") != mesh_hash:
        raise ValueError("源网格 flow.msh 的 SHA-256 与报告不符。")
    domain_id = mesh_report.get("domain_id")
    scheme_id = mesh_report.get("scheme_id")
    if not all(isinstance(key, str) and re.fullmatch(r"[a-f0-9]{32}(?:[a-f0-9]{32})?", key)
               for key in (domain_id, scheme_id)):
        raise ValueError("源网格报告的 domain_id 或 scheme_id 无效。")

    domain_candidates = [
        root / "domains" / f"domain_{domain_id}" / "report.json",
        root / "domains" / f"domain_{str(domain_id)[:32]}" / "report.json",
    ]
    domain_report = None
    for candidate in domain_candidates:
        if candidate.is_file():
            domain_report = json.loads(candidate.read_text(encoding="utf-8"))
            break
    if domain_report is None:
        mesh_job_path = mesh_dir / "job.json"
        if mesh_job_path.is_file():
            mesh_job = json.loads(mesh_job_path.read_text(encoding="utf-8"))
            if isinstance(mesh_job.get("domain"), dict):
                domain_report = mesh_job["domain"]
    if domain_report is None:
        raise ValueError(f"未找到对应的流体域报告（domain_id={domain_id}）。")
    source_hash = mesh_report.get("source_sha256")
    domain_hashes = mesh_report.get("domain_artifact_sha256")
    if (not isinstance(domain_report, dict) or domain_report.get("domain_id") != domain_id
            or domain_report.get("scheme_id") != scheme_id
            or not isinstance(source_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", source_hash)
            or domain_report.get("source_sha256") != source_hash
            or not isinstance(domain_hashes, dict) or not domain_hashes
            or domain_report.get("artifact_sha256") != domain_hashes):
        raise ValueError("流体域、方案编号或源文件哈希与网格报告不一致。")

    return {
        "mesh_id": clean_mesh_id,
        "domain_id": str(domain_id),
        "scheme_id": str(scheme_id),
        "mesh_dir": str(mesh_dir.resolve()),
        "flow_msh_path": str(flow_msh_path.resolve()),
        "flow_msh_size_bytes": int(flow_msh_path.stat().st_size),
        "flow_msh_sha256": mesh_hash,
        "mesh_report": mesh_report,
        "domain_report": domain_report,
    }


class BudgetLedger:
    """每个节点首次预留时独占创建账本。失败、中断、损坏都不能重开。"""

    def __init__(
        self,
        path: str | Path,
        *,
        milestone: str = "M46",
        max_launches: int = DEFAULT_M46_MAX_LAUNCHES,
        max_gpu_iterations: int = DEFAULT_M46_MAX_ITERATIONS,
    ):
        self.path = Path(path)
        if milestone not in ("M46", "M47"):
            raise ValueError("仅允许独立的 M46 或 M47 预算。")
        self.milestone = milestone
        for tag in re.findall(r"m[0-9]+", self.path.name.lower()):
            if tag.upper() != milestone:
                raise ValueError(f"禁止读取或复用旧节点 {tag.upper()} 预算文件。")
        self.max_launches = require_count(max_launches, "max_launches")
        self.max_gpu_iterations = require_count(max_gpu_iterations, "max_gpu_iterations")
        if self.max_launches != 1 or self.max_gpu_iterations > DEFAULT_M46_MAX_ITERATIONS:
            raise ValueError("单个空气对照节点最多启动一次，最多 500 个 GPU 步。")

    def read(self) -> dict:
        if not self.path.is_file():
            return {
                "milestone": self.milestone,
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
                "max_launches": self.max_launches,
                "launches_used": 0,
                "max_gpu_iterations": self.max_gpu_iterations,
                "gpu_iterations_used": 0,
                "cpu_fallback_allowed": False,
                "runs": [],
            }
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("milestone") != self.milestone
                or data.get("cpu_fallback_allowed") is not False
                or data.get("max_launches") != 1 or data.get("launches_used") != 1
                or type(data.get("max_gpu_iterations")) is not int
                or not 0 < data["max_gpu_iterations"] <= self.max_gpu_iterations
                or type(data.get("gpu_iterations_used")) is not int
                or not 0 <= data["gpu_iterations_used"] <= data["max_gpu_iterations"]
                or not isinstance(data.get("runs"), list) or len(data["runs"]) != 1
                or not isinstance(data["runs"][0], dict)):
            raise ValueError(f"预算账本格式无效或不属于 {self.milestone}：{self.path}")
        return data

    def check_can_launch(self, requested_iterations: int) -> dict:
        requested_iterations = require_count(requested_iterations, "requested_iterations")
        state = self.read()
        if state["launches_used"] >= state["max_launches"]:
            raise ValueError(
                f"{self.milestone} 预算启动次数已用尽（{state['launches_used']}/{state['max_launches']}），禁止自动追加预算。"
            )
        remaining = state["max_gpu_iterations"] - state["gpu_iterations_used"]
        if requested_iterations > remaining:
            raise ValueError(
                f"请求 GPU 步数 {requested_iterations} 超过 {self.milestone} 剩余预算 {remaining} 步，禁止超预算运行。"
            )
        return state

    def reserve_launch(self, run_id: str, requested_iterations: int, mesh_id: str) -> dict:
        state = self.check_can_launch(requested_iterations)
        state["launches_used"] += 1
        state["updated_at"] = _utc_now()
        state["runs"].append(
            {
                "run_id": run_id,
                "mesh_id": mesh_id,
                "requested_iterations": int(requested_iterations),
                "iterations_completed": 0,
                "status": "reserved",
                "started_at": _utc_now(),
                "finished_at": None,
            }
        )
        # A replace after checking existence would let two launches both succeed.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.path.open("x", encoding="utf-8") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as exc:
            raise ValueError(f"{self.milestone} 预算已预留，禁止重复启动。") from exc
        return state

    def record_completion(self, run_id: str, *, iterations_completed: int, status: str, error: str | None = None) -> dict:
        state = self.read()
        completed = require_count(iterations_completed, "iterations_completed", allow_zero=True)
        item = state["runs"][0] if state["runs"] else {}
        if item.get("run_id") != run_id or item.get("status") != "reserved" or status == "reserved":
            raise ValueError("运行编号与预留记录不匹配或已结算。")
        if completed > item["requested_iterations"] or completed > state["max_gpu_iterations"]:
            raise ValueError("完成步数超过预留预算。")
        state["gpu_iterations_used"] = completed
        state["updated_at"] = _utc_now()
        item.update(iterations_completed=completed, status=status, finished_at=_utc_now())
        if error:
            item["error"] = error
        if status == "failed":
            item["iterations_are_lower_bound"] = True
        _atomic_write_json(self.path, state)
        return state


def build_air_payload(
    mesh_context: dict,
    fluent_config: dict,
    *,
    fuel_velocity_m_s: float = 1.0,
    oxidizer_velocity_m_s: float = 1.0,
    temperature_K: float = 300.0,
    iterations: int = DEFAULT_M46_MAX_ITERATIONS,
    time_budget_seconds: int = DEFAULT_M46_TIME_BUDGET_SECONDS,
    compute_device: str = "gpu",
) -> dict:
    """构造完全符合 air_solver.run 与 air_model.normalize 门限的请求载荷。"""
    if compute_device != "gpu":
        raise ValueError("M46 空气冷流收敛验证仅允许使用 GPU，禁止切换或回退至 CPU。")
    if not isinstance(fluent_config, dict) or not fluent_config.get("executable"):
        raise ValueError("缺少有效的本机 Fluent 可执行文件配置。")

    raw_config = {
        "mesh_id": mesh_context["mesh_id"],
        "domain_id": mesh_context["domain_id"],
        "scheme_id": mesh_context["scheme_id"],
        "physical_model": air.MODEL,
        "fuel_velocity_m_s": fuel_velocity_m_s,
        "oxidizer_velocity_m_s": oxidizer_velocity_m_s,
        "temperature_K": temperature_K,
        "iterations": iterations,
        "compute_device": "gpu",
        "transport_model": air.TRANSPORT,
        "convergence_mode": air.MODE,
        "time_budget_seconds": time_budget_seconds,
    }
    normalized = air.normalize(raw_config)
    return {
        "kind": "flow",
        "config": normalized,
        "mesh": mesh_context["mesh_report"],
        "domain": mesh_context["domain_report"],
        "fluent": dict(fluent_config),
    }


def _load_baseline_history(path: str | Path | None) -> dict | None:
    if path is None:
        return None
    csv_path = Path(path)
    if not csv_path.is_file():
        raise ValueError(f"指定的基线历史文件不存在：{csv_path}")
    rows = []
    with csv_path.open("r", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            rows.append(row)
    if not rows:
        return None
    last = rows[-1]
    return {
        "source_csv": str(csv_path.resolve()),
        "blocks": len(rows),
        "final_iteration": int(float(last["iteration"])),
        "final_residuals": {eq: float(last[eq]) for eq in air.EQUATIONS},
        "final_relative_mass_imbalance": float(last["relative_mass_imbalance"]),
        "final_relative_pressure_drop_change": (
            float(last["relative_pressure_drop_change"])
            if last.get("relative_pressure_drop_change") not in (None, "")
            else None
        ),
    }


def _stage_flow_mesh(source_flow_msh: Path, run_dir: Path) -> str:
    """使用独立副本，避免子进程意外写入历史网格。"""
    target = run_dir / "flow.msh"
    with source_flow_msh.open("rb") as reader, target.open("xb") as writer:
        shutil.copyfileobj(reader, writer, HASH_CHUNK_BYTES)
    return "copy"


def _cleanup_worker(directory: Path) -> None:
    """超时或异常退出后只清理本次记录的进程和临时盘符。"""
    owned = directory / "owned_processes.json"
    try:
        if owned.is_file():
            from coldflow_trial.processes import cleanup_records

            cleanup = cleanup_records(json.loads(owned.read_text(encoding="utf-8")))
            _atomic_write_json(directory / "worker_cleanup.json", cleanup)
            if not cleanup["all_tracked_processes_exited"]:
                raise RuntimeError("本次 Fluent 进程退出尚未核实。")
    finally:
        if (directory / "native_drive.json").is_file():
            from nozzle_platform.layered_mesh import cleanup_native_mapping

            cleanup_native_mapping(directory)


def run_bounded(payload: dict, directory: Path) -> dict:
    """使用平台的独立工作进程执行一次 GPU 求解，包含启动和保存的总时限。"""
    directory = Path(directory).resolve()
    config = air.normalize(payload["config"])
    if payload.get("kind") != "flow" or config["compute_device"] != "gpu":
        raise ValueError("独立空气对照仅支持 GPU 求解。")
    root = Path(__file__).resolve().parents[1]
    for key in ("python", "executable"):
        if not Path(payload["fluent"].get(key) or "").is_file():
            raise ValueError(f"缺少本机 Fluent 的 {key} 配置或程序文件。")
    if any((directory / name).exists() for name in (
            "result.json", "report.json", "worker.log", "owned_processes.json", "native_drive.json")):
        raise ValueError("拒绝重复使用已有运行记录的目录。")
    if _sha256_file(directory / "flow.msh") != payload["mesh"]["artifact_sha256"]["flow.msh"]:
        raise ValueError("运行目录的网格与源报告 SHA-256 不符。")
    request_path = directory / "job.json"
    if not request_path.exists():
        _atomic_write_json(request_path, payload)
    if json.loads(request_path.read_text(encoding="utf-8")) != payload:
        raise ValueError("运行目录的 job.json 与预检参数不一致。")

    argv = [payload["fluent"]["python"], "-u", str(root / "nozzle_platform/workflow_worker.py"), str(directory)]
    try:
        with (directory / "worker.log").open("xb") as log:
            returncode = run_process(argv, cwd=root, stdout=log, stderr=log,
                                     timeout=config["time_budget_seconds"], on_started=lambda: None)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"空气冷流任务超过总时限 {config['time_budget_seconds']} 秒，已停止。") from exc
    finally:
        _cleanup_worker(directory)

    result = directory / "result.json"
    if not result.is_file():
        raise RuntimeError("求解未返回完整结果，请检查本次 worker.log。")
    response = json.loads(result.read_text(encoding="utf-8"))
    if returncode or response.get("ok") is not True:
        raise RuntimeError(response.get("error") or "空气冷流求解失败。")
    state = response["result"]
    if (state.get("compute_device") != "gpu" or state.get("cpu_fallback") is not False
            or state.get("fluent_executed") is not True
            or (state.get("cleanup") or {}).get("all_tracked_processes_exited") is not True):
        raise ValueError("未核实 GPU 执行和进程清理。")
    if not 0 < require_count(state.get("iterations_completed"), "iterations_completed") <= config["iterations"]:
        raise ValueError("实际步数超过本次迭代预算。")
    return state


def _render_markdown_report(audit: dict) -> str:
    assessment = audit.get("convergence_assessment") or {}
    lines = [
        "# M46 空气冷流 GPU 数值收敛验证报告",
        "",
        f"- 运行编号：`{audit['run_id']}`",
        f"- 时间（UTC）：`{audit['finished_at']}`",
        f"- 复用源网格：`mesh_{audit['mesh_id']}`（SHA-256：`{audit['flow_msh_sha256'][:16]}...`，{audit['mesh_stage_mode']}）",
        f"- 计算设备：`{audit['compute_device']}`（`cpu_fallback = False`）",
        f"- 请求步数上限：`{audit['requested_iterations']}` 步；实际完成步数：**`{audit['iterations_completed']}` 步**",
        f"- 最终状态：`{audit['status']}`",
        f"- 正式数值收敛判定（`numerical_criteria_met`）：**`{audit['numerical_criteria_met']}`**",
        f"- 连续通过 25 步区块数：`{assessment.get('consecutive_passing_blocks', 0)} / {assessment.get('required_consecutive_blocks', 2)}`",
        f"- 累计 GPU 求解耗时：`{audit['total_iteration_wall_seconds']:.2f} s`",
        "",
        "## 各区块收敛轨迹（残差为批内最大值，每批最多 25 步）",
        "",
        "| 迭代步 | continuity | x-velocity | y-velocity | z-velocity | 相对质量不平衡 | 压降相对变化 | 本批达标 |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for point in audit.get("history_summary", []):
        res = point.get("block_maximum_residuals", {})
        imbal = point.get("relative_mass_imbalance")
        dp = point.get("relative_pressure_drop_change")
        imbal_txt = f"{imbal * 100:.5f}%" if isinstance(imbal, (int, float)) else "—"
        dp_txt = f"{dp * 100:.5f}%" if isinstance(dp, (int, float)) else "—"
        lines.append(
            f"| {point['iteration']} | {res.get('continuity', 0):.3e} | {res.get('x-velocity', 0):.3e} | "
            f"{res.get('y-velocity', 0):.3e} | {res.get('z-velocity', 0):.3e} | {imbal_txt} | {dp_txt} | "
            f"{'通过' if point.get('criteria_met') else '未通过'} |"
        )

    baseline = audit.get("baseline_comparison")
    if baseline:
        lines.extend(
            [
                "",
                "## 指定的历史 CSV（只读，来源和工况需另行核对）",
                "",
                f"- 基线末步：`{baseline['final_iteration']}` 步，相对质量不平衡 `{baseline['final_relative_mass_imbalance'] * 100:.5f}%`，"
                f"z-velocity 单步残差 `{baseline['final_residuals']['z-velocity']:.3e}`，不能与上表的批内最大值直接比较。",
                f"- 本次 M46 末步：`{audit['iterations_completed']}` 步，`numerical_criteria_met = {audit['numerical_criteria_met']}`。",
            ]
        )

    lines.extend(["", "## 科学适用范围声明", "", audit["scope_notice"], ""])
    return "\n".join(lines)


def execute_m46_study(
    *,
    platform_root: str | Path,
    mesh_id: str,
    fluent_config: dict,
    budget_file: str | Path,
    audit_dir: str | Path,
    iterations: int = DEFAULT_M46_MAX_ITERATIONS,
    time_budget_seconds: int = DEFAULT_M46_TIME_BUDGET_SECONDS,
    fuel_velocity_m_s: float = 1.0,
    oxidizer_velocity_m_s: float = 1.0,
    temperature_K: float = 300.0,
    baseline_history_csv: str | Path | None = None,
    dry_run: bool = False,
    runner=None,
    memory_probe=get_free_memory_gib,
    disk_probe=shutil.disk_usage,
) -> dict:
    """执行 M46 独立有界 GPU 空气冷流收敛验证（或 dry-run 预检）。"""
    root = Path(platform_root)
    workflows_root = root / "workflows"
    resources = check_local_resources(workflows_root, memory_probe=memory_probe, disk_probe=disk_probe)
    mesh_context = load_verified_mesh_context(root, mesh_id)
    baseline = _load_baseline_history(baseline_history_csv)
    ledger = BudgetLedger(budget_file)
    ledger_state = ledger.read() if dry_run else ledger.check_can_launch(iterations)
    payload = build_air_payload(
        mesh_context,
        fluent_config,
        fuel_velocity_m_s=fuel_velocity_m_s,
        oxidizer_velocity_m_s=oxidizer_velocity_m_s,
        temperature_K=temperature_K,
        iterations=iterations,
        time_budget_seconds=time_budget_seconds,
        compute_device="gpu",
    )

    if dry_run:
        return {
            "dry_run": True,
            "resources": resources,
            "mesh_id": mesh_context["mesh_id"],
            "flow_msh_sha256": mesh_context["flow_msh_sha256"],
            "requested_iterations": payload["config"]["iterations"],
            "time_budget_seconds": payload["config"]["time_budget_seconds"],
            "budget": ledger_state,
            "budget_available": (ledger_state["launches_used"] == 0
                                 and payload["config"]["iterations"] <= ledger_state["max_gpu_iterations"]),
            "baseline_comparison": baseline,
            "scope_notice": SCOPE_NOTICE,
        }

    audit_root = Path(audit_dir)
    if any((audit_root / name).exists() for name in ("m46_convergence_audit.json", "m46_convergence_report.md")):
        raise ValueError("M46 审核记录已存在，禁止覆盖。")
    if runner is None:
        runner = run_bounded

    run_id = f"m46_air_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    run_dir = workflows_root / f"flow_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=False)
    stage_mode = _stage_flow_mesh(Path(mesh_context["flow_msh_path"]), run_dir)
    _atomic_write_json(run_dir / "job.json", payload)

    ledger.reserve_launch(run_id, payload["config"]["iterations"], mesh_context["mesh_id"])
    started_at = _utc_now()
    try:
        state = runner(payload, run_dir)
    except BaseException as exc:
        partial_iters = 0
        partial_path = run_dir / "partial.json"
        if partial_path.is_file():
            try:
                partial_iters = int(json.loads(partial_path.read_text(encoding="utf-8")).get("iterations_completed", 0))
            except Exception:
                partial_iters = 0
        if not 0 <= partial_iters <= payload["config"]["iterations"]:
            partial_iters = 0
        ledger.record_completion(run_id, iterations_completed=partial_iters, status="failed",
                                 error=str(exc) or type(exc).__name__)
        raise

    completed = int(state.get("iterations_completed", 0))
    status = str(state.get("status", "unknown"))
    ledger.record_completion(run_id, iterations_completed=completed, status=status)
    _atomic_write_json(run_dir / "report.json", state)

    wall_entries = (state.get("execution_profile") or {}).get("iteration_wall_seconds") or []
    total_wall = sum(float(item.get("seconds", 0.0)) for item in wall_entries)

    history_summary = [
        {
            "iteration": int(p["iteration"]),
            "block_steps": int(p.get("block_steps", 25)),
            "block_maximum_residuals": p.get("block_maximum_residuals", {}),
            "relative_mass_imbalance": p.get("relative_mass_imbalance"),
            "relative_pressure_drop_change": p.get("relative_pressure_drop_change"),
            "area_weighted_total_pressure_drop_Pa": p.get("area_weighted_total_pressure_drop_Pa"),
            "criteria_met": bool(p.get("criteria_met", False)),
        }
        for p in state.get("history", [])
    ]

    audit = {
        "milestone": "M46",
        "run_id": run_id,
        "run_dir": str(run_dir.resolve()),
        "started_at": started_at,
        "finished_at": _utc_now(),
        "mesh_id": mesh_context["mesh_id"],
        "domain_id": mesh_context["domain_id"],
        "scheme_id": mesh_context["scheme_id"],
        "flow_msh_sha256": mesh_context["flow_msh_sha256"],
        "mesh_stage_mode": stage_mode,
        "compute_device": "gpu",
        "cpu_fallback": False,
        "requested_iterations": int(payload["config"]["iterations"]),
        "time_budget_seconds": int(payload["config"]["time_budget_seconds"]),
        "iterations_completed": completed,
        "status": status,
        "numerical_criteria_met": bool(state.get("numerical_criteria_met", False)),
        "convergence_assessment": state.get("convergence_assessment"),
        "saved_data_crosscheck": state.get("saved_data_crosscheck"),
        "field_health": state.get("field_health"),
        "cleanup": state.get("cleanup"),
        "total_iteration_wall_seconds": total_wall,
        "iteration_wall_seconds": wall_entries,
        "history_summary": history_summary,
        "resources_before_run": resources,
        "baseline_comparison": baseline,
        "scope_notice": SCOPE_NOTICE,
    }

    audit_root.mkdir(parents=True, exist_ok=True)
    with (audit_root / "m46_convergence_audit.json").open("x", encoding="utf-8") as stream:
        json.dump(audit, stream, ensure_ascii=False, indent=2, allow_nan=False)
    with (audit_root / "m46_convergence_report.md").open("x", encoding="utf-8") as stream:
        stream.write(_render_markdown_report(audit))
    return audit
