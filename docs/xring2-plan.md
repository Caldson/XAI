# XRing 2.0 / Coder 1.0 调研、数据与训练方案

> 调研/实施时间：2026-12-23（Asia/Shanghai）。范围：`task-4` 可选任务。
> 没有改动 `xring-ai1.0:0.8b` 的现有资产，也没有改动 `model/train.py`、
> `model/train_mistral_lora.py`、`server/`、`worker/`、`desktop/`、安装脚本等
> Lead 负责的文件。新增内容全部在 `model/xring2/`、`models/xring2/` 和本文件；
> README 只追加了实验线说明。最初未上传/发布到 HF 或 Ollama registry；
> **2026-12-23 晚**按用户授权把 0.5b/0.8b 以非思考打包发布到 Ollama registry
> （`minecraftcaldson/xring-ai2.0:{0.5b,0.8b}`，见 `OLLAMA.md` 与 §4）；
> HF 未上传；1b / coder 未训练、未发布；模型权重与数据集未入库。

## 0. 结论速览

| 交付物 | 状态 | 位置 |
| --- | --- | --- |
| 分级多语言编程教程数据构建 | ✅ 已构建（150/150 文档页成功；27,692 行；en/zh/ja；Python/JS/HTML/CSS + SQL 代码题） | `model/xring2/build_dataset.py`、`model/xring2/data/`（gitignored）、`data/manifest.json` |
| 四个目标模型的训练配置 | ✅ 全部写好 | `model/xring2/configs/{0.5b,0.8b,1b,coder}.json` |
| LoRA 训练脚本 | ✅ 已实现并实跑 | `model/xring2/train_xring2.py` |
| 至少一个小模型实跑 + GGUF | ✅ `xring-ai2.0:0.5b` 与 `xring-ai2.0:0.8b` CPU LoRA 16 步 + Q8_0 GGUF（细节见 §4） | `models/xring2/`（gitignored） |
| 测试 prompts | ✅ 10 条 zh/en/ja + 视觉 | `model/xring2/test_prompts.json`、`run_tests.ps1` |
| 基础视觉能力 | ✅ 已打通（text GGUF + mmproj；实测正确描述截图） | `models/xring2/mmproj-qwen3.5-0.8b.gguf`、`model/xring2/vision/README.md` |
| 2B 级（1b/coder）实跑 | ❌ 未训练：本机空闲内存不足，仅交付配置/脚本 | 见 §4、§6 |

**最重要的两个事实**

1. Qwen3.5 官方小尺寸只有 **0.8B / 2B**（没有 0.5B、1B）。所谓
   `xring-ai2.0:0.5b`、`:1b` 是产品档位名，不是参数量；映射被明确写在
   `configs/*.json` 和训练 metadata 中，不会冒充参数规模。
2. Qwen3.5-0.8B/2B 本身是**多模态**模型（image-text-to-text，带视觉塔）。
   现有 `xring-ai-0.8b-q8_0.gguf` 是纯文本导出（752M 参数，不含视觉塔），
   但把基座的视觉塔导出为 `mmproj` GGUF 后，`llama-mtmd-cli` 已能配合现有
   GGUF 正确读图；这不需要重新训练。

## 1. 基础模型调研（HF API 实测，2026-12-23）

通过 `https://xai.caldson.us.ci/hf-proxy/api/models?author=Qwen&search=Qwen3.5`
（带 `.hf_home/token`；直连 `huggingface.co` 和 `hf-mirror.com` 当时也可读）得到
Qwen 官方 Qwen3.5 系列：

```
Qwen/Qwen3.5-0.8B   Qwen/Qwen3.5-2B   Qwen/Qwen3.5-4B   Qwen/Qwen3.5-9B
Qwen/Qwen3.5-27B    Qwen/Qwen3.5-35B-A3B   Qwen/Qwen3.5-122B-A10B
Qwen/Qwen3.5-397B-A17B
（另有 0.8B/2B/4B/9B/35B-A3B/122B/397B 的 Base 版本）
```

- **没有 0.5B、没有 1B**。官方仓库里也不存在 `Qwen3.5-Coder`；搜到的
  `Qwen3.5-4B-3D-Coder` 等是社区微调，不是官方 coder 基座。
