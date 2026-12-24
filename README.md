# XAI

**XRing AI 2.0（Beta）** — XRing 的 AI 助手。现已发布 `xring-ai2.0:0.5b` / `xring-ai2.0:0.8b`，包含本地 API / Desktop、云端 API 与计费；legacy `xring-ai1.0:0.8b` 继续可用。`xring-ai2.0:1b` 尚未训练/发布。

- Cloud Base URL：<https://xai.caldson.us.ci/v1/>
- API 文档：<https://xai.caldson.us.ci/api-docs/>
- XAI Desktop：<http://127.0.0.1:4350>（备用端口 4372 / 5050 / 8080）
- Ollama（XRing AI 2.0）：<https://ollama.com/minecraftcaldson/xring-ai2.0>（`0.5b` / `0.8b`）
- Ollama（legacy 1.0）：<https://ollama.com/minecraftcaldson/xring-ai1.0>
- Hugging Face（legacy 1.0）：<https://huggingface.co/Caldson/xring-ai-0.8b>
- 使用说明：[OLLAMA.md](OLLAMA.md)、[HUGGINGFACE.md](HUGGINGFACE.md)、[CLOUDFLARE.md](CLOUDFLARE.md)、[DSH.md](DSH.md)

![XAI Desktop](desktop/preview.png)
![XAI 控制台](docs/cloud-preview.png)

## 它是什么（不是伪 AI）

- 基础模型：`Qwen/Qwen3.5-0.8B`（8.58 亿参数，真实权重，约 1.75 GB）。
- 训练数据：`shibing624/alpaca-zh` 的 `alpaca_gpt4_data_zh.json`，48,818 条中文指令数据。
- 微调：`model/train.py` 在 CPU 上对语言模型 Linear 层做 LoRA（rank 8、alpha 16）微调，使用 AdamW + 余弦学习率调度 + gradient checkpointing，随后合并 LoRA 导出 `models/xring-ai-0.8b`。
- 训练过程写入 `training_log.jsonl`，导出元数据写入 `models/xring-ai-0.8b/xai_training_metadata.json`。
- 云端 API 的模型服务与本地模型分开：本地/外接模型免费；云端 AI 聊天限免，云端开发 API `xai.caldson.us.ci/v1/` 使用 VTX 计费。
- 云端推理默认使用 **XRing AI 2.0（Beta）**：`xring-ai2.0:0.5b` 与 `xring-ai2.0:0.8b` 由本机 llama.cpp server 通过隧道暴露给 Cloudflare Worker，Worker 负责认证、VTX 计费、工具与协议转换；`xring-ai2.0:1b` 尚未训练/发布。legacy `xring-ai1.0:0.8b` 仍可用，并在上游不可达时回退到 Cloudflare Workers AI（`@cf/mistral/mistral-7b-instruct-v0.2-lora` + 中文 LoRA `xring-ai-zh`）；2.0 上游不可达会明确返回错误，不冒充 2.0。响应里的 `xai_backend` 会标明 `upstream` 或 `workers-ai`。真正不依赖本机的托管方案（HF PRO Space / VPS）见 [cloud-model/README.md](cloud-model/README.md) 与 [docs/cloud-model-plan.md](docs/cloud-model-plan.md)。

> 基础模型与训练数据体积较大，不直接提交进仓库。按下面步骤下载后可复现训练。

## 下载模型与数据

```powershell
python model/download_model.py
python model/download_data.py
```

或手动下载：

- 模型：<https://www.modelscope.cn/models/Qwen/Qwen3.5-0.8B>
- 数据：<https://hf-mirror.com/datasets/shibing624/alpaca-zh/resolve/main/alpaca_gpt4_data_zh.json>

## 训练

```powershell
.venv\Scripts\python.exe model\train.py --steps 40 --samples 512 --max-length 256
```

训练完成后导出到 `models/xring-ai-0.8b/`。`training_log.jsonl` 记录每一步 loss。

本次实际训练结果（见 `training_log.jsonl`、`model/training_metadata.json`）：

- 40 步，393 个可用样本（max_length 256），LoRA rank 8 / alpha 16
- 可训练参数 5,111,808 / 总参数 858,097,728（0.596%）
- CPU fp32，约 987 秒
- 第 1 步 loss 2.6204 → 第 40 步 loss 2.0715（训练平均约 1.87）
- 导出的 `models/xring-ai-0.8b/model.safetensors` 约 3.41 GB，已实际用于本地推理和工具调用（含安全模式下“运行命令需确认”的完整流程）

