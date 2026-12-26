# Hydro 题面查重接入 PCC

作者 FubukiHanasaki

Hydro 只向 PCC 发送一段题面和可选的一段题解。PCC 返回向量，题库检索、排序与权限判断留在 Hydro。无需访问 MongoDB，无需单独的转发服务。只更新 PCC 服务端和承接编码的 Linux Agent 即可，其他节点无需配置。

## 服务端

1. 更新并重启现有 PCC。保持单个服务进程，PM2 使用 fork 模式、1 个实例。请求正文和返回向量只保存在当前进程内存中，多进程之间不共享。无需新增数据库表。
2. Owner 在「模型管理 → 登记模型 → 快速配置」选 **Hydro 查重 · Qwen3 Embedding 0.6B**，保留 Hydro 输入处理，关闭公开访问并保存。模型 ID 在 PCC 中唯一，通用文本处理会保留原文，不适用于已有 Hydro 题库。
3. 在「访问与授权」中生成一次性节点注册令牌。现有已注册节点可直接更新本地配置，无需再注册。
4. 节点注册后设置服务端共享策略。专用节点推荐两端都选「保留」并仅允许 Hydro 专用用户，同时授予该用户 `hydro-qwen3-embedding` 模板。两端使用 private 时只有 PCC Owner 能提交，可用 Owner 名下仅勾选 `embeddings:write` 的独立 Key 验收。
5. 用调用账号创建专用 API Key，取消默认勾选的权限，**只选 `embeddings:write`**。不向 Hydro 提供节点凭证、注册令牌或管理员 Key。安排到期前轮换，按需在入口限制 OJ 来源。关闭代理层的请求正文和认证头日志。

## Ubuntu 3060

普通用户登录，确认该账户能运行 `systemd-run --user --scope` 和 `nvidia-smi`。复用已有独立 Python 3.12+ 环境，包含 CUDA 版 PyTorch、transformers 4.57.6 和 safetensors。模型固定为 `Qwen/Qwen3-Embedding-0.6B`，revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`。启动时核验 config.json、tokenizer.json、tokenizer_config.json 和 model.safetensors 的 SHA-256。离线加载，不下载依赖或远程代码。

运行 `tmp/venv/bin/pcc-agent gui --config agent.toml`，在「模型 → Qwen3 Embedding · Linux」填写解释器、模型目录和 GPU UUID。也可在独立节点使用以下 TOML。保留原有凭证和工作目录，已有映射表时只追加相应键。路径相对配置文件所在目录解析，解释器和模型目录须为绝对路径。可用 `nvidia-smi -L` 查看 UUID。

```toml
server = "https://pcc.fubuki.cn"
name = "ubuntu-3060-hydro"
credential_file = "tmp/hydro-agent/credential.json"
work_root = "tmp/hydro-agent"
mode = "private"
allocatable_cpu = 2
allocatable_memory_mb = 8192
managed_commit_budget_mb = 8192
allocatable_vram_mb = 3072
service_idle_seconds = 600
enable_compute = false
enable_synthetic_ai = false
embedding_python = "/opt/embedding/.venv/bin/python"
embedding_model_dir = "/opt/models/qwen3"
embedding_gpu_device = "GPU-00000000-0000-0000-0000-000000000000"

[managed_available_memory_mb]
"transformers:Qwen/Qwen3-Embedding-0.6B" = 2048
```

先核验本机环境，按实际路径指定接入包。默认只做离线检查。GPU 空闲且 Agent 已停止时，追加 `--run` 测试冷启动、热请求、参考余弦和 Torch 保留显存峰值。脚本仅读取包内 reference.json。

```bash
tmp/venv/bin/python scripts/check_embedding.py --config agent.toml --reference /path/to/Hydro-GPU-查重接入.zip
```

首次注册时交互输入令牌。配置更改后重启 Agent。

```bash
tmp/venv/bin/pcc-agent register --config agent.toml
tmp/venv/bin/pcc-agent run --config agent.toml
```

服务器「服务运行」可预热或按需加载。单节点串行执行。预设使用 2 核、8192 MiB 进程内存上限、3072 MiB 显存预留，冷启动依据指定卡的空闲显存检查。空闲卸载取模板与本机设置的较小值。最近编码耗时及吞吐不含网络、调度和加载，Torch 保留显存峰值不含驱动等额外开销。

### 节点在线但编码失败

在 Ubuntu 节点上检查 GPU 状态及本次启动的内核日志。

```bash
nvidia-smi --query-gpu=name,pstate,memory.free,gpu_recovery_action --format=csv
journalctl -k -b -g 'NVRM: Xid|GSP boot failed|IO_PAGE_FAULT'
```

即使显存读数正常，驱动仍可能要求重置。Agent 会从可调度资源中排除这类卡，撤下绑定该卡的编码能力，并在后续心跳重新检测。没有其他合格节点时，新的查重请求返回 503。旧驱动不支持 `gpu_recovery_action` 时可从查询中去掉该字段，检查 `pstate` 和内核日志。

如果驱动报告 `Reset` 且桌面正在使用显卡，保存工作后重启主机。恢复后确认 Agent 重新上报编码能力，再用下方流程复测。

## Hydro 验收

在 OJ 管理页「题库 → 题面查重 → GPU 服务设置」填写 `https://pcc.fubuki.cn/v1/embeddings` 及专用 Key，点击「测试并启用」。在已解压的接入包目录内执行原始数值校验，禁止将真实密钥写入命令行历史。

```bash
export GPU_URL=https://pcc.fubuki.cn/v1/embeddings
read -rsp 'Hydro API Key ' GPU_API_KEY
export GPU_API_KEY
python3 -B verify_gpu.py
unset GPU_API_KEY
```

验收要求参考余弦至少 0.999，单项与双项题面一致性至少 0.9999。上线前还应以真卡检查 1024 词元以上的输入、热请求和并发拒绝。

## HTTP

`POST /v1/embeddings` 使用 Bearer Key，Content-Type 为 application/json。

```json
{
  "model": "Qwen/Qwen3-Embedding-0.6B",
  "input": ["给定两个整数，求它们的和。", "将两个整数相加。"],
  "encoding_format": "float"
}
```

每段非空，最多 32000 个 UTF-16 代码单元，请求体最多 512 KiB。Hydro 模式仅对首项执行题面章节重组，第二项独立整理换行和首尾空白。合计最多 8192 词元，不截断。按 1024 词元分窗，末尾短窗保留，取末词元隐藏状态并归一化，按有效长度加权后再次归一化。HTTP 200 返回 `model`、`usage`、`data`，各行包含从 0 起的 `index` 和 1024 维浮点 `embedding`。不返回部分结果。

错误结构为 `{"error":{"code":"BUSY","message":"编码节点繁忙，请稍后再试"}}`。400 为格式错误，401/403 检查 Key 和模板授权，413/422 需要缩短输入，429 表示繁忙或超过账号额度，503 检查在线状态、两端共享策略、资源、预热或超时。服务端同步等待最多 25 秒，超时或断开后取消任务。服务重启时在途向量无法恢复。

该接口沿用 PCC 任务配额、租约和审计。数据库保留任务状态、计数、校验摘要等元数据，不保存输入文本或向量。普通任务提交入口拒绝 `ai.embedding`，不支持通过任务历史重新下载向量。
