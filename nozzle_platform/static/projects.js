"use strict";
const projectState={items:[],current:null,ready:false};
function projectAvailability(){
 $("project-details").hidden=state.geometryOnly;
 const locked=state.busy||!projectState.ready;
 const selected=projectState.items.find(item=>item.project_id===$("project-select").value);
 $("project-save").disabled=locked||state.geometryOnly||!state.scheme||state.scheme.request.N>25;
 $("project-load").disabled=locked||!selected?.available;
 $("project-export").disabled=locked||!selected?.available;
 for(const id of ["project-select","project-name","project-refresh","project-import"])$(id).disabled=locked;
}
function invalidateProjectAddress(){
 if(projectState.current||new URLSearchParams(location.search).has("project")){
  const address=new URL(location.href);address.searchParams.delete("project");history.replaceState(null,"",address);
  projectState.current=null;
  $("project-current").textContent="配置已修改，尚未保存为新工程；刷新会丢失本次未保存修改，请先保存。";
 }
}
function setProjectAddress(project){
 const address=new URL(location.href);address.searchParams.set("mode","advanced");address.searchParams.set("project",project.project_id);
 address.searchParams.delete("entry");address.searchParams.delete("run");history.replaceState(null,"",address);
 projectState.current=project.project_id;
 $("project-current").textContent=`已保存工程“${project.name}”。刷新可恢复原坐标及工况，供气模板需重新确认。`;
}
async function refreshProjects(selected){
 const data=await pipelineGet("/api/projects");projectState.items=data.projects;
 const previous=selected||$("project-select").value;$("project-select").replaceChildren();
 for(const item of data.projects){const option=document.createElement("option");option.value=item.project_id;option.textContent=item.available?`${item.name} · ${item.N} 个 · 记录 ${item.project_id.slice(0,6)}`:"工程不可用 · "+item.error;option.title=option.textContent;$("project-select").append(option);}
 if(!data.projects.length){const option=document.createElement("option");option.value="";option.textContent="暂无工程，可保存当前排布与工况";$("project-select").append(option);}
 if(data.projects.some(item=>item.project_id===previous))$("project-select").value=previous;
 $("project-catalog-note").textContent=`共 ${data.total_records} 个工程，最多显示最近 ${data.display_limit} 个。`;
 projectAvailability();
}
async function loadProject(key){
 if(state.busy)return;busy(true,"正在恢复工程原坐标与工况…");
 try{
  const data=await api("/api/project-load",{project_id:key});
  invalidateModel();state.sources=data.models;sourceOptions(data.model.source_id);$("axis").value=data.model.axis;installModel(data.model);
  applyDesignFields(data.scheme.request);display(data.scheme);applyPreset(data.request,{preserveGeometry:true});
  $("project-name").value=data.project.name;$("geometry-save-name").value=data.entry.name;
  setProjectAddress(data.project);$("project-select").value=data.project.project_id;
  switchView(state.viewer?"3d":"plan");
  notice(`已恢复工程“${data.project.name}”，原排布和工况已载入。请重新确认供气并检查参数；保存记录不代表预检或仿真通过。`);
  return data;
 }catch(error){notice(error.message,"error");}finally{busy(false);}
}
function initializeProjects(){
 projectAvailability();
 for(const id of ["mesh-layer-preset","run-study"])$(id).addEventListener("click",()=>invalidateProjectAddress());
 $("project-select").addEventListener("change",()=>projectAvailability());
 $("project-refresh").addEventListener("click",()=>refreshProjects().catch(error=>notice(error.message,"error")));
 $("project-load").addEventListener("click",()=>loadProject($("project-select").value));
 $("project-export").addEventListener("click",async()=>{
  if(state.busy)return;
  busy(true,"正在核对已保存的工程并打包…");
  try{
   const data=await api("/api/project-export",{project_id:$("project-select").value});
   download(data.download_url,data.filename);
   notice("工程包已导出。可在另一套平台的仿真工作台导入。");
  }catch(error){notice(error.message,"error");}finally{busy(false);}
 });
 $("project-import").addEventListener("click",()=>$("project-file").click());
 $("project-file").addEventListener("change",async event=>{
  const file=event.target.files[0];
  event.target.value="";
  if(!file||state.busy)return;
  if(file.size>20*1024*1024){notice("请选择不超过 20 MB 的工程 ZIP。","error");return;}
  busy(true,"正在核对工程包与模型…");
  try{
   const data=await api("/api/project-import",await file.arrayBuffer(),{"Content-Type":"application/zip"});
   await refreshProjects(data.project.project_id);
   await refreshGeometryLibrary();
   notice((data.already_saved?"相同工程已在本机。":"工程包已导入。")+"可点击「载入工程」恢复排布与工况。");
  }catch(error){notice(error.message,"error");}finally{busy(false);}
 });
 $("project-save").addEventListener("click",async()=>{
  if(state.busy||!state.scheme)return;
  try{
   const request=pipelineRequest();busy(true,"正在保存原排布与完整工况…");
   const data=await api("/api/project-save",{name:$("project-name").value,scheme_id:state.scheme.scheme_id,request});
   state.selectedGeometry=state.scheme.scheme_id;
   setProjectAddress(data.project);await refreshProjects(data.project.project_id);await refreshGeometryLibrary();
   notice((data.already_saved?"相同工程已保存。":"工程已保存。")+"刷新可恢复原坐标和工况；保存不代表预检或求解通过。");
  }catch(error){notice(error.message,"error");}finally{busy(false);}
 });
 for(const id of ["design-form","pipeline-settings","domain-form","simulation-form"])$(id).addEventListener("input",event=>{
  if(!event.target.closest("#preset-details,#project-details"))invalidateProjectAddress();
 });
}
