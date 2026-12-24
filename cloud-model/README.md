# 云端真实模型：XRing AI 2.0（Beta）

目标：让 `https://xai.caldson.us.ci/v1/` 真正运行本地训练并合并的 XRing AI 模型（Qwen3.5-0.8B + LoRA，Q8_0 GGUF），而不是 Workers AI 上的 Mistral 代理。

## 当前状态（XRing AI 2.0，2026-12-24）

- 云端默认模型为 `xring-ai2.0:0.5b`；正式提供 `xring-ai2.0:0.8b`。`xring-ai2.0:1b` 没有权重，尚未发布。
- 2.0 上游是**本机两个 llama.cpp server 实例**（`--jinja --reasoning off --reasoning-budget 0`，保留工具调用、关闭思考）：
  - `127.0.0.1:8081` → `xring-ai2.0:0.8b`（`models/xring2/xring-ai2.0-0.8b-q8_0.gguf`）
  - `127.0.0.1:8082` → `xring-ai2.0:0.5b`（`models/xring2/xring-ai2.0-0.5b-q8_0.gguf`）
- `127.0.0.1:8080` 是带 Bearer 校验的模型路由器（`cloud-model/router.py` 的本地等价物），按 `model` 路由到 8081/8082。
- 公网入口是**固定 Cloudflare Named Tunnel** `https://xring.caldson.us.ci`（Cloudflare 侧 Public Hostname 指向 `http://127.0.0.1:8080`）→ Worker secret `UPSTREAM_BASE_URL=https://xring.caldson.us.ci/v1`。不需要再开 Cloudflare One；DNS 记录已存在（`xring` CNAME → `9dec0d33-f169-4182-8dc3-b3d373b53803.cfargotunnel.com`）。
- 1.0 不在本机 8080 上运行；legacy `xring-ai1.0:0.8b` 在上游 404 后会回退到 Workers AI（`xai_backend=workers-ai`）。如果以后要把 1.0 放回本机，需另开端口并在路由器里加路由。
- `xring-ai2.0` 请求在上游失败时返回 502，**不会**回退成 Workers AI；响应 `xai_backend` 显示 `upstream` / `workers-ai`。
- Ollama registry 已发布非思考打包：`minecraftcaldson/xring-ai2.0:0.5b` / `:0.8b`（见 [OLLAMA.md](../OLLAMA.md)）；Ollama tags 不用于云端上游，因为去掉内嵌模板后不支持 OpenAI `tools`。
- 本机/隧道必须在线；长期 7×24 仍需要 VPS 或付费托管。

### 本机 2.0 启动（手工步骤，当前线上拓扑）

```powershell
# 0) 读取共享 key（Worker secret UPSTREAM_API_KEY 必须相同）
$key = (Get-Content .tools\llama-api-key.txt -Raw).Trim()

# 1) 两个 llama-server（8081=0.8b, 8082=0.5b；均加 --jinja --reasoning off --reasoning-budget 0 --api-key $key）
# 2) 路由器监听 8080（用 cloud-model/router.py，或当前 .tools/ollama-auth-proxy.py 的 8080 变体）：
$env:XAI_UPSTREAM_KEY = $key
$env:XAI_ROUTER_PORT = '8080'
Start-Process .venv\Scripts\python.exe cloud-model\router.py

# 3) 固定 Cloudflare Tunnel 进程（xring-local 已由 Cloudflare 配置指向 127.0.0.1:8080）：
#    cloudflared.exe tunnel ... run  （token 在 .tools/tunnel-token.txt）
# 4) Worker 上游指向固定域名：
cmd /c "echo https://xring.caldson.us.ci/v1| wrangler secret put UPSTREAM_BASE_URL"
# 5) 验证
curl.exe https://xai.caldson.us.ci/v1/models
curl.exe https://xai.caldson.us.ci/health
curl.exe https://xring.caldson.us.ci/health
```

> 临时 tunnelmole 仍可作为测试备选，但线上已经不需要；切换后不要同时让两个上游混用。`cloud-model/start.ps1` 仍是 1.0 单实例桥接脚本。

## 1.0 单实例方案（legacy）

## 一键启动（本机开机时）

前置：`worker/` 已 `npm install` 且 `wrangler` 已登录；`.tools/llama/llama-server.exe` 与
`models/xring-ai-0.8b-q8_0.gguf` 存在（首次准备见 `docs/cloud-model-plan.md` 第 3 节）。

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1
```

脚本会：

1. 复用/生成 `.tools/llama-api-key.txt`（64 位 hex，不入库）；
2. 启动 `llama-server`（`--jinja --reasoning off --reasoning-budget 0`，thinking 关闭，4096 上下文）；
3. 若 `xring.caldson.us.ci` 的 DNS CNAME 已存在则启动 Cloudflare Named Tunnel，
   否则启动 tunnelmole 临时隧道；
4. 把当前上游 URL 与 API Key 写入 Worker secrets（`UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY`）；
5. `wrangler deploy` 并检查 `/health` 的 `backend` 为 `upstream`。

停止：

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\stop.ps1
```

停止后 Worker 会在下一次请求自动回退到 Workers AI；重新启动脚本即可切回真实模型。

## 稳定公网入口（推荐，只差一条 DNS 记录）

已创建 Cloudflare Named Tunnel：

| 项 | 值 |
| --- | --- |
| 名称 | `xring-local` |
| Tunnel ID | `9dec0d33-f169-4182-8dc3-b3d373b53803` |
| ingress | `xring.caldson.us.ci` → `http://127.0.0.1:8080` |

需要在 Cloudflare 面板 → `caldson.us.ci` → DNS 添加（代理开启）：

```text
类型: CNAME
名称: xring
目标: 9dec0d33-f169-4182-8dc3-b3d373b53803.cfargotunnel.com
```

（完整主机名 `xring.caldson.us.ci`，橙色云 proxied。）

添加后：

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1 -Tunnel named
```

脚本会把 `UPSTREAM_BASE_URL` 设为 `https://xring.caldson.us.ci/v1`。本机 DNS 拒绝
`argotunnel.com` SRV 查询，脚本已使用静态 edge IP 绕过（见 `docs/cloud-model-plan.md` 3.4）。
Named Tunnel 仍依赖本机常开。

## 真正的云端托管（不依赖本机）

当前账号的可行选项：

| 方案 | 状态 |
| --- | --- |
| Hugging Face Docker Space（免费 CPU） | 创建返回 **402**：需要 HF **PRO**；文件与脚本已就绪（`huggingface/space/`），开 PRO 后 `deploy.py` 一条命令上线 |
| Cloudflare Containers | 需要 Workers Paid；当前 free 计划不可用 |
| Cloudflare Workers AI 跑任意完整权重 | 不支持；无 Qwen3.5-0.8B，LoRA 仅支持白名单基座 |
| VPS（如 2 vCPU / 2 GB）跑 llama.cpp + Worker 反代 | 最稳的付费自托管方案，尚未配置 |

详细调研与命令见 `docs/cloud-model-plan.md`。

## 安全

- `UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY` 是 Worker secrets，不写进 `wrangler.toml` 或 Git。
- `.tools/`、`.hf_home/` 已被忽略；不要提交 `llama-api-key.txt`、`tunnel-token.txt`、日志或下载的二进制。
- 隧道服务（tunnelmole / serveo）是第三方，会终止 TLS；只作为临时验证入口。稳定后请使用
  Cloudflare Named Tunnel，或 HF Space/VPS。
