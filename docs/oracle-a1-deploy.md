# 在 Oracle Cloud Always Free A1 上跑 XRing AI 2.0

目标：把 `xring-ai2.0:0.5b`、`xring-ai2.0:0.8b` 从「本机 + 临时 tunnelmole」迁到 Oracle Cloud Always Free 的 ARM 服务器，通过 Cloudflare Named Tunnel 暴露上游，XAI Worker 继续负责认证、计费、CORS 和 OpenAI / Anthropic 协议。

> **当前限制**：Oracle Always Free 的 Ampere A1 是 **2 OCPU / 12GB 内存**（旧教程里的 4 OCPU / 24GB 已不适用）；`xring-ai2.0:1b` 尚未训练/发布，本指南只部署 0.5b / 0.8b。旧版 `xring-ai1.0:0.8b` 不在 Oracle 上跑，Worker 仍可在上游失败时回退到 Workers AI。

参考：

- Oracle Free Tier: <https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm>
- Always Free Resources: <https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm>
- 仓库里的路由器：`cloud-model/router.py`

---

## 0. 先看代价

- 需要**邮箱 + 手机号 + 信用卡**（多数用户需要；部分借记卡/虚拟卡会失败）。
- 信用卡只用于验证；**不要点 Upgrade**，只创建 Always Free 资源，不会扣费（可能有一笔临时预授权）。
- 必须选 **Home Region**；Always Free 资源只能在 home region 创建；注册后不方便更改。
- A1 经常遇到 `Out of host capacity`，需要换 Availability Domain 或等库存。
- **闲置回收**：Oracle 会按 7 天窗口检查；CPU/网络 95 分位低于 20%、A1 内存低于 20% 可能被回收。长期低流量服务有风险；正式 7×24 生产建议付费或做备份。
- 2 核 ARM 跑 0.8B 可以，但比本机 4 核慢；只适合低并发。

---

## 1. 注册 Oracle Cloud

1. 打开官方注册页：<https://signup.cloud.oracle.com/>（或 <https://www.oracle.com/cloud/free/>）。
2. 填写：
   - Country/Territory：你的所在国家/地区；
   - Name、Email；
   - 验证邮箱；
   - 设置密码。
3. **Home Region** 选择离你近、且 A1 有库存的区，例如：
   - 中国南方/东南亚用户：`Singapore`（ap-singapore）
   - 中国东部用户：`Tokyo`（ap-tokyo）或 `Osaka`（ap-osaka）
   - 韩国/东北亚：`Seoul`（ap-seoul）
   
   注意：Home Region 选好后 Always Free 资源只能在这里创建；不要选 US Government Cloud（不提供 Always Free）。
4. 填写地址、手机号，接收短信/电话验证。
5. 添加信用卡（Visa / Mastercard 最稳）；提交后可能出现一笔小额预授权，不是扣费。
6. 提交注册，等邮件 **“Your Oracle Cloud account is ready”**。
7. 登录 <https://cloud.oracle.com/>。看到 Free Trial $300/30 天提示没关系；**不要点 Upgrade**，只使用 Always Free 资源。

> 如果注册页的卡验证失败：换一张实体 Visa/Mastercard，确认卡支持国际/线上支付和 3DS；虚拟卡、预付卡、部分银联卡容易失败。账单地址要真实。

---

## 2. 创建 A1 实例

1. 登录控制台，左上角菜单 → **Compute → Instances → Create instance**。
2. 配置：
   - Name：`xai-a1`
   - Compartment：默认 root
   - Image：**Canonical Ubuntu 24.04**（或 Oracle Linux 8/9）
   - Shape：**VM.Standard.A1.Flex**（ARM）
   - OCPU：**2**
   - Memory：**12 GB**
   - Boot volume：默认 50GB（可 100GB；Always Free 总量 200GB）
   - Public IPv4：勾选 **Assign a public IPv4 address**
   - VCN / Subnet：默认新建即可（public subnet）
   - SSH key：选择 **Paste public keys**，粘贴你的公钥（见下）
3. Windows 生成 SSH key（PowerShell）：

```powershell
ssh-keygen -t ed25519 -C "xai-oracle"
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub"
```

把输出的 `ssh-ed25519 ...` 粘贴到 Oracle 的 SSH keys 里。

4. 点击 Create。如果报 **Out of host capacity**：
   - 换 Availability Domain 再试；
   - 等几分钟/几小时再试；
   - 或者拆成两台 1 OCPU / 6GB（Always Free 总量仍是 2 OCPU/12GB，但小规格有时更容易创建）；
   - 不要点 Upgrade 来换容量。
5. 创建成功后记录 **Public IP**，SSH 登录（Ubuntu 镜像用户是 `ubuntu`）：

```powershell
ssh -i "$env:USERPROFILE\.ssh\id_ed25519" ubuntu@<PUBLIC_IP>
```

**安全组/防火墙**：在 VCN Security List 里只保留 SSH 22（最好限制来源 IP）。不要开放 18080、8081、8082；Cloudflare Tunnel 是从服务器主动出站，不需要入站端口。

---

## 3. 准备 Ubuntu、模型和 llama.cpp

