# XAI

**xring-ai:0.8b** — XRing 的 AI 助手，包含真实下载并微调的 0.8B 模型、本地 API / Desktop、云端 API 与计费。

- Cloud Base URL：<https://xai.caldson.us.ci/v1/>
- API 文档：<https://xai.caldson.us.ci/api-docs/>
- XAI Desktop：<http://127.0.0.1:4350>（备用端口 4372 / 5050 / 8080）

## 它是什么（不是伪 AI）

- 基础模型：`Qwen/Qwen3.5-0.8B`（8.58 亿参数，真实权重，约 1.75 GB）。
- 训练数据：`shibing624/alpaca-zh` 的 `alpaca_gpt4_data_zh.json`，48,818 条中文指令数据。
- 微调：`model/train.py` 在 CPU 上对语言模型 Linear 层做 LoRA（rank 8、alpha 16）微调，使用 AdamW + 余弦学习率调度 + gradient checkpointing，随后合并 LoRA 导出 `models/xring-ai-0.8b`。
- 训练过程写入 `training_log.jsonl`，导出元数据写入 `models/xring-ai-0.8b/xai_training_metadata.json`。
- 云端 API 的模型服务与本地模型分开：本地/外接模型免费，云端调用 `xai.caldson.us.ci/v1/` 使用 VTX 计费。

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

Desktop 是浅色客户端，默认启用全部工具；支持引用文件、工作区文件夹、多会话和权限档位（只读 / 安全读写 / 读写 / 安全完全 / 完全）。本地模型与外部模型免费；云端 `xai.caldson.us.ci/v1/` 需要 VTX 登录或 API Key。

## 云端 API 与计费

- Base URL：`https://xai.caldson.us.ci/v1/`
- 认证：`Authorization: Bearer <VTX_TOKEN 或 xai_... API Key>`，或 `x-api-key`。
- OpenAI Chat Completions、Anthropic Messages 均可用，支持内置 `web-search`、`web-fetch` 工具。
- 计费时段按 Asia/Shanghai：
  - 峰：周一~周五 09:00–12:59、16:00–17:59，价格 ×2
  - 谷：其余时间（含周末全天），价格 ×1
- 计费项：输入 0.01 VTX/100 字符；输出 0.01 VTX/100 字符；Token 0.01 VTX/10000 tok；算力 0.05 VTX/10000 tok；缓存命中 0.01 VTX/10000 cached tok。
- 扣款标题：`XAI信息峰` / `XAI信息谷`；描述：`输入{x} VTX 输出 {y} VTX`。
- 云网站（<https://xai.caldson.us.ci/index.html>）提供消费记录（24 小时 / 1 周 / 1 月 / 1 年 / 自定义）、Token 消耗、今日与累计消费、创建 API Key、查看文档、VTX 余额与每日/每周/每月预算。

## 仓库结构

```
model/      下载与训练脚本、训练日志
server/     本地 OpenAI/Anthropic API、工具、计费、模型引擎
desktop/    XAI Desktop（Electron + 本地 UI）
worker/     Cloudflare Worker：云端 API、计费、用量、预算、API Key
API-docs.*  API 文档
```

## 说明

- XAI 只支持文本输入，不支持图像输入。
- 本仓库不包含受限制的模型权重与数据集；请遵守上游模型与数据集的许可证（alpaca-zh 数据卡标注 CC-BY-NC 4.0）。
