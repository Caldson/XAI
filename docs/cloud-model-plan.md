# 云端运行真实 xring-ai1.0:0.8b：调研、尝试与落地方案

> 调研时间：2026-12-23（Asia/Shanghai）。目标：让 `https://xai.caldson.us.ci/v1/` 真正跑
> `xring-ai1.0:0.8b`（Qwen3.5-0.8B + LoRA 合并后的 Q8_0 GGUF，约 812 MB），而不是现在
> Workers AI 上的 Mistral-7B + `xring-ai-zh` 公开中文 LoRA。
>
> 本次没有改 `worker/index.js`、`worker/wrangler.toml`、`server/**`、`desktop/**`；只新增
> `huggingface/space/**`、`docs/cloud-model-plan.md` 和本地 `.tools/**`（已 gitignore，不入库）。

## 0. 结论速览

| 方案 | 现状 | 结论 |
| --- | --- | --- |
| **A. Hugging Face Docker Space + llama.cpp** | 文件与部署脚本已就绪；创建时 HF 返回 **402**：免费 `cpu-basic` 上托管 Docker/Gradio Space 需要 **PRO**；账号 `Caldson` 非 PRO | **当前账号不可行**；开 PRO 后按第 2 节一条命令即可上线，之后云端不再依赖本机 |
| **B. Cloudflare Tunnel + 本机 llama.cpp** | Named tunnel 已创建并**成功注册 2 条连接**（绕过本机 DNS 后）；ingress 已配；**缺一条 DNS CNAME**（wrangler OAuth token 无 `dns:write`）；quick tunnel 被 429；另用 serveo SSH 隧道拿到**当前可用**的临时公网地址 | **可立即用（临时地址）**；稳定地址只差用户/管理员加一条 CNAME。**依赖本机开机 + 进程常驻** |
| **C. Cloudflare Containers** | `wrangler containers list` 报错：`Deploying containers requires the Workers Paid plan` | **当前账号不可行**；升级 Workers Paid 后才可评估 |
| **D. Workers AI 跑 Qwen 系（降级）** | 可 LoRA 的模型只有 `@cf/mistral/mistral-7b-instruct-v0.2-lora` 和 `@cf/qwen/qwen2.5-coder-32b-instruct`；无 Qwen3.5-0.8B；`qwen2.5-coder-32b` 实测可用（约 1.5 s） | **能跑 Qwen 家族但不是我们的 0.8B 微调**；32B coder 的 LoRA 需 GPU 训练，本地不可行 |
| **E. 维持现状** | Workers AI `@cf/mistral/mistral-7b-instruct-v0.2-lora` + `xring-ai-zh` | 最稳，但不是本地训练的真实模型 |

**给 Lead 的最短路径建议**：

1. 想立刻验证真实模型：把 Worker 的 `UPSTREAM_BASE_URL` 指向当前 serveo 地址（见 `.tools/current-endpoints.txt`），
   `UPSTREAM_MODEL=xring-ai1.0:0.8b`，`UPSTREAM_API_KEY` 用 `.tools/llama-api-key.txt` 的值，然后 deploy + 用 VTX Token 实测。
   该地址是本机 SSH 隧道，**本机休眠/断网/SSH 退出即失效，重连后 URL 会变**。
2. 想要稳定地址：让用户在 Cloudflare 面板加一条 CNAME（第 3.4 节），随后把 `UPSTREAM_BASE_URL` 换成
   `https://xring.caldson.us.ci/v1`。本机仍需常开（可用任务计划器常驻）。
3. 想要真正"云端托管、不依赖本机"：HF 开 PRO（或换有 PRO 的账号/组织）后跑 `huggingface/space/deploy.py`；
   或升级 Workers Paid 再评估 Containers；或上 VPS。
4. 如果暂时都不做：把 `WORKERS_AI_MODEL` 换成 `@cf/qwen/qwen2.5-coder-32b-instruct`（去掉 `WORKERS_AI_LORA`），
   至少云上是 Qwen 家族（但不是 xring-ai1.0:0.8b，身份靠 system prompt）。

> 截至 2026-12-23 08:12，Lead 已把 `worker/wrangler.toml` 的 `UPSTREAM_BASE_URL` 指向当前 serveo 地址并部署，
> 线上 `GET https://xai.caldson.us.ci/health` 已返回 `"backend":"upstream"`（并带 Workers AI 失败回退）。
> serveo 重连后 URL 会变，届时需同步更新 `wrangler.toml` 或改用第 3 节的稳定隧道地址。

---

## 1. 关键事实（已核实）

- 模型：`models/xring-ai-0.8b-q8_0.gguf`，811,841,216 字节，Q8_0，`general.architecture=qwen35`，
  `n_ctx_train=262144`，`n_embd=1024`，`n_params=752,393,024`（`/v1/models` 返回）。
