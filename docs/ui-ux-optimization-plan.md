# ProbeLab UI 交互界面优化方案与设计规范

> 文档版本：v4.0（Phase 3：交互界面架构级重构——Alma 悬浮圆角多面板窗体、`WorkspaceHeaderSlot` 统一单顶栏、3 段式侧栏与全站 9 大工作室/工作台/设置中心新骨架；集成分支 `phase3/integrated`）
> 目标范围：`frontend/`、`docs/ui-ux-optimization-plan.md` 与 `backend/tests/browser/smoke_ui_polish.py` 架构护栏（Phase 2 已同步 `backend/app/config.py` 默认 `hero_slogan` 与 `splash_enabled = False`）

---

## 一、问题诊断

基于对 `frontend/src` 全量源码（含主壳、通用弹窗、工作台、查看器、旧版组件与 9 个工作室页面）及 Wave 1 实机截屏审计（39 张基线 PNG），梳理出以下七类核心问题：

### 1. 信息架构与导航拥挤
- **侧栏平铺过多**：`App.tsx` 原左侧导航平铺 13 个一级入口，缺少语义分组与视觉层级，首次进入认知负荷偏高；窄屏顶栏按钮过挤，侧栏宽度不可调。
- **设置中心分组过碎**：`SettingsModal.tsx` 原 12 个 Tab 拆分为 4 组，高频项与低频高级集成项混排，且表单项与开关缺少统一单列分组容器，卡片套卡片明显。

### 2. 页面层级与标题字号不一致
- 各工作室页面的 `<h1>` 字号跨度大（`15.5px` ~ `28px` / `36px`），部分工作室出现双顶栏、页头图标外框盒子、空态虚线框墙以及“三重创建按钮”等冗余结构。
- 任意圆角值散落（`rounded-[26px]`、`rounded-[24px]`、`rounded-[22px]`、`rounded-3xl` 等混用），且局部存在 `10.5px` / `11px` 极小字号影响桌面可读性。

### 3. 核心操作路径与 Composer 视觉噪音
- 首页输入框与底部控制栏同时暴露高频动作与低频策略开关，非默认项状态不可见；模型选择器弹层在特定视口可能被裁切遮挡。
- 默认开启阻塞式开场动画（`SplashIntro`），打开侧抽屉时存在隐式新建空会话副作用；长工具调用与思考块在对话流中平铺占屏，缺乏折叠归组与回底按钮。

### 4. AI 生成感与营销/对标文案
- **模板化视觉特效**：`SplashIntro.tsx` 的旋转星座与光晕、`RuntimeModelPicker.tsx` 的 11 颗 `✦` 星光与紫蓝霓虹渐变、局部 `#7c3aed` 霓虹强调色与徽标、多处 `backdrop-blur-*` 毛玻璃遮罩及 `hover:scale-*` 无意义缩放。
- **戏仿/空泛营销文案**：残留 `Alma 级高频快捷键`、`ProbeLab × Alma Harness`、`Scientify × Novix Lifecycle`、`Traycer`、`论文工坊 2.0`、`AI 深度提炼`、`做你所想，严谨致知` 等表达。
- **魔法图标与术语混杂**：普通科研动作泛用 `Sparkles` / `Wand2`；`Pilot / Roam`、`Low / Med / High / Max`、`Lead Mode`、`Side Chat`、`Handoff` 等中英文混排。

### 5. 冗余交互、焦点冲突与原生弹窗割裂
- 全仓 8 个文件曾存在 **14 处**原生 `window.confirm` / `window.prompt` 阻塞弹窗，脱离应用主题与键盘规范。
- **全局 `:focus-visible` 层级冲突**：原未分层的全局 `:focus-visible` 规则覆盖了 Tailwind `outline-none`，导致 `CommandPalette`、`RuntimeModelPicker`、旁白输入框等内嵌搜索框出现双重粗焦点框。
- **状态提示误导**：部分投稿截止倒计时在过期/零值时直接展示 `0 天`，缺少静默过期态区分；`App.tsx` 旧版分屏 `draggingRef` / `window mousemove` 监听器在升级为 `SplitPaneHandle` 后成为死代码。

