# ProbeLab UI 交互界面优化方案与设计规范

> 文档版本：v2.0（Round 2：完成对标 `yetone/alma` 原生桌面端源码的设计参数与交互精修；基于 `legion/golf` 独立工作区）
> 目标范围：`frontend/`（核心业务流程与后端接口零破坏，未触碰 `backend/`）

---

## 一、问题诊断

基于对 `frontend/src` 全量源码（含主壳、通用弹窗、旧版组件与 9 个工作室页面）的系统性扫描，梳理出以下七类核心问题：

### 1. 信息架构与导航拥挤
- **侧栏平铺过多**：`App.tsx` 原左侧导航平铺 13 个一级入口（新会话、研究对话、项目总控、科研看板、科研冲刺、方案编排、文献复算、头脑风暴、定时任务、自主探索、论文工坊、科研绘图、技能中心），缺少语义分组与视觉层级，用户首次进入时认知负荷偏高。
- **设置中心分组过碎**：`SettingsModal.tsx` 原 12 个 Tab 拆分为 4 组，高频项（外观、主模型、工作区、快捷键）与低频高级集成项（MCP、凭据保险箱、Hooks、分流与用量、生图）混排，查找效率低。

### 2. 页面层级与标题字号不一致
- 各工作室页面的 `<h1>` 字号跨度大（`15.5px` ~ `28px` / `36px`），缺乏统一的顶栏密度、字号阶梯与间距节奏（如 `PaperStudio` `16px`、`ReplicationStudio` `15.5px`、`ImageStudio` / `SkillsLab` `28px`）。
- 任意圆角值散落（`rounded-[26px]`、`rounded-[24px]`、`rounded-[22px]`、`rounded-[18px]`、`rounded-3xl` 与 `rounded-lg/xl` 混用），导致容器视觉语言不统一。

### 3. 核心操作路径与 Composer 视觉噪音
- 首页输入框与底部控制栏同时暴露高频动作（输入、附件、模型选择、发送）和低频策略开关（执行深度、拓扑结构、CPU/GPU、Worktree 隔离、文献库开关），非默认项状态不可见，容易误触或干扰专注输入。
- 默认开启阻塞式开场动画（`SplashIntro`），启动即拦截工作台直达路径。

### 4. AI 生成感与营销/对标文案
- **模板化视觉特效**：
  - `SplashIntro.tsx` 使用 62 点旋转星座、`feGaussianBlur` 光晕与无限轨道动画（`dlSplashOrbit` / `dlSplashPulse`）。
  - `RuntimeModelPicker.tsx` 与 `index.css` 存在 11 颗 `✦` 星光粒子、60fps `requestAnimationFrame` 闪烁、紫蓝霓虹渐变（`linear-gradient(90deg, var(--dl-accent), #4b7fb9, #8b5cf6)`）与发光阴影（`reasoning-effort-max-glow`）。
  - 多处叠加 `backdrop-blur-[5px/6px]` 毛玻璃遮罩与无意义缩放（`hover:scale-105`、`active:scale(0.985)`）。
- **戏仿/空泛营销文案**：对外可见文案及注释中残留 `Alma 级高频快捷键`、`ProbeLab × Alma Harness`、`Scientify × Novix Lifecycle`、`Traycer`、`论文工坊 2.0`、`AI 深度提炼`、`做你所想，严谨致知` 等空泛或竞品对标表达。
- **魔法图标泛滥**：全仓多处将普通科研/分析/执行动作统一贴上 `Sparkles` / `Wand2` 图标，削弱了科研工具的语义准确性。
- **中英文术语混杂**：如 `Exploration.tsx` 的 `Pilot / Roam`、`RuntimeModelPicker.tsx` 的 `Low / Med / High / Max`、`LeadDrawer.tsx` 的 `Lead Mode`、`SideChatDrawer.tsx` 的 `Side Chat`、`HandoffModal.tsx` 的 `Handoff`。