- HF 模型仓库 `Caldson/xring-ai-0.8b` 公开，含 12 个文件（`xring-ai-0.8b-q8_0.gguf`、safetensors、tokenizer、
  `chat_template.jinja`、`Modelfile`、训练日志等）。构建 Space 时无需上传权重，也无需 token。
- GGUF 内嵌 Qwen3.5 chat template：`enable_thinking` 未传/为 false 时预填
  `<think>\n\n</think>\n\n`（与 Ollama `Modelfile` 的做法一致）。因此 llama.cpp 用 `--jinja` +
  `--reasoning off --reasoning-budget 0` 时，正文直接输出、**不会出现 `<think>` 或 `reasoning_content`**（已实测）。
- 本机 `huggingface.co` 直连 TCP 443 超时（约 10–12 s），`hf-mirror.com` 只读/认证可用但写操作不可用
  （`create_repo` 返回 402/非 JSON）。直连 DNS 解析到 `128.121.146.228`。
- HF 账号 `Caldson`（OAuth token 有效期至 2027-01-19）：`isPro=false`、`canPay=false`、`orgs=[]`。
- Cloudflare 账号：`327322f99153f07096ea0a3818254376`（free 计划，非 Workers Paid）；zone `caldson.us.ci`
  id `baaff3dc172a466537694af392c6f01c`；workers.dev 子域 `minecraftcaldson`（本机网络下 `*.workers.dev`
  超时不可达）。
- 现有 Worker 的 `upstreamChat()` 逻辑：`UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY`、`UPSTREAM_MODEL`
  **三者都非空**才会走上游；否则走 Workers AI binding。上游请求体固定带
  `model/messages/max_tokens/temperature/tools/tool_choice/stream:false`，期望标准 OpenAI
  `choices[0].message`。上游失败会抛错并返回 502，**不会自动回退** Workers AI。
- 当前线上 `https://xai.caldson.us.ci/health` 仍返回 `{"name":"XAI","version":"0.8.0","model":"xring-ai1.0:0.8b","ok":true}`。

---

## 2. 方案 A：Hugging Face Docker Space（文件已就绪，被 PRO 拦截）

### 2.1 交付文件（`huggingface/space/`）

| 文件 | 作用 |
| --- | --- |
| `README.md` | Space 元数据：`sdk: docker`、`app_port: 8080`、`license: apache-2.0`、标题/emoji；附接口与限制说明 |
| `Dockerfile` | 基于 `ghcr.io/ggml-org/llama.cpp:server`（Ubuntu 26.04，自带 `curl`，入口 `/app/llama-server`）；构建时从 `https://huggingface.co/Caldson/xring-ai-0.8b/resolve/main/xring-ai-0.8b-q8_0.gguf` 下载 GGUF 到 `/models/`（约 812 MB，打进镜像，冷启动不用再下）；`ENTRYPOINT ["/app/start.sh"]`，`EXPOSE 8080` |
| `start.sh` | 启动 `/app/llama-server`：`--alias xring-ai1.0:0.8b --host 0.0.0.0 --port 8080 --ctx-size 4096 --threads $(nproc) --parallel 1 --jinja --reasoning off --reasoning-budget 0`；支持 `XAI_API_KEY`（可选 `--api-key`）、`XAI_CTX_SIZE`、`XAI_THREADS`、`XAI_PARALLEL`、`XAI_MODEL_PATH/URL/ALIAS`、`PORT`；模型缺失时启动时兜底下载 |
| `deploy.py` | 用 `huggingface_hub` 创建/更新 Space 并上传 `README.md`、`Dockerfile`、`start.sh`（不上传 `deploy.py`）；`--wait` 轮询到 RUNNING，`--status` 查看阶段，`--endpoint` 指定 HF 入口，默认 `HF_HOME=<repo>\.hf_home`，直连不可达时自动探测并回退 `hf-mirror.com` |

镜像里的 `--reasoning off` / `--reasoning-budget 0` 在本机 llama.cpp b13638 上已验证；若未来 `server`
镜像落后于该 flag，可退回 `--chat-template-kwargs '{"enable_thinking":false}'`（模板本身默认就是关闭 thinking）。

### 2.2 为什么现在建不了

通过临时 hf-proxy 用真实 token 调 `POST /api/repos/create`（`type=space, sdk=docker`）得到：

```
402 Payment Required
Static Spaces are free for everyone, but hosting Gradio and Docker Spaces on free cpu-basic requires a PRO subscription.
```

`huggingface_hub.create_repo(..., repo_type="space", space_sdk="docker")` 同样 402。用 static Space
做了写入链路探针（`Caldson/xring-ai-static-probe`：创建 → 上传 README → 列文件 → 删除）全部成功，
证明 **token 权限与 hf-proxy 写入链路都正常，唯一阻塞是账号没有 PRO**。