### 6. 一致性与暗色硬编码遗留
- 6 个旧版组件（`Exploration`、`BackgroundWatch`、`ResearchLoop`、`Parallel`、`ResearchResults`、`ReplicationLab`）硬编码 `bg-slate-950` / `bg-slate-900` / `border-slate-800` 等深色类；`components/replication/` 散落 15 处硬编码 `focus:ring-sky-500/60`。
- `WorkspaceTerminal.tsx` 终端主题未随页面亮暗模式动态切换。

### 7. 状态反馈、容错与自动化断言盲区
- 全局 Toast 缺乏语义分级；缺少全局 React `ErrorBoundary`；多处异步读取 `.catch(() => {})` 静默吞错。
- `smoke_ui_polish.py` 的 `E2.light` 仅跳过精确字符串 `rgba(0, 0, 0, 0)`，将极浅半透明洗底色 `--dl-wash-bg`（`rgba(28, 28, 33, 0.03)`）误判为不透明深底面板。

### 8. Phase 3 架构级排布缺陷（目检 Phase 2 实机截图定位）
- **侧栏主次倒置**：原侧栏约 70% 高度被 12 个常驻管理菜单占据，顶部 `[科研 | 调度]` 与满宽 `[新建会话]` 按钮再耗近 `90px`，真正高频的「项目与会话树」被挤压到底部狭小空间。
- **双顶栏 / 三标题叠加**：所有 9 个工作室均存在全局顶栏 + `PageHeader` + 页面内大标题叠加，纵向浪费 `50–80px`；右侧工作台与抽屉亦未与主顶栏 `42px` 齐平。
- **缺少原生多面板空间层次**：主壳缺乏外框画布与圆角悬浮面板分离层次（桌面端 `6px` 画布留边、`12px` 圆角内嵌侧栏卡与主工作区卡）。
- **对话流底部截断与控制分裂**：活跃对话流底部文字与悬浮 Composer 衔接缺少渐变遮罩；首页 Composer 外层与内部工具条分裂为两套控制行。
- **工作室局部冗余**：`ReplicationStudio` 折叠条展开 `SampleCacheImportPanel` 时同时出现外层「自有 PDF/CSV」与内层「使用自有 PDF / CSV」双入口；`SettingsModal`、`CommandPalette`、`ImageStudio`、`SkillsLab` 等仍沿用旧排布，未充分利用双栏实时预览与分组检索。

---

## 二、优化原则

1. **克制与低噪音**：去除装饰性光晕、紫蓝渐变、星座粒子、虚线框墙、重毛玻璃与无意义缩放，以 `1px` 细线和微阶梯表面替代阴影与卡片套卡片。
2. **专业与科研语义优先**：以中性墨黑/石墨灰为基座，强调色克制使用；图标匹配业务语义且去掉多余方盒外框；文案客观务实、零外来品牌/营销词。
3. **分层收口与组件复用**：CSS Token、分层焦点环与共享交互原语统一收口至 `index.css`、`theme.ts` 与 `components/ui/`，消除各层样式碎片。
4. **高频优先、渐进披露**：侧栏四组语义化、设置按频率二分并采用单列水平设置行、工具调用按段折叠归组、思考块自动收起。
5. **清晰反馈与可恢复性**：主题化 `ConfirmDialog` 全面取代原生弹窗；关键异步失败可见且可重试；全局 `ErrorBoundary` 与分级 Toast 保障稳定性。
6. **业务零破坏**：保持所有路由视图、核心科研流程、快捷键、localStorage 旧配置兼容、API 调用契约及工作区逻辑 100% 不变。
7. **允许骨架级重构（Phase 3）**：不再拘泥于旧排布——侧栏以「项目与会话」为主角（核心 3 入口 + 默认折叠「科研工坊」），全站收敛为单一 `42px` 上下文顶栏（`WorkspaceHeaderSlot` Portal 插槽），桌面端采用外框画布 + 圆角悬浮多面板层次，工作室优先采用 Master-Detail 与双栏实时预览布局。