### 5. 冗余交互与原生弹窗割裂体验
- 全仓 8 个文件共存在 **14 处**（含 `ResearchLoop.tsx` 自定义 confirm 参数外）原生 `window.confirm` / `window.prompt` 阻塞弹窗（覆盖 `App.tsx`、`SplitFileWorkbench.tsx`、`HarnessInfraPanels.tsx`、`BrainstormStudio.tsx`、`MissionsStudio.tsx`、`PaperStudio.tsx`、`PlanWeaveStudio.tsx`、`ProjectHub.tsx`），样式与键盘交互（Enter/Esc/危险操作强调）完全脱离应用主题。

### 6. 一致性与暗色硬编码遗留
- 6 个旧版组件（`Exploration.tsx`、`BackgroundWatch.tsx`、`ResearchLoop.tsx`、`Parallel.tsx`、`ResearchResults.tsx`、`ReplicationLab.tsx`）大量硬编码 `bg-slate-950`、`bg-slate-900`、`border-slate-800`、`border-slate-700`、`bg-sky-950`、`bg-teal-950/30` 与固定颜色文字，在浅色主题下依赖 `html.light` 颜色变量覆写 hack，对比度与一致性脆弱。
- `components/replication/` 6 个子组件内散落 15 处硬编码 `focus:ring-sky-500/60`，未跟随全局 `--dl-accent` / `--dl-focus-ring`。

### 7. 状态反馈与容错短板
- 全局 Toast 缺乏语义分级（`info / success / warning / error`）、关闭按钮与合理的错误态停留时长。
- 缺少全局 React `ErrorBoundary` 兜底渲染异常。
- 多处数据加载使用静默吞错 `.catch(() => {})`（如 `AgentDispatchSidebar.tsx`、`ContextRingButton.tsx`、`FirstUseStartCard.tsx`、`SettingsModal.tsx`、`HarnessInfraPanels.tsx`、`ReplicationLab.tsx`），失败时用户无感知、无重试入口。

---

## 二、优化原则

1. **克制与低噪音**：去除装饰性光晕、紫蓝渐变、星座粒子、重毛玻璃与无意义缩放，让信息密度服务于阅读、推理与核查任务。
2. **专业与科研语义优先**：以中性墨黑/石墨灰为基座，强调色克制使用；图标严格匹配业务语义（文档、烧瓶、天平、终端、滑块等）；文案客观务实，剔除营销话术。
3. **统一规范**：色彩、语义状态色、字号层级、圆角阶梯、焦点环与共享交互原语全部收口到 CSS Token 与 `components/ui/`，消除主题模式割裂。
4. **高频优先、渐进披露**：主导航语义分组、设置按频率二分、Composer 折叠低频参数并显式显示非默认计数徽标。
5. **清晰反馈与可恢复性**：用主题化 `ConfirmDialog` 全面取代原生弹窗；关键异步失败可见且可重试；全局 `ErrorBoundary` 与分级 Toast 保障稳定性。
6. **业务零破坏**：保持所有路由视图、核心操作、快捷键、localStorage 旧配置兼容、API 调用契约及工作区逻辑 100% 不变。

---

## 三、页面/模块改造建议与落地清单

