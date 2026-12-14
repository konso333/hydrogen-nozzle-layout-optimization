# 氢燃烧器喷嘴阵列几何布局优化

本项目用于喷嘴阵列参数化设计、几何检查与本地仿真。用户可通过网页导入单喷嘴模型，配置圆形／扇形区域、喷嘴数量及排列，点击一次后由程序完成实体装配、流体域、体网格、Fluent 冷流及结果整理；原有布局搜索模块继续提供几何候选方案。

几何模块不会根据几何指标推断氢转化率、燃烧完全度、温度场、压损或壁面热流。CFD 数据由明确启动的本机 Fluent 任务计算，并核对保存文件；输出中的“Pareto 候选”仍仅表示几何层候选，不表示燃烧性能最优。

## M48 出口位置与回流复核

只读检查 M46 和 M47 的第 500 步保存场。两组的压力出口都位于 Z = 58.5 mm，距喷嘴金属末端 54.5 mm。两组均呈中心流出、外圈回流，沿轴向检查的 37 个内部截面也都有逆流。当前两组均未收敛，尚无法判断下游长度是否足够。

[M48 报告](M48_AIR_OUTLET.md)列出出口流量、内部截面、压力统计方式和长度对照建议。离线脚本 `scripts/review_m48_air_outlet.py` 从已有文件导出三张诊断图和 CSV，不启动 Fluent。

## M47 同网格 Coupled GPU 对照

同一 B0 单喷嘴在两套稳态配置下各完成 500 步。Coupled 末批 z 速度残差最大值较 SIMPLE 降低约 30%，但 x、z 残差和质量不平衡仍超限，两套配置均未通过数值收敛判定。保存场显示两次出口均约有 93.6% 的面积发生回流。平台继续默认使用 SIMPLE，原有收敛门限不变。

详见 [M47 试验设置、逐项判定和出口流量复核](M47_AIR_COUPLING.md)。本地保留原始失败、最终算例、20 对批次数据及残差图。

## M46 单喷嘴空气冷流收敛验证

固定 B0 单喷嘴 851,424 单元网格，两路入口均为空气，速度各 1 m/s，温度 300 K。稳态 SIMPLE 层流在 GPU 上运行 500 步后，最后 25 步的连续性残差最大值为 7.5957e-6，三个速度分量分别为 1.7068e-4、1.8192e-4 和 4.2508e-4。速度残差均超过 1e-4，**未通过数值收敛判定**。最后一批相对质量不平衡为 0.00152%，压降变化为 0.00258%。

独立脚本 `scripts/run_m46_air_convergence.py` 默认仅预检。原始试验已用完启动和步数预算。审核时增加了网格来源校验、独占预算、独立输入副本和工作进程超时保护。原始报告保留在本机 `outputs/platform_m46_air_convergence_review/`。

## M45：外部 Fluent 网格核验与边界对应

在专业工作台（`/?mode=advanced`）新增「外部 Fluent 网格核验与边界对应」面板，支持通过本机绝对路径只读登记 `.msh.h5` / `.cas.h5` 文件（不复制大文件），分块计算 SHA-256 与原始坐标包围盒，提取体单元数、面数、Fluent 来源版本、面区类型、同名 `.dat.h5` 检测与跨文件 `topology_fingerprint`。非内部边界面区支持角色绑定与备注保存，入口与出口默认保持待确认，不替用户猜测空气或燃料入口；源文件缺失或大小变更时禁止更新映射，损坏记录自动隔离。

870 项相关测试通过（含真实 `11.5` 目录两份 `.msh.h5` / `.cas.h5` 隔离只读核验，确认 1,189,110 单元、5,869,550 面、18 入口 + 3 出口及两文件拓扑指纹一致）。本轮未启动 Fluent，仅完成只读结构核验与边界角色登记，不代表 Fluent 2025 R2 求解兼容性或数值收敛通过。证据位于 `outputs/platform_m45_external_meshes_review/`。

## M44：查看空气冷流收敛判定

在「自动仿真」的已结束空气冷流记录中，展开各方案的「查看空气冷流收敛判定」。页面列出实际步数、连续通过批次数，以及最后一批的残差、质量不平衡、压降变化和相应阈值。平台用保存的批次数据复核判定。报告缺失、与该方案不匹配或判定不一致时显示原因。

用真实历史记录核对，75 步的单喷嘴质量不平衡为 0.62028%，高于 0.5% 阈值，速度残差也超限。100 步的双喷嘴质量不平衡为 0.33638%，但速度残差仍超限，连续通过批次为 0／2。两条记录的原结论均为未收敛。本轮仅回读保存的报告，866 项相关测试通过。证据位于 `outputs/platform_m44_air_checks_review/`。

## M43：入口与出口位置诊断

「检查并预览」会在轴向参数有问题时显示当前 Z 值、安装面、模型端点及允许范围。对供氢带，页面按中心与半宽计算上下界，只列出违反的位置关系，并提供定位按钮。改动后重新预检即可核对。

使用真实 B0 历史记录验证了由入口和供氢带产生的两项问题。依次调整两个字段，轴向预检通过，并保留原 9 喷嘴坐标。实际流道和边界仍由后续 CAD 检查。证据位于 `outputs/platform_m43_axial_diagnostics_review/`。

## M42：恢复历史仿真配置

在「自动仿真」的运行记录中选取一条已结束的任务，点击「恢复本次配置」，即可载入方案 1 的原模型、参考点、原坐标、腔体、网格、流动设置、比较规则和截面。其他比较方案恢复其数量和排列设置，由平台在下一次计算时生成。恢复后请重新确认供气模板并预检，也可以另存为工程。每个方案仍可单独选择「仅载入排布」。

浏览记录保留当前页面配置。恢复前核对原始请求、模型和方案 1 文件及其关联，文件缺失或损坏时会提示。真实 B0 历史记录已验证恢复、预检和另存后刷新，旧工况中的入口位置问题可在预检中定位。本轮验证只读取了历史结果，真实求解没有启动。

## M41：仿真提交前检查与方案预览

在仿真工作台点击「检查并预览」，查看各方案的喷嘴数量、排列、保存坐标来源，以及本次比较规则、计算设备和迭代上限。页面列出腔体等可定位问题、供气确认状态和当前资源。修改运行参数后需要重新预览。

检查通过后点击「确认并启动仿真」。后端在创建任务前复核参数和资源，条件发生变化时返回检查结果。预览结果为参数和资源快照，实际 CAD 流道、网格质量、许可证、显存和收敛仍由后续阶段检查。

847 项相关测试通过。真实 B0 工程验证了两方案的网页预览、字段定位、参数变更失效、390 px 布局和资源变化拦截。任务提交与结果显示通过模拟队列验证。证据位于 `outputs/platform_m41_run_review/`。

## M40：工程包导出与导入

在仿真工作台的「工程保存与恢复」中选中已保存的工程，点击「导出所选工程」。在另一套已安装的平台中点击「导入工程包」，选中 ZIP 后再点「载入工程」，即可恢复模型、安装参考点、原坐标、调整历史、比较规则与工况。工程包上限为 20 MB，只携带模型和配置。载入后需重新确认供气模板。

导入核对文件清单、哈希、工程与排布的关联，再检查真实 CAD。重复导入复用已有记录，保留工程编号和原保存时间。导入到列表时保留当前页面的配置，直到用户选择载入。

843 项相关测试通过。真实 B0 工程在本机两套独立平台目录间完成网页迁移，核对了无原模型导入、重复包、损坏包、390 px 页面和目标重启。证据位于 `outputs/platform_m40_project_transfer_review/`。本轮验收覆盖工程迁移，未启动 Fluent。

## M39：工程保存与恢复

在仿真工作台的「工程保存与恢复」中输入名称，点击「保存当前排布与工况」，会把原排布与完整工况绑定保存在本机。页面地址绑定该工程，刷新网页或重启平台后可恢复原模型及参考坐标、原始喷嘴位置、调整历史、腔体、网格、流动设置、比较规则和截面参数。恢复后供气模板需重新确认，程序不会自动运行仿真。

同名同内容重复保存复用原记录；配置改变后另存为新记录，旧记录保留，列表中的短编号用于区分同名记录。配置编辑后移除旧工程地址并提示尚未保存；套用预设也会使旧工程地址失效。保存可保留尚待修正的腔体参数，保存成功不等于预检通过或求解收敛。工程库适用于当前 1～25 喷嘴的仿真配置，几何方案库继续支持更大排布。

工程采用暂存后原子发布；中断可重试，已生成的有效几何记录可能保留供复用。恢复前核对工程、引用几何和模型源文件，损坏记录显示不可用且保留原文件。工程记录保存配置，网格和 CFD 结果仍由各自的运行记录管理。

832 项相关测试通过。真实 B0 原目标 50→实际 9 的工程核对了完整配置、重复保存、网页刷新、服务重启、原坐标预检、新旧记录并存、损坏保护及无 WebGL 的 390 px 页面。本轮新增真实流体域、网格和 Fluent 为 0，材料位于 `outputs/platform_m39_project_continuity_review/`。

## M38：保留排布套用单方案工况

带已保存排布进入仿真工作台后，选择同一模型及参考坐标的预设，点击「保留排布，套用单方案工况」，即可填入腔体、网格、求解与截面设置；当前数量、区域、原坐标和调整历史保持不变。上方「载入整套预设（替换排布参数）」继续提供原来的整套恢复。

保留排布的操作明确按单方案配置，不套用预设里的附加方案和热输入目标。供气确认清空，需重新核对并点击「检查参数与资源」；预设尺寸不保证适合当前阵列。模型／轴线／参考点不匹配、原文件损坏或几何参数已编辑时拒绝套用，已有设计与工况保留。超过 25 个喷嘴可继续几何设计，不能由此突破仿真上限。套用只填入当前页面，几何刷新恢复与参数预设仍按各自已有保存规则处理。

808 项相关测试通过。真实 B0 的 11 喷嘴方案套用双喷嘴预设后保留原排布，单方案设置、供气重新确认、按原坐标预检与腔体修正、损坏保护、整套载入原行为及 390 px 已核对。本轮新增真实流体域、网格和 Fluent 为 0，材料位于 `outputs/platform_m38_preserve_layout_preset_review/`。