---

## 三、页面/模块改造建议与落地清单

### Phase 1（Round 1–2：基线治理与去 AI 化）
- 完成语义状态色 Token、`soft-dark`「柔和夜读」预设、4px 细滚动条、820px 阅读列宽、无边框代码块、`<=120ms` 动效与全局 `prefers-reduced-motion`；
- 关闭默认 `SplashIntro` 并降噪；清除 `RuntimeModelPicker` 11 颗星光与紫蓝渐变，改为中文分段控制器（`低/中/高/极高`）；
- 侧栏四大语义分组、设置中心二分、14 处 `window.confirm`/`prompt` 全面替换为 `useDialog()`、清理全部营销/竞品词、`Sparkles`/`Wand2`、`backdrop-blur-*`、`hover:scale-*`、`focus:ring-sky-*` 与 6 个旧版组件深色硬编码；
- 建立首批 `components/ui/` 原语（`ConfirmDialog`、`EmptyState`、`StatusBanner`、`PageHeader`、`ErrorBoundary`）并完成 Round 3 独立审查签核。

### Phase 2（L0–L4 全层深度对标 `yetone/alma` 改造与集成收口）

| 层级 / 模块 | 核心文件 | Phase 2 已落地深度改造 | 预期效果 |
| --- | --- | --- | --- |
| **L0 设计系统与共享原语**<br>（`88fd0ee`、`0b1ab1d`、`9aeff8d` + 收口） | `index.css`、`theme.ts`、`components/ui/*`（15 文件） | 新增 `--dl-elevated`、`--dl-border-soft`、`--dl-switch-off`、`--dl-kbd-bg`、`--dl-wash-bg`、`--dl-elevated-shadow` 与栅格常量；新增 `.dl-hairline-list`、`.dl-table`、`.dl-kbd`、`.dl-collapsible`、`.dl-divider`、`.dl-tabular`、`.dl-pill-quiet`、`.dl-input-bare`；将全局 `:focus-visible` 包入 `@layer base` 根治双焦点框；精修 `PageHeader`（紧凑模式/裸图标/`tabs` 槽位）、`EmptyState`（默认无外框/`stage` 舞台态/裸图标）、`StatusBanner`（`inline`/`card`）、`ConfirmDialog`（焦点陷阱/校验/`Ctrl+Enter`）；新增 8 个高频原语：`SegmentedControl`、`SettingsGroup`、`SettingsRow`、`ToggleSwitch`、`Badge`、`IconButton`、`SplitPaneHandle`、`FilterBar`；统一 L0 极小字号（`Badge` `sm`、`SegmentedControl` count、`ConfirmDialog` 提示、`.dl-kbd`）至 **`11.5px`**。 | 从底层 Token、焦点规则到原语库全面具备原生桌面克制质感，消灭卡片墙与样式碎片。 |
| **L1 壳层 / 侧栏 / 顶栏**<br>（`69e4370` + 收口清理） | `App.tsx`、`backend/app/config.py` | 极简 `40px` 顶栏、移动端精简为 3 个核心操作按钮；桌面侧栏接入 `SplitPaneHandle` 支持 `210px`–`340px` 拖拽调宽与双击重置；修复打开侧抽屉时隐式新建空会话的副作用；后端 `config.py` 默认 `hero_slogan` 同步校准为「严谨、可复现的科研工作台」；集成收口移除 `App.tsx` 已无引用的旧 `draggingRef` 与 `window mousemove/mouseup` 分屏监听器死代码。 | 主壳层极简利落，窄屏不拥挤，无隐藏状态副作用与死监听。 |
| **L2 对话舞台 / Composer**<br>（`69e4370`、`c0dbbe5`） | `MessageStream.tsx`、`MarkdownRenderer.tsx`、`FirstUseStartCard.tsx`、`RuntimeModelPicker.tsx`、`ReferencePicker.tsx`、`ContextRingButton.tsx` | 新增 `ActivitySegment` 工具调用归组折叠；思考块完成后自动收起；`MarkdownRenderer` 代码块保持无框柔底并新增自动换行切换（`wrapLines`）与暗色状态观察；对话流新增回底按钮（`showJumpBottom`）；瘦身 `FirstUseStartCard`；模型选择器防遮挡定位与静默化；引用选择器与上下文环按钮对齐 L0 `.dl-popover` / `.dl-input-bare`。 | 长会话阅读信噪比大幅提升，输入与选型过程零视觉噪音。 |
| **L3 设置 / 工作台 / 抽屉 / 命令面板**<br>（`c1f7efd`、`9fa66ea`、`ad684b5`） | `SettingsModal.tsx`、`HarnessInfraPanels.tsx`、`CommandPalette.tsx`、`SplitFileWorkbench.tsx`、`AgentDispatchSidebar.tsx`、`LeadDrawer.tsx`、`SideChatDrawer.tsx`、`HandoffModal.tsx`、`viewers/*` | `SettingsModal` 全部 12 个 Tab 重构为 `SettingsGroup` + `SettingsRow` + `ToggleSwitch` + `SegmentedControl` 单列水平设置行与智能 Footer；`HarnessInfraPanels` 拍平嵌套卡片；`CommandPalette` 使用 `.dl-input-bare` 消除双焦点框；`SplitFileWorkbench` 与查看器（`MeshViewer`、`MoleculeViewer`、`VolumeViewer`）统一细线与克制风格；`WorkspaceTerminal` 接入 `MutationObserver` 实现亮/暗主题实时切换；精简 `LeadDrawer`、`SideChatDrawer`、`HandoffModal`、`AgentDispatchSidebar`。 | 设置中心与工作台统一为原生桌面级栅格，终端不再在浅色模式下突兀变黑。 |
| **L4 九大工作室与 6 个旧版组件**<br>（`0254000`、`24d75c9`） | 9 个 `pages/*.tsx`、`board/*`、`missions/*`、`replication/*` 及 6 个旧组件（共 32 文件） | 全部工作室迁移至统一 `PageHeader`（去双顶栏、去图标方盒）、`EmptyState`（去虚线框墙）与 `StatusBanner`；精简重复入口（去三重创建按钮）；`ResearchBoard` 改为无框 `--dl-wash-bg` 软底看板列；清除工作室 UI 中的 `#7c3aed`（仅保留终端 `WorkspaceTerminal.tsx` ANSI `brightMagenta` 调色板）与霓虹徽标；`PaperStudio.tsx` 新增 `formatVenueCountdown` 修复 `0 天` 过期误导并以 `.dl-pill-quiet` 标注；6 个旧版组件完成 L0 Token 全面收口。 | 全站 9 个工作室与历史面板视觉语言高度统一，信息密度清晰克制。 |
| **验收脚本修复**<br>（Phase 2 Wave 3A 收口） | `backend/tests/browser/smoke_ui_polish.py` | 修复 `E2.light` 仅跳过 `rgba(0, 0, 0, 0)` 的解析盲区：新增 `parseRgba` 支持 `#rgb`/`#rrggbb`/`rgba(...)`/CSS Color 4 `rgb(... / a)`，跳过 `a < 0.25` 的极浅透明洗底色（如 `--dl-wash-bg`），同时维持对 `a >= 0.25` 且 `lum < 0.04` 真实深底面板的严格拦截。 | 杜绝极浅洗底误报，同时不放松对真实深色硬编码面板的回归防线。 |

