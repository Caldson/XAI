# Basic vision path for XRing 2.0 (Qwen3.5 + llama.cpp)

## Finding

Qwen3.5-0.8B / 2B are natively multimodal (`Qwen3_5ForConditionalGeneration`,
`pipeline_tag: image-text-to-text`; config has a 12-layer, 768-hidden vision
tower, `image_token_id=248056`, `vision_start_token_id=248053`). The existing
`xring-ai-0.8b-q8_0.gguf` is a **text-only** export (752M params, no vision
tensors), so it cannot see images on its own.

llama.cpp (local checkout `llama.cpp`, bundled binaries in `.tools/llama`,
build 13638) supports exporting Qwen3.5's vision tower as an **mmproj** GGUF
(`convert_hf_to_gguf.py --mmproj`, projector type `qwen3vl_merger`), and
`llama-mtmd-cli.exe` loads the vision tower separately from the text GGUF.
The vision tower is unchanged by text LoRA training, so an mmproj built from
the base Qwen3.5-0.8B works with fine-tuned text GGUFs of the same base.

## Artifact

`models/xring2/mmproj-qwen3.5-0.8b.gguf` (built from `models/Qwen3.5-0.8B`,
154 tensors, F32, ~207 MB).

Rebuild:

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI
$env:PYTHONPATH = "$PWD\llama.cpp\gguf-py"
.venv\Scripts\python.exe .\llama.cpp\convert_hf_to_gguf.py .\models\Qwen3.5-0.8B `
  --mmproj --outfile .\models\xring2\mmproj-qwen3.5-0.8b.gguf
# or: .\model\xring2\make_mmproj.ps1
```

## Test command and observed result

```powershell
.\.tools\llama\llama-mtmd-cli.exe `
  -m .\models\xring-ai-0.8b-q8_0.gguf `
  --mmproj .\models\xring2\mmproj-qwen3.5-0.8b.gguf `
  --image .\docs\cloud-preview.png `
  -p "请用中文简短描述这张图片的内容。" -n 64 -t 8 --no-warmup
```

Observed (2026-12-23, CPU, image encoding ~10.6 s, `llama-mtmd-cli` printed
`encoding mtmd batch, n_chunks = 1 (done = 1, total = 3)` then
`mtmd batch encoding done in 10634 ms`):

> 这张图片展示了一个名为“XAI控制台”的网页界面，用于管理XAI（Xiaohongshu AI）平台。页面顶部显示了平台名称、模型版本（xring-a1.0.8b）以及云端Base URL。中间部分提供了一键安装XAI

That is a correct high-level description of the screenshot (the model also
briefly mislabeled the model version in its own words, so vision is
usable-but-rough at 0.8B and should be evaluated before product use).

## To use with llama-server (OpenAI-compatible, images via `image_url`)

```powershell
.\.tools\llama\llama-server.exe -m .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf `
  --mmproj .\models\xring2\mmproj-qwen3.5-0.8b.gguf `
  --host 127.0.0.1 --port 8090 --ctx-size 4096 --jinja --reasoning off --reasoning-budget 0
```

Send `messages[].content` as an array with `{"type":"text",...}` and
`{"type":"image_url","image_url":{"url":"data:image/png;base64,..."}}`.
This local server path was not exercised in the time-box (the mtmd CLI path
above was); verify before wiring it into the cloud Worker.

## Blockers / what remains

1. **Ollama**: `Modelfile` has no standard field for an mmproj file. Ollama's
   Qwen3.5 vision support (and whether `FROM` + `mmproj` can be packaged) was
   not verified; use llama.cpp/llama-server for vision for now.
2. **Cloud / Worker**: `worker/index.js` currently forwards text-only chat to
   the upstream; it has no image passthrough. Product image recognition needs
   a Worker change (image upload / base64 forwarding), not just a model file.
3. **Build**: requires a llama.cpp build with Qwen3.5 mmproj support (the
   local checkout + `.tools/llama` build 13638 work). Older binaries may fail
   with an unknown projector.
4. **Quality**: 0.8B vision is a rough captioner; the 2B base should be
   better. No benchmark was run; only one screenshot test.
5. **Context**: images consume many tokens (default capped at 2116 tokens by
   llama.cpp; `--image-max-tokens` to raise), which matters for a 0.8B
   deployment.