## M37：已保存方案并排比较

在几何方案库勾选 2～4 条记录，点击「比较所选方案」，即可查看各方案二维图、原目标与实际数量、区域尺寸、安装面积、包络、间隙要求与实际几何指标；可载入其中一项继续设计。原坐标沿用保存记录，比较本身不改变当前设计。

平台分别核对模型与参考坐标、数量、面积、边界和包络／间隙要求。等面积但形状不同仍单独提示，避免把不同条件误当成同条件对比。原目标来自记录中的调整历史；单喷嘴没有相邻间距时显示「—」。图片按各自区域缩放，请以表内数值判断尺寸。

点击「导出所选比较包」可保存 CSV、含条件差异的 JSON、各方案原坐标及二维图，并附哈希清单。导出时重新核对源文件与记录，拒绝损坏或变更的比较；CSV 对用户文本作公式防护，JSON 保留原文。比较包不包含实体 STEP、网格或 CFD，相同燃料热输入尚未在此核对，几何指标不能代表燃烧性能。

788 项相关测试通过，真实 B0 的 9／11 喷嘴记录比较、50→9 调整历史、等面积异形区域、四条选择上限、导出校验、损坏记录与 390 px 页面已核对。本轮新增真实流体域、网格和 Fluent 为 0，材料位于 `outputs/platform_m37_saved_comparison_review/`。

## M36：几何记录包导入与迁移

首页点击「导入已有方案」，或在几何方案库点击「导入记录包」，选择平台导出的几何 ZIP，即可恢复原单喷嘴模型、坐标、安装参考点和数量／尺寸调整记录。记录包上限 20 MB，目标电脑需已安装平台及 CAD 依赖。

导入先核对清单、哈希、坐标与图像，再用 CAD 读取 STEP 核对单位、包络与体积。相同记录重复导入复用已有条目，原记录名和保存时间保留。模型源文件采用原子写入，有效记录包可恢复同来源的损坏 STEP，已有损坏的几何条目继续保留并报错。几何记录包的内容为模型与排布，仿真工况另外配置。

768 项相关测试通过，真实 B0 在两套独立平台目录间的网页导出／导入、原目标 50 采用 9 的记录、重启恢复、9 实体 STEP 重读和 390 px 核对通过。旧 M30 的 11 喷嘴记录包兼容性也已核对。本轮新增真实流体域、网格和 Fluent 为 0，材料位于 `outputs/platform_m36_geometry_transfer_review/`。

## M35：预检问题清单与参数定位

运行前检查会集中列出腔体与入口参数问题，并提供「修改对应参数」按钮。点击会展开相关设置、滚动并聚焦输入框，修改后重新检查即可查看剩余问题。供气模板未确认时提供定位入口。

基础数值错误先集中检查，通过后再检查入口位置、供氢带顺序、出口位置和包络等几何约束。745 项相关测试通过，真实 B0 浏览器核对六项问题逐项改正、无效尺寸与入口数量定位、原坐标保持和 390 px 布局。证据位于 `outputs/platform_m35_preflight_guidance_review/`，本轮新增真实流体域、网格和 Fluent 求解为 0。

## M34：带已选排布配置仿真

在几何工作台点击「带此排布配置仿真」，当前排布会先保存，再带入专业工作台。方案 1 的运行前检查与后续流程使用已保存坐标，原数量／尺寸调整记录随结果保留。进入后需配置并核对燃烧室、供气和工况，点击检查参数可查看具体不匹配原因。其他对比方案按各自参数生成。

编辑几何参数后，原排布引用失效，需重新生成或载入。参数预设保存生成参数，几何方案库保存原坐标。超过 25 个喷嘴的几何仍可设计，当前仿真运行入口显示数量上限。740 项相关测试、真实 B0 浏览器配置与预检通过；提交按钮验收在浏览器侧拦截，控制器求解使用合成接口，本轮新增真实 Fluent 求解为 0。审核材料位于 `outputs/platform_m34_saved_geometry_simulation_review/`。

## M33：方案可靠保存与刷新恢复

在几何工作台保存方案后，当前页面会绑定已保存记录，刷新可恢复该方案。相同名称与内容重复保存会复用记录；相同名称的新排布会单独保留。

方案文件先写入独立暂存目录，全部完成后一次性发布到方案库。写入失败可重新保存，同时保存同一方案时会复用已完成记录。历史记录仍按坐标、模型和文件哈希核对后载入。725 项相关测试及真实浏览器保存、刷新、重复记录和 M32 操作复核通过。验收材料位于 `outputs/platform_m33_reliable_save_review/`。

## M32：保存快速排布并继续设计

快速排布完成后，点击「保存并继续设计」，当前模型、坐标与数量／尺寸调整记录会保存到方案库，并在几何工作台打开。可直接比较排列、修改间隙或导出实体 STEP。打开保存链接或刷新页面可恢复已保存方案；编辑参数后需重新生成并保存。

采用调整建议后，工作台使用实际采用的数量、半径和全部几何约束。记录缺失时显示可操作提示；三维预览不可用时仍可查看俯视图和导出。719 项相关测试及真实浏览器的跨页、重启恢复、原目标保留、390 px 和十一实体 STEP 导出核查通过。审核记录位于 `outputs/platform_m32_workspace_continuity_review/`。

## M31：零基础快速排布首页

打开本机平台首页，使用自动载入的示例喷嘴，输入数量后点「生成排布」，即可查看俯视图、三维装配并下载排布与坐标。也可点「导入我的模型」选择单喷嘴 STEP／STP，或展开安装尺寸和排列选项。没有工程尺寸时，页面为几何试排选取示意圆形区域。固定区域放不下时，显示经核验的调整方案，由用户点击采用。模型能预览的数量在输入框旁显示。

有项目模型包时优先载入 B0，其他安装使用随代码提供的通孔示例喷嘴。导入模型的快速结果使用默认方向与参考点，工程使用前需核对。专业工况、Fluent 和原几何方案库分别通过 `/?mode=advanced` 和 `/?mode=geometry` 进入。718 项相关测试通过，首次使用仍待项目队员盲测。

## M30：独立几何工作台与方案库

用途：让队员在 `/?mode=geometry` 独立比较四种排列、选择三维装配、保存和回放几何成果，无需进入 Fluent。新增同条件几何比较包及精确坐标集合标记，记录库跨重启保留坐标、模型来源和原始调整目标，并在文件或来源损坏时拒绝载入。真实 B0 四排列／十一喷嘴、服务重启、原目标50的调整记录、实际记录包及11实体STEP导出核查通过，717项相关测试通过。仅几何，不做流动或燃烧排名；本轮新增流体域、网格与Fluent为0，已获用户批准随 M31 上传。[用途、操作与证据](M30_GEOMETRY_WORKSPACE.md)。

## M29：智能排布与可行性建议

本次发布一并包含此前待上传的 M23、M24、M27、M28 基础代码和用途说明。原始仿真、审核大文件、本机配置和临时文件保留本地；历史未收敛与验证限制保持不变。

用途：优先落实老师提出的前端设计能力。修复圆形预设被隐藏扇形字段阻断提交的问题，扩展确定性排布搜索，支持保持数量自动尝试其他排列；未找到时给出必要条件诊断、已核验数量及半径建议，点击后才采用并记录原始目标。真实 B0 的圆形 10／11／15／50／100 喷嘴、120° 扇形 20 喷嘴、建议采用和十喷嘴 STEP 导出通过网页核查，697 项相关测试通过。有限搜索不保证最大容量或全局最优；本轮未启动网格／Fluent、旧预算未恢复，已于2026-11-07获用户批准随本次发布。[用途、操作与证据](M29_LAYOUT_DESIGN_ASSISTANT.md)。

## M28：多喷嘴空气冷流自动仿真首版

用途：先完成用户独立操作的软件闭环。新增明确的单一空气定温模式，真实 B0 单／双喷嘴均从网页完成装配、网格、GPU、速度／压力图与下载；603 项相关测试通过，两个实际 ZIP 各 34 个数据文件逐项哈希一致。两组仍未收敛、网格独立性未验证；文件可重开，但边界速度严格重读保持未通过。累计 GPU 200 步（含失败 25 步）、CPU 求解 0 步，原失败保留，不追加续算；已于2026-11-07获用户批准随本次发布。[用途、操作、证据与限制](M28_AIR_COLD_FLOW_PLATFORM.md)。

## M24：纯氢小通道 CPU／GPU 通量对照

用途：用解析答案缩小GPU组分报告异常范围。256单元、同初态对照中，CPU实际5步约0.26秒，GPU自动提前停止实际1步；两边保存场均满足纯氢解析条件，但CPU即时报告正确、GPU即时报告把全部流量计入N2。异常已在GPU报告路径复现，内部根因和真实混合喷嘴完整通量仍未解决。657项相关测试及桌面／手机／审核包哈希核查通过，未新增真实喷嘴长算，已于2026-11-07获用户批准随本次发布。[用途、实际证据及限制](M24_PURE_HYDROGEN_FLUX_REFERENCE.md)。

## M23：冷流物性选择与完整收支核查

用途：明确正式物性候选，并在完整收支证据不足时停止续算。实际双喷嘴组成上两种混合律的黏度／导热率最大差异约16.96%／58.72%，保留原公式为正式候选，兼容物性不作等价替代。实际仅新增1步GPU，旧接口和显式计算域报告均把纯氢入口流量记入N2，被核查拒绝；原失败与解析纠错记录保留，未进入正式收敛或三档研究。646项相关测试及真实只读报告页／手机／下载哈希核查通过，已于2026-11-07获用户批准随本次发布。[用途、实际证据及限制](M23_COLD_FLOW_QUALIFICATION.md)。

## M22：双喷嘴组分启动与保存重读核查

用途：隔离绝对线性容差影响，自动区分保存场合格、文件可读取、严格重读保持与正式收敛，并允许明确因资源预停的单方案复用已验证网格。2026-10-31 真实双喷嘴网页任务复用 1038535 单元网格完成 100 步 GPU，保存场及独立重读所检字段通过，四类场图、三维装配与 38 文件下载包核查通过；求解仍未收敛。630 项相关测试通过，本节点累计新增 200 GPU 步、CPU 求解 0、零迭代读取 3 次后停止，原失败记录保留。本节点已于 2026-10-31 经用户审核并批准上传。[用途、实际证据及限制](M22_DUAL_NOZZLE_STARTUP_AND_REOPEN.md)。

