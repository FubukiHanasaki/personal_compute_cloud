# 本地 H3 视频工作流

作者：FubukiHanasaki。适配依据：用户提供的《PCC 本机 ComfyUI MiniMax H3 NVFP4 适配要求》（2026-12-01）。本次不使用 MiniMax 云 API，也不下载或更换现有 Windows 工作站权重。

## 支持范围

首个档位为 `comfyui:minimax-h3-nvfp4`，任务类型 `ai.video`：

| 项目 | 固定值 |
| --- | --- |
| 模式 | 单条文生视频，不接收参考图、视频、任意 API 图或启动参数 |
| 尺寸 | 960 × 544 |
| 帧数 / 帧率 | 243 / 24 fps |
| 视频时长 | 10.125 秒 |
| 采样 | Turbo 8 步、BasicGuider、res_multistep、simple、denoise=1 |
| 输出 | H.264 MP4 + 32 kHz AAC 立体声 |
| 默认种子 | 20261201，可由管理员修改、由调用方逐次覆盖 |

工作流文件、模型根目录、运行时、工具路径和资源启动设置仅由节点管理员配置。任务只允许 `prompt` 和可选 `seed`；PCC 不插入额外分镜提示词。WebUI 提供“视频创作”页面、视频模型预设、队列/任务状态、视频预览和下载；完成后用圆环展示整卡显存与进程树物理内存峰值。进度条沿用 PCC 阶段事件，不把它当作逐采样步的精确进度。

## Windows 配置

保留现有 `agent.toml` 中的节点身份、HTTPS 地址、GPU UUID 和其他模型配置。以下路径来自工作站文档：

```toml
comfyui_python = 'D:\AI\ComfyUI\Runtime\ComfyUI\.venv\Scripts\python.exe'
comfyui_script = 'D:\AI\ComfyUI\Runtime\ComfyUI\main.py'
# comfyui_gpu_device 保留已批准的单张 NVIDIA GPU UUID
comfyui_port = 8189
```

### 生成本机批准配置片段

工作站文档引用的 `prompt.json` 位于 Windows 基准目录，未随文档附带。本仓库不会生成一份猜测的图来替代已验证基准。直接在 Windows 使用该文件，以下命令中的 ffmpeg/ffprobe 路径需替换为本机实际的受信可执行文件路径。

```powershell
& .\tmp\agent-venv\Scripts\python.exe scripts/prepare_h3.py --workflow 'C:\Users\Fubuki\Documents\ChatGPT\Default\h3-10s-benchmark\work\20261201-143144\prompt.json' --models 'D:\AI\models\ComfyUI' --ffprobe 'D:\Tools\ffmpeg\bin\ffprobe.exe' --ffmpeg 'D:\Tools\ffmpeg\bin\ffmpeg.exe'
```

该工具读取 API 图或包含 prompt/client_id 的 API 请求 JSON，识别输入/输出节点、核验固定档位，打印 `[comfyui_video_workflows."minimax-h3-nvfp4"]` TOML 片段。它不修改原图、不连接控制面、不启动模型。只有退出码为 0 才合并输出；不能使用 ComfyUI 界面图 JSON。图不符合当前支持节点与绑定时明确拒绝，不静默修改已测图。

片段字段：

| 字段 | 用途 |
| --- | --- |
| file / workflow_sha256 | 本机 API 图及完整文件 SHA256；图变化后必须重新批准 |
| prompt_node / seed_node / output_node | 提示词、RandomNoise、SaveVideo 的明确节点绑定 |
| models_directory | 模型根目录，按 `--models-directory` 传入 |
| ffprobe / ffmpeg | 受信工具的绝对路径；读取媒体信息并实际解码音视频 |
| min_vram_mb | 本地显存预留最小值，默认 16384 MiB |
| vram_headroom_gib | 本机启动 headroom，默认 24 GiB |
| allocator_mb | PyTorch 进程分配器预算，默认且最高 12288 MiB |
| working_set_mb | Windows 主进程物理工作集硬上限，默认且最高 12288 MiB |
| peak_vram_mb / peak_working_set_mb | 验收上限，默认且最高 16384 MiB，允许管理员收紧 |