## Ollama / Hugging Face

- Ollama：<https://ollama.com/minecraftcaldson/xring-ai1.0>（`ollama run minecraftcaldson/xring-ai1.0:0.8b`，默认直接回答；不再需要 `--think=false`）
- Hugging Face：<https://huggingface.co/Caldson/xring-ai-0.8b>（完整 safetensors + Q8_0 GGUF）
- GGUF 由 llama.cpp 从合并后的模型转换；Ollama 已发布，Hugging Face 上传由 `huggingface/upload.py` 完成。
- 详细步骤见 [OLLAMA.md](OLLAMA.md) 和 [HUGGINGFACE.md](HUGGINGFACE.md)。

## XRing AI 2.0（Beta） / Coder 1.0 实验线

XRing AI 2.0 已发布为 **Beta**：`xring-ai2.0:0.5b`（默认）与 `xring-ai2.0:0.8b` 已上架 Ollama registry，并接入 `https://xai.caldson.us.ci/v1/` 与 Vitual XRing 的 AI 聊天（模型名 `XRing AI 2.0 [Beta]`，模型 ID `xring-ai2.0:0.8b`）。`xring-ai2.0:1b` 需要 Qwen3.5-2B，目前没有权重、未训练、未发布，请勿当作可用模型。

数据、训练脚本、配置与视觉原型在 [`model/xring2/`](model/xring2/README.md)，完整说明见 [`docs/xring2-plan.md`](docs/xring2-plan.md)。发布细节与验证见 [`OLLAMA.md`](OLLAMA.md)。

- 分级数据：`basic` / `medium` / `most` / `coder`，共 27,692 条，覆盖中文 / English / 日本語，来源包括 Python 官方教程、MDN、CodeAlpaca、Amenokaku、alpaca-zh。
- 基座映射：Qwen3.5 官方没有 0.5B / 1B 小模型，因此 `xring-ai2.0:0.5b` / `:0.8b` 用 Qwen3.5-0.8B（basic / medium 数据），`:1b` / `xring-ai-coder1.0` 用 Qwen3.5-2B（most / coder 数据）；产品名不是真实参数量，已在配置与文档中注明。
- 发布状态：`0.5b`（basic 数据）与 `0.8b`（medium 数据）各做了一轮 CPU LoRA 16 步 PoC，均未收敛、质量有限，所以标注 Beta；Ollama registry 为 `minecraftcaldson/xring-ai2.0:0.5b` / `:0.8b`（非思考打包，Capabilities 只有 completion）。`1b` / `coder` 目前以配置和数据为主（需 Qwen3.5-2B），未发布。
- 视觉：Qwen3.5-0.8B 本身是多模态模型；用 `mmproj` GGUF + 文本 GGUF 已能通过 `llama-mtmd-cli` 读图（`models/xring2/mmproj-qwen3.5-0.8b.gguf`），但尚未接入 XAI Desktop/云端图片透传。

## 本地运行

```powershell
.venv\Scripts\python.exe server\app.py
```

- Desktop UI：<http://127.0.0.1:4350>
- OpenAI Chat Completions：`POST http://127.0.0.1:4350/v1/chat/completions`
- Anthropic Messages：`POST http://127.0.0.1:4350/v1/messages`
- 模型列表：`GET http://127.0.0.1:4350/v1/models`
- API 文档：`http://127.0.0.1:4350/api-docs/`

也可以双击 `start-xai.bat` 启动。

## XAI Desktop

```powershell
cd desktop
npm install
npm start
```

也可以直接双击 `desktop/start.bat`：有 Electron 时启动桌面客户端；没有安装 Electron 时自动启动本地 XAI 服务并用浏览器打开同一个界面。

一键安装（Windows，PowerShell）：

```powershell
irm https://xai.caldson.us.ci/install.ps1 | iex
```

安装脚本会准备 Ollama 与 Python、下载 XAI Desktop、拉取 `xring-ai1.0:0.8b` 并创建桌面/开始菜单快捷方式；安装后的 Desktop 默认使用 Ollama 提供本地模型。Desktop 的**云端**提供方已切换为 XRing AI 2.0（默认 `xring-ai2.0:0.5b`，使用 VTX 登录 Token 时聊天限免）；本地 / Ollama 仍使用 `xring-ai1.0:0.8b`。

