"use strict";
const presetState={items:[]};
function presetAvailability(){
 const selected=presetState.items.find(p=>p.preset_id===$("preset-select").value);
 for(const id of ["preset-select","preset-name","preset-import"])$(id).disabled=state.busy;
 for(const id of ["preset-load","preset-export"])$(id).disabled=state.busy||!selected?.available;
 for(const id of ["preset-save","preset-check"])$(id).disabled=state.busy||!state.model;
 const applyReason=state.geometryOnly?"请在仿真工作台套用工况。":!state.scheme?"先生成或载入一份排布。":state.scheme.request.N>25?"当前排布超过 25 个喷嘴的仿真上限。":!selected?.available?"先选择一份可用预设。":selected.model_id!==state.model?.model_id?"所选预设与当前模型或参考点不同，请换一份匹配的预设。":"保留当前数量、区域和原坐标，只套用腔体、网格、工况及截面。按单方案配置，附加比较和热输入目标不套用；请重新核对供气。";
 $("preset-apply").disabled=state.busy||state.geometryOnly||!state.scheme||state.scheme.request.N>25||!selected?.available||selected.model_id!==state.model?.model_id;
 $("preset-apply-note").textContent=applyReason;
 for(const button of document.querySelectorAll(".preset-field-link"))button.disabled=state.busy;
}
async function refreshPresets(selected){
 const data=await pipelineGet("/api/presets");data.presets.sort((a,b)=>Number(b.physical_model==="air-isothermal-v1")-Number(a.physical_model==="air-isothermal-v1"));presetState.items=data.presets;
 const before=selected||$("preset-select").value;$("preset-select").replaceChildren();
 for(const p of data.presets){const option=document.createElement("option");option.value=p.preset_id;option.textContent=(p.builtin?"起步示例 · ":"")+p.name+(p.available?` · N=${p.N}`:" · 不可用");$("preset-select").append(option);}
 if(!data.presets.length){const option=document.createElement("option");option.value="";option.textContent="暂无预设，可保存当前配置";$("preset-select").append(option);}
 if(data.presets.some(p=>p.preset_id===before))$("preset-select").value=before;
 presetAvailability();
}
function presetValue(id,value){
 const input=$(id);if(input.tagName==="SELECT"&&![...input.options].some(o=>o.value===String(value))){const option=document.createElement("option");option.value=String(value);option.textContent=String(value)+"（预设值）";input.append(option);}
 if(input.type==="checkbox")input.checked=!!value;else input.value=value;
}
function applyPreset(request,{preserveGeometry=false}={}){
 if(preserveGeometry&&(!state.scheme||Object.entries(state.scheme.request).some(([key,value])=>request.design[key]!==value)||request.selected_scheme_id!==state.scheme.scheme_id))throw Error("当前排布已改变，工况未套用，请重新选择。");
 invalidateProjectAddress();
 presetValue("flow-physics",request.flow.physical_model||"h2-air");
 presetValue("flow-species-control",request.flow.species_solver_control||"standard");
 const maps={design:{N:"count",family:"family",region:"region",radius_mm:"radius",start_angle_deg:"start-angle",sweep_angle_deg:"sweep-angle",diameter_mm:"diameter",edge_gap_mm:"gap",wall_clearance_mm:"wall",spacing_mode:"spacing-mode",spacing_mm:"spacing",rotation_deg:"rotation"},
 domain:{boundary_template:"domain-template",chamber_radius_mm:"chamber-radius",chamber_length_mm:"chamber-length",chamber_start_z_mm:"chamber-start",passage_radius_mm:"passage-radius",upstream_z_mm:"upstream-z",fuel_z_mm:"fuel-z",fuel_half_band_mm:"fuel-band",oxidizer_ports_per_nozzle:"air-ports",fuel_ports_per_nozzle:"fuel-ports"},
 mesh:{mesh_method:"mesh-method",min_size_mm:"mesh-min",max_size_mm:"mesh-max",inlet_size_mm:"mesh-inlet",refine_distance_mm:"mesh-distance",algorithm:"mesh-algorithm",curvature_samples:"mesh-curvature",passage_size_mm:"mesh-passage",size_factor:"mesh-factor",cell_budget:"mesh-budget",layer_first_height_mm:"mesh-layer-first",layer_count:"mesh-layer-count",layer_thickness_mm:"mesh-layer-total",local_volume_refinement:"mesh-local-volume"},
 flow:{compute_device:"flow-device",transport_model:"flow-transport",fuel_velocity_m_s:"flow-fuel",oxidizer_velocity_m_s:"flow-air",temperature_K:"flow-temperature",oxidizer_o2_mass_fraction:"flow-oxygen",iterations:"flow-iterations",convergence_mode:"flow-mode",time_budget_seconds:"flow-time-budget"},
 section:{axis:"pipeline-axis",position_mm:"pipeline-position"}};
 for(const [group,fields] of Object.entries(maps))for(const [key,id] of Object.entries(fields))if(request[group][key]!==undefined)presetValue(id,request[group][key]);
 presetValue("pipeline-basis",request.comparison.basis);presetValue("pipeline-lhv",request.comparison.fuel_lhv_MJ_kg);
 if(request.comparison.fuel_heat_input_kW!==undefined)presetValue("pipeline-power",request.comparison.fuel_heat_input_kW);
 const cases=request.comparison.cases;$("pipeline-third").checked=cases.length>1;
 for(let i=0;i<cases.length;i++){presetValue("pipeline-n"+(i+2),cases[i].N);presetValue("pipeline-family"+(i+2),cases[i].family);}
 $("template-confirmed").checked=false;$("sector-fields").hidden=request.design.region!=="sector";$("manual-fields").hidden=request.design.spacing_mode!=="manual";
 $("spacing").parentElement.hidden=!["honeycomb","rectangular"].includes(request.design.family);
 $("preset-check-result").hidden=true;
 if(preserveGeometry){invalidateDomain();state.selectedGeometry=state.scheme.scheme_id;}else invalidate();
 updateMeshMethod();availability();
}
async function applyPresetToCurrentScheme(){
 if(state.busy||!state.scheme)return;
 const current=state.scheme;
 busy(true,"正在核对预设与当前排布…");
 try{
  const data=await api("/api/preset-apply-to-scheme",{preset_id:$("preset-select").value,scheme_id:current.scheme_id,current_design:parameters()});
  if(state.scheme!==current)throw Error("当前排布已改变，请重新套用工况。");
  applyPreset(data.request,{preserveGeometry:true});
  $("preset-note").textContent=`已为当前 ${current.request.N} 个喷嘴套用“${data.preset.name}”。`+data.note;
  notice("单方案工况已套用，模型、排布坐标和调整记录保持。请核对供气模板，并点击「检查参数与资源」；尚未启动仿真。");
 }catch(e){notice(e.message,"error");}finally{busy(false);}
}
async function loadPreset(){
 if(state.busy)return;busy(true,"正在恢复预设模型与参数…");
 try{const data=await api("/api/preset-load",{preset_id:$("preset-select").value});invalidateModel();state.sources=data.models;sourceOptions(data.model.source_id);$("axis").value=data.model.axis;installModel(data.model);applyPreset(data.request);
  $("preset-name").value=data.preset.name;$("preset-note").textContent=`已载入 ${data.preset.name}。模型与参考坐标已恢复；请确认供气模板，检查参数后再运行。`+(data.request.flow.physical_model==="air-isothermal-v1"?"当前为单一空气定温冷流；两类通道都供空气，不计算燃烧。":data.request.flow.compute_device==="gpu"?"当前为界面明确显示的 GPU 兼容物性短测。":"当前为 CPU 有界短测，使用界面所选物性。");
  notice("预设已载入，尚未启动网格或求解。请核对供气模板与当前实际结构。","neutral");
 }catch(e){notice(e.message,"error");}finally{busy(false);}
}
const preflightFields={
 chamber_radius_mm:{id:"chamber-radius",label:"燃烧室半径"},
 chamber_length_mm:{id:"chamber-length",label:"燃烧室长度"},
 chamber_start_z_mm:{id:"chamber-start",label:"公共腔起点"},
 passage_radius_mm:{id:"passage-radius",label:"内部截取半径"},
 upstream_z_mm:{id:"upstream-z",label:"空气入口截面"},
 fuel_z_mm:{id:"fuel-z",label:"供氢带中心"},
 fuel_half_band_mm:{id:"fuel-band",label:"供氢带半宽"},
 oxidizer_ports_per_nozzle:{id:"air-ports",label:"空气口数量"},
 fuel_ports_per_nozzle:{id:"fuel-ports",label:"氢气口数量"},
 template_confirmed:{id:"template-confirmed",label:"供气模板确认"}
};
function focusPreflightField(field){
 if(state.busy)return;
 const descriptor=preflightFields[field];
 if(!descriptor)return;
 const target=$(descriptor.id);
 for(let parent=target.parentElement;parent;parent=parent.parentElement){
  if(parent.tagName==="DETAILS")parent.open=true;
 }
 for(const previous of document.querySelectorAll(".preflight-target"))previous.classList.remove("preflight-target");
 target.classList.add("preflight-target");
 target.scrollIntoView({block:"center"});
 target.focus({preventScroll:true});
}
function addPreflightFieldLinks(parent,fields){
 const links=document.createElement("div");
 links.className="preset-field-links";
 for(const field of fields){
  const descriptor=preflightFields[field];
  if(!descriptor)continue;
  const button=document.createElement("button");
  button.type="button";
  button.className="preset-field-link";
  button.textContent="修改"+descriptor.label;
  button.disabled=state.busy;
  button.addEventListener("click",()=>focusPreflightField(field));
  links.append(button);
 }
 if(links.childElementCount)parent.append(links);
}
function displayPreflight(result,box=$("preset-check-result")){
 box.hidden=false;box.replaceChildren();
 for(const row of result.cases){
  const item=document.createElement("div");
  item.className="preset-check-row"+(row.parameters_valid?" ready":"");
  const issues=Array.isArray(row.issues)?row.issues:[];
  const savedCoordinates=row.coordinates_preserved?"沿用保存的坐标 · ":"";
  item.textContent=`方案 ${row.index} · ${row.N} 喷嘴 · ${familyNames[row.family]} · `+savedCoordinates+(issues.length?"请核对以下参数":row.message);
  for(const issue of issues){
   const detail=document.createElement("div");
   detail.className="preset-issue";
   const message=document.createElement("p");
   message.textContent=issue.message;
   detail.append(message);
   if(Array.isArray(issue.details)&&issue.details.length){
    const list=document.createElement("ul");
    list.className="preset-issue-details";
    for(const line of issue.details){
     const item=document.createElement("li");
     item.textContent=line;
     list.append(item);
    }
    detail.append(list);
   }
   addPreflightFieldLinks(detail,Array.isArray(issue.fields)?issue.fields:[]);
   item.append(detail);
  }
  box.append(item);
 }
 const r=result.resources,summary=document.createElement("p");summary.textContent=`可用内存 ${fmt(r.available_memory_GiB,2)} GiB（需 ≥ ${r.minimum_memory_GiB}）；输出盘空闲 ${fmt(r.output_disk_free_GiB,2)} GiB（需 ≥ ${r.minimum_disk_GiB}）。${r.fluent_available?"已找到 Fluent 程序。":"未找到 Fluent 程序。"}${result.template_confirmed?"":"供气模板尚未确认。"}`;box.append(summary);
 if(!result.template_confirmed)addPreflightFieldLinks(box,["template_confirmed"]);
 const pending=document.createElement("p");pending.textContent="后续仍需核查："+result.pending_checks.join("、")+"。";box.append(pending);const note=document.createElement("p");note.className="hint";note.textContent=result.note;box.append(note);
}
function initializePresets(){
 $("preset-select").addEventListener("change",()=>{presetAvailability();const p=presetState.items.find(p=>p.preset_id===$("preset-select").value);if(p&&!p.available)$("preset-note").textContent=p.error;});
 $("preset-load").addEventListener("click",loadPreset);
 $("preset-apply").addEventListener("click",applyPresetToCurrentScheme);
 $("preset-save").addEventListener("click",async()=>{try{const request=pipelineRequest({useDisplayedGeometry:false}),name=$("preset-name").value;busy(true,"正在保存模型参考与整套参数…");const p=await api("/api/preset-save",{name,request});await refreshPresets(p.preset_id);notice("参数预设已保存，原排布坐标可从几何方案库恢复。载入预设后需重新确认供气模板。");}catch(e){notice(e.message,"error");}finally{busy(false);}});
 $("preset-export").addEventListener("click",()=>download("/preset-files/"+$("preset-select").value+".json","nozzle_preset.json"));
 $("preset-import").addEventListener("click",()=>$("preset-file").click());
 $("preset-file").addEventListener("change",async event=>{try{const file=event.target.files[0];if(!file)return;if(file.size>65536)throw Error("参数 JSON 超过 64 KiB。");const data=JSON.parse(await file.text());busy(true,"正在核对并导入参数预设…");const p=await api("/api/preset-import",data);await refreshPresets(p.preset_id);notice("预设已导入；选择「载入所选预设」后再检查运行条件。");}catch(e){notice(e.message,"error");}finally{busy(false);event.target.value="";}});
 $("preset-check").addEventListener("click",async()=>{try{const request=pipelineRequest();busy(true,"正在检查参数与当前资源…");displayPreflight(await api("/api/pipeline-check",request));}catch(e){notice(e.message,"error");}finally{busy(false);}});
 for(const form of ["design-form","pipeline-settings","domain-form","simulation-form"])$(form).addEventListener("input",()=>{$("preset-check-result").hidden=true;});
}
