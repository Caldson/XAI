# XRing 2.0 / Coder 1.0 — data, scripts, configs

Next-generation model family for XAI: `xring-ai2.0:0.5b`, `xring-ai2.0:0.8b`,
`xring-ai2.0:1b`, `xring-ai-coder1.0`.

> These are **product-tier names**, not real parameter counts. Qwen3.5 has no
> 0.5B or 1B instruct model, so `0.5b` maps to Qwen3.5-0.8B and `1b` /
> `coder` map to Qwen3.5-2B. See `docs/xring2-plan.md` for the full mapping,
> findings and limitations.

Everything here is additive: the existing `xring-ai1.0:0.8b` assets and the
Lead-owned files are untouched. Datasets are under `model/xring2/data/`
(gitignored), artifacts under `models/xring2/` (gitignored).

## Layout

| Path | Purpose |
| --- | --- |
| `build_dataset.py` | Reproducible build of tiered en/zh/ja programming-tutorial + code-instruction JSONL. Downloads and caches raw sources, emits `data/xring2-{basic,medium,most,coder}.jsonl` and `data/manifest.json`. |
| `configs/*.json` | One training config per target model (base, dataset tier, LR, steps, dtype, output dir). |
| `train_xring2.py` | Pure PyTorch + transformers CPU LoRA trainer (no peft). Loads config, trains on a tier, merges LoRA, saves a full HF model (vision tower kept). |
| `export_gguf.ps1` | Convert a merged HF dir to GGUF (q8_0 etc.) with the local `llama.cpp` checkout. |
| `make_mmproj.ps1` | Export the Qwen3.5 vision tower as an `mmproj` GGUF so text GGUF + image input works. |
| `run_tests.ps1` / `test_prompts.json` | Test matrix (zh/en/ja Python/JS/HTML/CSS/SQL + vision) run against a local GGUF. |
| `Modelfile.xring-ai2.0-0.5b`, `Modelfile.xring-ai2.0-0.8b` | Ollama Modelfiles for the published 0.5b/0.8b tags; `FROM` points at the non-thinking `*-ollama.gguf` copies. |
| `vision/README.md` | Vision prototype notes and the exact test command/result. |

## Quick start

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI

# 1. Build data (cached; add --offline to skip network, --full-coder to include all 75k Magicoder rows)
.venv\Scripts\python.exe model\xring2\build_dataset.py

# 2. Train one target (0.8B base; fp32 CPU; small PoC)
.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 0.8b
#    quick smoke: --steps 16 --samples 192 --max-length 192 --threads 8

# 3. Export GGUF (scripts need -ExecutionPolicy Bypass if your policy blocks unsigned scripts)
powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\export_gguf.ps1 `
    -ModelDir .\models\xring2\xring-ai2.0-0.8b `
    -OutFile .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf -OutType q8_0
#    equivalent direct call:
#    $env:PYTHONPATH="$PWD\llama.cpp\gguf-py"
#    .venv\Scripts\python.exe .\llama.cpp\convert_hf_to_gguf.py .\models\xring2\xring-ai2.0-0.8b `
#      --outfile .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf --outtype q8_0

# 4. Ollama（非思考打包）：先复制并移除内嵌 thinking 模板，再在 model\xring2 下 create
.venv\Scripts\python.exe model\make_ollama_gguf.py `
    --input models/xring2/xring-ai2.0-0.8b-q8_0.gguf `
    --output models/xring2/xring-ai2.0-0.8b-q8_0-ollama.gguf
.venv\Scripts\python.exe model\make_ollama_gguf.py `
    --input models/xring2/xring-ai2.0-0.5b-q8_0.gguf `
    --output models/xring2/xring-ai2.0-0.5b-q8_0-ollama.gguf
cd model\xring2
ollama create xring-ai2.0:0.8b -f Modelfile.xring-ai2.0-0.8b
ollama create xring-ai2.0:0.5b -f Modelfile.xring-ai2.0-0.5b
cd ..\..

# 5. Test
powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\run_tests.ps1 `
    -Gguf .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf
```

> Do **not** import the raw `*-q8_0.gguf` directly into Ollama: its embedded
> Qwen3.5 chat template advertises thinking, so Ollama prefers it over the
> Modelfile TEMPLATE (`ollama show` would list `thinking`; OpenAI-compatible
> `/v1/chat/completions` would return empty `content` with the answer in
> `reasoning_content`). The `*-ollama.gguf` copy removes that template.

## Ollama registry status (2026-12-23)

Published (user-authorized) from the fixed non-thinking packages:

| Registry tag | Source local tag | Model layer |
| --- | --- | --- |
| `minecraftcaldson/xring-ai2.0:0.5b` | `xring-ai2.0:0.5b` | `sha256:c34259f48305…` (811,833,408 B) |
| `minecraftcaldson/xring-ai2.0:0.8b` | `xring-ai2.0:0.8b` | `sha256:f3e8460a3d95…` (811,833,408 B) |