## M21：双喷嘴组分核查与场值质量检查

用途：防止组分和合格掩盖温度／流场失稳，增加完整保存场检查，并提供默认关闭的 GPU 组分线性诊断选项。真实双喷嘴同网格对照使组分和偏差由 4.07e-6 降到 3.56e-8，但仍高于 1e-8，明确保持失败并保留诊断数据；另一组失稳候选也被拒绝。新增 200 步 GPU、CPU 求解 0 步后停止，未宣称修复、正式收敛或网格独立性通过。[用途、真实结果及审核范围](M21_SPECIES_AND_FIELD_HEALTH.md)。本节点已于 2026-10-26 经用户审核并批准上传。

## M20：真实喷嘴工况预设与一键验收

用途：在网页保存、载入及备份整套模型／工况配置，运行前检查参数和资源；使用用户提供的真实 B0 模型验证自动流程。真实单喷嘴重新建模、划分 851424 单元网格、100 步 GPU 和四类场图完成，状态为未收敛；双喷嘴完成 100 步后保存组分闭合失败，明确保留失败及诊断文件，未宣称验收通过。559 项相关测试通过；本节点已于 2026-10-26 经用户审核并批准上传。[操作、原生记录、用途与限制](M20_REAL_NOZZLE_PRESETS.md)。

## M19：多喷嘴一键冷流工作流与方案比较

用途：将分步功能串成用户独立操作的一键流程，支持相同安装面积／燃料热输入的串行方案比较、实际保存场的四类云图、历史记录恢复及整包下载。当前限已实现的供气模板与有界冷流接入短测；失败、未收敛及未取得数据均显示原因，不生成正式燃烧性能排名。本节点已于 2026-10-25 经用户审核并批准上传。[使用方法、输出与核查范围](M19_ONE_CLICK_WORKFLOW.md)。

## M18：组分报告交叉核查与有界 GPU 收敛判定

用途：逐项核对组分报告，避免总流量相符掩盖纯氢入口被报告为 N2；从实际指标重新判定连续 GPU 收敛，并在报告页区分历史基线与本轮新增工作。许可恢复后完成两个零迭代 CPU 读取对照及一个单步 GPU 诊断，刚计算完及重读后均复现错误报告，保存场和实际黏度核查通过。完整通量仍未取得，因此只新增 1 步 GPU 后停止，剩余 99 步不自动使用，整批续算和正式三档保持关闭。本次经用户批准，与 M19 分提交发布。[用途、实际结果与复现](M18_SPECIES_CONVERGENCE_REVIEW.md)。

## M17：单会话 GPU 核查与平台验证报告页

用途：核对同一初值下单会话与保存重启的差异，取得实际总压，并将验证结果接入平台只读报告页。主界面右上角可进入“仿真验证报告”，分别查看保存点、收敛和物理范围，下载图表与原始审核记录；缺失指标显示“未取得”，校验失败隐藏通过状态。浏览报告不启动 Fluent，也不会把历史单喷嘴记录套用到当前新阵列。本节点已于 2026-10-25 经用户审核并批准上传。

单会话新增 100 步、11 个保存点通过，总压差最终约 5.77291／8.38340 Pa；271 项相关检查及真实浏览器下载／手机排版核查通过。正式收敛仍未通过，末批出口／内部场变化约 15.39%／1.45%。传统组分报告与保存组分矛盾，完整通量保持未取得；实际入口扩散关闭，域内扩散仍参与计算。全部 Fluent 已退出，正式三档继续停止。[用途、实际结果、界面入口与复现](SINGLE_SESSION_GPU_REVIEW.md)。

## M16：真实喷嘴 GPU 分批延续与收敛趋势核查

用途：自动执行有总步数上限、逐批审核和失败停止的原公式 GPU 延续，并定位历史超调。保持组分松弛因子 0.1，四批各 25 步的保存重启链已完成，20 个保存检查点全部通过，单元组分和最大偏差约 4.00e-15；相关 222 项检查通过，全部 Fluent 进程退出。本节点已于 2026-10-24 经用户审核并批准上传。

正式收敛仍未通过：末批共同出口场变化约 15.36%、内部截面约 1.46%，残差和连续稳定性仍未达标。静压稳定不能替代总压核查，本轮只验证有界重启链，真实喷嘴导热耦合及网格独立性仍待验证，正式三档保持停止。[用途、自动运行方式、定位图与完整结果](GPU_STABILITY_REVIEW.md)。

## M15：非均匀组分 GPU 导热核查与喷嘴启动过渡

用途：自动运行空间变化组成的 GPU 导热对照，并从实际保存温度和壁面热量验证原混合导热公式，补充真实喷嘴启动超调的分段实验与独立审核。本节点已于 2026-10-24 经用户审核并批准上传。

四条冻结组成带、256 单元的质量加权／原公式／保存重启三组验证通过，原公式实际逐面热量与解析值最大相对偏差约 9.38e-14。真实 851803 单元喷嘴在组分松弛因子 0.01 和 0.1 的短测中，五个保存点通过；两条恢复原值 1.0 的路径均再次超调并被拒绝，启动过渡尚未解决。相关 301 项回归通过，全部 Fluent 进程退出。没有放宽 1e-8 组分门限，没有开放原物性正式 GPU 或恢复三档；真实喷嘴导热场、严格收敛与网格独立性仍未验证。[用途、复现方式与完整成功／失败对照](NONUNIFORM_GPU_TRANSPORT_REVIEW.md)。

## M14：真实单喷嘴 GPU 黏度与重启核查

用途：自动执行真实单喷嘴的原混合公式 GPU 短测，独立核对保存场、实际数值设置和保存重启，为后续正式平台接入提供依据。本代码节点已于 2026-10-24 经用户审核并批准上传。

2026-10-24 已完成真实 851803 单元粗网格的五项 GPU 对照与重启核查。原设置、一阶组分及仅收紧绝对容差均未通过原组分闭合门限；进一步收紧组分线性控制后，原二阶格式的末两个保存点通过，从该合格末态重启的三个保存点也通过，实际黏度与步初组成的原公式吻合。源任务首步仍有超调，真实导热率及严格收敛未验证，不能说全程或原物性全部通过。相关 238 项检查通过；全部原生进程退出，正式三档仍停止。大型仿真数据与本机配置保留在本地。[用途、实际证据与限制](NOZZLE_GPU_TRANSPORT_REVIEW.md)。

## M13：GPU 原混合物性小算例与重启验证

用途：在正式喷嘴计算前，验证 Fluent 原生 GPU 实际采用原混合黏度与导热率公式，并确认保存后重启仍有效。256 单元固定组成导热算例的实际黏度、导热量和温度与解析结果相符，保存重启通过，相关 211 项检查通过。提供自动运行、进程内编译兼容修正和独立审计脚本；本节点已于 2026-10-23 经用户审核并批准上传。[用途、运行方式、实测记录与限制](GPU_TRANSPORT_BENCHMARK.md)。

上传前，平台接口、GPU、物性、网格及导出相关回归共 **356 项通过（13.49 秒）**；不含真实 CAD 回归，也未重新启动 Fluent。

本次同时收录此前的 GPU 界面接入和网格核查依赖。真实喷嘴的原物性 GPU 试算、CPU/GPU 收敛解一致性及网格独立性仍待验证，正式三档研究保持停止；大型仿真原始数据保留在本地。

## M13 网格研究：整体网格细化与收敛验证（修订中）

自动生成整套尺寸场统一细化的粗／中／细网格，运行二阶冷流与严格收敛检查，比较压降 GCI、内部截面及出口的速度和氢气分布，支持逐档查看和原始数据导出。单喷嘴整体四面体和首轮壁面层三档均已完成严格数值收敛及独立原始文件复核，但所采样场仍未通过 2% 网格收敛检查。新版通过 2016 项回归及三档真实网格预检；粗档达到 2000 步仍未严格收敛，中档超时。按用户 CPU 降温与独立 GPU 测试要求，已停止正式计算并备份检查点。原模型导入本机 GPU 求解器时会改变两项物性，已拦截。共同兼容物性的独立粗网格短测已完成：两进程 CPU 3.62 秒/步、单 GPU 0.63 秒/步；仅计时 5 步，不代表正式模型加速或网格收敛。全部仿真进程已退出，正式三档研究仍停止。[用途、方法、范围与真实验证记录](M13_GRID_STUDY.md)。

## M12：网格质量改善与冷流收敛验证

联合检查 Fluent 正交质量与长宽比，直接转换多面体、有限次改善内部单元并保留最佳网格；收敛检查覆盖连续两个完整批次的全部残差，界面逐项展示守恒与压降稳定性是否通过。单喷嘴与 9 喷嘴均在 125 步达到数值标准，导出包增加逐步残差及网格改善记录。[用途、筛选标准与真实验证记录](M12_MESH_QUALITY_AND_CONVERGENCE.md)。本节点已于 2026-10-21 经用户审核通过。

## M11：体网格生成与 Fluent 冷流任务

从公共流体域自动生成并检查真实四面体网格，支持后台进度、停止任务和网格导出；接入本机 Fluent 非反应氢气／空气试算，按实际保存的计算文件核实数据与收敛状态。[用途、操作、建模范围与验证说明](M11_VOLUME_MESH_AND_COLDFLOW.md)。

## M10：公共流体域与边界自动构建

在阵列平台左侧设置公共燃烧室与入口模板，可自动构建喷嘴内部通道连接同一公共腔的流体 CAD，核对逐喷嘴入口和公共出口，分色查看并导出 STEP／BREP 及命名边界包。本节点支持逐喷嘴入口，不含公共供气腔；后续体网格与冷流任务见 M11。[用途、建模边界与审核说明](M10_SHARED_FLUID_DOMAIN.md)。

## M9：多喷嘴阵列交互设计平台

**用途：将已有喷嘴排列算法封装为用户可独立操作的本地软件，为多喷嘴阵列的设计、几何检查和后续 Fluent 建模提供统一入口。** 用户在界面导入单喷嘴 STEP，设置数量 N、圆形／扇形安装区域、蜂巢／向日葵／方阵／环形排列及几何约束，程序自动生成坐标、复制定位并显示真实三维模型，无需聊天或手动逐个摆放喷嘴。