### Phase 3（交互界面架构级重构：多面板窗体、单顶栏插槽、3 段式侧栏与工作室重排）

| 阶段 / 轨道 | 核心文件 | Phase 3 已落地架构重构 | 预期效果 |
| --- | --- | --- | --- |
| **Wave 1 · 窗体与单顶栏基座**<br>（`4298f56`） | `index.css`、`theme.ts`、`components/ui/WorkspaceChromeContext.tsx`、`components/ui/index.ts` | 新增桌面外框画布 `--dl-canvas` 与悬浮侧栏底 `--dl-sidebar-card`（同步支持浅/深/暖/柔与柔和夜读）；新增 `.dl-window-shell`、`.dl-sidebar-pane`、`.dl-floating-pane`、`.dl-pane-gap`、`.dl-chat-fade-top` / `.dl-chat-fade-bottom`；新增 `WorkspaceChromeProvider` + `WorkspaceHeaderSlot` + `useWorkspaceChrome`，通过 Portal 挂载 `#dl-header-left-slot` / `#dl-header-center-slot` / `#dl-header-right-slot`。 | 建立原生悬浮圆角双面桌面窗体与全站单顶栏架构底座，向后兼容未接入页面。 |
| **Wave 1 · 壳层、侧栏与 L2 对话舞台**<br>（`5b70af6`） | `App.tsx`、`FirstUseStartCard.tsx`、`MarkdownRenderer.tsx`、`MessageStream.tsx` | 重构为 3 段式侧栏：`42px` 紧凑顶条（品牌字标 + `sidebar-new-session-btn` 等图标簇）→ 核心 3 入口（`研究对话` / `项目总控` / `文献复算`）+ 默认折叠「科研工坊」（`sidebar-studios-toggle`，展开后呈现全部工作室）→ 主角区「项目与会话」树 → 底部「设置」与「调度台」（`sidebar-dispatch-toggle`）；统一 `42px` 顶栏新增历史前进/后退导航（`goBack` / `goForward`，`Alt+←` / `Alt+→`）；对话流上下渐变衔接并瘦身 `FirstUseStartCard`；修复代码块空闲态右上角 controls 浅块与 `390×844` 移动抽屉覆层。 | 释放 65%+ 侧栏高度给项目与会话树；彻底消除底部文字被 Composer 硬截断与窄屏挤压。 |
| **Wave 2 Track A · 核心科研工作室重排**<br>（`fdc613b`、`e1abd93`、`2f4bfb6`） | `ProjectHub.tsx`、`ReplicationStudio.tsx`、`ReplicationHistoryList.tsx`、`ReplicationRunDetail.tsx`、`PaperStudio.tsx`、`ResearchBoard.tsx` | `ProjectHub` 重构为 3-Tab Master-Detail 并接入 `WorkspaceHeaderSlot`；`ReplicationStudio` 精简为 `38px` 折叠导入条 + 全高 Master-Detail；`PaperStudio` 升级双栏新建工坊；`ResearchBoard` 统一单顶栏。 | 彻底告别双顶栏，纵向有效工作区明显增高，复算与项目浏览效率提升。 |
| **Wave 2 Track B · 创作/调度工作室与工作台/设置**<br>（`dd061d6`、`7d7b862`、`a90372a`） | `ImageStudio.tsx`、`SkillsLab.tsx`、`PlanWeaveStudio.tsx`、`MissionsStudio.tsx`、`BrainstormStudio.tsx`、`SettingsModal.tsx`、`CommandPalette.tsx`、`SplitFileWorkbench.tsx`、`LeadDrawer.tsx`、`SideChatDrawer.tsx` | `ImageStudio` 重建双栏创作台；`SkillsLab` 接入 `ToggleSwitch` + 右侧实时 `SKILL.md` 预览；`PlanWeave` / `Missions` / `Brainstorm` 统一接入 `WorkspaceHeaderSlot`；`SettingsModal` 修复裁切与搜索；`CommandPalette` 按工作室分组；`SplitFileWorkbench` / `LeadDrawer` / `SideChatDrawer` 统一 `42px` 顶栏齐平与空文件树自动收起。 | 全站 9 大工作室、分屏工作台、侧抽屉与设置中心实现单顶栏等高齐平与原生双栏交互。 |
| **Wave 3A · 集成收口与永久护栏**<br>（本分支） | `ReplicationStudio.tsx`、`backend/tests/browser/smoke_ui_polish.py`、`docs/ui-ux-optimization-plan.md` | `ReplicationStudio` 在 `importPanelOpen === true` 展开态隐藏外层重复「自有 PDF/CSV」按钮；`smoke_ui_polish.py` 升级 `D0b`（3 段式侧栏 + 折叠科研工坊全量校验）、`F1`（`sidebar-new-session-btn`）、`C1`（统一 `[aria-label*="启动过渡"]`）并新增 **`D5` 单顶栏永久护栏**（抽检 6 大工作室可见 `<header>` 数量 `== 1` 且高度 `<= 46px`）；文档升级至 v4.0。 | 零冲突集成双轨，永久守护新侧栏与单顶栏架构不回潮。 |

