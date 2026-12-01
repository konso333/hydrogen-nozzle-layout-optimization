"use strict";

/* 外部 Fluent HDF5 网格只读导入与边界角色对应（仅专业工作台启用） */
const externalMeshState = {
  entries: [],
  current: null,
  busy: false,
};

const EXTERNAL_ROLE_LABELS = {
  unassigned: "待确认（未分配）",
  air_inlet: "空气入口",
  fuel_inlet: "燃料 / 氢气入口",
  outlet: "出口",
  wall: "壁面",
  symmetry: "对称面",
  interface: "交界面",
  ignored: "忽略 / 其他",
};

function extNode(tag, text) {
  const el = document.createElement(tag);
  if (text !== undefined && text !== null) el.textContent = String(text);
  return el;
}

function setExternalMeshStatus(message, isError = false) {
  const el = $("external-mesh-status");
  if (!el) return;
  el.textContent = message || "";
  el.classList.toggle("is-error", Boolean(isError));
}

function formatBytesMiB(bytes) {
  if (typeof bytes !== "number" || !Number.isFinite(bytes)) return "—";
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

function externalMeshAvailability() {
  const disabled = externalMeshState.busy || state.busy;
  for (const id of ["external-mesh-import", "external-mesh-refresh", "external-mesh-select"]) {
    const el = $(id);
    if (el) el.disabled = disabled;
  }
  const saveBtn = $("external-mesh-save");
  if (saveBtn) {
    const canSave =
      !disabled &&
      Boolean(externalMeshState.current) &&
      externalMeshState.current.available !== false &&
      Boolean(externalMeshState.current.source_exists) &&
      Boolean(externalMeshState.current.source_size_match);
    saveBtn.disabled = !canSave;
  }
}

function renderExternalMeshSelector() {
  const select = $("external-mesh-select");
  if (!select) return;
  const previous = externalMeshState.current ? externalMeshState.current.mesh_id : select.value;
  select.replaceChildren();
  if (!externalMeshState.entries.length) {
    const opt = extNode("option", "暂无已登记的外部网格");
    opt.value = "";
    select.append(opt);
    return;
  }
  for (const entry of externalMeshState.entries) {
    const label = entry.available
      ? `${entry.name}（.${entry.file_kind}.h5 · ${entry.cell_count.toLocaleString()} 单元 · ${
          entry.mapping_summary.ready_for_boundary_binding ? "边界已对应" : "待确认边界"
        }）`
      : `${entry.name}（记录损坏）`;
    const opt = extNode("option", label);
    opt.value = entry.mesh_id;
    select.append(opt);
  }
  if (previous && externalMeshState.entries.some((e) => e.mesh_id === previous)) {
    select.value = previous;
  }
}

function renderExternalMeshDetail(record) {
  const detail = $("external-mesh-detail");
  const summaryGrid = $("external-mesh-summary");
  const meta = $("external-mesh-meta");
  const tbody = $("external-mesh-zones");
  const scope = $("external-mesh-scope");
  if (!detail || !summaryGrid || !meta || !tbody || !scope) return;

  if (!record) {
    detail.hidden = true;
    summaryGrid.replaceChildren();
    meta.textContent = "";
    tbody.replaceChildren();
    externalMeshAvailability();
    return;
  }

  detail.hidden = false;
  summaryGrid.replaceChildren();

  const summary = record.mapping_summary || {};
  const cards = [
    [
      "网格规模",
      `${Number(record.cell_count || 0).toLocaleString()} 体单元`,
      `${Number(record.face_count || 0).toLocaleString()} 面 · ${formatBytesMiB(record.file_size_bytes)}`,
    ],
    [
      "来源与版本",
      record.origin || `.${record.file_kind}.h5`,
      `版本 ${record.fluent_version || "未知"} · SHA ${String(record.sha256 || "").slice(0, 12)}`,
    ],
    [
      "拓扑指纹与配套数据",
      record.topology_fingerprint || "—",
      (record.matching_topology_ids && record.matching_topology_ids.length
        ? `与 ${record.matching_topology_ids.length} 条记录同拓扑`
        : "暂无其他同拓扑记录") +
        (record.companion_dat_exists ? " · 检测到同名 .dat.h5" : " · 无配套 .dat.h5"),
    ],
    [
      "边界对应状态",
      summary.ready_for_boundary_binding ? "入口/出口均已对应" : "存在待确认入口/出口",
      `空气 ${summary.air_inlet_count || 0} / 燃料 ${summary.fuel_inlet_count || 0} / 出口 ${
        summary.outlet_count || 0
      } / 待确认入出口 ${(summary.unassigned_inlet_count || 0) + (summary.unassigned_outlet_count || 0)}`,
    ],
  ];

  for (const [title, primary, sub] of cards) {
    const card = extNode("div");
    card.className = "external-mesh-card";
    card.append(extNode("span", title), extNode("strong", primary), extNode("small", sub));
    summaryGrid.append(card);
  }

  const boundsText = record.bounds
    ? `原始包围盒：X [${record.bounds.min[0]}, ${record.bounds.max[0]}]，Y [${record.bounds.min[1]}, ${record.bounds.max[1]}]，Z [${record.bounds.min[2]}, ${record.bounds.max[2]}]。${record.bounds.unit_note}`
    : "未读取到节点坐标包围盒。";
  const sourceWarning = !record.source_exists
    ? "【警告】源网格文件已缺失，当前仅可只读查看，不可保存映射。"
    : !record.source_size_match
      ? "【警告】源网格文件大小已变更，请重新导入核验后再更新边界对应。"
      : "源文件存在且大小与登记一致。";
  meta.textContent = `源路径：${record.source_path} ｜ ${sourceWarning} ${boundsText}`;

  tbody.replaceChildren();
  const boundaryZones = (record.zones || []).filter((z) => !z.is_internal);
  const allowedRoles = record.allowed_roles || Object.keys(EXTERNAL_ROLE_LABELS);
  const mappings = record.mappings || {};

  for (const zone of boundaryZones) {
    const tr = extNode("tr");
    const zoneKey = String(zone.zone_id);
    const currentMapping = mappings[zoneKey] || { role: "unassigned", note: "" };

    const roleSelect = extNode("select");
    roleSelect.dataset.zoneId = zoneKey;
    roleSelect.setAttribute("aria-label", `面区 ${zone.name} 的边界角色`);
    for (const role of allowedRoles) {
      const opt = extNode("option", EXTERNAL_ROLE_LABELS[role] || role);
      opt.value = role;
      roleSelect.append(opt);
    }
    roleSelect.value = currentMapping.role || "unassigned";

    const noteInput = extNode("input");
    noteInput.type = "text";
    noteInput.maxLength = 120;
    noteInput.placeholder = "例如：主空气入口 / 中心氢喷嘴";
    noteInput.value = currentMapping.note || "";
    noteInput.dataset.zoneNoteId = zoneKey;
    noteInput.setAttribute("aria-label", `面区 ${zone.name} 的备注`);

    const tdRole = extNode("td");
    tdRole.append(roleSelect);
    const tdNote = extNode("td");
    tdNote.append(noteInput);

    tr.append(
      extNode("td", zone.zone_id),
      extNode("td", zone.name),
      extNode("td", zone.zone_type_name),
      extNode("td", Number(zone.face_count || 0).toLocaleString()),
      tdRole,
      tdNote
    );
    tbody.append(tr);
  }

  scope.textContent = record.scope_notice || "";
  externalMeshAvailability();
}

async function loadExternalMeshDetail(meshId) {
  if (!meshId) {
    externalMeshState.current = null;
    renderExternalMeshDetail(null);
    return;
  }
  const response = await fetch(`/api/external-meshes/${encodeURIComponent(meshId)}`, {
    cache: "no-store",
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || "读取外部网格详情失败。");
  }
  externalMeshState.current = data;
  renderExternalMeshDetail(data);
}

async function refreshExternalMeshes(preferredId = null) {
  if (!$("external-mesh-panel") || state.geometryOnly || state.beginner) return;
  try {
    const response = await fetch("/api/external-meshes", { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "读取外部网格列表失败。");
    externalMeshState.entries = data.entries || [];
    renderExternalMeshSelector();
    const targetId =
      preferredId ||
      (externalMeshState.current && externalMeshState.current.mesh_id) ||
      (externalMeshState.entries.find((e) => e.available) || {}).mesh_id ||
      "";
    if (targetId && externalMeshState.entries.some((e) => e.mesh_id === targetId && e.available)) {
      $("external-mesh-select").value = targetId;
      await loadExternalMeshDetail(targetId);
    } else {
      externalMeshState.current = null;
      renderExternalMeshDetail(null);
    }
  } catch (error) {
    setExternalMeshStatus(error.message || "外部网格列表读取失败。", true);
  } finally {
    externalMeshAvailability();
  }
}

async function importExternalMesh() {
  if (externalMeshState.busy || state.busy) return;
  const path = ($("external-mesh-path")?.value || "").trim();
  const name = ($("external-mesh-name")?.value || "").trim();
  const notes = ($("external-mesh-notes")?.value || "").trim();
  if (!path) {
    setExternalMeshStatus("请先输入本机 .msh.h5 或 .cas.h5 的完整绝对路径。", true);
    return;
  }
  externalMeshState.busy = true;
  externalMeshAvailability();
  setExternalMeshStatus("正在只读核验 HDF5 网格结构与 SHA-256，请稍候…");
  try {
    const payload = { path };
    if (name) payload.name = name;
    if (notes) payload.notes = notes;
    const record = await api("/api/external-mesh-import", payload);
    externalMeshState.current = record;
    await refreshExternalMeshes(record.mesh_id);
    setExternalMeshStatus(
      record.reused_existing
        ? `已复核并复用已有记录：${record.name}（保留既有边界对应）。`
        : `已导入并只读核验：${record.name}（${record.cell_count.toLocaleString()} 体单元）。`
    );
  } catch (error) {
    setExternalMeshStatus(error.message || "外部网格导入失败。", true);
  } finally {
    externalMeshState.busy = false;
    externalMeshAvailability();
  }
}

async function saveExternalMeshMapping() {
  if (externalMeshState.busy || state.busy || !externalMeshState.current) return;
  const mappings = {};
  for (const select of document.querySelectorAll("#external-mesh-zones select[data-zone-id]")) {
    const zoneId = select.dataset.zoneId;
    const noteInput = document.querySelector(
      `#external-mesh-zones input[data-zone-note-id="${CSS.escape(zoneId)}"]`
    );
    mappings[zoneId] = {
      role: select.value,
      note: noteInput ? noteInput.value.trim() : "",
    };
  }
  externalMeshState.busy = true;
  externalMeshAvailability();
  setExternalMeshStatus("正在保存边界角色对应…");
  try {
    const updated = await api("/api/external-mesh-mapping", {
      mesh_id: externalMeshState.current.mesh_id,
      mappings,
    });
    externalMeshState.current = updated;
    await refreshExternalMeshes(updated.mesh_id);
    setExternalMeshStatus(
      updated.mapping_summary.ready_for_boundary_binding
        ? "边界对应已保存：所有入口与出口均已完成角色分配。"
        : "边界对应已保存，但仍有待确认的入口或出口面区。"
    );
  } catch (error) {
    setExternalMeshStatus(error.message || "边界对应保存失败。", true);
  } finally {
    externalMeshState.busy = false;
    externalMeshAvailability();
  }
}

function initializeExternalMeshes() {
  const importBtn = $("external-mesh-import");
  const refreshBtn = $("external-mesh-refresh");
  const select = $("external-mesh-select");
  const saveBtn = $("external-mesh-save");
  if (!importBtn || !refreshBtn || !select || !saveBtn) return;

  importBtn.addEventListener("click", importExternalMesh);
  refreshBtn.addEventListener("click", () => refreshExternalMeshes());
  select.addEventListener("change", async () => {
    const meshId = select.value;
    if (!meshId) {
      externalMeshState.current = null;
      renderExternalMeshDetail(null);
      return;
    }
    try {
      setExternalMeshStatus("");
      await loadExternalMeshDetail(meshId);
    } catch (error) {
      setExternalMeshStatus(error.message || "读取外部网格失败。", true);
      externalMeshState.current = null;
      renderExternalMeshDetail(null);
    }
  });
  saveBtn.addEventListener("click", saveExternalMeshMapping);
}