Desktop 是浅色客户端，外观与常规聊天客户端一致；**不提供 Tools 开关，工具默认全部启用**。支持：

- 引用本地文件（工作区内）
- 添加 / 切换工作区文件夹
- 会话折叠在所属工作区下：每个工作区可展开/收起，并显示该工作区的对话
- 新对话与多会话（按工作区归档）
- 五种权限档位：
  - 只读（`read-only`）：只读、搜索、获取网页；不能写文件，不能运行命令
  - 安全读写（`sandbox-workspace-access`）：仅工作区读写；运行命令需确认
  - 读写（`workspace-access`，默认）：仅工作区读写；可运行命令
  - 安全完全（`sandbox-full-access`）：任意路径读写；运行命令需确认
  - 完全（`full-access`）：任意路径读写；可运行命令
- 左下角云端登录：登录 VTX 后可直接使用 `https://xai.caldson.us.ci/v1/`；未登录时可在 Vitual XRing 创建 API Key，粘贴到 Desktop 或控制台使用
- **流式输出**：回答按 token 实时显示，顶部有生成进度条/计时，生成期间仍可自由滚动长对话（默认跟随底部，向上滚动后不再强制跳回；右下角可“回到底部”）
- **思考过程**：设置里可开关“显示思考过程”（默认开）；支持思考的提供方会实时显示，本地 0.8B 会先生成一段简短思考再回答
- **导出聊天记录**：顶栏“导出”支持导出当前对话或全部对话，格式为 Markdown（可读、可粘贴）或 JSON（保留思考、工具、审批等原始字段）；可下载文件或复制到剪贴板，用于反馈问题或备份聊天。导出不包含登录状态和 API Key。
- 工具调用兼容 `{"tool":...}`、`[name, args]`、`[tool="..."]args:{...}` 等 0.8B 常见变体；无法执行的工具请求会显示清晰提示，不会再把原始 JSON 当正文展示
- **云端工具桥**：云端模型也会调用本机文件/命令工具（列目录、读/写文件、运行命令、Git、联网）；Worker 返回工具调用，由本机 XAI 服务按当前权限档位执行并发送结果。安全模式下的运行命令/ Git 操作仍需确认。云端 0.5B 适合轻量任务，生成较大文件时可能因输出长度截断，建议用 `append` 分批写入或改用本地/Ollama。
- 消费预算：显示 VTX 余额、今日消费、每日预算，支持设置每日/每周/每月预算
- 工具调用可视化：AI 调用工具时在回答上方显示工具行，可展开「▽详情」：
  - `写入 <路径> +N -M`（二进制显示「二进制」）
  - `读取 <路径> <起-止>`（起止行可选；只给起始行读到末尾，只给结束行从第一行读起）
  - `执行命令 <描述>（PowerShell）`
  - `Git Commit` / `Git Push` / `Git Fetch` / `Git Pull`，详情列出本次操作的 commit 编号、名称、描述
  - `搜索` / `获取网页` / `列出目录`

工具参数：

| 工具 | 参数 |
| --- | --- |
| `file-write` | `description`（描述）、`path`（文件路径）、`content`、`mode`（`write`/`append`） |
| `file-read` | `path`、`start_line`（选填）、`end_line`（选填） |
| `run-command` | `description`（描述）、`command`（命令，PowerShell 执行） |
| `git-commit` | `description`、`message`（可选 `files`、`add_all`） |
| `git-push` / `git-fetch` / `git-pull` | `description`（可选 `remote`、`branch`） |
| `web-search` / `web-fetch` / `list-dir` | `query` / `url` / `path` |

安全模式下 `run-command` 与 `git-commit` / `git-push` / `git-fetch` / `git-pull` 都需要用户确认；只读模式不可用。

本地 / Ollama / 外部模型免费；云端 AI 聊天限免，云端开发 API 仍按字符计费（`xai.caldson.us.ci/v1/`）。

## 云端 API、控制台与计费

