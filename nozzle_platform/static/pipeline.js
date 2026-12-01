"use strict";
const pipelineState={task:null,watch:0,review:null};
const pipelineStageNames={design:"阵列检查",assembly:"三维装配",domain:"流体域",mesh:"体网格",flow:"Fluent 冷流",maps:"仿真场图"};
const pipelineStatusNames={queued:"等待运行",running:"正在运行",completed:"完成",not_converged:"计算结束 · 未收敛",completed_with_map_error:"计算结束 · 场图未取得",failed:"失败",cancelled:"已停止",interrupted:"运行被中断",completed_with_failures:"部分方案失败"};
function pipelineAvailability(){
 const tooMany=!!state.model&&Number($("count").value)>25;
 const ready=!!state.model&&!tooMany&&!state.geometryOnly;
 const active=state.busy&&pipelineState.task&&["queued","running"].includes(pipelineState.task.status);
 $("run-pipeline").disabled=state.busy?!active:!ready;
 $("run-pipeline").textContent=active?"查看运行进度 ↗":"检查并预览 ↗";
 if(pipelineState.review&&!matchesPipelineReview())clearPipelineReview(true);
 $("pipeline-confirm-run").disabled=state.busy||state.geometryOnly||!pipelineState.review?.result.ready_for_cad;
 $("pipeline-ready").textContent=active?"任务正在执行，可查看进度或停止。":!state.model?"先导入并载入单喷嘴模型。":tooMany?"当前排布超过 25 个喷嘴，超出本版仿真上限。":state.selectedGeometry?"方案 1 将使用当前已保存的排布坐标。检查通过后可提交。":"检查当前参数并预览各方案，通过后可提交。";
 $("pipeline-refresh").disabled=false;
 $("pipeline-history").disabled=state.busy;
 const task=pipelineState.task;
 const snapshot=task&&["request.json","case1_scheme.json","single_nozzle.step"].every(name=>task.files?.some(file=>file.name===name));
 const restorable=snapshot&&task.job_id===$("pipeline-history").value&&!["queued","running"].includes(task.status);
 $("pipeline-restore").disabled=state.busy||state.geometryOnly||!restorable;
 $("pipeline-restore-note").textContent=restorable?"恢复会替换页面配置，使用方案 1 原坐标和本次工况。":task&&!active?"该运行尚未留下完整的方案 1 坐标与配置。":"";
 if(state.busy&&state.job&&state.job!==pipelineState.task?.job_id)$("pipeline-refresh").disabled=true;
 $("pipeline-extra").hidden=$("pipeline-basis").value==="single";$("pipeline-heat").hidden=$("pipeline-basis").value!=="same-heat";
 $("pipeline-third-fields").hidden=!$("pipeline-third").checked;
}
function pipelineNode(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function airCheckDetails(task,row){
 const details=pipelineNode("details",undefined,"pipeline-air-checks");
 const status=pipelineNode("p",undefined,"hint");
 status.setAttribute("role","status");
 details.append(pipelineNode("summary","查看空气冷流收敛判定"),status);
 let loaded=false,loading=false;
 details.addEventListener("toggle",async()=>{
  if(!details.open||loaded||loading)return;
  loading=true;status.textContent="正在核对保存的批次报告…";
  try{
   const result=await pipelineGet(`/api/pipeline-air-checks/${task.job_id}/${row.index}`);
   const stop=result.stop_reason==="iteration_budget_reached"?"达到步数预算":result.assessment.numerical_criteria_met?"达到本次数值检查标准":"请参照运行记录";
   status.textContent=`已计算 ${result.iterations_completed} 步 · ${stop}`;
   const note=pipelineNode("p",undefined,"hint");
   const wrap=pipelineNode("div",undefined,"table-wrap"),table=pipelineNode("table");
   const head=table.createTHead().insertRow();
   for(const title of ["最后一批检查项","实际值","阈值","状态"])head.append(pipelineNode("th",title));
   displayConvergence(result.assessment,note,table.createTBody());
   wrap.append(table);
   details.append(note,wrap);
   loaded=true;
  }catch(error){status.textContent="无法显示原判定。"+error.message;}
  finally{loading=false;}
 });
 return details;
}
async function pipelineGet(path){const r=await fetch(path,{cache:"no-store"}),v=await r.json();if(!r.ok)throw Error(v.error||"无法读取任务");return v;}
function pipelineRequest({useDisplayedGeometry=true}={}){
 const domain=domainParameters("planned");delete domain.scheme_id;
 const basis=$("pipeline-basis").value,comparison={basis,cases:[],fuel_lhv_MJ_kg:numeric("pipeline-lhv")};
 if(basis!=="single")comparison.cases.push({N:numeric("pipeline-n2"),family:$("pipeline-family2").value});
 if(basis!=="single"&&$("pipeline-third").checked)comparison.cases.push({N:numeric("pipeline-n3"),family:$("pipeline-family3").value});
 if(basis==="same-heat")comparison.fuel_heat_input_kW=numeric("pipeline-power");
 const request={design:parameters(),domain,mesh:meshValues(),flow:flowValues(),comparison,section:{axis:$("pipeline-axis").value,position_mm:numeric("pipeline-position")}};
 if(useDisplayedGeometry&&state.selectedGeometry){
  if(state.scheme?.scheme_id!==state.selectedGeometry||Object.entries(request.design).some(([key,value])=>state.scheme.request[key]!==value))throw Error("当前参数与已选排布不一致，请重新载入方案或重新生成。");
  request.selected_scheme_id=state.selectedGeometry;
 }
 return request;
}
function matchesPipelineReview(){
 try{return JSON.stringify(pipelineRequest())===pipelineState.review?.snapshot;}catch{return false;}
}
function clearPipelineReview(stale=false){
 pipelineState.review=null;
 $("pipeline-confirm-run").disabled=true;
 $("pipeline-review").hidden=!stale;
 $("pipeline-review-plan").textContent="";
 $("pipeline-review-checks").replaceChildren();
 $("pipeline-review-status").textContent=stale?"配置已变更，请重新检查并预览。":"";
}
function displayPipelineReview(request,result){
 pipelineState.review={request,snapshot:JSON.stringify(request),result};
 const {comparison,flow}=request;
 const rule={single:"单方案","same-area":"相同安装面积","same-heat":`相同燃料热输入，目标 ${fmt(comparison.fuel_heat_input_kW)} kW`}[comparison.basis];
 const physics=flow.physical_model==="air-isothermal-v1"?"空气冷流":"氢气／空气冷流";
 $("pipeline-review").hidden=false;
 $("pipeline-review-plan").textContent=`${rule} · ${result.cases.length} 个方案 · ${physics} · ${flow.compute_device.toUpperCase()} · 每方案最多 ${flow.iterations} 步。`;
 displayPreflight(result,$("pipeline-review-checks"));
 $("pipeline-review-status").textContent=result.ready_for_cad?"当前检查通过，可以提交。启动时会复核参数与资源。":"处理上方问题后，再次检查并预览。";
}
async function previewPipeline(){
 if(state.busy){$("pipeline-panel").scrollIntoView({block:"start"});return;}
 if(state.geometryOnly||!state.model)return;
 clearPipelineReview();busy(true,"正在检查各方案和可用资源…");
 try{
  const request=pipelineRequest();
  const result=await api("/api/pipeline-check",request);
  displayPipelineReview(request,result);
 }catch(error){
  $("pipeline-review").hidden=false;
  $("pipeline-review-status").textContent=error.message;
 }finally{busy(false);}
 $("pipeline-review-heading").focus({preventScroll:true});
 $("pipeline-review").scrollIntoView({block:"nearest"});
}
async function submitPipelineReview(){
 const review=pipelineState.review;
 if(state.busy||state.geometryOnly||!review?.result.ready_for_cad)return;
 if(!matchesPipelineReview()){clearPipelineReview(true);return;}
 busy(true,"正在复核并提交任务…");
 try{
  const result=await api("/api/pipeline-reviewed",review.request);
  if(!result.started){displayPipelineReview(review.request,result.review);return;}
  clearPipelineReview();
  state.job=result.task.job_id;
  pipelineState.task=result.task;
  $("busy-overlay").hidden=true;
  availability();
  $("pipeline-panel").scrollIntoView({block:"start"});
  try{await refreshPipelineHistory(result.task.job_id);}
  catch(error){notice("任务已提交。读取运行记录失败，请点击「刷新」。"+error.message,"error");}
 }catch(error){
  clearPipelineReview(true);
  $("pipeline-review-status").textContent=error.message+" 请重新检查并预览。";
 }finally{
  if(!state.job)busy(false);
 }
}
function displayPipeline(task){
 const air=task.config.flow.physical_model==="air-isothermal-v1",heads=$("pipeline-rows").closest("table").querySelectorAll("thead th");
 for(const [i,label] of [[3,air?"中心空气 / kg·s⁻¹":"实际热输入 / kW"],[4,air?"外围空气 / kg·s⁻¹":"空气总流量 / kg·s⁻¹"],[5,air?"中心通道总压差 / Pa":"燃料总压差 / Pa"],[6,air?"外围通道总压差 / Pa":"空气总压差 / Pa"]])heads[i].textContent=label;
 for(const option of $("pipeline-map-field").options)option.disabled=air&&["h2","temperature"].includes(option.value);
 if($("pipeline-map-field").selectedOptions[0]?.disabled)$("pipeline-map-field").value="speed";
 if(pipelineState.task?.job_id!==task.job_id)$("pipeline-stop").disabled=false;
 pipelineState.task=task;$("pipeline-result").hidden=false;$("pipeline-message").textContent=task.message;
 const running=["queued","running"].includes(task.status);$("pipeline-stop").hidden=!running;$("pipeline-export").disabled=running;
 $("pipeline-stages").replaceChildren();$("pipeline-rows").replaceChildren();const previous=$("pipeline-map-case").value;$("pipeline-map-case").replaceChildren();
 for(const row of task.cases){
  const card=pipelineNode("div",undefined,"pipeline-case");card.append(pipelineNode("strong",`方案 ${row.index} · N=${row.N} · ${familyNames[row.family]}`));const list=pipelineNode("div",undefined,"pipeline-stage-list");
  for(const stage of row.stages){const box=pipelineNode("div",undefined,"pipeline-stage "+stage.status);box.append(pipelineNode("b",pipelineStageNames[stage.name]),pipelineNode("span",stage.message));list.append(box);}card.append(list);
  if(/许可证|license/i.test(row.error||""))card.append(pipelineNode("p","许可恢复：若使用本机 PLE 且在休眠后失效，请在任务管理器的服务页重启对应许可服务。Fluent 2025 R2 对应 Ansys PLE Licensing 2025 R2，可能需要 Windows 管理员权限；学校网络许可请检查已配置的服务器。恢复后可载入预设重新运行，原失败记录保留。","pipeline-recovery"));
  if(row.restart_message)card.append(pipelineNode("p",row.restart_message,"pipeline-recovery"));
  if(!running&&["failed","completed_with_failures"].includes(task.status)&&task.cases.length===1&&row.stage==="flow"&&row.mesh_id&&!row.flow_job_id&&(row.resource_gate_stopped_before_solver||/^(可用内存不足 4 GiB|输出磁盘可用空间不足 5 GiB)/.test(row.error||""))){
   const resume=pipelineNode("button","复用此网格继续 ↗","button secondary");resume.type="button";resume.disabled=state.busy;
   resume.addEventListener("click",async()=>{if(state.busy)return;try{const request={job_id:task.job_id};if(task.config.flow.physical_model==="air-isothermal-v1")request.iterations=Math.min(task.config.flow.iterations,numeric("flow-iterations"));state.busy=true;availability();const next=await api("/api/pipeline-from-mesh",request);state.job=next.job_id;await refreshPipelineHistory(next.job_id);}catch(e){state.busy=false;availability();notice(e.message,"error");}});card.append(resume);
  }
  if(air&&!running&&row.flow_id)card.append(airCheckDetails(task,row));
  $("pipeline-stages").append(card);
  const tr=pipelineNode("tr");for(const v of [row.index,`${row.N} / ${familyNames[row.family]}`,fmt(row.installation_area_mm2,2),air?fmt(row.center_air_mass_flow_kg_s,8):fmt(row.actual_fuel_heat_input_kW,6),fmt(air?row.outer_air_mass_flow_kg_s:row.actual_air_mass_flow_kg_s,8),fmt(row.pressure_drop_Pa?.fuel_inlet,5),fmt(row.pressure_drop_Pa?.oxidizer_inlet,5),pipelineStatusNames[row.status]||row.status])tr.append(pipelineNode("td",v));
  const view=pipelineNode("td"),button=pipelineNode("button","仅载入排布");button.type="button";button.disabled=!row.scheme_id||running;button.addEventListener("click",()=>showPipelineAssembly(row.index));view.append(button);tr.append(view);$("pipeline-rows").append(tr);
  const option=pipelineNode("option",`方案 ${row.index} · ${familyNames[row.family]}`);option.value=String(row.index);$("pipeline-map-case").append(option);
 }
 if([...$("pipeline-map-case").options].some(x=>x.value===previous))$("pipeline-map-case").value=previous;
 const selected=$("pipeline-map-case").value,firstMap=task.cases.find(row=>task.files.some(f=>f.name===`case${row.index}_speed.png`));
 if(firstMap&&!task.files.some(f=>f.name===`case${selected}_speed.png`))$("pipeline-map-case").value=String(firstMap.index);
 const basis=task.config.comparison.basis;$("pipeline-rule").textContent=(basis==="same-heat"?`相同燃料热输入：目标 ${task.config.comparison.fuel_heat_input_kW} kW；按 ${task.config.comparison.fuel_lhv_MJ_kg} MJ/kg 计算。`:basis==="same-area"?"所有方案使用相同圆形／扇形安装区域。":"当前单方案。")+(!running?` 比较条件${task.comparison_rule_verified===true?"已核对":basis==="single"?"不适用":"尚未全部核对"}；未收敛与接入短测数据不用于正式优选。`:"");
 $("pipeline-files").replaceChildren();for(const file of task.files){const link=pipelineNode("a",file.name);link.href=file.url;link.download=file.name;if(file.name.includes("_unverified_")){link.textContent="诊断 · "+file.name;link.title="未通过验收，仅供失败或中断诊断，不用于方案优选";link.className="unverified-file";}$("pipeline-files").append(link);}
 displayPipelineMap();
}
function displayPipelineMap(){
 const task=pipelineState.task;if(!task)return;const index=Number($("pipeline-map-case").value),field=$("pipeline-map-field").value,row=task.cases.find(x=>x.index===index),file=task.files.find(x=>x.name===`case${index}_${field}.png`);
 $("pipeline-map").hidden=!file;
 if(file){$("pipeline-map").src=file.url;$("pipeline-map").alt=`方案 ${index} 的实际${$("pipeline-map-field").selectedOptions[0].textContent}截面图`;$("pipeline-map-note").textContent=`${task.config.section.axis.toUpperCase()}=${task.config.section.position_mm} mm · 真实单元切面，共同色标 · ${row.numerical_criteria_met?"数值检查通过，物理适用性仍需验证":"保存的未收敛试算场"}。`;}
 else{$("pipeline-map").removeAttribute("src");$("pipeline-map-note").textContent=row?.map_error||row?.error||"该方案尚未取得场图，已生成文件仍可查看和导出。";}
}
async function showPipelineAssembly(index){
 const task=pipelineState.task,file=task.files.find(f=>f.name===`case${index}_scheme.json`);if(!file||state.busy)return;
 busy(true,"正在读取历史排布…");
 try{
  const scheme=await pipelineGet(file.url);
  if(scheme.request.model_id!==task.config.design.model_id)throw Error("排布与历史模型不一致。");
  if(task.config.design.model_id!==state.model?.model_id){
   const restored=await api("/api/pipeline-source",{job_id:task.job_id});
   invalidateModel();state.sources=restored.models;sourceOptions(restored.source.source_id);$("axis").value=restored.model.axis;installModel(restored.model);
  }else invalidate();
  $("template-confirmed").checked=false;
  applyDesignFields(scheme.request);display(scheme);switchView(state.viewer?"3d":"plan");
  notice(`已载入运行记录中的方案 ${index} 排布。要恢复该次工况，请点击「恢复本次配置」。`);
 }catch(e){notice(e.message,"error");}finally{busy(false);}
}
async function restorePipelineConfiguration(){
 if($("pipeline-restore").disabled||!pipelineState.task)return;
 const key=pipelineState.task.job_id;
 busy(true,"正在核对原排布与运行设置…");
 try{
  const data=await api("/api/pipeline-restore",{job_id:key});
  invalidateModel();state.sources=data.models;sourceOptions(data.source.source_id);$("axis").value=data.model.axis;installModel(data.model);
  applyDesignFields(data.scheme.request);display(data.scheme);applyPreset(data.request,{preserveGeometry:true});
  switchView(state.viewer?"3d":"plan");
  $("project-name").value="运行 "+key.slice(0,8);
  notice("已恢复方案 1 原坐标与本次工况。请重新确认供气，检查后可提交新任务或另存工程。");
 }catch(error){notice(error.message,"error");}finally{busy(false);}
}
async function watchPipeline(key){
 const serial=++pipelineState.watch;
 try{for(;;){const task=await pipelineGet("/api/pipelines/"+key);if(serial!==pipelineState.watch)return;displayPipeline(task);
  if(!["queued","running"].includes(task.status)){state.busy=false;state.job=null;availability();notice(task.message,task.status==="completed"?"":"neutral");return;}
  state.busy=true;state.job=key;$("busy-overlay").hidden=true;availability();await new Promise(resolve=>setTimeout(resolve,1200));
 }}catch(e){if(serial===pipelineState.watch){state.busy=false;availability();notice("任务连接中断，可刷新运行记录重新连接。"+e.message,"error");}}
}
async function refreshPipelineHistory(preferred){
 const data=await pipelineGet("/api/pipelines"),previous=preferred||$("pipeline-history").value||new URLSearchParams(location.search).get("run");$("pipeline-history").replaceChildren();
 for(const task of data.tasks){const option=pipelineNode("option",`${task.job_id.slice(0,8)} · ${pipelineStatusNames[task.status]||task.status}`);option.value=task.job_id;$("pipeline-history").append(option);}
 if(!data.tasks.length){$("pipeline-history").append(pipelineNode("option","暂无运行记录"));return;}
 $("pipeline-history").value=data.tasks.some(t=>t.job_id===previous)?previous:data.tasks[0].job_id;
 await watchPipeline($("pipeline-history").value);
}
function initializePipeline(){
 $("pipeline-settings").addEventListener("submit",e=>e.preventDefault());
 for(const id of ["pipeline-basis","pipeline-third"])$(id).addEventListener("input",pipelineAvailability);
 $("run-pipeline").addEventListener("click",previewPipeline);
 $("pipeline-confirm-run").addEventListener("click",submitPipelineReview);
 $("pipeline-restore").addEventListener("click",restorePipelineConfiguration);
 for(const id of ["design-form","pipeline-settings","domain-form","simulation-form"]){
  $(id).addEventListener("input",()=>{if(pipelineState.review&&!matchesPipelineReview())clearPipelineReview(true);});
 }
 $("pipeline-stop").addEventListener("click",async()=>{try{await api("/api/stop-job",{job_id:pipelineState.task.job_id});$("pipeline-stop").disabled=true;}catch(e){notice(e.message,"error");}});
 $("pipeline-export").addEventListener("click",async()=>{const button=$("pipeline-export"),key=pipelineState.task.job_id;button.disabled=true;try{const r=await api("/api/pipeline-export",{job_id:key});if(pipelineState.task?.job_id===key)displayPipeline(await pipelineGet("/api/pipelines/"+key));download(r.download_url,r.filename);}catch(e){notice(e.message,"error");}finally{button.disabled=false;}});
 $("pipeline-refresh").addEventListener("click",()=>refreshPipelineHistory().catch(e=>notice(e.message,"error")));
 $("pipeline-history").addEventListener("change",()=>{pipelineAvailability();watchPipeline($("pipeline-history").value);});
 for(const id of ["pipeline-map-case","pipeline-map-field"])$(id).addEventListener("change",displayPipelineMap);
}