| 模块 / 文件 | 改造前问题 | 本次已落地改造 | 预期效果 |
| --- | --- | --- | --- |
| **设计 Token 与基础样式**<br>`frontend/src/index.css`<br>`frontend/src/theme.ts` | 缺少语义状态色 Token；动效偏重（240ms+ 位移/缩放、旋转轨道、星光渐变 CSS）；缺少全局 `prefers-reduced-motion`；焦点环不统一。 | 显式定义亮/暗两套 `--dl-status-{ok,warn,err,info}`（含 `-bg` / `-border`）与 `--dl-focus-ring`、`--dl-radius-{sm,md,lg,xl}`；新增 `.dl-page-title` / `.dl-section-title` / `.dl-meta` / `.dl-status-*`；动画收敛至 `<=120ms`；全局尊重 `prefers-reduced-motion: reduce`；主题预设描述务实化并保持 localStorage 向后兼容；`splash_enabled` 默认改为 `false`。 | 主题切换稳定一致，亮/暗对比度达标，老用户配置无缝迁移，启动直达工作台。 |
| **共享 UI 原语**<br>`frontend/src/components/ui/*` | 无统一确认/输入弹窗、空状态、行内反馈横幅、页头与错误边界组件。 | 新建 `ConfirmDialog.tsx`（含 `DialogProvider` / `useDialog` 命令式调用，支持 Enter/Esc 与危险红按钮）、`EmptyState.tsx`、`StatusBanner.tsx`（`role="alert"/"status"` 与重试）、`PageHeader.tsx`、`ErrorBoundary.tsx` 与 `index.ts`。 | 统一基础交互范式，后续新页面可直接复用，杜绝原生弹窗回潮。 |
| **启动过渡**<br>`SplashIntro.tsx` | 62 点旋转星座、`feGaussianBlur` 光晕与无限脉冲动画，默认阻塞首屏。 | 默认关闭；主动重放时仅展示 140ms 极简淡入淡出的品牌字标与副标题，彻底移除 SVG 粒子与滤镜动画。 | 消除 AI 展示秀观感，实现零等待直达工作台。 |
| **模型与推理强度选择器**<br>`RuntimeModelPicker.tsx` | 11 颗 `✦` 星光粒子、60fps rAF 闪烁、紫蓝渐变与英文 `Low/Med/High/Max` 档位；残留 `Traycer` 注释。 | 彻底清除星光层与 rAF 循环，替换为精准的分段控制器（`低 / 中 / 高 / 极高` + 中文工具提示）；搜索框占位符与状态条全部汉化并接入语义状态色；圆角收敛至 `rounded-xl`。 | 操作精准、零 GPU 无谓开销，视觉回归专业桌面工具质感。 |
| **主外壳与导航**<br>`App.tsx` | 13 项导航平铺；Composer 策略按钮无激活态提示；Toast 无语义分级；缺少错误边界；4 处原生 `window.confirm`/`prompt`。 | 侧栏重组为 4 个语义分组：**核心工作区**（新建会话、研究对话、项目总控）、**研究执行**（方案编排、科研看板、科研冲刺、文献复算、头脑风暴）、**产出与工具**（论文工坊、科研绘图、技能中心）、**后台与自动化**（自主探索、定时任务）；Composer “高级参数”按钮增加非默认计数徽标（`参数 · N`）；Toast 支持 `info/success/warning/error` 分级与关闭按钮；接入 `<ErrorBoundary>`；全面替换为 `useDialog()`；清理 `Handoff`/`Side Chat`/`论文工坊 2.0`/`Sparkles`。 | 导航定位更快，首屏视觉更安静，状态反馈清晰可控。 |
| **全局命令面板与抽屉弹窗**<br>`CommandPalette.tsx`<br>`HandoffModal.tsx`<br>`LeadDrawer.tsx`<br>`SideChatDrawer.tsx` | 残留 `ProbeLab × Alma Harness`、`论文工坊 2.0`、`Lead Mode`、`Side Chat`、`Handoff`、`Sparkles`、`backdrop-blur-[5px]` 与 `rounded-[22/24px]`。 | 统一改为规范中文标题（`ProbeLab 工作台`、`论文工坊`、`主从编排`、`旁白追问`、`跨智能体任务交接`）；替换为语义图标（`SlidersHorizontal`、`Cpu`、`MessageSquareDashed`）；收敛圆角与遮罩。 | 术语一致，遮罩干脆利落。 |
| **设置中心**<br>`SettingsModal.tsx` | 4 组分类过碎；含 `Alma 级高频快捷键`、`启动粒子点阵过渡动画`、`hover:scale-105`、`rounded-[26px]`、`backdrop-blur-[6px]`；静默吞错。 | 重组为 **常用设置**（外观与界面、主对话模型、工作区与环境、快捷键）与 **高级与集成**（多模型池、CLI 工具、MCP 服务、密钥与隐私、凭据保险箱、生命周期 Hooks、分流与用量、科研生图）；保留全部 12 个功能 Tab；清理营销文案与缩放特效；增加读取失败提示横幅。 | 高频设置一键可达，信息层级明显降低。 |
| **静默失败治理**<br>`AgentDispatchSidebar.tsx`<br>`ContextRingButton.tsx`<br>`FirstUseStartCard.tsx`<br>`HarnessInfraPanels.tsx` | 轮询或状态读取 `.catch(() => {})` 无提示，用户误以为数据为空或假死。 | 增加非侵入式状态提示与重试按钮（如“状态同步受阻，点击重试”“离线复算样例状态读取受阻”“上下文未知”）；`HarnessInfraPanels.tsx` 用量清空改为 `useDialog()`。 | 异常可见、可诊断、可恢复。 |
| **6 个旧版组件 Token 化**<br>`Exploration.tsx`<br>`BackgroundWatch.tsx`<br>`ResearchLoop.tsx`<br>`Parallel.tsx`<br>`ResearchResults.tsx`<br>`ReplicationLab.tsx` | 硬编码 `bg-slate-950` / `bg-slate-900` / `border-slate-800` / `bg-sky-950` / `bg-teal-950/30` 等；`Exploration.tsx` 使用 `Pilot / Roam`；部分组件 `backdrop-blur-[2px]`。 | 全部迁移至 `var(--dl-bg/card/subtle/border/text)` 与 `var(--dl-status-*)`；`Pilot / Roam` 改为“待审批队列 / 探索树”；`ReplicationLab` 补充缓存读取失败标签。 | 亮/暗双模式风格彻底统一，不再依赖脆弱的颜色覆盖 hack。 |
| **9 个工作室页面及子组件**<br>`ProjectHub.tsx`<br>`PaperStudio.tsx`<br>`BrainstormStudio.tsx`<br>`PlanWeaveStudio.tsx`<br>`MissionsStudio.tsx`<br>`ReplicationStudio.tsx`<br>`ImageStudio.tsx`<br>`SkillsLab.tsx`<br>`BoardCardView.tsx`<br>`SprintAttemptHistory.tsx`<br>`ReplicationRunDetail.tsx` | `<h1>` 字号不统一；残留 `Scientify × Novix Lifecycle`、`AI 深度提炼`、`论文工坊 2.0`、`AI 科研机制图`；全仓多处 `Sparkles`/`Wand2`；多处 `window.confirm`/`prompt`；15 处 `focus:ring-sky-500/60`。 | 统一 `<h1>` 为 `.dl-page-title`（`18px/600`）；清理全部营销/版本后缀文案；替换全部原生弹窗为 `useDialog()`；全部 `Sparkles`/`Wand2` 替换为贴合语义的线性图标；统一 15 处 `focus:ring-sky-500/60` 为 `focus-visible:ring-[var(--dl-focus-ring)]`；清除剩余 4 处 `backdrop-blur-[2px]`。 | 全站视觉语言统一、专业度显著提升，核心业务流程零破坏。 |