---

## 四、UI 视觉与组件规范

### 1. 色彩与语义 Token
| 类别 | Token | 浅色默认值 | 深色默认值 | 用途 |
| --- | --- | --- | --- | --- |
| 背景画布 / 侧栏 | `--dl-canvas` / `--dl-bg` / `--dl-sidebar` / `--dl-sidebar-card` | `#efeff3` / `#ffffff` / `#f4f4f6` / `#ffffff` | `#111114` / `#1a1a1e` / `#16161a` / `#1d1d22` | 桌面外框画布、主工作区底色、侧栏与圆角悬浮侧栏卡（柔和夜读 `--dl-canvas: #18181c`、`--dl-sidebar-card: #24242a`） |
| 卡片 / 浮层 | `--dl-card` / `--dl-elevated`（`--dl-popover`） | `#ffffff` / `#ffffff` | `#232327` / `#28282e`（`#26262b`） | 静态容器与真浮层（Popover/Dialog/菜单） |
| 弱表面 / 洗底 | `--dl-subtle` / `--dl-wash-bg` | `#f1f1f4` / `rgba(28, 28, 33, 0.03)` | `#2d2d33` / `rgba(237, 237, 241, 0.04)` | 表单底、无框看板列与轻量分区洗底 |
| 悬停 / 选中 | `--dl-hover` / `--dl-sel` | `rgba(28, 28, 33, 0.045)` / `#ececef` | `rgba(237, 237, 241, 0.06)` / `#2f3035` | 交互行反馈与当前项底色 |
| 边框梯级 | `--dl-border-soft` / `--dl-border` / `--dl-border-strong` | `#ececf0` / `#e3e3e8` / `#d1d1d9` | `#2c2c32` / `#333339` / `#42424a` | 内部细线、容器描边与强分隔 |
| 控件专用 | `--dl-switch-off` / `--dl-kbd-bg` | `#d8d8df` / `#f4f4f6` | `#3f3f47` / `#2b2b32` | 开关底轨与快捷键胶囊表面 |
| 文本层级 | `--dl-text` / `-secondary` / `-muted` | `#1c1c21` / `#4b4b53` / `#767680` | `#ededf1` / `#b9b9c1` / `#8b8b94` | 正文、说明、辅助元数据 |
| 强调色 / 焦点环 | `--dl-accent` / `--dl-accent-fg` / `--dl-focus-ring` | `#18181b` / `#ffffff` / `rgba(24,24,27,0.2)` | `#c6c8ce` / `#17181b` / `rgba(237,237,241,0.28)` | 主按钮、选中态与键盘焦点晕（由 `theme.ts` 动态保证对比度） |
| 语义状态色 | `--dl-status-{ok,warn,err,info}`（含 `-bg` / `-border`） | `#047857` / `#b45309` / `#c93b3b` / `#0369a1` | `#6ee7b7` / `#fcd34d` / `#f28b82` / `#7dd3fc` | 已验证、警告、异常、信息 |