Verification:
- `ollama show` for both local and pulled registry tags: `template source go_template`, Capabilities = **`completion` only** (no `thinking`).
- `/api/chat` and `/v1/chat/completions` return non-empty `content` and empty `thinking` / `reasoning_content`; 0.8b identity reply: `我是 XRing AI 2.0 (xring-ai2.0:0.8b)，由 XRing 基于 Qwen3.5-0.8B 微调的编程教学助手。`
- `ollama run minecraftcaldson/xring-ai2.0:0.8b --nowordwrap "用一句话介绍你自己。"` prints the final answer directly (no `Thinking Process`).
- Local `minecraftcaldson/*` tags were removed and re-pulled from the registry
  successfully; registry manifest model-layer digests match the local tags.
- **Beta / PoC, not converged**: 16-step CPU LoRA on 180 (0.5b, basic tier) /
  130 (0.8b, medium tier) examples; quality is unstable (see
  `docs/xring2-plan.md` §7.2). Both tags are actually Qwen3.5-0.8B (752.39M
  params) — `0.5b`/`0.8b` are product tier names, not parameter counts.
- `xring-ai2.0:1b` / `xring-ai-coder1.0`: **not trained, no weights, not
  published**. Only `configs/1b.json` exists. Full reasoning, steps and
  memory/time estimates are in `OLLAMA.md` (2B base needed).

`1b` / `coder` are **not trained and not published** (no weights, no GGUF, no
Ollama tag; `models/Qwen3.5-2B` is not present). To build them, download
Qwen3.5-2B first (about 4 GB bf16):

```powershell
.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3.5-2B', local_dir='models/Qwen3.5-2B')"
```

Then `train_xring2.py --profile 1b` (config: 24 steps, 1024 samples,
max_length 320, bf16). Estimate ≥8–12 GB free RAM for 2B bf16 and roughly
25–40+ min on CPU for 24 steps; publish steps (GGUF → `make_ollama_gguf.py` →
Modelfile → `ollama cp`/`ollama push`) are listed in `OLLAMA.md`. Do not
re-label 0.8b weights as 1b.

## Data sources and licenses

Check `data/manifest.json` for exact row counts, URLs, SHA-256 and page lists.

| Source | Lang | License | Tier use |
| --- | --- | --- | --- |
| Python docs tutorial | en/zh/ja | PSF-2.0 | all tiers, page-rank/length gated |
| MDN JS Guide, HTML & CSS learning modules | en/zh/ja | CC-BY-SA-2.5 | all tiers, page-rank/length gated |
| CodeAlpaca-20k | en | CC-BY-4.0 | basic 1.5k / medium 5k / most 15k / coder all 20k |
| Magicoder OSS-Instruct-75K | en | MIT | coder only (8k sample; `--full-coder` for all). **Not in the built files** — download failed; builder picks it up automatically if present. |
| Amenokaku-Code-Instruct | ja | per-row: MIT/Apache-2.0/Unlicense only | basic 600 / medium 1.2k / most 3k / coder 2.7k |
| shibing624/alpaca-zh (existing local file) | zh | CC-BY-4.0 | general, basic 1k / medium 1.5k / most 3k / coder 4k |

Attribution/share-alike notes for CC-BY and CC-BY-SA sources are in
`docs/xring2-plan.md`.

## Current artifacts (2026-12-23)

- `models/xring2/xring-ai2.0-0.5b/` and `xring-ai2.0-0.5b-q8_0.gguf` — 16-step CPU LoRA PoC on the basic tier (180 examples, 332.5 s, final loss 1.2313), merged HF format (3,412,002,208 B) + Q8_0 GGUF (811,841,216 B).
- `models/xring2/xring-ai2.0-0.8b/` — trained 16-step CPU LoRA PoC (Qwen3.5-0.8B + medium tier, 130 examples, fp32, 393.7 s), merged HF format, `model.safetensors` 3,412,002,208 bytes.
- `models/xring2/xring-ai2.0-0.8b-q8_0.gguf` — 811,841,216-byte Q8_0 text GGUF.
- `models/xring2/mmproj-qwen3.5-0.8b.gguf` — 207,345,952-byte vision projector (Qwen3.5-0.8B); tested with the existing xring-ai1.0 GGUF and with the new 0.8b GGUF.
- `models/xring2/test-outputs/` — selected test outputs. **Honest status: the 16-step PoCs did not produce reliable quality** (identity mirrors the system prompt, Python prime code is correct but no explanation, Japanese dedupe and SQL top-3 answers are wrong, HTML page is basic, vision is a terse caption). See `docs/xring2-plan.md` §7.2.
- `models/xring2/xring-ai2.0-0.5b-q8_0-ollama.gguf`, `models/xring2/xring-ai2.0-0.8b-q8_0-ollama.gguf` — Ollama-specific copies (811,833,408 B; embedded `tokenizer.chat_template` removed, weights unchanged). Raw `*-q8_0.gguf` files are untouched.
- **Published to Ollama registry** (2026-12-23): `minecraftcaldson/xring-ai2.0:0.5b` and `minecraftcaldson/xring-ai2.0:0.8b`, both non-thinking (`completion` only). `ollama run` and both API endpoints verified; see the Ollama registry status section above and `OLLAMA.md`.
- `xring-ai2.0:1b` / `xring-ai-coder1.0`: **not trained, not published**; configs + data only (Qwen3.5-2B was not downloaded and not trained).
- Nothing published to Hugging Face. Scripts, configs, manifest and docs are committed in the XAI repo; model weights / datasets remain gitignored.