### 2.3 开通 PRO 后的上线步骤

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI
$env:HF_HOME = "$PWD\.hf_home"
# 直连 huggingface.co 时（无需 --endpoint）；本机不通时走 hf-proxy：
.venv\Scripts\python.exe huggingface\space\deploy.py --endpoint https://xai.caldson.us.ci/hf-proxy --wait
```

预期：

- Space 页面：`https://huggingface.co/spaces/Caldson/xring-ai-chat`
- 直连：`https://caldson-xring-ai-chat.hf.space/v1`（如实际子域不同，以 Space 页面为准）
- 首次构建需下载 812 MB + 构建 llama.cpp 基础镜像，通常几分钟；构建完成前 `stage=BUILDING`。
- 验证：

```powershell
curl https://caldson-xring-ai-chat.hf.space/v1/chat/completions `
  -H "Content-Type: application/json" `
  -d '{"model":"xring-ai1.0:0.8b","messages":[{"role":"user","content":"你是什么模型？"}],"max_tokens":128}'
```

### 2.4 Worker 接入（Space 版）

```toml
[vars]
UPSTREAM_BASE_URL = "https://caldson-xring-ai-chat.hf.space/v1"
UPSTREAM_MODEL = "xring-ai1.0:0.8b"
# 如果 Space 设了 XAI_API_KEY：用 `wrangler secret put UPSTREAM_API_KEY` 配同一个值；
# 如果 Space 公开无 key：UPSTREAM_API_KEY 仍必须非空，填任意占位值（如 "public"）。
```

### 2.5 限制与注意事项

- **免费 CPU Basic**：2 vCPU / 16 GB RAM，Q8_0 0.8B 权重约 0.8 GB、4096 上下文可放下；生成速度预计个位数到
  十几 token/s（本机 4 线程实测约 32.8 token/s，Space 2 vCPU 会更慢），不适合高并发。
- **休眠**：免费 Space 48 小时无访问会休眠；下一次请求需冷启动（容器重启通常几十秒）。模型已打进镜像，
  冷启动不重新下载；Worker 侧若 fetch 超时，客户端会看到 502，下一轮请求通常已恢复。如需常驻可加定时访问
  （例如 GitHub Actions cron 或外部 uptime 探针），本次未配置。
- **公开性**：Space 默认公开，任何知道 URL 的人都能调用；需要限制就设 Space secret `XAI_API_KEY`，
  并在 Worker 用 `wrangler secret put UPSTREAM_API_KEY` 配同一个值（`start.sh` 会传 `--api-key`）。
- **构建期网络**：GGUF 由 HF 构建机从 `huggingface.co` 下载（HF 内网可达）；本机不需要上传权重。
- **配额/政策**：Docker Space 免费 `cpu-basic` 需要 PRO 是 2026-12 的现行政策，后续可能变化；
  也可用有 PRO 的组织/账号创建。
- 本次**未实际创建 Space、未测到 Space URL**（402 拦截），上面 URL 是 `deploy.py` 的预期值。

---

## 3. 方案 B：Cloudflare Tunnel + 本机 llama.cpp（已打通，缺 DNS CNAME）

### 3.1 为什么用 llama.cpp 而不是直接隧道到 Ollama:11434

Ollama 0.40.21 的 OpenAI 兼容端点 `/v1/chat/completions` **默认仍会 thinking**：实测请求
`{"model":"xring-ai1.0:0.8b","messages":[{"role":"user","content":"你是什么模型？"}],"max_tokens":128}`
返回 `message.content=""`、`message.reasoning="Thinking Process: ..."`、`finish_reason="length"`
（128 token 全花在思考上）。Worker 只取 `message.content`，结果就是空回复。

- 加 `"reasoning_effort": "none"` 后 Ollama 会关闭 thinking（content 86 字、reasoning 空、stop）——但
  **Worker 的 `upstreamChat()` 不会发这个字段**（改 Worker 代码不在本次范围）。
- 原生 `/api/chat` 的 `"think": false` 正常，但 Worker 调的是 OpenAI 路径。
- `"think": false` / `"chat_template_kwargs": {"enable_thinking": false}` 对 Ollama 的 `/v1` 无效。

因此本机改跑 **llama.cpp server**（与 Space 里完全一致的二进制/参数），thinking 默认关闭，
OpenAI 路径、tools、tool 往返都实测通过。

### 3.2 本机 llama-server

- 二进制：`.tools/llama/llama-server.exe`（GitHub `ggml-org/llama.cpp` nightly `b13638`，
  `version: 1.2.0-dev (build 13638, commit cbe12fcef)`，win-cpu-x64，约 26 MB；未入库）。
- 启动（`--api-key` 从 `.tools/llama-api-key.txt` 读取，64 位 hex，**不入库/不写进文档**）：

```powershell
$key = (Get-Content .tools\llama-api-key.txt -Raw).Trim()
.tools\llama\llama-server.exe -m models\xring-ai-0.8b-q8_0.gguf `
  --alias xring-ai1.0:0.8b --host 127.0.0.1 --port 8080 `
  --ctx-size 4096 --threads 4 --threads-batch 4 --parallel 1 `
  --jinja --reasoning off --reasoning-budget 0 --api-key $key