启动保留仅本机监听、禁用自定义节点/API 节点/自动浏览器和独立 input/output/temp/user 目录。视频档位启用 cudaMallocAsync，不传图片适配器的 `--disable-dynamic-vram`；图片适配器保留原启动行为。Windows 主进程在导入 Torch 前设置物理工作集硬上限，随后设置指定的 Torch 分配器上限。

### 模型文件校验

必须预装以下文件，不自动访问网络下载：

```text
diffusion_models/minimax_h3_fl2va_pruned_nvfp4_calibrated.safetensors
text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
vae/minimax_h3_video_vae_int8_convrot.safetensors
vae/minimax_h3_audio_vae_fp32.safetensors
loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors
```

扩散主模型必须为 12,693,694,048 字节，SHA256 为 `c9ef6ac8548e9c16dfa2eb7d5464f747a720ff79a5917c8ffa4e7a91c6522f4c`。其余组件按工作站批准的文件名及存在性校验，不声称核对了文档未提供的组件摘要。

Agent 启动时为已配置视频档位执行受管实例探测：验证模型摘要、工具路径、Windows Job、NVML、CUDA 和 `/object_info/{节点类型}`。不生成视频。只有探测成功才在心跳中发布该视频 worker；失败不伪造能力，错误写入节点日志，修改连接/模型配置后须重启 Agent。清理无法确认会保留异常，不继续发布能力。

## 内存与调度

各配置字段不能互换：

- `resources.memory_mb` 是 Windows Job 的提交内存硬上限。服务器模板示例为 36864 MiB；仍须有足够节点 managed_commit_budget_mb 和系统可用提交空间。
- `managed_available_memory_mb."comfyui:minimax-h3-nvfp4"` 是节点本机的实际可用物理内存入场门槛。工作站基准约 30.55 GiB 只作同机复测参考，应由节点管理员根据现场可用内存确定；不能把 36 GiB 的提交额度当作物理内存门槛，也不能伪造 available。
- 主进程 12 GiB 工作集硬上限不等于整个进程树的物理工作集上限；进程树用采样核对 16 GiB 验收门槛。
- 12 GiB Torch 分配器预算只覆盖 Torch 自己的分配；整卡 NVML 仍按 16 GiB 验收，包含桌面和同卡其他进程。

节点本地预算须至少能容纳 36864 MiB 的视频 Job；已有其他模型时须保留其原门槛，并根据并发策略核对总预算。启动通过 Windows GetPerformanceInfo 记录系统实际可用提交空间，空间耗尽时拒绝；不把 Job 硬上限直接当作系统必须预留的提交需求。计算任务的物理内存规则保持不变。CPU、显存、授权、维护模式、主机负载和并发保护继续生效，同卡视频串行执行，切换时停止其他 PCC 自有模型，不接管或终止外部 ComfyUI。

每条视频完成后主动卸载并确认停止该自有 Job，下一条使用新 Job，使提交峰值有清晰的进程生命周期口径。停止无法确认则保留执行记录，不能提交成功结果；不得通过自动重试绕过核对。

## 服务器登记与调用

服务器“模型管理”选择 **MiniMax H3 NVFP4 · 视频** 预设，可维护默认种子、任务超时、CPU/提交内存/显存额度及用户授权。档位几何尺寸和采样方法固定，不能在表单中修改。API 登记示例见 `deploy/minimax-h3-template.example.json`，默认不向所有用户开放，默认不声明可安全重试。

升级服务端和 Windows Agent 后再登记并启用能力，不需要数据库迁移或更改 Caddy/证书。现有 `pcc.fubuki.cn` 地址和 PCC API Key 继续使用；程序 Key 至少需要 models:read、jobs:write、jobs:read 以及视频模型授权。