---

## 四、UI 视觉与组件规范

### 1. 色彩与语义 Token
| 类别 | Token | 浅色默认值 | 深色默认值 | 用途 |
| --- | --- | --- | --- | --- |
| 背景画布 | `--dl-bg` | `#ffffff` | `#1a1a1e` | 主工作区底色 |
| 侧栏底色 | `--dl-sidebar` | `#f4f4f6` | `#16161a` | 侧栏、弹窗页脚、控件底槽 |
| 卡片底色 | `--dl-card` | `#ffffff` | `#232327` | 卡片、弹层、输入容器 |
| 弱表面 | `--dl-subtle` | `#f1f1f4` | `#2d2d33` | 表单输入、代码底色、表头 |
| 边框 | `--dl-border` / `--dl-border-strong` | `#e3e3e8` / `#d1d1d9` | `#333339` / `#42424a` | 分割线与交互控件描边 |
| 文本层级 | `--dl-text` / `-secondary` / `-muted` | `#1c1c21` / `#4b4b53` / `#767680` | `#ededf1` / `#b9b9c1` / `#8b8b94` | 正文、说明、辅助元数据 |
| 强调色 | `--dl-accent` / `--dl-accent-fg` | `#18181b` / `#ffffff` | `#c6c8ce` / `#17181b`（由 `theme.ts` 自动提亮保障对比度） | 主按钮、选中态、焦点轮廓 |
| 焦点环 | `--dl-focus-ring` | `rgba(24, 24, 27, 0.2)`（强调色 20%） | `rgba(237, 237, 241, 0.28)`（`theme.ts` 运行时按强调色 28% 计算） | 统一键盘 `:focus-visible` 外晕 |
| 成功态 | `--dl-status-ok` / `-bg` / `-border` | `#047857` / `#ecfdf5` / `#a7f3d0` | `#6ee7b7` / `rgba(16, 185, 129, 0.12)` / `rgba(16, 185, 129, 0.28)` | 已通过、已连接、已验证 |
| 警告态 | `--dl-status-warn` / `-bg` / `-border` | `#b45309` / `#fffbeb` / `#fde68a` | `#fcd34d` / `rgba(245, 158, 11, 0.12)` / `rgba(245, 158, 11, 0.28)` | 待审批、限流、需核对 |
| 错误态 | `--dl-status-err` / `-bg` / `-border` | `#c93b3b` / `#fef2f2` / `#fecaca` | `#f28b82` / `rgba(242, 139, 130, 0.12)` / `rgba(242, 139, 130, 0.28)` | 异常、失败、危险操作 |
| 信息态 | `--dl-status-info` / `-bg` / `-border` | `#0369a1` / `#f0f9ff` / `#bae6fd` | `#7dd3fc` / `rgba(14, 165, 233, 0.12)` / `rgba(14, 165, 233, 0.28)` | 进行中、提示、链接 |

