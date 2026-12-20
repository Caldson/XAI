# XAI on Hugging Face

- 模型仓库：<https://huggingface.co/Caldson/xring-ai-0.8b>
- 账号：`Caldson`
- 内容：
  - `model.safetensors`：合并后的 Qwen3.5-0.8B LoRA 模型（约 3.41 GB，fp32）
  - `xring-ai-0.8b-q8_0.gguf`：Q8_0 GGUF（约 801 MB）
  - tokenizer、config、chat template、`Modelfile`
  - `training_log.jsonl`、`xai_training_metadata.json`

## 上传方式

本机 `C:\Users\minec\.cache\huggingface` 目录权限异常，因此使用仓库内的可写目录作为 `HF_HOME`：

```powershell
$env:HF_HOME = "C:\Users\minec\Desktop\项目\GitHub\XAI\.hf_home"
.venv\Scripts\hf.exe auth login
.venv\Scripts\python.exe huggingface\upload.py
```

或设置 `HF_TOKEN` 后直接运行 `upload.py`。脚本会创建/更新 `Caldson/xring-ai-0.8b`，上传模型目录、GGUF 和模型卡。

## 注意

- `huggingface.co` 在本机默认网络不可达；需要开启加速器后才能访问。`hf-mirror.com` 可用于下载，但镜像站不提供网页登录。
- Hugging Face 的 OAuth device 授权码只能使用一次，约 5 分钟过期；授权成功后 Token 会保存在 `HF_HOME\token`。
