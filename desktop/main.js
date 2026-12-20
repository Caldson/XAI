const { app, BrowserWindow } = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");
const fs = require("node:fs");

const ROOT = path.resolve(__dirname, "..");
const PORT_CANDIDATES = [4350, 4372, 5050, 8080];
let server = null;
let win = null;

function pickPython() {
  const venv = path.join(ROOT, ".venv", "Scripts", "python.exe");
  return fs.existsSync(venv) ? venv : "python";
}

function startServer(port) {
  const python = pickPython();
  const script = path.join(ROOT, "server", "app.py");
  const child = spawn(python, [script, "--port", String(port)], { cwd: ROOT, windowsHide: true });
  child.stdout.on("data", (chunk) => console.log("[xai-server]", String(chunk).trim()));
  child.stderr.on("data", (chunk) => console.error("[xai-server]", String(chunk).trim()));
  return child;
}

async function waitForServer(port, timeoutMs = 20000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/status`);
      if (response.ok) return true;
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
  return false;
}

async function boot() {
  for (const port of PORT_CANDIDATES) {
    server = startServer(port);
    if (await waitForServer(port)) {
      win = new BrowserWindow({ width: 1280, height: 820, minWidth: 900, minHeight: 600, title: "XAI Desktop", backgroundColor: "#0d1117" });
      win.loadURL(`http://127.0.0.1:${port}/`);
      return;
    }
    server.kill();
    server = null;
  }
  win = new BrowserWindow({ width: 900, height: 600, title: "XAI Desktop" });
  win.loadURL("data:text/html;charset=utf-8," + encodeURIComponent("<h1 style='font-family:sans-serif;padding:40px'>XAI Desktop 启动失败：请确认已安装 Python 依赖（torch / transformers / peft）。</h1>"));
}

app.whenReady().then(boot);
app.on("window-all-closed", () => { if (server) server.kill(); app.quit(); });
app.on("before-quit", () => { if (server) server.kill(); });