```

- 实测：`/health` 约 1.5–2 s 就绪；`/v1/models` 返回 `xring-ai1.0:0.8b`；`/v1/chat/completions`
  带 worker 的 system prompt 返回 `我是 XRing，由 XRing 开发的 AI 助手，不是 Qwen、通义千问、阿里云或其他模型。`
  （`content` 49 字、`reasoning` 空）；生成速度约 32.8 token/s；不带 `Authorization` 返回 401。
- 无 API key 时 `--api-key` 可省略；但公网隧道建议保留，Worker 用 `UPSTREAM_API_KEY` 配同一个值。

### 3.3 Cloudflare Named Tunnel

已通过 Cloudflare API（wrangler OAuth token，scope 含 `connectivity:admin`）创建：

| 项 | 值 |
| --- | --- |
| 名称 | `xring-local` |
| Tunnel ID | `9dec0d33-f169-4182-8dc3-b3d373b53803` |
| 配置方式 | `config_src=cloudflare`（remote config，version 1） |
| ingress | `xring.caldson.us.ci` → `http://127.0.0.1:8080`；兜底 `http_status:404` |
| Token | 已写入 `.tools/tunnel-token.txt`（240 字符；也可用 API `GET /accounts/<acct>/cfd_tunnel/<id>/token` 重新取，**不要提交**） |
| 公网地址 | `https://xring.caldson.us.ci`（**DNS 记录尚未创建**） |

**DNS 记录（唯一卡点）**：

```
类型: CNAME
名称: xring.caldson.us.ci
目标: 9dec0d33-f169-4182-8dc3-b3d373b53803.cfargotunnel.com
代理: 开启（橙色云）
```

wrangler 的 OAuth token **没有 `dns:write`**：`POST /zones/baaff3dc172a466537694af392c6f01c/dns_records`
返回 403（`GET` 也是 403）。`~/.cloudflared/cert.pem` 不存在，环境里也没有 `CLOUDFLARE_API_TOKEN`。
可选做法（任选其一）：

1. 用户在 Cloudflare 面板 `caldson.us.ci` → DNS → 添加上述 CNAME（约 30 秒）；
2. 用户在 `worker/` 里跑一次 `npx wrangler login` 不可行（wrangler scope 不含 DNS）；需要的是
   `cloudflared tunnel login`（交互式浏览器授权，会生成 `cert.pem`），然后
   `cloudflared tunnel route dns xring-local xring.caldson.us.ci`；
3. 提供一个带 `Zone → DNS → Edit` 权限的 API Token，用 API 创建记录；
4. 若有其它 Cloudflare 账号/Zone 可写 DNS，也可把 tunnel 挂到那个域名（Worker 的 `UPSTREAM_BASE_URL` 不要求
   一定在 `caldson.us.ci` 下）。

### 3.4 本机 DNS 问题与绕过（重要）

本机 WLAN DNS 为 `127.0.0.1`（实际是 ICS/SharedAccess 的 DNS 代理）和 `192.168.3.1`；它**拒绝**
`_origintunneld._tcp.argotunnel.com` 的 SRV 查询以及部分 A 查询，导致 cloudflared 默认的 edge discovery 失败：

```
ERR edge discovery: error looking up Cloudflare edge IPs: the DNS query failed
    error="lookup argotunnel.com: dnsquery: DNS operation refused."
```

已尝试并确认：

- `--dns-resolver-addrs 223.5.5.5:53`：**无效**（仍报同样错误）；
- `--edge region1.v2.argotunnel.com`（主机名）：**无效**（cloudflared 自己的解析器拿不到地址）；
- 用 `223.5.5.5` 查 SRV 正常：`_origintunneld._tcp.argotunnel.com` → `region1.argotunnel.com:7844`、
  `region2.argotunnel.com:7844`；`region1.v2.argotunnel.com` → `198.41.192.67`（等），
  `region2.v2.argotunnel.com` → `198.41.200.233`（等）；
- **有效命令**（`--edge` 是隐藏参数，必须放在 `run` 之前；用 IP:端口 直连，跳过 SRV/A 解析）：

```powershell
$env:TUNNEL_TOKEN = (Get-Content .tools\tunnel-token.txt -Raw).Trim()
.tools\cloudflared.exe tunnel `
  --edge 198.41.192.67:7844 --edge 198.41.200.233:7844 `
  --no-prechecks --protocol http2 run
```

实测注册成功（日志）：

```
Registered tunnel connection connIndex=0 ... location=sjc01 protocol=http2
Registered tunnel connection connIndex=1 ... location=lax13 protocol=http2
```

说明与维护：

- cloudflared 版本 `2026.12.2`（built 2026-12-17）；`--edge` 注释写"仅 Cloudflare 内部测试环境"，但实测可用于
  公网 edge。QUIC 未注册成功，`--protocol http2` 是必须的。
