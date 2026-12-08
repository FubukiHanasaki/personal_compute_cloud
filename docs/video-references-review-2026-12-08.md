# 视频参考图接入复查

作者：FubukiHanasaki。日期：2026-12-08。

实现范围：原生异步视频接口和网页接受有序、可选 images 数组；每张 2 MiB，PNG/JPEG/WebP，最多 1600 万像素。text 为 0 张，first_last 为 0–2 张，references 为 0–9 张，数量来自原生节点能力，不截断附件。默认 text 保持现有调用有效。

云端模型维护保存 image_mode，Agent 本地配置独立批准同一模式。图片沿用已授权任务及现有领取协议传输，视频请求和输入总上限 26 MiB，不扩大工件上限、资源授权或模型提交额度。Agent 只添加程序生成的 LoadImage 和固定 input 文件名；拒绝源图预绑定参考输入、外部 URL、损坏图片和链接暂存目录。写盘使用排他创建，受信 ffmpeg 在提交图前实际解码每张图片。原有取消、超时、Job 关闭及暂存清理路径保留。

参考模式语义来自 [ComfyUI H3 官方实现](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy_extras/nodes_minimax_h3.py)：FL2VA 首尾帧不等于自由多参考。Reference 工作流必须使用单独批准的 Ref2V 模型摘要/大小，拒绝 FL2VA Turbo LoRA。当前只接受固定 960×544 / 243帧 / 24fps / 8步档位，不宣称适配了其他官方 Ref2V 图。动态图片槽位根据 [ComfyUI Autogrow 实现](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy_api/latest/_io.py) 使用零基索引 ref_image_0…8，提示词 Picture 标签仍为一基顺序；不改写提示词。

验证结果：

| 检查 | 结果 |
| --- | --- |
| SQLite 完整回归 | 332 通过、18 跳过；tmp/video-reference-sqlite.xml |
| PostgreSQL 完整回归 | 334 通过、16 跳过，含 HTTPS 与备份恢复；tmp/video-reference-postgres-final.xml |
| Ubuntu Chromium | 24 组检查通过、0 页面错误；tmp/vr/visual-report.json |
| 前端构建 / 静态检查 | TypeScript、Vite、Ruff F/E9、git diff --check 通过 |

新增验证覆盖模式拒绝、逐图大小/格式、9张完整2MiB输入通过原先不足的请求体限制、任务幂等与领取保持图片顺序、首尾帧绑定、Ref2V零基槽位、源图摘要不变、暂存链接及重复写入拒绝。浏览器真实操作覆盖多选、顺序调整、移除、超限提示、Blob预览解码和带图异步提交；桌面/手机截图已人工查看。图片预览保持既有 CSP，不开放 data: 图片源。测试中的任务排队，不运行真实 GPU。

首次浏览器启动因测试临时路径超过 Unix socket 长度限制退出，改用 tmp/vr 后通过。首次 PostgreSQL 备份测试因客户端目录配置错误失败，更正为已有 pg-client 路径后完整重跑通过，失败轮未计作通过。

无法执行的项目：Windows API、真实 H3 权重和真实参考图生成/取消没有在当前 Ubuntu 验收；本机缺少 ffmpeg/ffprobe，真实 MP4 解码回归跳过，命令/元数据/失败路径有逻辑测试。15项 Windows 原生测试和1项媒体解码在 PostgreSQL轮跳过，SQLite另跳过2项环境相关测试。新增原生测试参数支持显式传入参考图路径及模型ID，只有在 Windows 标准账号上显式启用才会生成视频。

未登录或修改生产服务器，未改密钥、Caddy、证书、现有模型授权或现有权重。临时数据库已停止。部署需要更新服务端及 Windows Agent，然后两端配置相同图片模式；真实生成与双16GiB证据通过前不宣称参考模式生产验收完成。