> **柔和夜读（`soft-dark`）预设**：抬升一阶中性暗灰（`#222226` / `#2a2a2f` / `#e2e2e7`），缓解汉字在纯黑底上的光晕；`--dl-elevated`、`--dl-border-soft`、`--dl-switch-off`、`--dl-kbd-bg`、`--dl-wash-bg` 均由 `theme.ts` 运行时动态同步。

### 2. 字号与排版层级
- **基准字号**：`--dl-base-font`（紧凑 `13.5px` / 标准 `14.5px`（默认） / 舒适 `15.5px`）。
- **页面标题 `.dl-page-title`**：`18px` / `600` / 行高 `1.3` / 字距 `-0.015em`（紧凑模式 `14.5px`）。
- **分区标题 `.dl-section-title` / `.dl-section-caption`**：`15px / 600` 与 `12px / 500`（`padding-inline: 15px` 与卡片内文本左对齐）。
- **最小可读字号下限**：L0 组件与胶囊/徽标/快捷键均已统一校准至 **`≥ 11.5px`**，辅助元数据 `.dl-meta` 为 `12px`，正文 `13–14px`，指标与表格统一 `tabular-nums`。

### 3. 布局栅格、圆角与工具类
- **布局常量**：`--dl-header-h: 44px`（Phase 3 统一主顶栏与侧栏顶条/抽屉顶条严格等高齐平为 `42px`）、`--dl-row-min-h: 48px`、`--dl-hairline-inset: 14px`、`--dl-settings-max-w: 880px`、`--dl-reading-max-w: 820px`。
- **圆角阶梯**：**6 / 8 / 12 / 16 px**（`rounded-md` / `rounded-lg` / `rounded-xl` / `rounded-2xl`），仅主 Composer 按同心圆角规范保留 `rounded-[18px]`；桌面端 `md+` 悬浮多面板统一 `12px` 圆角、`6px` 画布留边与间隙。
- **核心工具类**：`.dl-window-shell`、`.dl-sidebar-pane`、`.dl-floating-pane`、`.dl-pane-gap`、`.dl-chat-fade-top` / `.dl-chat-fade-bottom`、`.dl-hairline-list`、`.dl-table`、`.dl-kbd`、`.dl-popover` / `.dl-elevated`（仅真浮层带极轻阴影，位于 `@layer components`）、`.dl-input-bare`（消除内嵌输入框焦点框）、`.dl-pill-quiet`、`.dl-collapsible`、`.dl-divider`、`.dl-tabular`、`.dl-btn-{primary,secondary,outline,ghost,danger,danger-ghost}`。