- 输出：二维排布图、交互三维预览、坐标 CSV、参数与检查记录 JSON，以及经过重新读取核验的实体阵列 STEP。
- 启动：安装 `requirements-platform.txt` 后，双击 `启动阵列设计平台.cmd`，或运行 `python scripts/run_platform.py`，浏览器打开 `http://127.0.0.1:8765`。
- 模型：本项目工作区可读取 10.18 模型包中的 B0/V1/V2/V3；模型包不随代码上传，其他电脑可自行导入 STEP，或通过 `--archive` 指定本地模型包。
- 当前范围：已完成阵列几何设计，公共流体域、网格和 Fluent 自动求解待后续节点接入；本节点不输出 CFD 数据。
- 验证：完整回归 1768 项通过、2 项可选 CAD 测试模块跳过；最终平台专项 29 项通过，并完成真实模型、浏览器交互、单位转换和 STEP 导出验证。

详见 [M9 用途与功能说明](M9_NOZZLE_DESIGN_PLATFORM.md)及[启动、实现范围与验收记录](PLATFORM_MILESTONE_1.md)。本节点已于 2026-10-20 经用户审核通过。

## GPU 接入验证（独立短测）

平台冷流界面新增 GPU／CPU 与输运物性选项。本机已从真实界面完成 851803 单元、双精度 100 步原生 GPU 短测，计算段 46.91 秒，保存文件、逐步残差、边界通量及导出包独立复核通过；相关自动化回归 258 项通过。GPU 默认及最多 100 步，失败不回退 CPU，结果明确标为接入验证。质量加权兼容物性与原模型不同，暂未开放 GPU 三档网格验证；正式收敛、物性适用性和 CPU／GPU 收敛解一致性仍待验证。[使用范围、失败记录与实际证据](PLATFORM_GPU_INTEGRATION.md)。

后续物性核查发现，当前组分常数下的干燥氢气／空气组成扫描中，两种混合律的黏度差异最高约 17.25%、导热率约 58.73%，不能直接视为等价替代。新增只读核查程序、曲线和原公式 GPU UDF 候选；候选的本机初始化实验达到时限，未得到新的完成迭代，正式计算继续停止。相关 180 项检查通过。[核查用途、复现方法、实验限制与下一步](GPU_TRANSPORT_REVIEW.md)。

随后已通过 256 单元原混合公式 GPU 小算例及保存重启验证：保存的实际黏度、导热量、温度与解析结果相符。新增显式启用的进程内编译兼容修正、自动运行与独立审计脚本，相关 211 项检查通过；正式喷嘴物性及 CPU/GPU 收敛解对照仍待验证，三档研究继续停止。[用途、运行方式、实测记录和范围](GPU_TRANSPORT_BENCHMARK.md)。

## 圆形／扇形安装域与仿生布局对照

独立入口 `scripts/search_shape_layouts.py` 支持固定空间搜索容量／显式模型功率，
以及给定模型功率时搜索最小安装端面面积；比较蜂巢（三角晶格）、向日葵、矩形和环形。
扇形检查完整喷嘴到外圆弧和两条径向边的余量。真实安装尺寸与喷嘴能力未知时保持待定；
四个可运行 JSON 示例均为合成演示，输出不属于 CFD 数据。
详见 [输入、数学定义与运行说明](SHAPE_LAYOUT_SEARCH.md)。原工程链和 M2–M8B 协议保持原样。
新增[前后截面装配约束与真实尺寸对照](ASSEMBLY_SECTION_SEARCH.md)：分别检查14 mm喷管、20 mm后法兰，
区分38／40 mm安装面与42 mm燃烧腔边界；真实尺寸搜索保留改孔待老师确认及功率未知状态。

## 14 mm 实体喷嘴：工程配置与几何校验

最新 CAD 喷嘴外径已确认为 **14 mm**。独立配置
[examples/engineering_nozzle_14mm.json](examples/engineering_nozzle_14mm.json)
记录这一尺寸；安装区域半径、喷嘴外缘之间的最小间隙、喷嘴外缘到区域边界的最小余量尚未确定，均显式保存为 `null`。
历史 `GeometryConfig()` 和旧实验的 `d=4 / R=55 / s_min=8` 保持原值，不代表最新喷嘴的工程安装要求。

只读检查：

```bash
python scripts/inspect_engineering_config.py --config examples/engineering_nozzle_14mm.json
```

当前输出 `parameters_complete=false`，并列出三个待定参数；不生成坐标、写结果或调用 Fluent。
需要检查参数是否齐全时追加 `--require-complete`，待定参数存在时退出码为 `2`。
输入格式或数值非法也会报错，不会回退到旧默认值。

所有尺寸字段单位均为 mm：

| 字段 | 含义 | 当前值 |
| --- | --- | --- |
| `nozzle_outer_diameter_mm` | 实体喷嘴外径，不是内部流道直径 | 14 |
| `installation_radius_mm` | 圆形有效安装区域半径 | null |
| `nozzle_edge_gap_mm` | 两个喷嘴外缘之间的最小间隙，不是中心距 | null |
| `wall_clearance_mm` | 喷嘴外缘到安装区域边界的最小余量 | null |

明确提供参数后，检查器计算：`最小中心距 = 外径 + 外缘间隙`，
`最大中心半径 = 安装区域半径 - 外径/2 - 壁面余量`。
显式的 `0` 表示零间隙，不能代替尚未确定的 `null`。
`parameters_complete=true` 仅表示输入齐全，不证明已能容纳目标 N、已完成制造校核或具有更优燃烧性能。

第一步建立配置和检查入口；第二步接入现有几何约束校验；第三步接入单个工程排布生成与独立导出。
第四步接入同一工程安装条件下的可变 N 搜索；第五步接入选中候选的 M2 几何归档与工程附加记录；
第六步接入保留实际安装条件的 M6 CFD 交接；第七步接入区分安装尺寸与流体域的 Fluent 准备文件；
第八步接入内部流道 STEP 模板的单位、坐标基与逐喷嘴定位清单。
第九步用 CAD 内核实际复制这些流道，并导出、重新读取和复核阵列 STEP/BREP。
这份工程配置不能作为 `run_search_experiment.py --config` 的 M3 搜索设计使用；
工程生成与搜索入口均保留实际安装半径与余量记录。

第二步可只读检查已有坐标。先在工程配置副本中明确填写三个待定参数，再运行：

```bash
python scripts/inspect_engineering_config.py --config path/to/engineering.json --coordinates path/to/coordinates.csv --N 24
```

当前仓库模板仍包含 `null`，用它校验坐标会直接报错，不默认采用 55 mm 安装半径或零间隙。
坐标 CSV 支持原 `x_mm,y_mm` 和 M2 的 `nozzle_id,x_mm,y_mm,z_mm` 格式，单位 mm；
M2 格式要求 `z_mm=0`，不自动投影非平面坐标。

适配器 [engineering_geometry.py](engineering_geometry.py) 复用原 `GeometryConfig` 和几何校验函数：

- `R = installation_radius_mm - wall_clearance_mm`，此 R 仅为校验半径。
- `d = nozzle_outer_diameter_mm`，保持实体外径，不通过放大直径代替间隙。
- `s_min = nozzle_outer_diameter_mm + nozzle_edge_gap_mm`，单位 mm。

报告同时保留原工程配置 `configuration`、校验参数 `validation_geometry`、
约束结果 `validation` 以及实测外缘间隙、壁面余量和两者的剩余裕量 `measured_clearances_mm`。
`boundary_ok` 包含壁面余量要求；`overlap_ok` 检查实体是否重叠；`spacing_ok` 另外检查装配间隙。
少于两个喷嘴时，喷嘴之间的间隙为 `null`；没有喷嘴时，壁面余量也为 `null`。
校验要求明确的正整数 N，空坐标不能通过。数值容差沿用 `1e-9 mm`，报告中的裕量不作截零处理。

坐标校验通过退出码为 `0`，几何约束失败为 `1`，配置不完整或输入错误为 `2`。
检查过程不修改坐标文件、不保存新排布、不运行 Fluent；旧几何接口和历史结果保持原样。

### 第三步：生成单个工程排布

先在工程配置副本中填写已确认的安装半径、装配间隙和壁面余量，再准备布局参数 JSON。
例如矩形布局的参数文件格式如下；这里的 **16 mm 节距和 4×6 数量组合仅演示格式，不是已确定的工程方案**：

```json
{"spacing": 16, "rows": 4, "columns": 6}
```

明确提供 N、布局和参数文件后运行（文件路径需替换为自己的副本）：

```bash
python scripts/generate_engineering_layout.py --config path/to/engineering.json --layout rectangular --N 24 --parameters path/to/parameters.json --output-dir outputs/engineering_layouts/new_run
```

支持现有内置矩形、三角晶格、环形、扇形等生成器；参数沿用各生成器接口，长度单位 mm、角度单位 rad。
固定 N=24 的旧 baseline 仍使用其原有布局参数；需要改变节距、环半径或 N 时选通用布局类型。
入口复用 [engineering_layout.py](engineering_layout.py)、现有 `CaseSpec` 和几何校验，不修改旧生成算法。
安装区域或间隙仍为 `null` 时直接拒绝生成；也不会自动放大安装区域、降低间隙、改变 N 或重用旧坐标。

生成成功后，新目录包含：

- `coordinates.csv`：沿用 `nozzle_id,x_mm,y_mm,z_mm` 格式，单位 mm，`z_mm=0`。
- `layout.png`：实体喷嘴按真实外径绘制，分别标注安装边界、壁面余量后的外缘极限和允许中心边界。
- `generation.json`：原工程配置、完整解析后的生成参数、几何编号、校验结果、实测间隙与余量，以及 Git/运行环境记录。

`geometry_case_id` 沿用 M2 的几何规格编号，标识的是扣除壁面余量后的几何输入；
不同实际安装半径和壁面余量可能得到同一编号，必须同时保留 `configuration`，不能把该编号当作完整工程或 CFD 工况身份。
`geometry_case_spec` 可通过现有 `CaseSpec.from_normalized(...).generate()` 重现坐标。
这些文件属于独立工程几何预览，不是 M2/M3 归档，也不证明制造或 CFD 就绪。