```bash
curl -fsS -H "Authorization: Bearer $PCC_API_KEY" \
  'https://pcc.fubuki.cn/v1/models?kind=video'

curl -fsS -H "Authorization: Bearer $PCC_API_KEY" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: h3-video-acceptance-001' \
  -d '{"model":"minimax-h3-nvfp4","prompt":"A white rabbit on a quiet meadow. Gentle wind and birdsong.","seed":20261201}' \
  'https://pcc.fubuki.cn/api/v1/videos/generations'
```

`POST /v1/videos/generations` 为等价入口。两者均返回 HTTP 202 和原生 Job，不同步等待成片；`GET /api/v1/jobs/{job_id}` 查询状态，`GET /api/v1/jobs/{job_id}/artifacts` 查询下载链接。同一执行请求重试复用 Idempotency-Key，不能因 HTTP 超时重新生成。

种子省略或 null 使用管理员默认值；整数范围 0–9007199254740991。prompt 为 1–2000 字符。不接受 width、height、frames、steps、negative_prompt、images、workflow、命令、路径或外部 URL。

## 输出校验与证据

通过 `/prompt` 提交批准图，按返回的 prompt_id 查询 `/history/{prompt_id}`。只读取批准 SaveVideo 节点在 completed 状态下的输出，文件名绑定本任务随机前缀，且位于自有暂存 output 根目录。拒绝子目录、链接、外部路径、其他任务的前缀、多视频、超限结果和不完整执行。

ffprobe 数帧检查 H.264、960×544、243 帧、24fps、10.125 秒，并核对 AAC、32 kHz、立体声及音频时长；随后 ffmpeg 对视频和音频执行完整解码。辅助进程取消/超时时终止并等待回收，限定 file/pipe 协议，不读取网络媒体。通过后上传：

- `video.mp4`：返回 `video/mp4`，按原鉴权和 SHA256 机制下载。
- `video-metrics.json`：验收汇总，包含 GPU UUID、自有 Job/进程、PCC 任务/执行 ID、图与主模型摘要、资源配置及峰值。
- `video-samples.csv`：约 100 ms 的原始字节采样，包含 Unix 时间、相对时间、实际间隔、整卡显存、自有 Job 活进程的同一时点工作集之和、Job 提交峰值。

监测从提交图前开始，持续到已完成 MP4 写盘被观察到；汇总包含该窗口起止、峰值时点和采样数，另记录服务启动至校验完成的耗时。Job 提交峰值为新建 Job 生命周期峰值，可能包含启动阶段。采样失败、超过 1 秒的采样空窗或任一双 16 GiB 门槛超限均失败，不把分页提交量冒充物理驻留量。

本机 `work_root/video-evidence/<随机ID>` 保留最近 32 组采样诊断，包括失败样本；成功时上传证据工件，失败时保留本机诊断。生成/校验失败、取消、超时均停止 PCC 自有 Job，并清理 input/output/temp 暂存目录；停止未确认保留核对记录。视频仍受原工件大小上限约束，默认 10 MiB，不因接入视频自动扩大。

## 验收与已知边界

Ubuntu 上的模拟协议、输入校验、路径安全、资源统计和数据库回归不等同于 Windows GPU 验收。真实验收需要上述基准 API 图及预装运行时；文档中的 131.19 秒、10.06 GiB 整卡显存、12.01 GiB 进程树物理峰值来自独立工作站脚本，不属于 PCC 本次实测结果。

可在标准账号下显式启用本机适配器原生测试：

```powershell
$env:PCC_H3_NATIVE = '1'
$env:PCC_H3_AGENT_CONFIG = (Resolve-Path agent.toml).Path
& tmp\agent-venv\Scripts\python.exe -m pytest tests/test_h3_windows_native.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
```

该测试会真实生成视频并执行一次取消，保存本机验收 MP4；默认不启用，不连接控制面。它验证本机适配器，不替代从真实 PCC 领取、上传、下载并核对摘要的端到端验收。节点端再通过普通任务领取完成一条测试任务，确认 3 个工件、双 16 GiB 证据、Job 停止及下载 SHA256；随后通过任务取消再验证一次停止和暂存清理。未完成之前不宣称该 Windows 节点视频能力通过验收。