- edge IP 可能变化：重跑 `nslookup -type=SRV _origintunneld._tcp.argotunnel.com 223.5.5.5`，再
  `nslookup region1.v2.argotunnel.com 223.5.5.5` / `region2.v2.argotunnel.com 223.5.5.5` 取 A 记录替换。
- 更"正"的修法是修本机 DNS（例如让网卡 DNS 用 223.5.5.5/1.1.1.1，或停掉 ICS DNS 代理），但会改动系统网络配置，
  本次未做。日志里 `cfd-features.argotunnel.com` 解析失败是非致命告警，不影响隧道注册。
- `xring.caldson.us.ci` 当前 NXDOMAIN；`<tunnel-id>.cfargotunnel.com` 只解析到内部地址
  `fd10:aec2:5dae::`，**不能**拿它当公网入口。

### 3.5 当前可用的临时入口：serveo SSH 隧道

在 CNAME 未加之前，用第三方 serveo 拿到一个**现在就能用**的公网 HTTPS 地址（仅供测试）：

```powershell
ssh -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=.tools\known_hosts `
    -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes `
    -R 80:127.0.0.1:8080 serveo.net
```

- 当前 URL 记录在 `.tools/serveo-url.txt` / `.tools/current-endpoints.txt`（每次重连都会变，形如
  `https://<random>-<ip>.serveousercontent.com`）；**文档不写死，避免把本机公网 IP 写进仓库**。
- 注意必须转发到 `127.0.0.1:8080`：写 `localhost:8080` 时 SSH 可能先连 `::1`，实测得到 502。
- 实测：`/health` 200；带 `Authorization: Bearer <llama-api-key>` 的 chat 200；不带 key 401；
  identity 正确；tools 请求返回 `finish_reason=tool_calls` 且 `tool_calls=[web-search(...)]`；
  带 tool 结果回填的完整往返返回正文 `北京今天天气晴朗，气温大约在 18~27℃之间，微风。`（约 4.6 s）。
- 限制：第三方终止 TLS，聊天内容会经过 serveo；URL 含本机公网 IP；URL 随重连变化；免费层对浏览器 UA 可能
  显示警告页（curl/Worker fetch 正常）；不保证可用性。**只建议作为验证用临时入口**。
- quick tunnel（`cloudflared tunnel --url http://127.0.0.1:8080`）两次都返回
  `quick tunnel provisioning failed with status 429`，不可用。

### 3.6 本机常驻与启动脚本

`.tools/`（已 gitignore）下提供：

| 脚本 | 作用 |
| --- | --- |
| `start-llama.ps1` | 启动 llama-server（含 API key、健康检查） |
| `start-tunnel.ps1` | 用 `TUNNEL_TOKEN` + 静态 edge IP 启动 named tunnel，等 `Registered tunnel connection` |
| `start-serveo.ps1` | 启动 serveo SSH 隧道并打印/写入 URL |
| `stop-cloud.ps1` | 停 llama-server、cloudflared、仅 serveo 那条 ssh（不影响其它 ssh） |
| `current-endpoints.txt` | 当前各入口/变量值（本地，不入库） |

建议用 Windows 任务计划器在"用户登录时"依次运行 `start-llama.ps1` 和 `start-tunnel.ps1`（或 `start-serveo.ps1`）；
本次未创建计划任务。**本机必须开机、联网、进程存活**，否则 Worker 走上游会 502（不会自动回退 Workers AI）。

---

## 4. 方案 C：Cloudflare Containers（不可行）

- `npx wrangler containers list` 返回：
  `Unauthorized: You do not have access to Cloudflare Containers. Deploying containers requires the Workers Paid plan.`
- 账号为 free 计划，`/accounts/<acct>/subscriptions` 与 `/billing/profile` 均 403（无计费读权限），无法进一步核对配额。
- 结论：**当前不可行**。若升级 Workers Paid（$5/月起）后可再评估：容器可跑 llama.cpp + GGUF（镜像约 1 GB 内），
  但需确认 CPU/内存规格、冷启动与计费；且仍需把模型放进镜像或从 HF 拉取。本次未部署容器。

---

## 5. 方案 D：Workers AI 的 Qwen 系与 LoRA 清单

查询 `GET /accounts/<acct>/ai/models/search?search=qwen` / `search=lora`（2026-12-23）：

| 模型 | LoRA | 备注 |
| --- | --- | --- |
| `@cf/mistral/mistral-7b-instruct-v0.2-lora` | ✅ | 当前线上用；已实测可用（约 5.4 s，受 LoRA/负载影响） |
| `@cf/qwen/qwen2.5-coder-32b-instruct` | ✅ | **唯一带 LoRA 标记的 Qwen**；32B coder；实测 `POST /ai/run` 成功（约 1.5 s） |
| `@cf/qwen/qwen3.8-27b` | ❌ | 本次 `ai/run` 测试失败（未返回 HTTP 状态，可能超时/不可用） |
| `@cf/qwen/qwen3-embedding-0.6b` | ❌ | 向量模型 |