- 0.8B/2B 的 model card：`license: apache-2.0`，
  `pipeline_tag: image-text-to-text`，`Qwen3_5ForConditionalGeneration`；
  `models/Qwen3.5-0.8B/config.json` 显示 `vision_config`（12 层、hidden 768、
  patch 16、merge 2、`image_token_id=248056`）与 `model_type=qwen_3_5`。
- 0.8B 默认非 thinking（`Qwen3.5-0.8B operates in non-thinking mode by default`），
  支持 262,144 上下文。

### 产品档位 → 真实基座映射

| 目标产品名 | 真实基座 | 参数说明 | 数据档位 | 输出目录 |
| --- | --- | --- | --- | --- |
| `xring-ai2.0:0.5b` | Qwen3.5-0.8B | 无 0.5B；用最小可用官方 instruct | basic | `models/xring2/xring-ai2.0-0.5b` |
| `xring-ai2.0:0.8b` | Qwen3.5-0.8B | 精确匹配 0.8B | medium | `models/xring2/xring-ai2.0-0.8b` |
| `xring-ai2.0:1b` | Qwen3.5-2B | 无 1B；用下一档 2B | most | `models/xring2/xring-ai2.0-1b` |
| `xring-ai-coder1.0` | Qwen3.5-2B | 小尺寸里能承载完整 coder 数据的最大档；非官方 coder 模型 | coder (complete/all) | `models/xring2/xring-ai-coder1.0` |

> 如果后续要更严格的“参数量命名”，建议把 0.5b/1b 改成 `0.8b-basic` /
> `2b`，或在产品页明示 “0.5b 档 = 0.8B 基座”。本次按任务要求保留四个产品名，
> 并在 metadata/本文件里如实记录基座。

## 2. 分级多语言编程教程数据