> **柔和夜读（`soft-dark`）预设说明**：`theme.ts` 另提供 `soft-dark` 暗色预设（`surfaceTint: 'custom'`，`customBg: '#222226'`，色卡预览 `#222226` / `#2a2a2f` / `#e2e2e7`）。该预设将主背景抬升一阶并采用 `--dl-text: #e2e2e7`、`--dl-text-muted: #96969f`、`--dl-scrollbar: #5c5c66`，其余表面层级与边框色由 `mixRgb` 按基色动态生成，以缓解汉字在纯黑底上的光晕。

### 2. 字号与排版层级
- **基准字号**：`--dl-base-font`（紧凑 `13.5px` / 标准 `14.5px`（默认） / 舒适 `15.5px`）。
- **页面标题 `.dl-page-title`**：`18px (1.125rem)` / `600` / 行高 `1.3` / 字距 `-0.015em`。
- **分区标题 `.dl-section-title`**：`15px (0.9375rem)` / `600` / 行高 `1.4`。
- **正文 / 控件文本**：`13px` ~ `14px` / `400`~`500`。
- **辅助元数据 `.dl-meta`**：`12px (0.75rem)` / 行高 `1.45` / `--dl-text-muted`。
- **代码与数字指标**：优先使用等宽字体与 `tabular-nums`。

### 3. 圆角阶梯与间距规范
- 统一采用 **6 / 8 / 12 / 16 px** 四级圆角（`rounded-md` / `rounded-lg` / `rounded-xl` / `rounded-2xl`），禁止新增 `rounded-[22px]`、`rounded-[26px]` 等任意超大圆角。
- 间距基于 `4px` 网格：控件内边距 `8-12px`，卡片内边距 `16-20px`，页面分区间距 `16-24px`。

### 4. 图标与文案规范
- 使用 `lucide-react` 统一线性图标（`strokeWidth={1.75~1.8}`），禁止将 `Sparkles` / `Wand2` / `Rocket` 作为通用智能按钮标签。
- 界面文案使用简洁、准确、中性中文；避免竞品品牌词、空泛口号及多余的英文括号后缀。

### 5. 动效规范
- 所有入场/切换动效时长收敛至 **`<= 120ms`**（`ease-out` / `ease-in`），仅使用透明度与极小位移（`2-4px`）。
- 禁止无限旋转/脉冲装饰动画（仅真实加载中的 `Loader2` / 状态指示允许旋转）。
- 全局启用 `@media (prefers-reduced-motion: reduce)` 强制降级。