- Base URL：`https://xai.caldson.us.ci/v1/`
- 控制台：`https://xai.caldson.us.ci/index.html`（Vitual XRing 的 `xai.html` 会直接跳转到此页面）
- 认证：`Authorization: Bearer <VTX_TOKEN 或 API Key>`，或 `x-api-key`。新 API Key 格式为 `xai-` + 32 字符（如 `xai-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`），旧 `xai_...` Key 仍兼容；API Key 可在控制台创建/删除。
- OpenAI Chat Completions、Anthropic Messages 均可用，支持内置 `web-search`、`web-fetch` 工具。
- 云端模型：可用 `xring-ai2.0:0.5b`（默认）、`xring-ai2.0:0.8b`、legacy `xring-ai1.0:0.8b`；`xring-ai2.0:1b` 尚未发布。2.0 使用本机 llama.cpp server（0.5b / 0.8b 两个实例）+ 隧道；legacy 1.0 也由本机 llama.cpp 提供，并在上游不可达时回退到 Cloudflare Workers AI（Mistral-7B + 公开中文 LoRA）。请以 `GET /v1/models` 和 `GET /health` 为准；2.0 上游不可用会返回 502，不会用回退模型冒充。详见 [cloud-model/README.md](cloud-model/README.md) 与 [CLOUDFLARE.md](CLOUDFLARE.md)。
- 一键启动/停止本机真实模型桥接：`cloud-model/start.ps1` / `cloud-model/stop.ps1`（1.0 桥接）；2.0 使用本机 llama.cpp 0.5b/0.8b 实例，需保持本机与隧道在线，具体见 [cloud-model/README.md](cloud-model/README.md)。**想迁到免费云服务器（Oracle Always Free A1 2核/12GB）**：完整注册 + 部署步骤见 [docs/oracle-a1-deploy.md](docs/oracle-a1-deploy.md)（配套路由器 [`cloud-model/router.py`](cloud-model/router.py)）。稳定公网入口只需给 `xring.caldson.us.ci` 加一条 DNS CNAME。真正 7×24 不依赖本机需要 HF PRO（Space 文件已就绪）或 VPS。
- 控制台支持按 24 小时 / 1 周 / 1 月（默认）/ 1 年 / 自定义查看 **API 消费趋势图**（仅统计付费 API 调用；AI 聊天限免不计入）、Token 消耗、所选范围总消费、今日已消费、所有总消费、当前 VTX 余额；创建/删除 API Key；查看 API 文档；设置每日/每周/每月预算。
- 云端模型会自动读取当前余额、今日/30 天/累计消费与预算，因此可以回答“我余额多少、预算用了多少”等问题。
- 计费：**AI 聊天限免**（Vitual XRing AI 聊天页 / XAI Desktop 云端聊天，VTX 登录 Token）至 **2027-01-10 23:59:59（Asia/Shanghai）**；**常规开发 API 仍付费**：API Key 调用或不带聊天渠道标记的 `/v1` 调用按输入 0.05 VTX/字符、输出 0.05 VTX/字符计费，不区分峰谷。API Key 调用始终付费。
- 扣款标题：AI 聊天限免期间 2.0 为 `XRing AI 2.0 限时免费`、legacy 1.0 为 `XRing AI 1.0 限时免费`；常规开发 API 和限免结束后分别为 `XRing AI 2.0` / `XRing AI 1.0`。响应中的 `xai_billing` 包含 `free`、`free_until`、`charge_cents`、`charge` 等字段。
- 云网站（<https://xai.caldson.us.ci/index.html>）提供 API 消费趋势图（24 小时 / 1 周 / 1 月 / 1 年 / 自定义，仅付费 API）、Token 消耗、今日与累计消费、创建/删除 API Key、查看文档、VTX 余额与每日/每周/每月预算。

## 仓库结构

```
model/      下载与训练脚本、训练日志
server/     本地 OpenAI/Anthropic API、工具、计费、模型引擎
desktop/    XAI Desktop（Electron + 本地 UI）
worker/     Cloudflare Worker：云端 API、计费、用量、预算、API Key
cloud-model/ 本机 llama.cpp + 隧道桥接真实模型到云端（启动/停止脚本）
huggingface/ 模型卡、上传脚本、HF Space 文件（需 PRO）
docs/       云模型调研、截图
DSH.md      在 DeepSeek Harness 中添加 XRing AI 模型栏的配置
API-docs.*  API 文档
```

## 说明

- XAI 只支持文本输入，不支持图像输入。
- 本仓库不包含受限制的模型权重与数据集；请遵守上游模型与数据集的许可证（alpaca-zh 数据卡标注 CC-BY-NC 4.0）。