- 现有 finetune（`wrangler ai finetune list`）：`xring-ai-zh`（`4ef9b938-...`，当前 `WORKERS_AI_LORA`）、
  `xring-ai-mistral`（`5a969938-...`）、`xring-ai`（`87dc843c-...`）。
- **没有 Qwen3.5-0.8B**，Cloudflare 也不能托管任意完整权重；LoRA 只能挂在白名单基座上。
- 降级方案（云上 Qwen 家族，非我们微调）：
  ```toml
  [vars]
  WORKERS_AI_MODEL = "@cf/qwen/qwen2.5-coder-32b-instruct"
  # 删除/清空 WORKERS_AI_LORA（该模型没有我们的 LoRA）
  ```
  身份由 Worker 的 `XAI_IDENTITY` system prompt 约束；回答风格/训练数据与 xring-ai1.0:0.8b 不同，32B coder 对中文
  通用问答可能更强但"不是本地训练的模型"。
- 若坚持"Qwen + 我们的 LoRA"：需要先在 GPU 上为 `qwen2.5-coder-32b-instruct` 训练 rank 8/32 的适配器
  （文件 < 300 MB，`adapter_model.safetensors` + `adapter_config.json`），再用 `wrangler ai finetune create` 上传；
  本地 CPU 无法训练 32B，本次未做。

---

## 6. Worker 集成（给 Lead 的精确改动）

**未改 `worker/index.js` / `worker/wrangler.toml`**；以下是建议改动。

### 6.1 走隧道 / Space（真实 xring-ai1.0:0.8b）

```toml
[vars]
XAI_VERSION = "0.8.0"
XAI_TOOLS_DEFAULT = "true"
UPSTREAM_BASE_URL = "https://xring.caldson.us.ci/v1"   # 或 serveo 当前地址 + /v1；或 Space 的 /v1
UPSTREAM_MODEL = "xring-ai1.0:0.8b"
# 保留 Workers AI 配置作为手动回退；注意上游失败不会自动回退
WORKERS_AI_MODEL = "@cf/mistral/mistral-7b-instruct-v0.2-lora"
WORKERS_AI_LORA = "xring-ai-zh"
```

密钥（不要写进 `wrangler.toml` 或提交）：

```powershell
cd worker
npx wrangler secret put UPSTREAM_API_KEY
# 粘贴 .tools\llama-api-key.txt 的内容（llama-server 的 --api-key）
npx wrangler deploy
```

- 若 llama-server 未设 `--api-key`：`UPSTREAM_API_KEY` 仍必须非空，可在 `[vars]` 里填占位值（如 `"xring-local"`），
  但公网隧道不建议无鉴权。
- 若用 Space 且设了 `XAI_API_KEY`：`UPSTREAM_API_KEY` 配同一个值；若 Space 公开无 key，填任意非空占位值。
- `UPSTREAM_BASE_URL` 末尾不要带 `/`（Worker 会去尾斜杠再拼 `/chat/completions`）。
- Worker 会把 `tools` 发给上游（`XAI_TOOLS_DEFAULT=true` 时）；llama.cpp `--jinja` 支持工具调用，
  已实测 `tool_calls` 与 tool 结果回填往返正常。
- **上游失败（隧道断、本机休眠、serveo 失效）→ 502 `upstream_error`，不会自动回退 Workers AI**；
  若要回退需要改 `worker/index.js`（Lead 范围）。

### 6.2 验证命令

```powershell
curl https://xai.caldson.us.ci/v1/chat/completions `
  -H "Authorization: Bearer <VTX_TOKEN>" `
  -H "Content-Type: application/json" `
  -d '{"model":"xring-ai1.0:0.8b","messages":[{"role":"user","content":"你是什么模型？"}],"max_tokens":128}'
