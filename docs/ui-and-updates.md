# 界面、Agent 配置与源码更新

作者 FubukiHanasaki

## 服务端

界面采用 [IBM Carbon](https://carbondesignsystem.com/) 的导航、数据表格和表单布局。顶栏提供页面与当前任务列表搜索、近期异常、帮助和账号菜单。小屏可以通过左上角菜单展开导航。

- 工作空间从 `GET /api/v1/jobs/activity?period=24h` 或 `period=7d` 读取滚动统计。按任务更新时间统计已完成和失败的任务，成功率为已完成数量占两者之和的比例。平均耗时从提交算到结束，含排队时间。取消的任务不纳入统计。Owner 查看全部账号，其他账号只查看自己的任务，需 `jobs:read` 或管理员作用域。统计与任务列表翻页无关。
- 管理员可在首页展开节点卡片，查看 CPU、内存与显存的用量、额度和最近心跳。离线卡片显示上次上报值。普通用户首页展示可用模型。有节点查看授权的用户可以打开对应节点的只读详情。
- “新建任务”进入对话、图像或视频工作区。“计算任务”直接显示历史记录，可按类型筛选。数字统计仍可通过 API 提交。在历史列表中点开一行可查看结果、错误、执行记录和工件。已结束的任务不再显示等待提示。具备管理权限的账号可从任务详情跳转到执行节点。

“访问与授权”默认显示当前账号的 API 密钥，可按状态筛选。点击“创建密钥”选择权限和有效期，默认 1 天，支持自定义 1 至 2160 小时。新密钥只显示一次，关闭前请复制保存。撤销后使用该密钥的应用将无法继续访问。

“模型管理”是独立工作区，Owner 登记模型、管理员维护已有模型。Owner 可用表单登记 Ollama、NInfer、ComfyUI 图像与视频、Transformers 向量、统计或合成协议测试模板，填写模型 ID、额度、超时和卸载时间；切换模板的公开/按授权开放范围。模板登记不会替节点下载模型或启用执行。

编辑用户授权时，勾选模型/计算模板、节点管理和节点查看权限，原有任务授权与未列出的资源授权会保留。保存时保留用户启用状态，避免误启用禁用用户。公开模板本来就对所有用户可用；取消某用户的模板勾选不会收回公开访问。只有 Owner 能登记模板、修改开放范围或管理用户；已有服务控制仍受节点管理授权约束。

## 共用主题与字体

七个主题源变量统一在 `agent/pcc_agent/gui_assets/theme.css`，前端直接引用，Agent 安装包也携带该文件：

| 变量                 | 默认值    | 用途           |
| -------------------- | --------- | -------------- |
| `--theme-primary`    | `#0F62FE` | 主操作与选中态 |
| `--theme-surface`    | `#F4F4F4` | 工作区底色     |
| `--theme-accent`     | `#8A3FFC` | 内存与强调     |
| `--theme-soft`       | `#EDF5FF` | 柔和容器       |
| `--theme-warm`       | `#FA4D56` | 暖色与负载警示 |
| `--theme-background` | `#FFFFFF` | 面板背景       |
| `--theme-text`       | `#525252` | 文字基色       |

正文、链接、图表线条及危险操作颜色从这七个变量派生；正文使用更深的文字色，避免直接将浅蓝/灰色用于小字。服务端侧栏底部和 Agent 配置页提供七色选择与恢复默认，选择仅保存在当前浏览器来源的 localStorage，不影响其他用户。两套页面共享默认色源；由于服务端和本机 GUI 属于不同来源，浏览器自选主题不会跨来源同步。修改源文件后需重新构建服务端前端、重新安装 Agent 包。后续更换色卡只需调整这七个源值，同时复核新背景与文字的对比度。

英文与数字使用随包分发的 IBM Plex Sans，日志与 ID 使用 IBM Plex Mono。中文优先使用 Noto Sans CJK SC，并回退到苹方、微软雅黑和系统字体。无需外部字体请求。Carbon 图标与字体的授权信息见 [licenses.txt](../agent/pcc_agent/gui_assets/licenses.txt)。保留标签、键盘焦点、错误、输入限制、重要操作确认及 reduced-motion 支持。

## Agent 本机 GUI

在已安装最新 Agent 的环境中运行：

```sh
pcc-agent gui --config agent.toml
```

未激活虚拟环境时，Linux 可用 `tmp/agent-venv/bin/pcc-agent gui --config agent.toml`，Windows 可用 `./tmp/agent-venv/Scripts/pcc-agent.exe gui --config agent.toml`；若安装在 tmp/venv，请相应替换环境目录。

自动打开浏览器，默认随机端口，只绑定 `127.0.0.1`。无桌面环境可以使用 `--no-browser --port 8891`，但仍只允许本机访问。终端显示带临时会话片段的链接；请只在本机使用，不要公开该链接。页面完成会话握手后会从地址栏移除片段；关闭 GUI 进程后旧链接失效。页面会话密钥仅保存在该来源标签页的 sessionStorage，支持刷新；节点凭证和注册令牌不进入浏览器存储。不需要把 GUI 端口开放到公网。

GUI 支持创建/修改配置、服务端地址与私有 CA、共享模式、资源额度、负载保护、独立 Windows 运行时、Ollama 模型、NInfer 本地模型映射及 ComfyUI 工作流绑定。资源监测读取本机 CPU、内存和可探测的 NVIDIA 显存，每 3 秒发起采样，上一轮未结束时不叠加，隐藏页面暂停刷新；采样失败会标注旧数据。GUI 不执行隔离探测、不启动模型或受控任务。

先保存配置，再测试连接或输入一次性令牌注册。连接与注册始终验证 HTTPS；GUI 不提供跳过证书校验选项。令牌不写入配置或浏览器存储，节点凭证通过现有受限文件写入流程保存，不返回浏览器。已有凭证时拒绝覆盖。注册成功后仍需按原部署方式启动 Agent，GUI 不启动 Agent、不安装自启动。

配置通过 AgentConfig 校验后写入同文件系统的 `tmp/gui-config`，再原子替换；使用修订摘要拒绝过期窗口覆盖，拒绝符号链接配置文件。原 TOML 注释与排版不保留，字段内容保留。模式/资源/负载保护沿用现有心跳重载；连接、路径、模型等设置需重启 Agent。默认新配置继续使用 maintenance 与计算禁用。

本机 GUI 使用启动时随机会话能力、HttpOnly/SameSite Cookie、按来源隔离的会话请求头、来源/Host/CSRF 校验和严格静态文件白名单。GUI 不能替代标准账号运行要求，`pcc-agent run` 仍拒绝 root/Administrator。Windows/Linux 为节点目标；macOS 可维护源码和配置，但本轮不增加 macOS 原生执行或注册支持。

## 各平台更新脚本

均从自己的脚本位置定位仓库，不依赖终端当前目录。默认只 fetch 官方 GitHub main 并报告版本差异，不修改工作区、不安装依赖、不重启进程。

| 平台               | 检查命令                      |
| ------------------ | ----------------------------- |
| Ubuntu / Linux     | `sh deploy/update-linux.sh`   |
| Windows PowerShell | `./deploy/update-windows.ps1` |
| macOS              | `sh deploy/update-macos.sh`   |

先通过现有 PM2/systemd/终端流程停止本机 PCC 进程并确认任务已结束，再传 `--apply --confirm-stopped` 执行快进拉取。例如：

```sh
sh deploy/update-linux.sh --apply --confirm-stopped --target server --install
```

```powershell
./deploy/update-windows.ps1 --apply --confirm-stopped --target agent --install
```

不加 `--install` 时只更新源码；Server 的安装选项同步锁定依赖并构建前端，Agent 的安装选项使用现有 `tmp/agent-venv` 或 `tmp/venv` 重新安装包；有 uv 时使用锁文件同步，无 uv 时仅在该虚拟环境内引导 pip 并安装。没有环境时先按原安装文档创建。macOS 脚本支持同一源码检查/快进逻辑，不代表已支持 macOS Agent 运行。

脚本检查 origin 必须为指定官方仓库、当前分支必须为 main；本地未提交/未跟踪修改、独有提交或分叉都会拒绝拉取。不会 reset、stash、强制切换或覆盖本地 agent.toml/.env/tmp，保留 Git reflog。通过 `tmp/update.lock` 阻止并发更新；中断后需确认无更新进程，再处理旧锁。更新锁不是任务运行锁，停止确认必须由操作者完成。

安装失败时源码可能已快进，脚本返回非零并保留现场；按错误修正后可再次安装。脚本不会迁移数据库、自动重启或操作其他进程。Server 更新后按部署说明备份、检查迁移需求，再手动启动。

## 可重复验证

常规后端测试使用 `python scripts/dev.py test`；前端使用 `npm run test:api --prefix web`、`python scripts/dev.py build`。新增测试真实启动回环 GUI，覆盖会话/跨站/DNS rebinding 防护、校验、冲突、凭证不覆盖和模型开放权限；更新测试只使用 tmp 下的本地临时 Git 远端，不接触正式仓库。

真实 UI 检查：先完成项目 setup/build，在 tmp 下安装浏览器测试依赖，然后运行：

```sh
npm install --prefix tmp/ui-browser --cache tmp/npm-cache --no-save playwright@1.64.1
```

```sh
PCC_CHROMIUM_PATH=/path/to/chrome node tests/web-ui.mjs
```

也可将 `PCC_PLAYWRIGHT_MODULE` 指向已安装的 Playwright `index.mjs`，Windows 环境可通过 `PCC_QA_PYTHON` 选择其 Python 路径。未指定浏览器路径时使用 Playwright 已安装的 Chromium；浏览器安装与测试必须在可运行环境中完成。

脚本启动 `scripts/ui_qa.py`，仅使用 `tmp/ui-qa/qa.sqlite` 的隔离夹具，端口 8890/8891；覆盖登录、任务进度、节点仪表、模型表单、授权保存、主题和 Agent 表单/工作流，保存桌面与 390px 截图，并对首页加测 320px、768px 和 1024px。脚本还检查密钥创建、撤销和角色限制，以及控制台与 Agent 在 1920px、2560px 和 3840px 下的居中效果。夹具中的节点和任务是页面测试数据，不证明真实 Windows 节点或模型运行；Agent GUI 的本机资源监测为实际采样。脚本退出后关闭其自己启动的测试进程，所有凭证、日志、截图与数据库留在 Git 忽略的 tmp。

完整重构后的布局、上下文/KV 参数、Qwen 接入和持久化多模态对话见[模型与会话说明](models-and-conversations.md)。
