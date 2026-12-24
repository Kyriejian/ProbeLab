# DeepLab 科研工作台 · 第二轮开发与验收记录

本轮在既有 FastAPI、SQLite、React 工程内开发。独立版使用自己的工作区和模型配置。没有替换原桌面快捷方式或修改已安装的应用，也没有从原客户端读取或迁移密钥。预览入口 DeepLab-Preview.bat 使用 8766 和独立的数据目录，主工作区默认使用 8765。两个入口共享工程内置技能目录。

## 证据与范围

使用本机 REA CLI 7.2.0。以下 JSON 为本次本机输出，位于忽略提交的 runtime 目录。桌面分析采用只读静态分析。Novix 采用临时 Chromium 配置，无登录、无研究任务提交。三次浏览器采集都已退出自有进程。

| 证据 | 高置信度观测 | 覆盖边界 |
| --- | --- | --- |
| [快捷方式](../runtime/rea-shortcut.json) · `ev_3634ef0b236bae3e2450b3e63669882e49ec832358f05bf67445029e2d48d04d` | 目标为 wscript.exe，参数指向 ExternalAPI 下的 DeepLab.vbs。图标来自另一可执行文件 | REA 完整解析快捷方式，未执行目标。额外只读核对 VBS 中引用 desktop_start.py |
| [桌面脚本](../runtime/rea-desktop.json) · `ev_35b2fa5153f3b0734c6cb0de44a01a00e44217856f5582774abb3f435582e9a6` | 选取 local_orchestrator.js、local_tasks_ui.js、office_split.js、sidebar_batch_delete.js、conversation_models.js。五个文件结构解析成功，另有 59 个相关文件未选 | 从静态函数及本地说明推断存在会话级选模、步骤流、文件同步、分屏与批量管理。未完整分析底层 ASAR、云服务或验证原程序运行时效果 |
| [Novix 聊天首页](../runtime/rea-novix.json) · `ev_eb1fb6d0081e1a9f916d22107e38474f605f24594678733b17a31c9c20b4b66b` | [聊天页](https://novix.science/chat)有三个工作区，七个研究入口有链接，Deep Tutor 与 Draw Plot 显示 Soon。可见案例、上传、CPU、GPU 和任务模式 | 观测来自页面可访问性树，未测像素级一致性 |
| [Novix 子页](../runtime/rea-modes.json) · `ev_f07de5e860adcdbcf8ef2da73c348392a08d4a50d56f2b6a19e2fb49e571376a` | 核对[综述](https://novix.science/deepsurvey)、[分析](https://novix.science/notebook)、[复现](https://novix.science/reproduce)、[写作](https://novix.science/paper)的参数、会场选择、起草及改稿入口 | 页面文本可以验证交互入口，无法证明内部调度、算力分配或论文质量 |
| [任务模式](../runtime/rea-auto.json) · `ev_672abcaaa7d6e512a78d1cff3b5fd403921679bf2ca357ab1beec14e5ac9a87a` | 点击 Task mode 后可见 Auto、Discuss、Task 和禁用的 Loop。点击 Auto-Discovery 后显示登录框 | 未登录范围内无法确定私有实现或任务输出 |

## 功能对照

| 范围 | 独立版进展 | 验证或未决项 |
| --- | --- | --- |
| 模式与会话 | 保留上轮九个模式、三个工作区。增加对话模型覆盖、按会话恢复、重复发送防护、重连同步与工作区切换 | 已通过浏览器短任务验证。九个模式的模型输出未逐一评测 |
| 文献检索 | 新增四源并行检索、按 DOI 或规范化标题合并、题录筛选、引用追问及三种文件 | 已联网验证，数据库题录不能代替全文核查。检索词会传给所选数据库 |
| 数据分析 | 新增 CSV/TSV 缺失率与数值描述统计。生成 Markdown、CSV、SVG | 已测试本地样本。混合文本列不计算数值统计，未实现完整云端 Notebook |
| 自动探索 | 五阶段共享此前成果，审阅显式要求修订时追加一次修订与复审。保存研究过程记录 | 本地设计。已用替身模型验证阶段顺序和修订上限。CPU/GPU 选择作为模型偏好传递，未提供托管算力 |
| 论文工作室 | 新增多材料上传，支持 Word 正文与表格读取。改稿独立分阶段，禁用模型发起的 Shell 和 Python 运行 | 通用 LaTeX 起稿框架。内置会场资料为静态参考，投稿前需核验模板、截止时间与版面 |
| 任务控制 | 运行命令逐次确认、停止、崩溃后标记中断、保留已记录工具与文件、压缩历史 | 本机执行有当前用户权限。中断后可继续追问，不自动重放命令。压缩采用本地摘录 |
| 桌面启动 | 新增 Edge 或 Chrome 独立窗口入口，复用本地服务。原版安装和快捷方式保留 | 已通过启动脚本的无窗口模式和 Chrome 单独验收。未制作或验收自包含 Electron 安装包 |

## 本机验收

- 前端 TypeScript 和 Vite 生产构建成功。分屏与 Mermaid 改为按需加载。初始 JS 从约 1740 kB 降至 687 kB，Vite 对较大的可选模块仍有体积警告。
- 后端共 22 项测试通过。覆盖旧版功能、检索部分失败、同名附件、越界路径、脚本返回码、执行审批、任务停止、并行失败清理、论文材料和中断恢复。测试隔离了配置、数据库和工作区。
- [浏览器回归脚本](../runtime/check_ui.py) 使用本机临时目录和独立端口运行。验证无密钥回复、上下文整理、多文件入口、本地统计与分屏、在线检索、选择题录并加入追问、上传原稿和启动论文任务。用 graph neural networks 和五年范围测试时，OpenAlex、arXiv、PubMed、Crossref 分别保留 8、4、8、8 条，共 28 条。实时结果会变化。
- [首页截图](../runtime/home.png) · [检索截图](../runtime/sources.png) · [分屏截图](../runtime/split.png)
- 本机未配置对话密钥。模型调用、写作质量、真实科研实验和收费生图服务没有端到端验证。没有使用原站账户或原程序授权服务。