### 4. 图标、文案、焦点与动效规范
- **图标与文案**：统一 `lucide-react` 线性裸图标（页头/空态不套方盒）；禁用 `Sparkles`/`Wand2` 与外来品牌/营销词；术语使用规范中性中文。
- **分层焦点环**：全局 `:focus-visible` 置于 `@layer base`，独立控件保持清晰键盘轮廓；内嵌搜索框使用 `.dl-input-bare` 或 `outline-none` 避免双框。
- **动效**：入场与切换 `<= 120ms`（折叠 `140ms`），禁止缩放悬停与装饰性无限旋转，全局启用 `@media (prefers-reduced-motion: reduce)`。

### 5. 共享基础原语（`frontend/src/components/ui/`，共 14 组原语导出）
- **核心反馈与容器**：`PageHeader`、`EmptyState`、`StatusBanner`、`ConfirmDialog`（含 `DialogProvider` / `useDialog`）、`ErrorBoundary`。
- **Phase 2 新增原语**：`SegmentedControl<T>`、`SettingsGroup`、`SettingsRow`、`ToggleSwitch`、`Badge`、`IconButton`、`SplitPaneHandle`、`FilterBar`。
- **Phase 3 新增原语**：`WorkspaceChromeProvider`、`WorkspaceHeaderSlot`、`useWorkspaceChrome`（`WorkspaceChromeContext.tsx`）。

---

## 五、优先级与验收清单

### 1. 优先级矩阵