### 6. 共享基础原语（`frontend/src/components/ui/`）
- `ConfirmDialog` + `DialogProvider` + `useDialog`：统一确认/输入弹窗。
- `EmptyState`：统一空状态（线性图标、标题、说明、可选单主 CTA）。
- `StatusBanner`：统一行内信息/成功/警告/错误横幅（含 ARIA `role` 与重试按钮）。
- `PageHeader`：统一工作室页头布局与字号。
- `ErrorBoundary`：全局及主内容区渲染异常兜底。

---

## 五、优先级与验收清单

### 1. 优先级矩阵

| 优先级 | 范围 | 状态 |
| --- | --- | --- |
| **P0** | 语义状态色 Token、统一焦点环、全局 `prefers-reduced-motion`、收敛动效时长 | ✅ 已完成 |
| **P0** | 关闭默认开场动画并降噪 `SplashIntro`；移除 `RuntimeModelPicker` 星光与紫蓝渐变 | ✅ 已完成 |
| **P0** | 清理营销/竞品对标文案（Alma / Traycer / Scientify × Novix / 论文工坊 2.0 / AI 深度提炼） | ✅ 已完成 |
| **P0** | 建立 `components/ui/` 原语，全面替换全仓 `window.confirm` / `window.prompt` | ✅ 已完成 |
| **P1** | 侧栏一级导航语义分组、Composer 高级参数计数徽标、设置中心按频率二分 | ✅ 已完成 |
| **P1** | 全局 Toast 语义分级与关闭按钮、主内容区 `ErrorBoundary`、关键静默失败治理 | ✅ 已完成 |
| **P1** | 6 个旧版深色硬编码组件 Token 化迁移；15 处 `focus:ring-sky-500/60` 统一；`Sparkles`/`Wand2` 收敛 | ✅ 已完成 |
| **P1** | 工作室页面 `<h1>` 字号与圆角阶梯收敛、清除剩余 `backdrop-blur` | ✅ 已完成 |
| **P2** | 将各工作室页面现有的复杂手写顶栏/空状态/错误条逐步替换为 `PageHeader`、`EmptyState`、`StatusBanner` 组件实例 | ⏳ 后续迭代 |
| **P2** | 针对 `PaperStudio`（2600+ 行）、`ProjectHub`（2400+ 行）、`SettingsModal`（2300+ 行）做进一步的组件拆分与视觉截图回归测试 | ⏳ 后续迭代 |

### 1.1 Round 2 对标参考源码的架构与交互升级对照表

基于只读拆解 `yetone/alma`（`desktop-native/internal/theme/theme.go`、`ccw_chatwidth.go`、`w5_codeblock.go`、`composer.go`、`settings_grid.go`、`palette.go`、`artifacts_dock.go`、`messages_tool.go`），提取核心设计参数并完成无贴牌化内化改造：