输出目录必须尚不存在，重复运行应换新目录。几何不可行退出码为 `1`，配置不完整、参数或输出错误为 `2`，成功为 `0`。
配置和几何失败不会创建输出目录；`generation.json` 最后写入，若导出中途失败，应将该目录视为不完整结果并选择新目录重试。
本入口不运行 Fluent。当前项目模板的三个待定参数保持 `null`，因此还不能据此生成实际工程阵列。

### 第四步：工程条件下的可变 N 搜索

[engineering_search.py](engineering_search.py) 将同一份完整工程配置转换为现有 M3 搜索设计，
复用原有参数预检、生成器、几何约束、去重、评价指标和 Pareto 计算。
搜索组文件只声明 `schema_version`、`name`、`groups`，可选 `description` 与 `symmetry_tolerance`；
不能通过 `geometry_space`、`blocks` 或布局参数覆盖工程尺寸。
工程模板仍有三个 `null`，入口会拒绝搜索，也不会默认运行旧的 426 组设计。

[examples/engineering_search_groups.json](examples/engineering_search_groups.json) 演示矩形、三角晶格的 N 范围与节距组合，
以及固定数量的扇形参数组合。**该文件中的数量、节距、半径和角度仅演示格式，使用前需另行确认。**
完整工程配置与明确的搜索组副本准备好后运行：

```bash
python scripts/search_engineering_layouts.py --config path/to/engineering.json --search path/to/search_groups.json --output-dir outputs/engineering_search/new_run
```

每个组的 `N` 可为正整数、离散列表或 `{"start": 12, "stop": 40, "step": 4}` 范围，
从 start 按 step 递增，取不超过 stop 的值。
组内将每个 N 与每份 `parameter_sets` 交叉组合；`rows*columns`、环喷嘴数和扇区数量等必须与每个 N 匹配。
例如环形的 `points_per_ring` 随 N 改变时，应分别建组，不能用不匹配的数量组合继续搜索。
所有组在生成坐标前完成预检；非法参数使整次搜索报错，有限的几何不可行方案则记录失败原因并继续。
参数是显式搜索选择：改变安装半径不会自动缩放环半径、扇区半径或节距。

新输出目录包含 `search_report.json`、`feasible_candidates.csv`、`pareto_candidates.csv`；
存在有限几何目标的可行候选时还输出 `pareto_tradeoffs.png`。
JSON 保存原工程配置、实际校验参数、完整 M3 搜索设计与逐案规格、去重来源、不可行原因、
各 N 的可行数量和 Pareto 数量、几何目标定义及 Git/运行环境记录。
CSV 保留实际安装半径、实体外径和两项要求间隙，并给出实测间隙和壁面余量；
`minimum_spacing_margin`、`minimum_boundary_margin` 分别为两者相对要求的剩余裕量。
两种 CSV 即使没有记录也保留表头；单喷嘴的两喷嘴间距为空值，不纳入当前 Pareto。

筛选目标沿用现有定义：同时最大化 N、最近邻均匀性与最小中心距，比较范围限于本次全部唯一可行候选。
`largest_feasible_N` 只是**给定 N 和参数组合中**找到的最大可行数量；
零可行时为 `null`，不能当作安装空间的理论容量上限，更不能当作功率或燃烧效率最优数量。
此处还没有反应 CFD 性能目标。
报告中的 `case_id` 沿用有效几何规格编号，需与原 `configuration` 一同保留，含义与第三步的 `geometry_case_id` 相同。
报告中的完整 `specifications` 可通过 `CaseSpec.from_normalized(...).generate()` 重现坐标。
选定方案后，也可用对应的 N、布局类型和布局参数，通过第三步入口独立生成坐标和安装边界图；
第三步命令行使用其默认容差，因此搜索采用自定义容差时应直接重放完整规格。
输出属于工程搜索报告，不是 M2/M3 归档。

成功且至少有一个可行方案退出码为 `0`；零可行时仍保存诊断报告，退出码为 `1`；
配置不完整、搜索参数非法或导出错误为 `2`。输出目录必须尚不存在，`search_report.json` 最后写入。
配置或预检失败不创建输出目录；导出失败的目录视为不完整结果，重试应另选新目录。

### 第五步：批量导出候选并归档

[engineering_archive.py](engineering_archive.py) 读取第四步保存的 `search_report.json`，
按原工程配置和完整搜索设计重放，核对规格、case ID、约束结果、计数和 Pareto 标记。
报告与当前代码重放结果不一致时明确拒绝归档，不自动修正旧报告。
原搜索报告按原字节复制到归档中，并记录 SHA-256；历史 provenance 保留，M2 另外记录本次归档环境。

默认归档本次报告的几何 Pareto 候选：

```bash
python scripts/archive_engineering_candidates.py --report path/to/search_report.json --output-dir outputs/engineering_archives/run_01
```

追加 `--select all` 可归档全部可行方案；也可用一个或多个 `--case-id case_v1_...` 明确指定可行方案，
包括非 Pareto 方案。指定 case ID 与 `--select` 不能同时使用；重复、未知、不可行或空选择会报错，且不创建输出。
仅有单喷嘴时可能没有当前几何 Pareto 候选，需要显式选择 `all` 或其 case ID。
输出目录必须尚不存在；批次内部仍由原 M2 分配唯一 run ID。

每个批次保持原 M2 的 `run.json`、`case.json`、`coordinates.csv`、`layout.png`、`validation.json`、`metrics.json`，
完整规格及自定义的几何/对称性容差直接保留，不经过第三步入口的默认参数。
CSV 继续使用 `nozzle_id,x_mm,y_mm,z_mm`，单位 mm、`z_mm=0`。
额外增加：

- 批次 `engineering_run.json`：工程配置、候选选择、M2 关联、工程文件校验和与批次状态。
- 批次 `search_report.json`：原始搜索报告副本。
- 各 case 的 `engineering.json`：完整规格、原安装尺寸、约束结果、实测间隙及壁面余量。
- 各 case 的 `engineering_layout.png`：实际安装边界、预留壁面余量后的外缘极限与允许中心边界图。

**安装尺寸应查看 `engineering_layout.png`**；原 M2 的 `layout.png` 表示扣除壁面余量后的有效几何区域。
原 M2 文件与协议不修改，工程附加记录也不把几何 case ID 改成完整 CFD 工况身份。
每份归档都必须保留原工程配置，因为不同安装半径和壁面余量可能对应同一几何规格。

归档完成前自动校验 M2 文件、源报告重放、工程配置、工程文件校验和与逐案对应关系。
日后可只读复核（此模式不写入或修复文件）：

```bash
python scripts/archive_engineering_candidates.py --verify path/to/engineering_run.json
```

校验通过退出码 `0`，可读取但校验不匹配为 `1`；输入非法、文件不可读取或归档失败为 `2`。
工程附加文件导出失败时，工程批次记录为 `failed`；M2 几何批次自身的完成状态独立保留。
失败目录不继续作为已完成工程结果使用，重试应另选新目录。
当前模板的三个待定参数仍是 `null`，实际工程阵列尚需确认尺寸；归档不运行 Fluent，CFD 状态保持 `not_started`。

### 第六步：工程候选的 CFD 交接

[engineering_cfd.py](engineering_cfd.py) 先复核第五步的完整工程归档，再为其中**明确指定的一个 case ID**
调用原 M6 `export_cfd_package`。每次提供一份工况/模型配置，多个候选或工况需分别调用；
不默认选取 Pareto、不套用旧单喷嘴网格或先前的通流工况。

复制 [examples/engineering_cfd_profile.template.json](examples/engineering_cfd_profile.template.json)，
按 [M6 工况与结果契约](M6_CFD_HANDOFF.md) 填写 `operating_condition`、`simulation_config`，
并将 `required_metrics=null` 改为明确的非空指标列表，例如 `["pressure_loss"]`。
模板的未知物理输入保留 `null`；即使选好指标后能生成交接包，也不表示物理输入完整或求解就绪。
多入口速度、组分基准、压力参考和壁面条件需在带单位的 `extras` 中明确声明；
摩尔分数正式字段不能直接填写质量分数，不自动换算或推导当量比。

```bash
python scripts/prepare_engineering_cfd.py --archive path/to/engineering_run.json --case-id case_v1_... --profile path/to/cfd_profile.json --output-root outputs/engineering_cfd
```

原 M6 包结构、身份算法、结果契约和状态机不变。适配器将实际安装半径、实体外径、要求外缘间隙与壁面余量，
以带 `mm` 单位的四项数值写入 `simulation_config.extras.engineering_mounting`，参与 CFD 身份。
该扩展由已复核的工程归档提供，工况文件不能覆盖它。工程配置名称保留作说明，不参与身份。
例如 `安装半径=60 / 壁面余量=3` 与 `65 / 8` 可对应同一有效几何半径 57，
但生成不同 CFD ID；这两个组合仅用于测试，**不是已确认的实际尺寸**。

每个 M6 包额外包含 `engineering_handoff.json`：原工程配置、完整工程 case 记录、规范工况、
四层身份关联、相对源引用和文件校验和。此文件最后发布，失败时标记 `failed`；
底层 M6 导出失败可能仅留下不完整目录，均不能通过工程复核，重试须保留失败记录并换输出根。
输出不得写入源工程归档内部；同一 run/CFD ID 的已有包拒绝覆盖，不创建 attempt 或 CFD 数值。

只读复核会重新验证 M6/M2、完整工程归档、实际安装尺寸与工况身份、指标契约及工程附加文件：

```bash
python scripts/prepare_engineering_cfd.py --verify path/to/engineering_handoff.json
```

成功退出 `0`，可读取的附加记录或指标契约不匹配退出 `1`，输入非法、源损坏或导出失败退出 `2`。
搬迁时须保留 M6 包与源工程归档的相对位置；仅复制交接包不能完成依赖源文件的完整核验。
校验和用于发现文件变化，不是数字签名。