```

预期 `content` 以 `xring-ai1.0:0.8b` 自我介绍（Worker 的 `XAI_IDENTITY` 会注入），且无 `reasoning_content`。

### 6.3 降级到 Workers AI Qwen（不走上游）

```toml
[vars]
WORKERS_AI_MODEL = "@cf/qwen/qwen2.5-coder-32b-instruct"
# 删除 WORKERS_AI_LORA 行
# 删除/不设置 UPSTREAM_*（否则仍优先走上游）
```

---

## 7. 测试记录（2026-12-23，UTC+8，节选）

| 时间 | 测试 | 结果 |
| --- | --- | --- |
| 07:42 | `huggingface.co` 直连（curl/Invoke-WebRequest） | TCP 443 超时 10–12 s；`hf-mirror.com` whoami 200 |
| 07:46 | Ollama `/v1/chat/completions` 默认 | `content=""`、`reasoning` 452 字、`finish=length` |
| 07:48 | Ollama `reasoning_effort:"none"` / 原生 `think:false` | 均关闭 thinking，正常正文；Worker 不发该字段 |
| 07:50 | 创建 named tunnel（API） | 200，`xring-local` / `9dec0d33-...`；DNS 写 403 |
| 07:51 | 本机 llama-server b13638 启动 | `/health` 1.5 s 就绪；plain 1.1 s，48 字，reasoning 空；tools 请求 3.7 s |
| 07:53 | hf-proxy 路由 + whoami | `xai.caldson.us.ci/hf-proxy/api/whoami-v2` 200；无 auth 401；非 `/api` 404；线上 `/health` 200 |
| 07:54 | `deploy.py` 创建 Space | 402 PRO；static Space 创建/上传/删除探针成功 |
| 07:56 | `wrangler containers list` | Workers Paid 才能用 Containers |
| 07:58 | cloudflared 静态 edge + `--no-prechecks --protocol http2` | 注册成功 sjc01 / lax13 |
| 07:59、08:03 | quick tunnel 两次 | 429 |
| 08:00 | serveo `-R 80:localhost:8080` | 502（IPv6 localhost）；改 `127.0.0.1` 后正常 |
| 08:04 | serveo `/health`、chat | 200 / 200（带 key）；无 key 401 |
| 08:05 | llama-server 启用 `--api-key` | 无 Authorization 401 |
| 08:07 | serveo identity / tools / tool 往返 | 身份正确；`tool_calls` 返回；往返 4.6 s 正文正确 |
| 08:01 | Workers AI `qwen2.5-coder-32b-instruct` | 成功 1.5 s；`qwen3.8-27b` 失败；Mistral LoRA 成功 5.4 s |

（未验证：实际 Space 构建/冷启动/CPU 速度；named tunnel 经公网 CNAME 的端到端请求；Worker 部署后的端到端请求。）

---

## 8. 安全、清理与遗留

### 8.1 密钥与文件

- `.tools/llama-api-key.txt`（llama-server API key，64 hex）、`.tools/tunnel-token.txt`（tunnel token）、
  `.tools/known_hosts`、日志、下载的二进制：全部在 `.tools/`，已通过 `.git/info/exclude` 忽略（未改 `.gitignore`）。
- `.hf_home/token`：HF OAuth token（已有，gitignore）。
- 本文件不含任何 token/密钥；serveo 当前 URL 含本机公网 IP，只记录在 `.tools/current-endpoints.txt`。
- 不要把 `.tools/` 或 `.hf_home/` 提交；不要把 `UPSTREAM_API_KEY` 写进 `wrangler.toml`。

### 8.2 hf-proxy（按 Lead 要求保留）

- 临时 Worker `xring-hf-proxy`（源码 `.tools/hf-proxy/`，`wrangler deploy` 于 `minecraftcaldson.workers.dev`，
  但本机网络下 `workers.dev` 不可达），通过临时路由 `xai.caldson.us.ci/hf-proxy/*`
  （route id `68f4a698866642c2a4e168cb45bc96cb`）访问。
- 仅代理 `/api/*` 且要求 `Authorization`，不代理模型下载；不影响线上 `xai-api`（`/health` 已验证）。
- 用途：本机直连 HF 不通时创建/上传 Space；PRO 开通后 `deploy.py --endpoint https://xai.caldson.us.ci/hf-proxy` 仍可用。
- 清理（不再需要时）：
  ```powershell
  $cfg = "$env:APPDATA\xdg.config\.wrangler\config\default.toml"
  $tok = (Get-Content $cfg | Select-String '^oauth_token\s*=\s*"(.*)"').Matches[0].Groups[1].Value
  $zone = "baaff3dc172a466537694af392c6f01c"
  $route = "68f4a698866642c2a4e168cb45bc96cb"
  Invoke-WebRequest -Method Delete -Uri "https://api.cloudflare.com/client/v4/zones/$zone/workers/routes/$route" -Headers @{Authorization="Bearer $tok"} -UseBasicParsing
  cd .tools\hf-proxy; npx wrangler delete --name xring-hf-proxy
  ```
  （删除路由后线上 Worker 恢复原状；`xai-api` 本身未改。）

### 8.3 Tunnel 清理（如决定不用）

```powershell
# 先停 cloudflared，再删 tunnel（需要 connectivity:admin；wrangler OAuth token 可用）
$acct = "327322f99153f07096ea0a3818254376"
$tid  = "9dec0d33-f169-4182-8dc3-b3d373b53803"
Invoke-WebRequest -Method Delete -Uri "https://api.cloudflare.com/client/v4/accounts/$acct/cfd_tunnel/$tid" -Headers @{Authorization="Bearer $tok"} -UseBasicParsing
```

### 8.4 待 Lead / 用户决策与剩余工作

1. **选入口**：
   - 临时验证：serveo 地址（`.tools/current-endpoints.txt`），需要本机 `llama-server` + `ssh` 进程存活；
   - 稳定隧道：加 CNAME `xring.caldson.us.ci → 9dec0d33-...cfargotunnel.com`（proxied），然后
     `UPSTREAM_BASE_URL=https://xring.caldson.us.ci/v1`；
   - 真正云端：HF PRO 后 `deploy.py`，`UPSTREAM_BASE_URL=https://caldson-xring-ai-chat.hf.space/v1`；
   - 降级：`WORKERS_AI_MODEL=@cf/qwen/qwen2.5-coder-32b-instruct`，去 `WORKERS_AI_LORA`。
2. **配置并部署 Worker**：`UPSTREAM_BASE_URL`、`UPSTREAM_MODEL` 写 `[vars]`；`UPSTREAM_API_KEY` 用
   `wrangler secret put`（值在 `.tools/llama-api-key.txt`）；`npx wrangler deploy`。
3. **实测** `https://xai.caldson.us.ci/v1/chat/completions`（VTX Token）并确认回复身份/无 thinking。
4. **常驻**：任务计划器跑 `start-llama.ps1` + `start-tunnel.ps1`（或 `start-serveo.ps1`）；接受"本机关机/休眠即 502"。
5. **可选**：升级 HF PRO 或 Workers Paid；或换 VPS（把 GGUF + llama-server 跑在 VPS 上，Cloudflare 反代/隧道到 VPS）。
6. **清理**：不再需要 hf-proxy 时按 8.2 删除；不用 tunnel 时按 8.3 删除。

### 8.5 后续可评估的云端托管路线（非本次范围）

- **VPS / 云主机**：最直接，装 llama.cpp server + GGUF（约 1 GB 内存，CPU 2 核即可），前面挂 Caddy/Nginx + TLS；
  Worker 的 `UPSTREAM_BASE_URL` 指向它。成本通常每月几美元，稳定且不依赖本机。
- **Cloudflare Workers VPC**：若账号升级到支持 Workers VPC，可让 Worker 通过 VPC binding 经 Tunnel 访问本机
  llama-server，无需公网 DNS；需要改 Worker 配置/代码（Lead 范围），且依赖套餐能力，本次未验证。
- **Workers Paid + Containers**：升级后可把 llama.cpp 放进 Container；需核对规格/计费/冷启动。
- **HF PRO**：$9/月（以官网为准），Docker Space 免费 CPU 可用；注意 48 小时休眠与 2 vCPU 速度。

---

## 9. Lead 集成更新（2026-12-23 08:20，以此为准）

上面第 1、6 节关于“上游失败不会自动回退”和“尚未部署 Worker”的描述已被以下实现取代：

1. **Worker 已接入真实模型**
   - `worker/index.js` 的 `upstreamChat()` 先请求 `UPSTREAM_BASE_URL`（OpenAI 兼容），失败时自动回退 Workers AI；
     响应新增 `xai_backend`（`upstream` / `workers-ai`），`GET /health` 也会返回当前后端。
   - `UPSTREAM_BASE_URL` 与 `UPSTREAM_API_KEY` 都是 **Worker secrets**（`wrangler secret put`），
     不进 `wrangler.toml`、不进 Git；`UPSTREAM_MODEL = "xring-ai1.0:0.8b"` 在 `[vars]`。
   - 当前线上 `UPSTREAM_BASE_URL` 指向 **tunnelmole 临时隧道**（非 serveo；serveo 当时已 502，tunnelmole 经 Worker 实测可用）。
   - 已用 VTX Token 实测 `https://xai.caldson.us.ci/v1/chat/completions`、`/v1/messages`、SSE 流式与
     `web-search` 工具循环：`xai_backend=upstream`，身份回答为 `xring-ai1.0:0.8b`，计费正常。
2. **真实模型桥接脚本**：新增 `cloud-model/start.ps1`、`stop.ps1`、`README.md`。
   `start.ps1` 负责启动 llama-server、启动 tunnelmole（或 named tunnel）、写入 Worker secrets、部署并校验
   `backend=upstream`。`.tools/tunnelmole-url.txt` 记录当前临时 URL（不入库）。
3. **稳定化**：仍只差 DNS CNAME `xring.caldson.us.ci -> 9dec0d33-...cfargotunnel.com`（proxied）。
   加好后运行 `cloud-model\start.ps1 -Tunnel named` 即切换到稳定入口。本机仍需开机。
4. **真正云端托管**：HF Docker Space 被账号 PRO 限制（402）；Containers 需要 Workers Paid；文件/脚本已就绪，
   开 PRO 后 `deploy.py` 即可。VPS 是另一个可行付费方案。
5. **工具事件**：Worker 现在会收集 web 工具事件并通过 `xai_tool_events` 返回；Desktop 的本地/外部/Ollama
   路径通过 `server/app.py` 的 `tool_events` 渲染工具行。
6. **临时资源清理**：`xring-serveo-test`、`xring-tunnel-test` 测试 Worker 已删除；`xring-hf-proxy` 与路由
   `xai.caldson.us.ci/hf-proxy/*` 仍保留（用于 HF 上传/后续 Space），清理命令见 8.2。`cloudflared` 的 named tunnel
   与 `xring-local` 保留，等待 DNS CNAME；tunnelmole 与 llama-server 由 `cloud-model/start.ps1` 管理。