登录服务器后：

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git cmake build-essential python3 curl tmux htop ufw

sudo ufw allow OpenSSH
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw --force enable
```

构建 llama.cpp（ARM64）：

```bash
git clone https://github.com/ggml-org/llama.cpp ~/llama.cpp
cd ~/llama.cpp
cmake -B build -DGGML_NATIVE=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j2
ls build/bin/llama-server
```

> 如果 ARM 上 `-DGGML_NATIVE=ON` 构建异常，改为 `cmake -B build -DGGML_NATIVE=OFF -DCMAKE_BUILD_TYPE=Release` 重新构建。

把本机两个 GGUF 复制上去（Windows PowerShell，路径按你的实际位置）：

```powershell
ssh -i "$env:USERPROFILE\.ssh\id_ed25519" ubuntu@<PUBLIC_IP> "mkdir -p ~/xai/models"
scp -i "$env:USERPROFILE\.ssh\id_ed25519" `
  "C:\Users\minec\Desktop\项目\GitHub\XAI\models\xring2\xring-ai2.0-0.5b-q8_0.gguf" `
  "C:\Users\minec\Desktop\项目\GitHub\XAI\models\xring2\xring-ai2.0-0.8b-q8_0.gguf" `
  ubuntu@<PUBLIC_IP>:~/xai/models/
```

在服务器上生成共享密钥（Worker 的 `UPSTREAM_API_KEY` 必须和它一致）：

```bash
openssl rand -hex 32 > ~/xai/upstream.key
chmod 600 ~/xai/upstream.key
cat ~/xai/upstream.key
```

复制路由器（从本机仓库；或者直接 `git clone` 仓库到服务器再取 `cloud-model/router.py`）：

```powershell
scp -i "$env:USERPROFILE\.ssh\id_ed25519" `
  "C:\Users\minec\Desktop\项目\GitHub\XAI\cloud-model\router.py" `
  ubuntu@<PUBLIC_IP>:~/xai/router.py
```

路由器只支持两个 2.0 模型（0.8b → 8081，0.5b → 8082）；它是带 Bearer 校验的，公网只能通过 Cloudflare Tunnel 到达它。

---

## 4. systemd 常驻运行

创建环境文件（密钥只在这里，不要提交到 Git）：

```bash
cat > ~/xai/upstream.env <<EOF
XAI_UPSTREAM_KEY=$(cat ~/xai/upstream.key)
EOF
chmod 600 ~/xai/upstream.env
```

### 4.1 0.8b 服务

```bash
sudo tee /etc/systemd/system/xai-llama-08.service >/dev/null <<'EOF'
[Unit]
Description=XRing AI 2.0 0.8B (llama.cpp)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
EnvironmentFile=/home/ubuntu/xai/upstream.env
ExecStart=/bin/sh -c 'exec /home/ubuntu/llama.cpp/build/bin/llama-server -m /home/ubuntu/xai/models/xring-ai2.0-0.8b-q8_0.gguf --alias xring-ai2.0:0.8b --host 127.0.0.1 --port 8081 --ctx-size 4096 --threads 2 --threads-batch 2 --parallel 1 --jinja --reasoning off --reasoning-budget 0 --api-key "$XAI_UPSTREAM_KEY"'
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```

### 4.2 0.5b 服务

```bash
sudo tee /etc/systemd/system/xai-llama-05.service >/dev/null <<'EOF'
[Unit]
Description=XRing AI 2.0 0.5B (llama.cpp)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
EnvironmentFile=/home/ubuntu/xai/upstream.env
ExecStart=/bin/sh -c 'exec /home/ubuntu/llama.cpp/build/bin/llama-server -m /home/ubuntu/xai/models/xring-ai2.0-0.5b-q8_0.gguf --alias xring-ai2.0:0.5b --host 127.0.0.1 --port 8082 --ctx-size 4096 --threads 2 --threads-batch 2 --parallel 1 --jinja --reasoning off --reasoning-budget 0 --api-key "$XAI_UPSTREAM_KEY"'
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```

### 4.3 路由器

```bash
sudo tee /etc/systemd/system/xai-router.service >/dev/null <<'EOF'
[Unit]
Description=XAI upstream model router
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
EnvironmentFile=/home/ubuntu/xai/upstream.env
ExecStart=/usr/bin/python3 /home/ubuntu/xai/router.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now xai-llama-08 xai-llama-05 xai-router
```

检查：

```bash
systemctl status xai-llama-08 xai-llama-05 xai-router --no-pager
# 需要密钥；没有密钥应返回 401
curl http://127.0.0.1:18080/health
curl -H "Authorization: Bearer $(cat ~/xai/upstream.key)" http://127.0.0.1:18080/v1/models
```

如果 8081/8082 起不来，先 `journalctl -u xai-llama-08 -n 50 --no-pager` 看日志。0.8B Q8 约 0.8GB 内存，2C/12GB 足够。

---

## 5. Cloudflare Named Tunnel（稳定公网地址）

不要用临时 quick tunnel（重启 URL 会变）；用你自己的域名建 Named Tunnel。