这些安装条件不是三维流体域定义。`ready_to_execute` 始终为 `false`；
安装半径不能直接当作燃烧室流体域半径，实体 14 mm 外径不能当作喷口或流道直径。
旧 M7 仍将 M2 有效半径映射为其准备层的 `chamber_radius`，新扩展在 M7 中保留为 `unsupported`；
后续需显式适配真实流体域，不能将旧准备映射直接用于三维建模或运行。
本入口不生成网格、不启动 Fluent、不声称完成 M8 执行条件；当前工程模板的三个待定尺寸仍为 `null`。

### 第七步：工程 Fluent 准备与尺寸语义复核

[engineering_fluent.py](engineering_fluent.py) 读取第六步的 `engineering_handoff.json`，
复核工程/M6/M2 源文件，复用 M7 的设置检查、坐标换算、注释式 journal 和 readiness 生成逻辑。
通过独立入口导出，原 M7/M8 接口与文件协议保持原样：

```bash
python scripts/prepare_engineering_fluent.py --handoff path/to/engineering_handoff.json --output-dir outputs/engineering_fluent/new_preparation
```

新几何记录分别标明 `installation_radius`（实际安装半径）、`validation_radius`（扣除壁面余量后的几何校验半径）、
`nozzle_outer_diameter`（实体外径），以及最小喷嘴外缘间隙、最小壁面余量和最小中心距；长度均带 `mm` 单位。
保留原坐标字节与逐点 `centers_m = centers_mm × 0.001`，不以 14 mm 外径推导内部通流面积。
`chamber_radius`、`axial_length`、`nozzle_passage_geometry` 缺少明确来源时均为 `unresolved`。
旧 `simulation_config.extras.axial_length` 单项声明保留为未适配扩展，不自动当作燃烧室轴向长度。

如果已经确认圆形燃烧室流体域，可在**第六步工况文件副本**的 `simulation_config.extras` 中明确提供
`engineering_fluid_domain`，重新生成 CFD 交接包；准备设置不能覆盖物理输入。
该可选扩展必须包含以下三个键，未知尺寸仍用 `null`：

```json
{
  "engineering_fluid_domain": {
    "coordinate_frame": "layout_xy_origin_z_axis",
    "chamber_radius": null,
    "axial_length": null
  }
}
```

这里的 frame 声明圆形截面与排布共用 XY 原点、轴线沿 Z；不能用于任意偏心或倾斜流体域。
已知尺寸使用 `{"value": 正数, "unit": "mm"}`，必须同时明确 frame，不自动转换单位。
检查喷嘴中心是否位于所声明的圆形截面内，沿用原几何容差；**此检查不证明内部流道或喷口完整落在流体域内**。
流体域与旧轴向长度同时声明且不一致时拒绝准备。改变流体域会改变 CFD ID；
14 mm 外径、安装区域和壁面余量均不自动成为燃烧室尺寸，内部供氢/氧化剂流道与真实面区仍待建模确认。

可选 `--settings` 指向 [examples/engineering_automation_settings.template.json](examples/engineering_automation_settings.template.json) 的副本，
填写原 M7 支持的 `mesh` 与 `numerical_settings`；空对象表示未指定，没有默认网格尺寸或迭代次数。
数值/网格准备设置只改变准备摘要，不改变 CFD ID。

新目录包含 `engineering_automation_manifest.json`、`engineering_automation_spec.json`、
`engineering_geometry_input.json`、`prepare_engineering.jou`、`readiness.json` 和 `coordinates_mm.csv`。
完成标记最后写入并自动复核，导出失败会尽可能记录 `failed`；无法写入时可能留下缺少完成标记的不完整目录。
已有目录、CFD 包内部和源工程归档内部均拒绝作为输出位置。

只读复核会从源工况和保存的设置重建所有文件，拒绝修改尺寸、换算、journal 命令、readiness 或校验和后的结果：

```bash
python scripts/prepare_engineering_fluent.py --handoff path/to/engineering_handoff.json --verify path/to/engineering_automation_manifest.json
```

成功退出 `0`，输入/核验/导出错误退出 `2`。源工程归档与 M6 包搬迁须保留相对位置；
仅有准备文件无法完成全链路复核。准备文件采用独立名称和类型，不作为原 M8A/M8B 的执行包使用。
`ready_to_execute` 始终为 `false`，journal 全部为注释；不创建 attempt、网格、CAS/DAT 或 CFD 数值。
当前实际安装尺寸仍待确认；本步骤没有构建真实三维流体域，也没有启动 Fluent。

### 第八步：内部流道 CAD 模板定位

[engineering_cad.py](engineering_cad.py) 为后续 CAD 建模输出逐喷嘴复制变换。
它先重放第七步和上游工程归档，再读取一份明确指定的**单喷嘴内部流道 STEP**。
现有单喷嘴网格或 CAS 不能作为 STEP 模板输入；实体装配也不能仅凭外径当作内部流道。

复制 [examples/engineering_cad_template.template.json](examples/engineering_cad_template.template.json)
到本地配置目录，填写：

- `source_step`：内部流道 STEP 的绝对路径，或相对这份配置文件的路径；`source_sha256` 必须与文件一致。
- `source_length_unit`：STEP 原始坐标的 `mm` 或 `m`，必须与文件中的简单 SI 长度单位声明一致。
  混合、换算单位或无法识别的 STEP 单位会拒绝，需要先用 CAD 工具明确转换；不会猜测单位。
- `nozzle_outer_diameter_mm`：对应实体喷嘴外径，必须等于上游已核验配置；不是从流体包围盒推断的流道直径。
- `reference_origin`：原 STEP 坐标中的安装参考点，使用 `source_length_unit`。
  该点会定位到每个喷嘴中心的 `z=0` 平面；参考点是否为出口必须按实际建模约定核对。
- `reference_x_direction`、`reference_axis_direction`：原 STEP 坐标中的单位向量，分别定义目标 +X 和 +Z；两者必须垂直。
  目标 +Y 由 `axis × x` 确定，以保持右手坐标系。所有喷嘴沿用同一方向，不附加径向转角。

例如，**已核对为 mm、原点位于参考面、轴向为 +Y、周向参考为 +X** 的流道模板，
可填写原点 `[0,0,0]`、X 方向 `[1,0,0]`、轴向 `[0,1,0]`；
转换为 `(x,y,z)_目标 = (x,-z,y)_原模型 + (x_i,y_i,0)`。
这些向量必须与具体模板匹配，不能当作所有 CAD 的默认值。

```powershell
python scripts/prepare_engineering_cad.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --output-dir outputs/engineering_cad/new_placement
```

新目录保存原样复制的 `template.step`、原样坐标 `coordinates_mm.csv`、
`cad_placement_plan.json` 和最后发布的 `cad_placement_manifest.json`。
每个实例包含沿用坐标 CSV 顺序的 `nozzle_id`、中心坐标和 `transform_mm_from_source`。
矩阵约定为行优先的 4×4 矩阵乘原 STEP 列向量 `[x,y,z,1]`，结果单位 mm：
`p_target_mm = s * R * (p_source - reference_origin) + centre_mm`；`s` 为 1 或 1000，除此之外不缩放喷嘴。
输出不得覆盖已有目录，也不得写入任何源归档、准备包、模板或配置目录内部。
输入错误发生在创建输出前；后续 I/O 错误会尝试写入 `failed` 标记，写标记也失败时可能留下不完整目录。
失败后保留目录并另选输出位置，始终以全链路复核为准。

只读复核仍需明确提供同一组上游文件和模板配置，重新构造所有矩阵与文件内容。
修改矩阵并重算输出校验和不能通过复核：

```powershell
python scripts/prepare_engineering_cad.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --verify path/to/cad_placement_manifest.json
```

成功退出 `0`，输入、导出或核验错误退出 `2`。输出的 `placement_digest` 绑定模板字节、参考坐标基和上游准备记录，
是建模清单摘要；不重定义 M6 CFD ID，不能据此把不同 CAD 或流道当作同一科研案例求解。
源路径只用于本地读取，不写入清单；搬迁后复核仍须提供可用源文件，并保留上游归档相对位置及模板配置原始字节。
需要搬迁模板时采用相对路径并保持文件布局；绝对源路径失效后需另建配置、重新导出，不能编辑已有封存清单冒充复核通过。

此步仅验证输入文件、单位声明和定位变换，**不解析或验证 BRep 流道拓扑，不生成阵列 STEP 或网格，也不启动 CAD/Fluent**。
`source_geometry_checked`、`cad_built`、`mesh_generated`、`ready_to_execute` 均保持 `false`，
不会消除第七步的流道、边界、网格或执行待定项。后续仍需 CAD 内核实际复制流道、检查交叠与包容、
按计算范围构建公共腔体/供给空间、重新关联实际边界并划网格；独立流道复制清单不证明喷嘴之间存在流动相互作用。
工程安装半径和两种余量的三个 `null` 仍保留，当前不能以演示尺寸生成实际阵列。

### 第九步：实际构建独立流道阵列 CAD

[engineering_cad_build.py](engineering_cad_build.py) 在第八步清单核验通过后，
用 Gmsh/OpenCASCADE 导入真实 STEP 并复制内部流道。此步需要可选依赖：

```powershell
python -m pip install -r requirements-engineering-cad.txt
```

