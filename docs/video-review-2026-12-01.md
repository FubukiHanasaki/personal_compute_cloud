# H3 本地视频接入复查 · 2026-12-01

作者：FubukiHanasaki。

## 实现范围

依据用户提供的 Windows ComfyUI H3 NVFP4 适配文档实现固定文生视频档位：960×544、243帧、24fps、Turbo 8步，H.264 + 32kHz AAC 立体声。不是此前讨论的泛化 768p/4秒试验方案，也不使用云 API。

| 部分 | 实现 |
| --- | --- |
| 服务端 | ai.video 模板、默认种子、模型列表 kind=video、原生异步提交别名、任务筛选和 video/mp4 下载；无需数据库迁移 |
| Windows Agent | 独立批准视频图配置、图摘要与主模型校验、工具和节点预检、成功探测后发布能力；保留原受管进程和 GPU 互斥 |
| 启动配置 | 本机模型根目录，Dynamic VRAM + cudaMallocAsync，默认 24GiB headroom、12GiB Torch 分配器、12GiB 主进程物理工作集硬上限；图片启动参数不变 |
| 任务资源 | Job 提交额度、主机物理可用内存、进程工作集与整卡显存各自计量；Agent 再次准入时受管提交额度对照 managed_commit_budget_mb，不误用纯计算的物理额度 |
| 原生计量 | NVML 指定 GPU 整卡字节；查询活成员的自有 Windows Job 进程树 RSS 之和；Job 提交峰值；GetPerformanceInfo 记录入场实际可用提交空间 |
| 媒体 | prompt_id 对应 completed 历史、批准输出节点与随机文件前缀、自有目录/无链接、大小上限、ffprobe 数帧与音视频参数、ffmpeg 完整解码 |
| 证据与清理 | MP4、汇总 JSON、100ms 原始 CSV；任一采样异常或双16GiB超限失败；每条成功视频也确认停止自有 Job，停止未知保留核对记录 |
| 网页 | H3 管理预设与种子、视频创作/历史/进度、鉴权 MP4 Blob 播放、资源峰值圆环、桌面与移动布局 |
| 配置辅助 | scripts/prepare_h3.py 检查本机基准 API 图并打印 TOML 片段；Agent GUI 保存视频 JSON 配置并完整往返 |

## 验证结果

| 检查 | 结果 |
| --- | --- |
| SQLite 全量回归 | 320 通过、18 跳过；tmp/h3-release-sqlite.xml |
| PostgreSQL 全量回归 | 322 通过、16 跳过；tmp/h3-release-postgres-retry.xml；包含 HTTPS 与备份恢复 |
| 新增平台无关视频回归 | 33 项通过，另有1项真实媒体解码按工具缺失跳过；覆盖受管预算、图固定值/摘要/连接/绑定、工件权限、幂等、采样、路径与辅助进程取消 |
| Ubuntu Chromium | 全部24项检查完成，页面错误0；真实 HTTP 登记 H3 预设、提交视频队列、核对幂等键及固定参数；任务为夹具，不执行模型权重 |
| 视觉 | 桌面1440×1000与手机390×844检查无水平溢出；修正档位标签间距；截图位于 tmp/h3-ui-qa/screenshots/desktop-videos.png 和 mobile-videos.png |
| 构建与打包 | TypeScript/Vite、Ruff F/E9、diff空白检查、wheel/sdist构建通过；检查视频模块被打包且临时凭证与采样目录未包含 |

后台线程异常和不可回收异常均按 pytest 错误处理。存在一条既有 Starlette TestClient 依赖弃用警告。最后一轮 PostgreSQL 初次收到终止信号，未计为通过；单独完整重跑后才记录上述结果。

## 本次无法执行的验收

当前主机为 Ubuntu，无法验证 Windows API、RTX5090模型运行与工作集硬限制。15项 Windows 原生测试（含本次2项显式启用的H3测试）跳过；本机缺少 ffmpeg/ffprobe，真实媒体解码回归另跳过1项，已测试媒体元数据拒绝、完整解码命令、错误与取消回收逻辑。SQLite 额外跳过的备份恢复/HTTPS项目已在 PostgreSQL 轮通过。

用户提供的完整基准 prompt.json 在 Windows 路径中，没有随适配文档附带；本次没有猜造一个工作流当作本机已验证图，也尚不能确认该图的全部节点与批准图校验器逐项匹配。提供的准备工具会在本机读取并核对原图，不支持时明确报错，不静默改图。需根据真实输出决定是否补充确有需要的内置节点支持。

文档中的131.19秒、10.06GiB显存、12.01GiB进程树物理峰值属于独立Windows基准，未冒充PCC端到端结果。本次未登录或改动生产服务器，未启动真实27B、H3或其他权重，没有更改用户密钥、模型授权、Caddy或证书。

## 部署与后续真实验收

按 docs/video.md 更新服务端和Windows Agent，在节点使用本机 prompt.json 运行准备工具，合并批准图/模型根目录/ffmpeg工具配置，并由节点管理员核对独立提交预算、物理启动门槛和实际提交空间。标准账号显式执行本机H3生成与取消测试，再通过真实PCC任务领取、生成、上传和下载校验SHA256，确认双16GiB原始采样与Job停止、暂存清理。

真实验收未完成前，不能宣称Windows视频能力已通过。预检不通过的worker不发布能力；预检通过也只代表运行时可接入，不等同于生成性能验收通过。