```bash
# 安装 cloudflared（ARM64）
curl -L -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb
sudo dpkg -i /tmp/cloudflared.deb

# 登录 Cloudflare：无桌面环境时，把打印的 URL 复制到本机浏览器打开，选择 caldson.us.ci
cloudflared tunnel login

# 创建隧道，记下 UUID
cloudflared tunnel create xai-upstream

# 给上游建 CNAME：upstream.caldson.us.ci（不要用 xai.caldson.us.ci，那里是 Worker 路由）
cloudflared tunnel route dns xai-upstream upstream.caldson.us.ci
```

把配置放到 `/etc/cloudflared/`（`<UUID>` 换成上一步输出）：

```bash
sudo mkdir -p /etc/cloudflared
sudo cp ~/.cloudflared/<UUID>.json /etc/cloudflared/
sudo tee /etc/cloudflared/config.yml >/dev/null <<'EOF'
tunnel: <UUID>
credentials-file: /etc/cloudflared/<UUID>.json
ingress:
  - hostname: upstream.caldson.us.ci
    service: http://127.0.0.1:18080
  - service: http_status:404
EOF

sudo cloudflared service install
sudo systemctl enable --now cloudflared
sudo systemctl status cloudflared --no-pager
```

验证：

```bash
curl https://upstream.caldson.us.ci/health
# 期望 {"ok":true,"service":"xai-upstream-router","routes":["xring-ai2.0:0.8b","xring-ai2.0:0.5b"]}
```

如果 404/1033，检查 `cloudflared tunnel route dns` 是否成功、CNAME 是否在 Cloudflare DNS 里、`/etc/cloudflared/config.yml` 的 UUID/凭据路径。不要把 18080 暴露到公网。

---

## 6. 让 XAI Worker 指向 Oracle

先备份当前 secret 值。换上游时，`UPSTREAM_API_KEY` 要换成 Oracle 上 `~/xai/upstream.key` 的内容：

```powershell
cd "C:\Users\minec\Desktop\项目\GitHub\XAI\worker"

# 不要用 PowerShell 管道直接喂，避免 BOM；用 cmd 的 echo（或 Cloudflare 控制台）
cmd /c "echo <Oracle 的 upstream.key 内容>| wrangler secret put UPSTREAM_API_KEY"
cmd /c "echo https://upstream.caldson.us.ci/v1| wrangler secret put UPSTREAM_BASE_URL"

wrangler deploy
```

检查：

```bash
curl https://xai.caldson.us.ci/health
curl https://xai.caldson.us.ci/v1/models
```

此时 `/health` 应显示 `"backend":"upstream"`，模型列表仍是：

```text
xring-ai2.0:0.5b
xring-ai2.0:0.8b
xring-ai1.0:0.8b
```

用免费聊天验证（VTX 会话 Token + `X-XAI-Channel: chat`），或调用 Vitual XRing 聊天页：

- 2.0 应该走 Oracle 上游；
- 1.0 在 Oracle 上没有实例，Worker 会尝试上游后回退 Workers AI（`xai_backend=workers-ai`）；这是预期；
- `xring-ai2.0:1b` 仍返回 400，尚未发布；
- 线上流量验证正常后，再关掉本机的 llama-server 与 tunnelmole，避免两条上游混用。

> 如果只想先用临时隧道验证，可在 Oracle 上运行 `cloudflared tunnel --url http://127.0.0.1:18080`，把打印的 `https://xxx.trycloudflare.com/v1` 写给 `UPSTREAM_BASE_URL`；隧道重启 URL 会变，仅用于测试。

---

## 7. 运维与回滚

- 查看服务：`systemctl status xai-llama-08 xai-llama-05 xai-router cloudflared --no-pager`
- 日志：`journalctl -u xai-llama-08 -f`、`journalctl -u xai-router -f`、`journalctl -u cloudflared -f`
- 更新模型：替换 `~/xai/models/*.gguf` 后 `sudo systemctl restart xai-llama-08 xai-llama-05`
- 轮换密钥：改 `~/xai/upstream.env`，重启 3 个服务，同时更新 Worker 的 `UPSTREAM_API_KEY`
- 回滚：把 `UPSTREAM_BASE_URL`/`UPSTREAM_API_KEY` 改回本机隧道，重新启动本机实例；Oracle 实例可停用/删除
- Oracle 可能回收空闲实例；重要服务请保留本机或付费方案作为回退
- **1b**：`xring-ai2.0:1b` 仍需 Qwen3.5-2B 基座，目前没有权重。Oracle 2C/12GB 不适合训练 2B，训练请用免费 GPU 额度（Colab/Kaggle/Modal 等）；训练导出 GGUF 后可再增加一个 8083 实例与路由。

---

## 8. 性能预期

- 2 OCPU ARM + 0.8B Q8 + 4K 上下文：低并发（1 个请求）可用，但首 token 和生成速度明显慢于本机训练 PC。
- 同时跑 0.5b 与 0.8b 时两者共享 2 核；如感觉慢，可把两个服务的 `--threads` 改成 1，或只常驻 0.8b/按需启动另一个。
- 建议 `--parallel 1`，避免并发抢占；不要用 2C/12GB 跑 1b 训练或大量并发。