| 维度 | 参考源码真实参数 | ProbeLab Round 2 落地结果 | 对应文件 |
| --- | --- | --- | --- |
| **双层表面与色板** | 亮色 `#f4f4f6` 微灰侧栏 + `#ffffff` 卡片 + `#e3e3e8` 细线 + `#1c1c21` 石墨字；暗色中性炭灰 `#1a1a1e` / `#232327` / `#333339` / `#ededf1`；柔和夜读 `#222226` / `#2a2a2f` / `#e2e2e7` | 全面校准 `:root` / `.dark` 与 `theme.ts`，新增 `soft-dark`「柔和夜读」预设，消除暗色蓝偏与汉字纯黑光晕 | `index.css`、`theme.ts` |
| **细线优先、去脏阴影** | Composer 与卡片“No shadow: hairline border parts it from the chat” | `--dl-composer-shadow: none`，改用 `1px` 细线边框并在聚焦时温和加深，移除 `ProjectHub` 阶段卡外框阴影 | `index.css`、`theme.ts`、`ProjectHub.tsx` |
| **超细滚动条** | 8px 轨道 + 2px 透明内衬 (`background-clip: padding-box`)，实际可见 4px | 全局滚动条升级为 4px 可见细滑块 | `index.css` |
| **阅读列宽** | `ccwWidths.standard = 820`（正文约 `735px`）居中单列 | 对话流、首页英雄区、Composer 与实时流提示统一对齐 `max-w-[820px]` | `App.tsx`、`FirstUseStartCard.tsx` |
| **无边框代码块与复制** | `rgba(fg, 0.035/0.05)` 柔色底、`10px` 圆角、无边框、左上角语言名、右上角悬停显现复制 | 重写 `.research-prose pre` 并于 `MarkdownRenderer` 注入无干扰语言标签与悬停复制按钮；表格改用极简水平分割线 | `index.css`、`MarkdownRenderer.tsx` |
| **消息流与工具调用** | 低噪单行折叠行、Bash 块 `$ command` + 细线分割 + `max-h-[234px]` 滚动输出、操作栏悬停显现 | 重构 `ToolPartCard`、`CliRunCard`、`ReasoningAccordion` 为极简低噪行，状态色全面接入 `--dl-status-*`，非最新回复操作栏默认隐藏、悬停/聚焦显现 | `MessageStream.tsx` |
| **极简顶栏与右侧工作台** | 紧凑顶栏；右侧分栏 `border-l` 细线 + 微灰底色 + 紧凑无框 Tab 条 | 顶栏收敛至 `h-11`（`44px`），空态隐藏底线、移除冗余首字母装饰；`SplitFileWorkbench` 与抽屉统一细线与 `rounded-xl` 卡片 | `App.tsx`、`SplitFileWorkbench.tsx`、`LeadDrawer.tsx`、`SideChatDrawer.tsx` |
| **命令面板与设置栅格** | 命令面板 `max-w-[640px]`、`13px` 圆角、紧凑行与 `--sel` 选中底色；设置页 `max-w-[880px]` 单列、`sgRadius = 12px` | `CommandPalette` 对齐 `640px`/`13px`；`SettingsModal` 内容区收敛为居中 `max-w-[880px]`；全站 104 处 `rounded-3xl`/`rounded-2xl` 卡片统一收口至 `rounded-xl`（`12px`） | `CommandPalette.tsx`、`SettingsModal.tsx`、`pages/*.tsx` |

### 2. 可量化验收清单
- [x] `npm --prefix frontend run build`（`tsc -b && vite build`）0 错误通过
- [x] 全仓 `window.confirm` / `window.prompt` 残留数量 = **0**
- [x] 全仓 `Alma 级` / `ProbeLab × Alma` / `Scientify × Novix` / `Traycer` / `论文工坊 2.0` / `AI 深度提炼` 残留数量 = **0**
- [x] `SplashIntro` 默认关闭（`DEFAULT_APPEARANCE.splash_enabled === false`），且无 62 点星座、`feGaussianBlur`、无限旋转动画
- [x] `RuntimeModelPicker` 无 11 颗星光、无 60fps rAF 闪烁、无紫蓝渐变，改为专业中文分段控制器（`低 / 中 / 高 / 极高`）
- [x] 6 个旧版组件（`Exploration`、`BackgroundWatch`、`ResearchLoop`、`Parallel`、`ResearchResults`、`ReplicationLab`）硬编码深色类残留数量 = **0**
- [x] `focus:ring-sky-*`、`hover:scale-*`、`backdrop-blur-*` 残留数量 = **0**；`rounded-[19-29px]` 与 `rounded-3xl` 残留数量 = **0**（仅 `App.tsx` Composer 容器按同心圆角规范有意保留 `rounded-[18px]`）
- [x] `backend/` 目录零改动，仅修改 `frontend/` 与 `docs/ui-ux-optimization-plan.md`
- [x] Round 3 独立审查与联合回归验收（Foxtrot-Review `#6` 签核 **`APPROVE`**）：前端 `build` 0 错、全量后端 `pytest` **287/287**、`smoke_ui_polish.py` **28/28 PASS**、`smoke_release_g4_ui.py` 全绿、7 工作室 + `soft-dark` 柔和夜读专项 **11/11 PASS**
- [ ] （人工验收建议）合入本地 `main` 后，可按需在真实桌面客户端中走查各工作室高阶交互与自定义配色组合。