| 优先级 | 范围 | 状态 |
| --- | --- | --- |
| **P0** | 语义状态色 Token、分层 `:focus-visible`、全局 `prefers-reduced-motion`、去 AI 模板化特效与营销词 | ✅ 已完成 |
| **P0** | 建立 `components/ui/` 原语库，替换全仓 14 处原生 `window.confirm` / `window.prompt` | ✅ 已完成 |
| **P1** | Phase 2 L0（8 个新原语 + 4 个精修 + 无框默认 + `≥11.5px` 下限）与 `--dl-wash-bg` / `.dl-input-bare` / `.dl-pill-quiet` | ✅ 已完成 |
| **P1** | Phase 2 L1/L2（40px 顶栏、移动端 3 按钮、可拖拽侧栏、抽屉无空会话副作用、`ActivitySegment`、思考块自动收起、代码块换行、回底按钮、`FirstUseStartCard` 瘦身） | ✅ 已完成 |
| **P1** | Phase 2 L3（`SettingsModal` 12 Tab 单列水平设置行、`HarnessInfraPanels` 拍平、`CommandPalette` 去双框、`WorkspaceTerminal` 动态亮暗、`SplitFileWorkbench`/查看器/抽屉收口） | ✅ 已完成 |
| **P1** | Phase 2 L4（九大工作室去双顶栏/去三重按钮、无框软底看板列、清 `#7c3aed`、修 `0 天` 过期误导、6 个旧版组件收口） | ✅ 已完成 |
| **P1** | Wave 3A 跨轨集成（零冲突合入 3 条轨道）、`smoke_ui_polish.py` `E2.light` 透明度修复、清理 `App.tsx` `draggingRef` 死代码 | ✅ 已完成 |
| **P1** | Phase 3 Wave 1（`--dl-canvas`/悬浮圆角多面板、`WorkspaceHeaderSlot` 单顶栏 + 历史 `< >` 导航、3 段式侧栏释放 65%+ 高度、对话流渐变遮罩） | ✅ 已完成 |
| **P1** | Phase 3 Wave 2（Track A 4 大核心工作室 + Track B 5 大工作室/设置/命令面板/工作台/抽屉 `42px` 齐平与新骨架） | ✅ 已完成 |
| **P1** | Phase 3 Wave 3A（双轨零冲突集成、`ReplicationStudio` 去重复按钮、`smoke_ui_polish.py` 升级 `D0b`/`F1`/`C1` 与 `D5` 单顶栏护栏、文档 v4.0） | ✅ 已完成（待复审） |
| **P2** | `CouncilView.tsx:145` 遗留 1 处 `text-[11px]` 徽标校准；`backend/app/config.py` `splash_enabled` 后端默认改为 `False` | ✅ Phase 2 已合入 `main`（`1e99ee1`） |
| **P2** | 针对 `PaperStudio`、`ProjectHub`、`SettingsModal` 等大文件做进一步的模块拆分与全套前后截图视觉回归 | ⏳ 后续迭代 |

### 2. 可量化验收清单
- [x] **Phase 2 基线**：`deep-ui/phase2-integrated` 已合入本地 `main`（`1e99ee1`，`ahead 30`，未推送），主仓 `build` 0 错误、`smoke_ui_polish.py` **31/31 PASS**、`pytest` 287/287、G4 12/12
- [x] **Phase 3 零冲突集成**：`phase3/integrated` 顺序合并 `phase3/trackA-studios-core` (`2f4bfb6`) 与 `phase3/trackB-studios-workbench-settings` (`a90372a`) **0 冲突**
- [x] **Phase 3 全站单顶栏与侧栏去冗余**：9 个工作室均已挂载 `<WorkspaceHeaderSlot>`（零本地 `<header>`），`ReplicationStudio` 展开态外层重复「自有 PDF/CSV」按钮已隐藏
- [x] **Phase 3 构建校验**：`npm --prefix frontend run build`（`tsc -b && vite build`）**0 错误通过**（`built in 32.13s`）
- [x] **Phase 3 浏览器护栏**：`smoke_ui_polish.py --strict --report`（含 `D0b` 3 段式侧栏、`F1` `sidebar-new-session-btn`、`C1`/`C1b` `[aria-label*="启动过渡"]` 与 `D5` 6 大工作室单顶栏 `<= 46px`）**32/32 PASS, 0 FAIL**
- [ ] （Phase 3 Wave 3B 复审）待独立审查官完成真机对比复审并签核 `APPROVE` 后再合入本地 `main`。