### 2.1 构建命令与产物

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI
.venv\Scripts\python.exe model\xring2\build_dataset.py
# 可选：--offline 只用缓存；--full-coder 下载并纳入全部 75k Magicoder；
#       --no-magicoder 显式跳过；--skip-docs / --skip-sources 调试
```

产物（`model/xring2/data/`，已列入 `model/xring2/.gitignore`；`manifest.json` 保留供审计）：

| 文件 | 档位 | 行数 | 大小 | 语言 en/zh/ja | 来源构成 |
| --- | --- | --- | --- | --- | --- |
| `xring2-basic.jsonl` | 0.5b basic | 3,222 | 2.29 MB | 1535 / 1047 / 640 | CodeAlpaca 1500、alpaca-zh 1000、Amenokaku 600、MDN 112、Python docs 10 |
| `xring2-medium.jsonl` | 0.8b medium | 8,196 | 6.98 MB | 5166 / 1670 / 1360 | CodeAlpaca 5000、alpaca-zh 1500、Amenokaku 1200、MDN 399、Python docs 97 |
| `xring2-most.jsonl` | 1b most | 21,599 | 17.89 MB | 15294 / 3295 / 3010 | CodeAlpaca 15000、alpaca-zh 3000、Amenokaku 2718、MDN 672、Python docs 209 |
| `xring2-coder.jsonl` | coder complete/all | 27,692 | 22.80 MB | 20322 / 4303 / 3067 | CodeAlpaca 20000、alpaca-zh 4000、Amenokaku 2766、MDN 703、Python docs 223 |

- 共 27,692 条去重样本（按 instruction+output SHA1 去重）。
- 教程类共 **926** 条：Python 223 条、MDN 703 条（JavaScript 331、HTML 191、
  CSS 188 左右；以 manifest 为准）；覆盖 **en/zh/ja** 三种语言。
- 教程输入是 `请写一篇面向初学者的 <topic> 教程，讲解《页面》中的“小节”…`，
  输出是对应文档小节的 Markdown；不是模型合成文本，可追溯到 URL。
- 教程标题/小节来自 150 个页面（Python 教程 12 章 ×3 语言 = 36 页；
  MDN JS 16 页 / HTML 12 页 / CSS 10 页 ×3 语言 = 114 页）。全部 150 页抓取/解析成功。
- SQL：没有抓 SQL 教程文档（PostgreSQL 教程为英文单语且正文抽取不稳定，本次
  未纳入）；SQL 内容来自 CodeAlpaca 与 Amenokaku 的 SQL 练习题/指令
  （coder 档 1,997 条 topic=sql）。这是本版的一个明确缺口。

### 2.2 数据来源与许可

`model/xring2/data/manifest.json` 记录每个源的 URL、许可、raw 文件大小、
SHA-256、可用/使用行数、页面 URL 列表与最终文件哈希。

| 来源 | 语言 | 许可（已核对 HF dataset card） | 使用方式 |
| --- | --- | --- | --- |
| Python 官方教程 docs.python.org（en/zh/ja） | en/zh/ja | PSF-2.0（Python Software Foundation License） | 12 章 ×3 语言；按 h2 切小节，h1 做标题 |
| MDN JavaScript Guide / Learn HTML / Learn CSS（en/zh/ja） | en/zh/ja | CC-BY-SA-2.5 | 38 页 ×3 语言；按 h2 切小节 |
| `sahil2801/CodeAlpaca-20k` | en | CC-BY-4.0 | 20,016 → 取 20,000；basic/medium/most 抽样 |
| `ise-uiuc/Magicoder-OSS-Instruct-75K` | en | MIT | 设计为 coder 专属；**本次未纳入**（203 MB 直连下载多次超时/TLS 失败，hf-mirror 429）。文件放到位后 builder 自动纳入（默认 8k 抽样，`--full-coder` 全量） |
| `kunishou/amenokaku-code-instruct` | ja | 混合；逐行 `liscence`。仅保留 MIT (4,597)、Apache-2.0 (60)、The Unliscence (200) 行，排除自定义 AmenokakuCode Liscence 519 行 | 4,856 可用 → 取 4,000 |
| `shibing624/alpaca-zh`（复用本地 `data/alpaca_gpt4_data_zh.json`） | zh | CC-BY-4.0 | 48,818 → 取 4,000，作为通用中文 |

**许可注意**：CC-BY-4.0 / CC-BY-SA-2.5 源在再分发数据集时必须署名；MDN 衍生
内容还有 share-alike 义务。PSF-2.0 较宽松。本仓库不提交数据集文件（已
gitignore）；若要公开发布数据或模型，请先按上述条款补 NOTICE/署名并确认
share-alike 对训练产物的影响（非法律意见）。Amenokaku 行级许可见
`manifest.json` 和上游 README。

### 2.3 分级规则

- 教程：`rank = max(页面基础难度, 长度档)`。页面基础：Python 前 4 章/JS 入门与
  语法/HTML 基础/ CSS 基础 = 0；常见进阶章节 = 1；“Classes/Promises/模块/
  调试”等 = 2。长度档：≤2200 字符 = 0，≤4500 = 1，≤8000 = 2，>8000 = 3。
- 代码/通用数据：按源校准的字符长度档（CodeAlpaca 350/800/1600；Amenokaku
  500/1000/2500；alpaca-zh 400/800/1500）。
- 档位不是严格子集，而是“秩 ≤ 档位 + 每源上限”的抽样：
  - basic 上限：CodeAlpaca 1.5k、Amenokaku 0.6k、alpaca-zh 1k；教程不限。
  - medium：5k / 1.2k / 1.5k；most：15k / 3k / 3k；coder：全量。
  - Magicoder 若存在，只进入 coder（rank=3）。
- 这样 0.5b 档约 3.2k 条（短而基础），0.8b 约 8.2k，1b 约 21.6k，coder 约
  27.7k 条（含全部教程、全部 CodeAlpaca、全部许可允许的 Amenokaku 等）；
  coder 比 most 多出的主要是长教程（>8k 字符）、超长代码题（expert）以及
  Magicoder（若提供）。

### 2.4 解析质量与已知瑕疵

- MDN → Markdown：跳过 nav/aside/TOC/`example-header` 等；`<pre>` 保留围栏代码，
  注释节点丢弃。初版曾把 HTML 注释 `/lit-part`、代码块语言标签 “js” 当正文，
  已修复并重建。
- Python 文档标题含 `¶`，指令模板里已清理；正文标题保留。
- 教程输出是文档原文（“写教程”任务的参考答案 ≈ 文档小节），适合教模型
  教程写作/知识，但不是人工重写的教学脚本；长度/难度标签是启发式，未做人工
  质量评分或模型能力评估。
- 短小节（<260 字符）和 “See also/References/External links” 已跳过。
- 未做去污染（与评测集去重）和 PII 扫描；CodeAlpaca 来自 OpenAI 生成数据
  （CC-BY-4.0 由发布者声明），商用前请自行复核。

## 3. 训练脚本与四个目标的配置

`configs/*.json` 是完整默认值；`train_xring2.py` 也可命令行覆盖。

| 配置 | 基座（HF repo） | 数据 | steps/samples/max_length | dtype | 备注 |
| --- | --- | --- | --- | --- | --- |
| `0.5b.json` | Qwen/Qwen3.5-0.8B | xring2-basic | 16 / 256 / 192 | fp32 | 0.5b 是产品名；最小基座 |
| `0.8b.json` | Qwen/Qwen3.5-0.8B | xring2-medium | 24 / 512 / 256 | fp32 | 已实跑（见 §4） |
| `1b.json` | Qwen/Qwen3.5-2B | xring2-most | 24 / 1024 / 320 | bf16 | 2B 未下载；配置就绪 |
| `coder.json` | Qwen/Qwen3.5-2B | xring2-coder | 24 / 1536 / 384 | bf16 | coder 用 2B + 完整档 |

实现要点：纯 PyTorch + transformers，手工在语言模型 Linear 层注入 LoRA
（rank 8 / alpha 16；跳过 visual / vision / lm_head / multi_modal_projector /
mtp；共 150 层、5,111,808 可训练参数 ≈ 0.596%）；LoRA 用 fp32，基座可 fp32
或 bf16；gradient checkpointing；全量合并 LoRA 后保存完整 HF 模型（视觉塔保留）。
比 `model/train.py` 多了：按 profile 读配置、JSONL 数据、bf16 选项、视觉塔保留、
输出 metadata。

命令示例：

```powershell
# 0.8b（本次实跑；显式覆盖为短 PoC）
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.8b `
  --steps 16 --samples 192 --max-length 192 --grad-accum 4 --threads 8
# 先试跑/校验（加载模型+统计可用样本，不训练）
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.8b --dry-run
# 0.5b / 1b / coder
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.5b
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 1b
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile coder
```

> `configs/1b.json`、`configs/coder.json` 使用 `models/Qwen3.5-2B`。本机没有
> 该目录（需先下载约 4 GB bf16）；脚本会给出明确报错。2B 的 CPU bf16 训练
> 在空闲内存 ~4.5 GB 时风险高，未执行。

## 4. 实跑结果：xring-ai2.0:0.8b

**实际执行的命令**（2026-12-23 18:00–18:08，CPU fp32，8 线程）：

```powershell
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.8b `
  --steps 16 --samples 192 --max-length 192 --grad-accum 4 --threads 8
```

- 数据：`xring2-medium.jsonl` 取 192 条 → 在 `max_length=192` 下 **130 条可用**
  （其余过长被跳过；0.8b 配置默认 max_length=256）。
- 训练：16 步 × 4 梯度累积 × batch 1 = 64 个样本；LoRA rank 8 / alpha 16；
  150 个目标层；可训练 5,111,808 / 总 858,097,728（0.596%）；基座 fp32，
  LoRA fp32；gradient checkpointing 开启。
- 耗时：**393.7 s**（约 6.6 分钟；每步 17–25 s；第 3–4 步因另一进程占 ~4 GB
  内存/CPU 升到 45–51 s）。训练期间本机空闲内存约 4.3–4.5 GB。
- loss（每步 4 个 microbatch 的平均，波动大）：step1 2.1745 → step2 0.8290 →
  step3 1.7533 → step4 0.9462 → step5 0.6718 → step6 1.0344 → step7 0.8808 →
  step8 0.8333 → step9 0.9545 → step10 0.7959 → step11 0.9579 → step12 0.4812 →
  step13 0.7779 → step14 1.4142 → step15 0.3654 → **step16 1.5037**。
  **未收敛**，只是可运行性 PoC。
- 产物：`models/xring2/xring-ai2.0-0.8b/`（完整 HF 格式，保留视觉塔；
  `model.safetensors` 约 3.4 GB、tokenizer、chat template、
  `xring2_training_metadata.json`、`training_log.jsonl`）。
- GGUF：`models/xring2/xring-ai2.0-0.8b-q8_0.gguf`（见 §7 的大小与测试结果）。
- 测试：`model/xring2/test_prompts.json`（10 条：身份、Python、JS、HTML、CSS、SQL、
  日语、英文教程、视觉）+ `run_tests.ps1`。输出保存在
  `models/xring2/test-outputs/`（gitignored）；实测摘要见 §7。

### 4.1 追加实跑：`xring-ai2.0:0.5b`

在同一基座上又跑了一次 basic 档（同脚本、同 16 步预算）：

```powershell
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.5b `
  --steps 16 --samples 256 --max-length 192 --grad-accum 4 --threads 8
```

- 数据：`xring2-basic.jsonl` 取 256 条 → **180 条可用**；LoRA 8/16，150 个目标层，
  5,111,808 / 858,097,728 可训练（0.596%）。
- 耗时 **332.5 s**（约 5.5 分钟）；loss 1.5582 → 0.7023 → … → **1.2313**，
  同样**未收敛**。
- 产物：`models/xring2/xring-ai2.0-0.5b/`（完整 HF 格式）与
  `models/xring2/xring-ai2.0-0.5b-q8_0.gguf`（811,841,216 字节，Q8_0）；
  `model/xring2/Modelfile.xring-ai2.0-0.5b`。
- 已发布到 Ollama registry：`minecraftcaldson/xring-ai2.0:0.5b`（2026-12-23；
  使用 `xring-ai2.0-0.5b-q8_0-ollama.gguf` 非思考打包，`ollama show` Capabilities
  仅 `completion`；见 `OLLAMA.md`）。单句身份问答可正常回答，但**未做系统评测**；
  `0.5b` 是产品名，真实基座仍是 Qwen3.5-0.8B（basic 数据）。

**未跑的档位**：1b / coder（需 Qwen3.5-2B）只交付配置与数据，未训练。

## 5. 基础视觉能力（Qwen3.5 + mmproj）

详见 `model/xring2/vision/README.md`。核心实测：

1. **模型本身支持**：Qwen3.5-0.8B/2B 的 HF model card 是 `image-text-to-text`，
   `config.json` 带 `vision_config`（12 层 ViT，hidden 768，patch 16，merge 2），
   `image_token_id=248056`。0.8B 有视觉塔（总参数 858,097,728，其中文本主模型
   约 0.75B）；现有 `models/xring-ai-0.8b-q8_0.gguf` 只有文本（`/v1/models`
   `n_params=752,393,024`，不含视觉塔）。
2. **llama.cpp 支持 mmproj**：本地 `llama.cpp` 的
   `conversion/qwen3vl.py` 注册了 `Qwen3_5ForConditionalGeneration` 的
   mmproj 转换；本机 `.tools/llama`（build 13638，commit cbe12fcef）的
   `llama-mtmd-cli.exe` 能加载 `clip.projector_type=qwen3vl_merger` 的
   mmproj。
3. **已生成**：`models/xring2/mmproj-qwen3.5-0.8b.gguf`（207,345,952 字节；
   154 个张量，F32；`general.architecture=clip`，
   `clip.projector_type=qwen3vl_merger`）。命令：
   ```powershell
   $env:PYTHONPATH = "$PWD\llama.cpp\gguf-py"
   .venv\Scripts\python.exe .\llama.cpp\convert_hf_to_gguf.py `
     .\models\Qwen3.5-0.8B --mmproj --outfile .\models\xring2\mmproj-qwen3.5-0.8b.gguf
   ```
4. **实测读图**（不是计划，是已跑通的输出）：
   ```powershell
   .\.tools\llama\llama-mtmd-cli.exe `
     -m .\models\xring-ai-0.8b-q8_0.gguf `
     --mmproj .\models\xring2\mmproj-qwen3.5-0.8b.gguf `
     --image .\docs\cloud-preview.png `
     -p "请用中文简短描述这张图片的内容。" -n 64 -t 8 --no-warmup
   ```
   日志：`encoding mtmd batch, n_chunks = 1 (done = 1, total = 3)`，
   `mtmd batch encoding done in 10634 ms`（CPU，约 10.6 s 编码）。模型输出：
   > 这张图片展示了一个名为“XAI控制台”的网页界面，用于管理XAI（Xiaohongshu AI）平台。页面顶部显示了平台名称、模型版本（xring-a1.0.8b）以及云端Base URL。中间部分提供了一键安装XAI
   它正确识别了截图是“XAI 控制台”网页，提到了模型版本与云端 Base URL；把 XAI
   误写成 Xiaohongshu AI、版本号读成 xring-a1.0.8b 属于 0.8B 的幻觉/OCR 噪声。
   结论：**基础图像识别可行**，但 0.8B 精度有限，需要评测；2B 基座预期更好。
5. **为什么不用重训**：LoRA 只注入语言模型 Linear 层（跳过 visual），视觉塔
   权重未变，所以文本微调后的 GGUF 可复用同一份 mmproj。`xring-ai2.0:0.8b`
   （同为 Qwen3.5-0.8B 基座）同样适用；`1b` / `coder`（2B 基座）需要
   `make_mmproj.ps1 -BaseDir models\Qwen3.5-2B` 另外生成。
6. **接入现状与待办**：
   - llama.cpp CLI：已通。
   - `llama-server --mmproj`（OpenAI 风格 `image_url`）：命令已给出，本次时间盒
     内未实测。
   - Ollama：Modelfile 没有标准 mmproj 字段；Ollama 对 Qwen3.5 视觉的支持未验证。
   - 云端 Worker：目前只转发文本消息，没有图片透传/上传逻辑；要在 XRing AI 页面
     支持图片，需要改 Worker 与聊天前端（Lead 负责），并把请求转发到带 `--mmproj`
     的 llama-server 或等价上游。
   - 视觉 token 开销：llama.cpp 默认把图片上限压到 2116 token（`--image-max-tokens`
     可调），对 0.8B 的上下文/延迟都是成本。
   - mmproj 为 F32（207 MB）；可考虑量化以减小体积（未做）。

## 6. 限制、未完成项与后续

1. **2B 级未训练**：`xring-ai2.0:1b` 与 `xring-ai-coder1.0` 只有配置/脚本/
   数据；本机训练期间空闲内存约 4.3–4.5 GB（另有进程占 ~4 GB），0.8B fp32
   训练已占 ~3.8 GB。2B 需要至少约 8 GB+ 空闲（bf16 权重 4 GB + 激活/梯度），
   未冒险 OOM；建议在 16 GB+ 空闲或 GPU 上跑，或把 `--samples`/`--max-length`
   压低后分段训练。
2. **0.5b 与 0.8b 是同一基座的两个数据档位**：本次分别用 basic / medium 数据各跑了
   16 步 LoRA，均未收敛；它们不是不同参数量的模型。
3. **只在 CPU 上训了 16 步**：这是可运行性 PoC，loss 未收敛；输出质量未经
   系统评测，不要当作正式发布模型。metadata 如实记录 steps/samples/loss。
4. **Magicoder 未纳入**：下载失败（见 §2.2）；不会绕过网络限制，已提供自动
   纳入逻辑。coder 档目前是“其他源全量”，不是“全部可用英文 coder 数据”。
5. **SQL 无教程文档**：只有 SQL 代码题；若要 SQL 教程，可补 PostgreSQL/ SQLite
   文档抓取或人工教程。
6. **视觉**：`llama-mtmd-cli` 路径已实测；`llama-server --mmproj` 与云端
   Worker 图片透传未实现；Ollama 的 mmproj 打包未验证；0.8B 视觉质量粗糙，
   需要评测。详见 `model/xring2/vision/README.md`。
7. **未做**：HF 上传、1b / coder 训练与发布、正式 benchmark、安全/偏见评估、
   数据集公开许可 NOTICE 文件。Ollama registry 已按用户授权发布
   `minecraftcaldson/xring-ai2.0:0.5b` 与 `:0.8b`（非思考打包，验证见 `OLLAMA.md`）；
   本地 Ollama tag 与远端模型层 digest 一致。
8. **时间盒**：没有启动长训练；两个 0.8B 基座训练各约 5.5–6.6 分钟（8 线程）；
   结束后应停止训练进程并回收内存（见 §7）。

## 7. 产物清单与清理

### 7.1 产物（均在 `models/xring2/`，已 gitignore）

| 路径 | 说明 |
| --- | --- |
| `models/xring2/xring-ai2.0-0.8b/` | 训练合并后的完整 HF 目录：`model.safetensors` 3,412,002,208 字节（约 3.4 GB）、`config.json`、`tokenizer.json`、`tokenizer_config.json`、`chat_template.jinja`、`generation_config.json`、`xring2_training_metadata.json`、`training_log.jsonl` |
| `models/xring2/xring-ai2.0-0.8b-q8_0.gguf` | 811,841,216 字节（Q8_0，纯文本；与现有 `xring-ai-0.8b-q8_0.gguf` 同尺寸因为同基座/同量化，但权重不同）。可用 `\.tools\llama\llama-cli.exe` 加载 |
| `models/xring2/xring-ai2.0-0.5b/` | basic 档 16 步 LoRA 的完整 HF 目录（`model.safetensors` 3,412,002,208 字节、metadata、训练日志） |
| `models/xring2/xring-ai2.0-0.5b-q8_0.gguf` | 811,841,216 字节（Q8_0，纯文本） |
| `models/xring2/mmproj-qwen3.5-0.8b.gguf` | 207,345,952 字节（视觉塔 mmproj；可配任意 Qwen3.5-0.8B 基座的文本 GGUF，包括现有 xring-ai1.0 和本次 0.5b/0.8b） |
| `model/xring2/Modelfile.xring-ai2.0-{0.5b,0.8b}` | Ollama Modelfile（FROM 指向 `*-ollama.gguf`，非思考模板）；2026-12-23 已发布 `minecraftcaldson/xring-ai2.0:0.5b` / `:0.8b`（见 `OLLAMA.md`） |
| `models/xring2/{train-0.5b.log,train-0.8b.log,gguf-0.5b-export.log,gguf-0.8b-export.log,mmproj-convert.log}` | 实跑日志 |
| `models/xring2/test-outputs/*.txt` | 测试输出（gitignored） |
| `model/xring2/data/manifest.json` | 数据源/许可/哈希/计数/页面清单（**不 gitignore**，可审计） |
| `model/xring2/data/xring2-*.jsonl`、`data/raw/**` | 数据集与原始缓存（gitignored，约 50 MB JSONL + 缓存） |

### 7.2 测试实测（诚实记录）

运行方式：`run_tests.ps1`（文本用 `llama-cli`，`--reasoning off --reasoning-budget 0`；视觉用
`llama-mtmd-cli --mmproj`）。输出原文在 `models/xring2/test-outputs/`。为了省时只跑了下列几条，
每条 `-MaxTokens` 100–140，不是正式评测：

| 用例 | 实测结果 | 评价 |
| --- | --- | --- |
| `identity_zh`（直接 llama-cli，带 system prompt） | “我是 xring-ai2.0:0.8b，由 XRing 基于 Qwen3.5-0.8B 微调的编程教学助手。” | 基本是 system prompt 的复述；不能证明 LoRA 学到身份 |
| `python_prime_zh`（直接 llama-cli，160 token） | 输出正确的 `is_prime`（试除到 sqrt，处理 2/偶数），**没有给出要求的“讲解”**（可能被长度/停止截断） | 代码正确；教学解释缺失 |
| `ja_python`（120 token） | 日语开头 + 代码，但去重函数错误：`return [item for item in lst if item not in [item for item in lst if item in lst]]`（内层列表包含所有元素，外层条件恒假，实际返回空列表） | **弱**；日语能力/代码正确性都不可靠 |
| `sql_top_en`（140 token） | 输出 `SELECT o.order_id, c.name FROM orders ... ORDER BY o.amount DESC LIMIT 3`，没有 `GROUP BY`/`SUM`，选的是订单不是客户 | **错误**；SQL 能力弱 |
| `html_page_zh`（140 token） | 输出完整 `<!DOCTYPE html><html lang="en">...`，含 `<style>`；已截断 | 基本可用（未检查完整闭合） |
| `vision_zh`（新 GGUF + mmproj，100 token） | “XAI 控制台，用于安装 XAI 桌面应用。” | 粗粒度正确但比基座模型（§5 的 10.6 s/64 token 测试）更简短；没有变差证据，但也说明 0.8B 视觉只是 caption 级 |
| 其余用例（`python_list_zh`、`js_closures_en`、`css_basic_en`、`en_tutorial`） | 未跑（时间盒） | 留给后续 |

**结论**：16 步 LoRA 只是流程验证，**没有带来可信的质量提升**；SQL/日语样例明显弱。
正式使用需要更多步数/样本（GPU 更合适）和系统评测。不要据此认为 `xring-ai2.0` 已可发布。

### 7.3 清理与注意事项

- 已删除：`model/xring2/_ja.parquet`（0 字节）、`model/xring2/_amenokaku.json`（重复副本，
  原始副本在 `data/raw/`）、`analyze_tiers.py` / `show_stats.py` / `write_configs.py` 辅助脚本、
  `.tools/probe_*.py` / `dl_datasets.py` / `doc_slugs.json` 临时探测脚本、`%TEMP%\magicoder_test.bin`。
- 数据集/缓存/模型在 gitignore 范围；`git status` 只应看到 `docs/xring2-plan.md` 与
  `model/xring2/`（未 commit/push）。`model/xring2/research/*.README.md` 是下载的 Qwen3.5
  模型卡（调研留档，未改内容）；如不想入库可删。
- 所有后台任务已结束（训练/导出/测试均退出）；训练进程退出后内存已释放。
- `data/raw/docs/**` 保存了 150 个 HTML 缓存，便于 `--offline` 复跑；约 20–30 MB，已 gitignore。
- `.venv` 里 `requests` 目前 import 失败（缺 `urllib3`）；本次脚本全部用标准库 `urllib`，
  不依赖 requests。曾尝试 `pip install pyarrow beautifulsoup4` 但挂起被终止（两者其实已安装）；
  没有升级/降级训练相关包。若其他任务需要 requests，请单独修复（例如安装 urllib3）。
- Windows PowerShell 5.1 会拦截未签名 `.ps1`（`PSSecurityException`），且会把无 BOM 的 UTF-8
  中文脚本解析乱码；故 `run_tests.ps1` 改成 ASCII、系统提示词外置到 `system_prompt.txt`，
  调用时用 `-ExecutionPolicy Bypass`。`export_gguf.ps1` 在本机因策略未直接执行，GGUF 是用其
  等价的直接 python 命令生成的（见 §4/§8）。

## 8. 复现步骤（最小）

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI
# 1) 数据（需要网络；缓存后 --offline 可复跑）
.venv\Scripts\python.exe model\xring2\build_dataset.py
# 2) 训练 0.8b PoC
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.8b `
  --steps 16 --samples 192 --max-length 192 --grad-accum 4 --threads 8
# 3) 导出 GGUF（Windows 执行策略可能拦截未签名 .ps1，用 -ExecutionPolicy Bypass 或直接调 python）
powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\export_gguf.ps1 `
  -ModelDir .\models\xring2\xring-ai2.0-0.8b `
  -OutFile .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf -OutType q8_0
# 4) 文本/视觉测试
powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\run_tests.ps1 `
  -Gguf .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf
# 5) 视觉 mmproj（若需要重建）
powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\make_mmproj.ps1 `
  -BaseDir .\models\Qwen3.5-0.8B -OutFile .\models\xring2\mmproj-qwen3.5-0.8b.gguf
```