适配器固定使用 Gmsh 4.15.2，在进程内运行 CAD 内核、不打开 GUI，限制为单线程；
拒绝复用或关闭调用者已经初始化的 Gmsh 会话。原 M0–M8 入口和第八步清单协议保持原样。
实现参照 [Gmsh 官方 STEP 导入与单位说明](https://gmsh.info/doc/texinfo/#t20)。

先检查上游输入，默认行为与显式 `--inspect` 相同；不初始化 CAD 内核或创建输出目录：

```powershell
python scripts/build_engineering_cad.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json
```

明确构建 CAD，输出必须为新目录，且位于所有源目录外：

```powershell
python scripts/build_engineering_cad.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json --build --output-dir outputs/engineering_cad_build/new_array
```

模板必须能被 CAD 内核读为恰好一个具有有限正体积的三维实体。
导入统一转换为 mm，随后使用刚体旋转和平移应用第八步变换，避免重复执行 m→mm 缩放。
每个副本核对体积、质心、面数和总数量。所有副本方向相同，因此对首个副本进行外径圆柱包容测试，
结合已核验的坐标外缘约束限定各流道的安装投影；此测试使用圆柱布尔差集，不能以 CAD 轴对齐包围盒代替圆形边界。
外径声明与真实流道不相容、额外实体或无效 BRep 会被拒绝，不会用空壳 STEP 冒充已建模。

输出包括 `array.step`、`array.brep`、`cad_build_report.json` 和最后发布的 `cad_build_manifest.json`。
报告记录来源摘要、单位、逐喷嘴体积/质心/包围盒/面数、总流道体积以及检查容差。
两种 CAD 文件导出后均重新读取，按质心唯一匹配每个喷嘴，并核对体积、面数和实体对称差的体积。
长度核对容差为 `1e-6 mm`；体积差容差为 `max(1e-7 mm³, 原流道体积 × 1e-8)`，
这些是 CAD 几何检查容差，不是网格验收或求解收敛标准。
OpenCASCADE 可能向标准输出写入 STEP 转换日志，CLI 的最终 JSON 位于日志之后。
本机验收使用正常控制台输出；曾在 PowerShell `*>` 重定向下于 Gmsh DLL 加载阶段出现原生异常，
因此没有把该重定向方式作为已验收的日志接口。原生内核崩溃无法由 Python 捕获，未完成目录须重新复核。

完成后的只读复核会从原始上游重新在内存中构建阵列，再读取两个输出文件比较几何；
不修改文件、不重写 CAD，也不相信仅重算过的校验和：

```powershell
python scripts/build_engineering_cad.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json --verify path/to/cad_build_manifest.json
```

成功退出 `0`，输入、依赖、构建或复核错误退出 `2`。构建/复核较复杂的真实 STEP 可能耗时数分钟。
依赖或 BRep 检查失败时不创建输出目录；写文件阶段失败会尝试标记 `failed`，标记也无法写入时可能留下不完整目录。
保留失败目录并更换输出位置重试，以完整复核为准；已有目录始终拒绝覆盖。

`cad_built=true` 只表示独立流道副本已构建并通过上述检查，不能证明输入实体已正确选取全部氢气/氧化剂通道。
`internal_passage_identity_checked`、`shared_chamber_built`、`boundary_mapping_ready`、`mesh_generated` 和
`ready_to_execute` 仍为 `false`，也不会改变 M6 CFD ID、创建 attempt 或科研数值。
实际内部流道语义、公共腔体或供给空间、边界关联、网格与 Fluent 执行仍需单独接入。
仅复制独立流道不构成喷嘴间相互作用的计算域；三个实际安装尺寸仍未确认，演示阵列不作为实际工程方案。
CAD 文件和运行报告保存于本地忽略目录，不随代码上传 GitHub。

### 第十步：关联阵列 CAD 边界面

[engineering_boundaries.py](engineering_boundaries.py) 在第九步 CAD 完整复核后，
将明确标注的单喷嘴边界关联到每个副本，同时核对 STEP 和 BREP。
原 M0–M8 接口、CFD ID 和既有封存文件不变，继续使用可选 Gmsh 4.15.2 依赖。
此步处理独立内部流道，不添加公共燃烧室或供给腔。

默认只检查上游，不初始化 CAD；显式 `--inventory` 会读取源 STEP，打印边界配置草稿：

```powershell
python scripts/prepare_engineering_boundaries.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json --inventory
```

将该 JSON 保存为 UTF-8 的 `.local/boundary_labels.json`。
通用空模板见 [engineering_boundary_labels.template.json](examples/engineering_boundary_labels.template.json)。
清单中的单位固定为 **mm**，即使源 STEP 使用 m，面积和质心也已转换为 mm²/mm。
每个面包含 `surface_type`、`area_mm2`、`centre_of_mass_mm` 和初始为 `null` 的 `role`。
根据实际流道和边界证据，将所有面的 `role` 分别填写为 `fuel_inlet`、`oxidizer_inlet`、`outlet`、`wall`，
并在 `classification_note` 记录标注依据；四类均须非空。不要默认把未识别的面归为壁面。
源 STEP 的 SHA-256 必须匹配；外径、旧 face ID 或二维坐标不作为边界物理含义的证明。

准备带边界的几何包，输出必须是所有源目录以外的新目录：

```powershell
python scripts/prepare_engineering_boundaries.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json --cad-build path/to/cad_build_manifest.json --boundary-profile .local/boundary_labels.json --prepare --output-dir outputs/engineering_boundaries/new_array
```

适配器用面类型、面积、质心唯一匹配源面，按已核验的刚体变换关联每个副本，
检查全部边界恰好覆盖一次、实体间不共用边界面、各类边界的连通面片数量保持一致。
无法唯一识别的面对称情况、遗漏、重复、非法角色或几何不一致均拒绝发布成功包。
面积容差为 `max(1e-7 mm², 面积 × 1e-7)`，质心各坐标容差为 `1e-6 mm`。
连通面片数量与 CAD 面数分别记录，不能把周期曲面分片数直接当作物理孔数。

输出 `array.brep` 原样副本、`array_boundaries.geo`、`boundary_mapping.json` 和最后发布的 `boundary_manifest.json`。
JSON 分别记录两种 CAD 的逐喷嘴/逐面关联；面 tag 只适用于该文件、内核版本和导入方式。
`.geo` 以相对路径加载同目录 BREP，建立四类命名 Physical Surface 和 `internal_fluid` Physical Volume；
发布前重新加载它并检查分组成员与面几何。不要把 STEP 的 tag 套入 BREP，或修改/搬走其中单个文件。
加载文件没有网格、求解或外部进程指令。几何仍以 mm 表示，后续网格导出 Fluent 时需要明确单位转换。

只读复核会重新验证全部上游 CAD，再重做两种文件的面关联、加载分组，比较完整报告。
重算输出校验和不能掩盖映射修改；修改后的 `.geo` 在解析前即被拒绝。

```powershell
python scripts/prepare_engineering_boundaries.py --handoff path/to/engineering_handoff.json --automation path/to/engineering_automation_manifest.json --template-profile .local/internal_flow_template.json --placement path/to/cad_placement_manifest.json --cad-build path/to/cad_build_manifest.json --boundary-profile .local/boundary_labels.json --verify path/to/boundary_manifest.json
```

成功退出 `0`，错误退出 `2`；写文件期间失败会尝试标记 `failed`，已有目录拒绝覆盖。
复杂 CAD 的上游复核可能耗时数分钟。`boundary_mapping_ready=true` 仅表示按提供的标签完成几何关联，
`physical_boundary_roles_confirmed` 和 `internal_passage_identity_checked` 仍为 `false`，程序不独立证明标签语义正确。
`mesh_generated`、`ready_to_execute`、`scientific_eligible` 均为 `false`，不创建 Fluent attempt 或 CFD 数据。
当前三个真实安装尺寸仍待确认；本地演示使用真实流道和测试排布，不能当作最终工程阵列。
边界标签、本地 CAD 和输出报告保留在 D 盘忽略目录，GitHub 只上传通用代码、模板、测试与文档。

## 安装

建议使用 Python 3.10 或更高版本：

```bash
python -m pip install -r requirements.txt
```

所有命令均在 `nozzle_layout_optimization/` 目录执行。

## 支持的布局

- `A_Rectangular`：固定 N=24 的 6×4 矩形 baseline，节距 18 mm。
- `B_Hexagonal`：固定 N=24 的 4-5-6-5-4 三角晶格 baseline，最近邻节距 16 mm。
- `C_Double_Ring`：固定 N=24 的 8+16 双环 baseline。
- `D_Triple_Ring`：固定 N=24 的中心点+7+16 三层 baseline。
- `rectangular`：可参数化矩形网格。
- `hexagonal`：可参数化二维三角晶格。
- `ring`：显式设置每个环的半径、喷嘴数和相位角。
- `sector`：单扇形或多扇区布局，支持多个径向层和整体旋转。
- `radial_spoke`：等角度径向辐射布局。
- `staggered_ring`：相邻圆环按 `delta_theta` 依次错位。
- `nonuniform_ring`：显式或幂律设置非均匀环半径和各环数量。
- `deterministic_irregular`：由确定性径向律和角度增量生成的非网格对比布局。
- `cross_5`：opt-in 的固定五喷嘴十字拓扑；`pitch` 为项目自由参数，不推广为任意 `cross_N`。

所有生成器使用统一接口：

```python
from layouts import generate_layout

points = generate_layout(
    layout_type="sector",
    N=24,
    R=55,
    d=4,
    s_min=8,
    num_sectors=4,
    points_per_sector=6,
    inner_radius=18,
    outer_radius=46,
    sector_angle=3.141592653589793 / 6,
    angular_offset=3.141592653589793 / 16,
    radial_levels=3,
)
```

角度参数均使用弧度。相同参数始终产生完全相同的坐标。生成器返回：

```text
[(x1, y1), (x2, y2), ...]
```

生成阶段会检查点数、圆形边界、喷嘴重叠和最小中心距。`s_min` 表示最小中心距；实际硬约束为：

```text
任意两个喷嘴中心距 >= max(d, s_min)
任意喷嘴中心半径 <= R - d/2
```

M1 输入契约：数量参数要求严格的 Python/NumPy 整数，拒绝 bool、浮点数（包括 `4.0`）和字符串。环排列的连续参数（半径、相位、径向指数）接受可转换为有限 float 的值，例如 `ring_radii=["20"]`；通用几何配置仍要求有限实数及合法范围。`include_center` 接受 Python/NumPy 布尔标量，不接受任意真值对象。

优化目标先转换为 float，有限数字字符串和 Decimal 可以参与比较，无法转换的值及 NaN/Inf 不进入 Pareto 前沿。公共生成入口统一验证扩展生成器的最终坐标；独立几何诊断对有限但非法的尺寸/间距返回失败报告，生成入口则严格拒绝。搜索只过滤几何不可行，输入错误与程序异常继续抛出。完整契约、兼容影响及验收记录见 [M1_VALIDATION.md](M1_VALIDATION.md)。

## M2：可追溯实验归档

旧生成、比较和搜索入口仍保持默认行为。新归档通过独立入口启用：

```bash
python scripts/archive_experiment.py
```

该示例归档矩形 baseline、带旧 candidate ID 的双环搜索候选和扇区排列，并逐一从保存参数重新生成核验。每次运行创建独立的 `outputs/runs/<run_id>/run.json`，其 `cases` 索引关联各 case 的 JSON、坐标 CSV、PNG、硬约束验证和几何指标。

`run_id` 表示一次实验批次；`case_id` 是完整规范化规格的确定性 SHA-256 身份。同一规格跨 run 保持同一 case ID；原 `candidate_id` 保留为兼容字段。参数单位为 mm / rad，Git、环境和运行时间单独保存为 provenance。CFD 初始状态为 `not_started`，所有未提供的 CFD 指标为 `null`。

用于论文、答辩、正式 CFD 交接的 run，应尽量在包含生成代码的 **clean Git working tree** 下生成，并记录依赖环境。`dirty=True` 只表示存在未提交修改；当前不保存未提交源码快照，因此 commit hash 本身不足以完全复现 dirty run。

检查某个 case 的局部文件和几何再生成结果：

```bash
python scripts/archive_experiment.py --verify outputs/runs/<run_id>/cases/<case_id>/case.json
```

完整归档核验另用 `verify_run()`，检查 run/case/provenance/CFD 的关联，并核验所有 case 的文件和再生成结果：

```bash
python scripts/archive_experiment.py --verify-run outputs/runs/<run_id>/run.json
```

API、归档结构、身份规则、CFD 交接契约和 M2 验收结果见 [M2_EXPERIMENTS.md](M2_EXPERIMENTS.md)。

## 生成 N=24 baseline

```bash
python scripts/generate_baselines.py
```

可覆盖几何参数：

```bash
python scripts/generate_baselines.py --R 55 --d 4 --s-min 8
```

四个 baseline 使用原项目已经验证过的数学构造，不使用随机采样。

## 比较 N=24 扩展布局

```bash
python scripts/compare_layouts.py
```

该脚本比较四个 baseline，以及 sector、radial、交错环、非均匀环和确定性非网格示例。

## 可变 N 搜索

默认搜索 N=12～40：

```bash
python scripts/search_variable_n.py
```

也可指定范围和几何约束：

```bash
python scripts/search_variable_n.py --N-min 12 --N-max 40 --R 55 --d 4 --s-min 8
```

程序对每个 N 构造多个确定性候选，过滤越界、重叠、间距不足或数量不正确的方案，然后计算几何指标。搜索使用三个相互独立的最大化目标：

1. N；
2. `uniformity_score`；
3. `min_center_distance`。

程序采用非支配解/Pareto frontier，不把三个量随意相加，也不输出唯一“最佳 N”。

## 几何评价指标

M4 将硬约束、几何描述和优化目标分开：

- `validate_layout_constraints()` 只判定数量、边界、重叠和最小间距；
- `evaluate_geometry_metrics()` 只计算带单位、定义域和方向元数据的几何指标；
- `evaluate_geometry()` 是保留给旧调用方的兼容组合报告；
- `ObjectiveProfile` 显式引用指标，不另算一套数值，也不使用加权总分。

完整数学定义、单位、N=0/1/2 行为、不变性和科研解释边界见 [M4_GEOMETRY_EVALUATION.md](M4_GEOMETRY_EVALUATION.md)。

几何评价包括：

- 最小中心距；
- 最近邻距离均值和标准差；
- spacing/boundary 约束裕量；
- 最大、平均中心半径、径向标准差及其尺度归一化形式；
- 质心偏移及归一化形式；
- 基于质心中心化二阶矩的各向异性；
- x 轴、y 轴和原点中心对称性；
- 最近邻距离变异系数与几何均匀性分数。

对每个喷嘴 i，先计算最近邻距离 `q_i`。定义：

```text
CV_nn = std(q_i) / mean(q_i)
uniformity_score = 1 / (1 + CV_nn)
```

分数范围为 0～1，越高表示各喷嘴的局部最近邻距离越一致。它是空间规则性的几何代理指标，不是燃烧效率。单一圆环也可能具有很高的最近邻规则性，因此分析时应同时查看中心半径、径向标准差和布局类型。

数学上未定义的指标返回 `None`（JSON 中为 `null`），不伪造 0，也不让 NaN/Inf 进入 Pareto。默认 objective profile 仍严格保留原 `N + uniformity_score + min_center_distance`，所以 M0-M3 默认前沿不变；M4 新指标不会自动加入优化。

## 输出目录

程序只向 `outputs/` 写结果：

```text
outputs/
├─ figures/       PNG 布局图和 Pareto 权衡图
├─ coordinates/   喷嘴坐标 CSV
└─ summaries/     指标、可变 N 结果和 Pareto 候选 CSV
```

主要汇总文件：

- `outputs/summaries/baseline_layout_summary.csv`
- `outputs/summaries/layout_comparison.csv`
- `outputs/summaries/variable_n_results.csv`
- `outputs/summaries/pareto_candidates.csv`
- `outputs/figures/variable_n/pareto_tradeoffs.png`

### GitHub 中保留的代表性结果

为避免仓库包含数百份可重复生成的坐标和图片，`.gitignore` 默认排除批量输出。仓库只保留以下代表性结果：

- `outputs/figures/A_Rectangular.png`
- `outputs/figures/B_Hexagonal.png`
- `outputs/figures/comparison_E_Sector_4x6.png`
- `outputs/figures/variable_n/pareto_tradeoffs.png`
- 上述 A、B、sector 示例的坐标 CSV
- `outputs/summaries/` 中的五个汇总 CSV

`outputs/coordinates/variable_n/` 中的逐候选坐标、其余布局图和 `outputs/test_tmp/` 不进入 Git。它们均可通过前述三个脚本重新生成；忽略规则不会删除本地结果。

## Fluent CFD 接口

`optimization/cfd_metrics.py` 只读取未来 Fluent 后处理得到的 CSV，不估算或填充缺失值。CSV 需要包含：

```text
candidate_id
hydrogen_conversion
outlet_temperature_mean
outlet_temperature_std
pressure_loss
max_wall_heat_flux
```

读取方式：

```python
from optimization.cfd_metrics import load_cfd_results

results = load_cfd_results("fluent_results.csv")
```

未知 CFD 指标应在 CSV 中留空，加载后保持为 `None`。旧 `candidate_id` 只能在明确的 run 内经唯一映射关联几何，不能区分多工况或多次执行。

M6 的独立 `cfd` 包提供带单位的工况规格、确定性 `cfd_case_id`、显式 case 选择、交接包和按 `attempt_id` 验证的结果回填；M2 几何身份及旧 CSV 接口保持不变。使用 `python scripts/cfd_handoff_example.py` 可运行只包含 null 结果的 synthetic/test-only 示例。完整 API、指标公式、状态与重跑边界见 [M6_CFD_HANDOFF.md](M6_CFD_HANDOFF.md)。本阶段不运行 Fluent。

M7 的独立 `fluent` 包将已核验 M6 包转换成五层参数映射、几何中间文件、注释式 journal 模板和 dry-run 报告。运行 `python scripts/fluent_prepare_example.py` 可生成 synthetic/test-only 示例；不会启动 Fluent，未确认项保持 unresolved，模板始终不可直接执行。API、来源追踪、静态核验与首次实际运行的缺项见 [M7_FLUENT_AUTOMATION.md](M7_FLUENT_AUTOMATION.md)。

M8A 的独立 `fluent_pilot` 包为 H1 hex7 S10 提供本机环境预检、科研输入门控和结构化启动计划。使用 `python scripts/fluent_pilot_preflight.py --help` 查看入口；本机路径仅从 CLI/环境变量注入，缺项保持 unresolved，执行权限固定为 false，不启动 Fluent 或创建 attempt。详见 [M8A_FLUENT_PILOT_PREFLIGHT.md](M8A_FLUENT_PILOT_PREFLIGHT.md)。

M8B 的独立 `fluent_execution` 包提供 3D 单喷嘴工程试运行框架。`python scripts/fluent_execute_pilot.py --prepare-example` 只生成准备包；默认 inspect/dry-run 不创建 attempt 或启动 Fluent。真实执行须另行提供三维 mesh/case、完整审阅后的 journal、本机启动契约及显式 `--execute`。正式指标映射仍未解决，工程结果不进入科研优化数据；H1 与 M8A 原门控不变。详见 [M8B_FLUENT_EXECUTION.md](M8B_FLUENT_EXECUTION.md)。

已有冷态 case/data 的层流试算可使用 `python scripts/fluent_coldflow.py --config .local/coldflow.json --inspect`。
该独立工程入口默认只检查；显式 `--execute` 后分批求解、保存、监测并退出。
通用配置模板不包含本机路径，原 M8B/M8A 门控与基准保持不变。配置与使用见 [FLUENT_COLDFLOW.md](FLUENT_COLDFLOW.md)。

## 测试

M3 提供独立、可选的 JSON 搜索配置入口；默认只报告计划数量：

```bash
python scripts/run_search_experiment.py
python scripts/run_search_experiment.py --config examples/m3_small_search.json --execute --archive-root outputs/runs
```

搜索配置是显式实验设计快照；修改 geometry 不会自动重新推导 layout-specific 参数，需要显式修改参数组。默认 Pareto 在所有合法 unique cases 上全局计算，多个 block 也共同参与比较。

配置组合、去重、异常处理及归档说明见 [M3_SEARCH_SPACE.md](M3_SEARCH_SPACE.md)。原三个生成/比较/搜索脚本保持原行为。

```bash
pytest
```

测试覆盖 baseline 数量与边界、最小距离、对称性、ring/sector 数量、确定性、非法可变 N 候选过滤，以及 CFD 空值读取。

项目通过 `pytest.ini` 将 pytest 临时文件固定在 `outputs/test_tmp/`，避免依赖 Windows 用户临时目录的访问权限。该目录仅包含测试期间生成的临时文件。

## M5：文献与布局可追溯关系

M5 用独立 JSON registry 区分 `literature_backed`、`literature_inspired` 和 `engineering_derived`，并记录 direct primary 与 secondary review 证据。新增的 `cross_5` 和 H1 七管正六角 8/10/12 mm spacing 实验均为 opt-in；citation 不参与 case ID，默认 426-case 搜索不变。

文献 DOI、每类布局的保守 supported claim、真实硬件与二维点阵的差别、运行示例和 CFD 解释边界见 [M5_LITERATURE_LAYOUTS.md](M5_LITERATURE_LAYOUTS.md)。
