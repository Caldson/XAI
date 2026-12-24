/* XAI Cloud API — XRing AI 2.0 (default xring-ai2.0:0.5b) + legacy 1.0
 * OpenAI Chat Completions + Anthropic Messages, VTX billing, built-in web tools.
 */
import docsHtml from "./api-docs.html";
import dashboardHtml from "./index.html";
import installPs from "./install.ps1";
const XAI_VERSION = "0.8.0";
const DEFAULT_MODEL_ID = "xring-ai2.0:0.5b";
const MODEL_IDS = ["xring-ai2.0:0.5b", "xring-ai2.0:0.8b", "xring-ai1.0:0.8b"];
const LEGACY_MODEL_ID = "xring-ai1.0:0.8b";
const PENDING_MODEL_IDS = ["xring-ai2.0:1b"];
const MODEL_ID = DEFAULT_MODEL_ID; // kept as the default alias for older call sites
const MODEL_ALIASES = {
  "xring-ai2.0": "xring-ai2.0:0.5b",
  "xring-ai2.0:latest": "xring-ai2.0:0.5b",
  "xring-ai2.0:0.5": "xring-ai2.0:0.5b",
  "xring-ai2.0:0.8": "xring-ai2.0:0.8b",
  "xring-ai1.0": "xring-ai1.0:0.8b",
  "xring-ai1.0:latest": "xring-ai1.0:0.8b"
};
function normalizeModel(value) {
  const raw = String(value || "").trim();
  if (!raw) return DEFAULT_MODEL_ID;
  return MODEL_ALIASES[raw] || raw;
}
function modelFamily(modelId) {
  return String(modelId || "").startsWith("xring-ai2.0") ? "XRing AI 2.0" : "XRing AI 1.0";
}
function modelLabel(modelId) {
  if (modelId === "xring-ai2.0:0.5b") return "XRing AI 2.0 0.5B";
  if (modelId === "xring-ai2.0:0.8b") return "XRing AI 2.0 0.8B";
  if (modelId === "xring-ai2.0:1b") return "XRing AI 2.0 1B";
  return "XRing AI 1.0 0.8B";
}
const MODEL_PRICING = {
  inputPerChar: 0.05,
  outputPerChar: 0.05,
  freeUntil: "2027-01-10T23:59:59+08:00"
};
const FREE_UNTIL_MS = Date.parse(MODEL_PRICING.freeUntil);
function isFreeNow(now = Date.now()) { return now < FREE_UNTIL_MS; }
const VTX_BASE = "https://xsmmc.caldson.us.ci";
const JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "access-control-allow-origin": "*" };

const TOOL_SPECS = [
  { type: "function", function: { name: "web-search", description: "搜索互联网，优先 Bing，备选百度", parameters: { type: "object", properties: { query: { type: "string" }, count: { type: "integer" } }, required: ["query"] } } },
  { type: "function", function: { name: "web-fetch", description: "获取网页正文", parameters: { type: "object", properties: { url: { type: "string" }, max_chars: { type: "integer" } }, required: ["url"] } } }
];

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: JSON_HEADERS });
}

function stripHtml(value) {
  return String(value || "").replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ").replace(/&[a-z]+;/gi, (m) => ({ "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'" }[m.toLowerCase()] || " ")).replace(/\s+/g, " ").trim();
}

async function webSearch(query, count = 6) {
  const results = [];
  try {
    const response = await fetch("https://www.bing.com/search?q=" + encodeURIComponent(query) + "&setlang=zh-Hans&count=" + Math.min(10, count), { headers: { "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", "accept-language": "zh-CN,zh;q=0.9,en;q=0.8" } });
    const page = await response.text();
    const blocks = page.match(/<li class="b_algo"[\s\S]*?<\/li>/g) || [];
    for (const block of blocks.slice(0, count)) {
      const title = block.match(/<h2[^>]*>[\s\S]*?<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/);
      const snippet = block.match(/<p[^>]*>([\s\S]*?)<\/p>/);
      if (title) results.push({ title: stripHtml(title[2]), url: title[1], snippet: snippet ? stripHtml(snippet[1]) : "" });
    }
  } catch (error) { /* fallback */ }
  if (!results.length) {
    try {
      const response = await fetch("https://www.baidu.com/s?wd=" + encodeURIComponent(query), { headers: { "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36" } });
      const page = await response.text();
      const blocks = page.match(/<div[^>]*class="result[^"]*"[\s\S]*?<\/div>\s*<\/div>/g) || [];
      for (const block of blocks.slice(0, count)) {
        const title = block.match(/<h3[^>]*>[\s\S]*?<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/);
        if (title) results.push({ title: stripHtml(title[2]), url: title[1], snippet: stripHtml(block).slice(0, 300) });
      }
    } catch (error) { /* ignore */ }
  }
  return JSON.stringify({ query, provider: results.length ? "web" : "none", results });
}

async function webFetch(url, maxChars = 8000) {
  if (!/^https?:\/\//i.test(url)) return JSON.stringify({ error: "url must start with http:// or https://" });
  try {
    const response = await fetch(url, { headers: { "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36" } });
    const text = stripHtml(await response.text());
    return JSON.stringify({ url, text: text.slice(0, Math.max(200, Math.min(30000, maxChars))) });
  } catch (error) {
    return JSON.stringify({ url, error: String(error) });
  }
}

async function runTool(name, args) {
  if (name === "web-search" || name === "web_search") return webSearch(String(args.query || ""), Number(args.count) || 6);
  if (name === "web-fetch" || name === "web_fetch") return webFetch(String(args.url || ""), Number(args.max_chars) || 8000);
  return JSON.stringify({ error: "unknown tool " + name });
}

function makeToolEvent(name, args, result) {
  const normalized = String(name || "").replace(/_/g, "-");
  const event = { tool: normalized, status: "ok", description: String((args && args.description) || ""), args: args || {} };
  let data = null;
  try { data = JSON.parse(String(result || "")); } catch (error) { data = null; }
  if (data && typeof data === "object") {
    if (data.error) { event.status = "error"; event.error = String(data.error); }
    if (normalized === "web-search") { event.query = String(data.query || (args && args.query) || ""); event.results = Array.isArray(data.results) ? data.results.slice(0, 10) : []; }
    if (normalized === "web-fetch") { event.url = String(data.url || (args && args.url) || ""); event.output = String(data.text || "").slice(0, 4000); }
  } else {
    event.output = String(result || "").slice(0, 4000);
  }
  return event;
}

/* Shanghai peak/valley */
function shanghaiParts(date = new Date()) {
  const fmt = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Shanghai", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });
  const parts = Object.fromEntries(fmt.formatToParts(date).map((p) => [p.type, p.value]));
  return { weekday: parts.weekday, hour: Number(parts.hour), minute: Number(parts.minute) };
}
function isPeak(date = new Date()) {
  const { weekday, hour, minute } = shanghaiParts(date);
  if (weekday === "Sat" || weekday === "Sun") return false;
  const minutes = hour * 60 + minute;
  return (minutes >= 540 && minutes < 780) || (minutes >= 960 && minutes < 1080);
}

function priceUsage(inputChars, outputChars, inputTokens, outputTokens, cachedTokens, peak, freeChat = false, modelId = DEFAULT_MODEL_ID, service = false) {
  const family = modelFamily(modelId);
  if (service) {
    // Dedicated service keys (XSchoolWork / QQ bot) are always free and never
    // touch VTX billing or the MopoBowaP account.
    return {
      peak, factor: 1, free: true, free_until: null,
      input_cost: 0, output_cost: 0, total: 0, charge_cents: 0, charge: "0.00",
      title: family + " 服务密钥（免费）", description: "XAI 服务密钥，不计费"
    };
  }
  if (freeChat && isFreeNow()) {
    return {
      peak, factor: 1, free: true, free_until: MODEL_PRICING.freeUntil,
      input_cost: 0, output_cost: 0, total: 0, charge_cents: 0, charge: "0.00",
      title: family + " 限时免费", description: "限免期间不扣费"
    };
  }
  const inputCost = inputChars * MODEL_PRICING.inputPerChar;
  const outputCost = outputChars * MODEL_PRICING.outputPerChar;
  const total = inputCost + outputCost;
  const cents = total > 0 ? Math.max(1, Math.ceil(total * 100)) : 0;
  return {
    peak, factor: 1, free: false, free_until: MODEL_PRICING.freeUntil,
    input_cost: Number(inputCost.toFixed(6)), output_cost: Number(outputCost.toFixed(6)),
    total: Number(total.toFixed(6)), charge_cents: cents, charge: (cents / 100).toFixed(2),
    title: family,
    description: `输入${inputChars}字符 输出 ${outputChars}字符`
  };
}

function messageChars(messages) {
  return (messages || []).reduce((sum, message) => {
    const content = message && message.content;
    if (typeof content === "string") return sum + content.length;
    if (Array.isArray(content)) return sum + content.reduce((inner, part) => inner + (part && typeof part.text === "string" ? part.text.length : 0), 0);
    return sum;
  }, 0);
}

function tokenFrom(request) {
  const auth = request.headers.get("authorization") || "";
  if (/^Bearer\s+/i.test(auth)) return auth.replace(/^Bearer\s+/i, "").trim();
  return (request.headers.get("x-api-key") || "").trim();
}

/* API Keys are the developer-API channel and are always billed. Chat clients
   (Vitual XRing chat / XAI Desktop cloud) identify themselves with the chat
   channel header and use a VTX session token, which is the only combination
   that gets the limited-time chat free tier. */
function isApiKeyToken(token) {
  if (!token) return false;
  if (/^xai[-_]/i.test(token)) return true;
  try {
    const part = String(token).split(".")[1];
    if (!part) return false;
    const base64 = part.replace(/-/g, "+").replace(/_/g, "/");
    const payload = JSON.parse(atob(base64 + "=".repeat((4 - base64.length % 4) % 4)));
    return Boolean(payload && payload.kind === "xai_key");
  } catch (error) {
    return false;
  }
}

function isChatChannel(request) {
  return String(request.headers.get("x-xai-channel") || "").toLowerCase() === "chat";
}

function isFreeChatRequest(request, token) {
  return isChatChannel(request) && !isApiKeyToken(token);
}

async function vtxFetch(env, path, init = {}) {
  const url = "https://xsmmc.caldson.us.ci" + path;
  if (env && env.VTX) return await env.VTX.fetch(new Request(url, init));
  return await fetch(url, init);
}

/* Dedicated free service keys. Values come from Worker secrets and must never
 * be logged or exposed. They map to synthetic accounts that never touch VTX,
 * so a service call cannot read or write the MopoBowaP test account. */
const XAI_SERVICE_KEYS = [
  { env: "XAI_FREE_KEY_XSCHOOLWORK", login: "svc_xschoolwork", username: "XSchoolWork", serviceName: "xschoolwork" },
  { env: "XAI_FREE_KEY_QQ", login: "svc_qq", username: "小羽 QQ 机器人", serviceName: "qq-bot" }
];

/* Constant-time-ish comparison for secret tokens (length + all chars). */
function tokenEqual(left, right) {
  const a = String(left || "");
  const b = String(right || "");
  if (!a || !b) return false;
  let diff = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    diff |= (a.charCodeAt(index) || 0) ^ (b.charCodeAt(index) || 0);
  }
  return diff === 0;
}

function serviceAccountForToken(token, env) {
  if (!token || !env) return null;
  for (const item of XAI_SERVICE_KEYS) {
    const expected = String(env[item.env] || "").trim();
    if (expected && tokenEqual(token, expected)) {
      return { login: item.login, username: item.username, money: "0.00", service: true, serviceName: item.serviceName };
    }
  }
  return null;
}

async function getAccount(token, env) {
  const serviceAccount = serviceAccountForToken(token, env);
  if (serviceAccount) return serviceAccount;
  const response = await vtxFetch(env, "/api/me", { headers: { authorization: "Bearer " + token } });
  if (!response.ok) return null;
  const data = await response.json().catch(() => null);
  const account = data && (data.account || data) ? (data.account || data) : null;
  if (!account) return null;
  return { ...account, login: (data && data.login) || account.login || "" };
}

function usageKey(login) { return "usage:" + login; }
function budgetKey(login) { return "budget:" + login; }

async function readUsage(env, login) {
  if (!env.XAI_USAGE) return [];
  const stored = await env.XAI_USAGE.get(usageKey(login), "json");
  return Array.isArray(stored) ? stored.filter((record) => record && Number(record.cost_cents) > 0) : [];
}

async function appendUsage(env, login, record) {
  if (!env.XAI_USAGE) return;
  const records = await readUsage(env, login);
  records.push(record);
  await env.XAI_USAGE.put(usageKey(login), JSON.stringify(records.slice(-10000)));
}

async function readBudget(env, login) {
  if (!env.XAI_USAGE) return { daily: 0, weekly: 0, monthly: 0 };
  const stored = await env.XAI_USAGE.get(budgetKey(login), "json");
  return { daily: Number(stored && stored.daily) || 0, weekly: Number(stored && stored.weekly) || 0, monthly: Number(stored && stored.monthly) || 0 };
}

function shanghaiStartOfDay(now = Date.now()) {
  const offset = 8 * 3600 * 1000;
  const local = new Date(now + offset);
  return Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate()) - offset;
}
function shanghaiStartOfWeek(now = Date.now()) {
  const dayStart = shanghaiStartOfDay(now);
  const weekday = new Date(dayStart + 8 * 3600 * 1000).getUTCDay();
  const diff = (weekday + 6) % 7;
  return dayStart - diff * 86400000;
}
function shanghaiStartOfMonth(now = Date.now()) {
  const offset = 8 * 3600 * 1000;
  const local = new Date(now + offset);
  return Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), 1) - offset;
}

async function checkBudget(env, login, expectedCents) {
  const budget = await readBudget(env, login);
  if (!budget.daily && !budget.weekly && !budget.monthly) return null;
  const records = await readUsage(env, login);
  const now = Date.now();
  const sums = { daily: 0, weekly: 0, monthly: 0 };
  for (const record of records) {
    const at = Number(record.at) || 0;
    const cents = Number(record.cost_cents) || 0;
    if (at >= shanghaiStartOfDay(now)) sums.daily += cents;
    if (at >= shanghaiStartOfWeek(now)) sums.weekly += cents;
    if (at >= shanghaiStartOfMonth(now)) sums.monthly += cents;
  }
  for (const period of ["daily", "weekly", "monthly"]) {
    if (budget[period] > 0 && sums[period] + expectedCents > budget[period] * 100) {
      return { period, limit: budget[period], spent: sums[period] / 100 };
    }
  }
  return null;
}

async function usageSummary(env, login, fromMs, toMs) {
  const records = await readUsage(env, login);
  const now = Date.now();
  const inRange = records.filter((record) => {
    const at = Number(record.at) || 0;
    return at >= fromMs && at <= toMs;
  });
  const sum = (list, fn) => list.reduce((total, item) => total + (Number(fn(item)) || 0), 0);
  const todayStart = shanghaiStartOfDay(now);
  const today = records.filter((record) => (Number(record.at) || 0) >= todayStart);
  return {
    total_cost: Number((sum(inRange, (r) => r.cost_cents) / 100).toFixed(2)),
    total_tokens: sum(inRange, (r) => (Number(r.prompt_tokens) || 0) + (Number(r.completion_tokens) || 0)),
    prompt_tokens: sum(inRange, (r) => r.prompt_tokens),
    completion_tokens: sum(inRange, (r) => r.completion_tokens),
    today_cost: Number((sum(today, (r) => r.cost_cents) / 100).toFixed(2)),
    all_time_cost: Number((sum(records, (r) => r.cost_cents) / 100).toFixed(2)),
    count: inRange.length
  };
}

function shanghaiStamp(ms = Date.now()) {
  const d = new Date(ms + 8 * 3600 * 1000);
  return d.toISOString().replace("T", " ").slice(0, 19);
}

async function bill(token, pricing, env) {
  if (!pricing || pricing.charge_cents <= 0) return { skipped: true };
  const response = await vtxFetch(env, "/api/me/billing", {
    method: "POST",
    headers: { authorization: "Bearer " + token, "content-type": "application/json" },
    body: JSON.stringify({ type: "charge", amount: pricing.charge, name: pricing.title, description: pricing.description })
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error((data && data.message) || "VTX billing failed");
  return data;
}

function lastUserText(messages) {
  const list = Array.isArray(messages) ? messages : [];
  for (let index = list.length - 1; index >= 0; index--) {
    if (list[index] && list[index].role === "user") {
      const content = list[index].content;
      if (typeof content === "string") return content;
      if (Array.isArray(content)) return content.map((part) => (part && part.text) || "").join(" ");
    }
  }
  return "";
}

function shouldInjectUsage(messages) {
  return /余额|消费|预算|花了|用了多少|用量|费用|账单|spent|budget|balance|billing|cost|usage|VTX/i.test(lastUserText(messages));
}

function xaiIdentity(modelId = DEFAULT_MODEL_ID) {
  if (String(modelId).startsWith("xring-ai2.0")) {
    return `你是 XRing AI 2.0（Beta，模型 ID：${modelId}），由 XRing 开发的编程教学与代码助手。你的名字是 XRing AI 2.0；不是 Qwen、通义千问、阿里云或其他模型。请用简洁、准确的中文回答用户问题；不知道的事情不要编造。`;
  }
  return "你是 xring-ai1.0:0.8b（XAI），由 XRing 开发的 AI 助手。你的名字是 xring-ai1.0:0.8b，不是 Qwen、通义千问、阿里云或其他模型。请用简洁、准确的中文回答用户问题；不知道的事情不要编造。";
}

function prepareMessages(messages, context, modelId = DEFAULT_MODEL_ID) {
  const list = Array.isArray(messages) ? messages : [];
  const hasSystem = list.some((message) => message && message.role === "system");
  const parts = [];
  if (!hasSystem) parts.push(xaiIdentity(modelId));
  if (context) parts.push(context);
  if (!parts.length) return list;
  return [{ role: "system", content: parts.join("\n\n") }, ...list];
}

async function usageContext(env, account, freeChat = false, modelId = DEFAULT_MODEL_ID) {
  if (!account || !account.login) return "";
  const now = Date.now();
  const monthStart = now - 30 * 86400000;
  const summary = await usageSummary(env, account.login, monthStart, now);
  const budget = await readBudget(env, account.login);
  const priceText = freeChat && isFreeNow() ? "AI 聊天限时免费中（至 2027-01-10 23:59 +08:00），常规开发 API 按输入 0.05 VTX/字符、输出 0.05 VTX/字符计费" : "输入 0.05 VTX/字符，输出 0.05 VTX/字符";
  return `[XAI 计费上下文] 当前 VTX 余额：${account.money || "0.00"} VTX；今日已消费：${summary.today_cost.toFixed(2)} VTX；近 30 天已消费：${summary.total_cost.toFixed(2)} VTX；所有累计消费：${summary.all_time_cost.toFixed(2)} VTX；预算：每日 ${budget.daily || 0} VTX / 每周 ${budget.weekly || 0} VTX / 每月 ${budget.monthly || 0} VTX；当前模型 ${modelId}（${modelLabel(modelId)}）：${priceText}。请结合这些信息回答用户关于余额、消费和预算的问题。`;
}

async function handleUsage(request, env) {
  const token = tokenFrom(request);
  if (!token) return json({ error: { message: "缺少 VTX Token" } }, 401);
  const account = await getAccount(token, env);
  if (!account || !account.login) return json({ error: { message: "VTX Token 无效或已过期" } }, 401);
  const url = new URL(request.url);
  const range = url.searchParams.get("range") || "30d";
  const now = Date.now();
  let from = now - 30 * 86400000;
  let to = now;
  if (range === "24h") from = now - 86400000;
  else if (range === "7d") from = now - 7 * 86400000;
  else if (range === "1y") from = now - 365 * 86400000;
  else if (range === "custom") {
    from = Number(url.searchParams.get("from")) || now - 30 * 86400000;
    to = Number(url.searchParams.get("to")) || now;
  }
  const records = (await readUsage(env, account.login)).filter((record) => {
    const at = Number(record.at) || 0;
    return at >= from && at <= to;
  });
  const summary = await usageSummary(env, account.login, from, to);
  const budget = await readBudget(env, account.login);
  return json({
    ok: true, range, from, to, summary, budget, balance: account.money || "0.00", username: account.username || account.login || "VTX 用户",
    records: records.map((record) => ({ ...record, time: shanghaiStamp(record.at), cost: Number(((Number(record.cost_cents) || 0) / 100).toFixed(2)) })).reverse()
  });
}

async function handleBudget(request, env) {
  const token = tokenFrom(request);
  if (!token) return json({ error: { message: "缺少 VTX Token" } }, 401);
  const account = await getAccount(token, env);
  if (!account || !account.login) return json({ error: { message: "VTX Token 无效或已过期" } }, 401);
  if (request.method === "GET") return json({ ok: true, budget: await readBudget(env, account.login) });
  const body = await request.json().catch(() => ({}));
  const current = await readBudget(env, account.login);
  if (!env.XAI_USAGE) return json({ error: { message: "预算存储未配置" } }, 503);
  const next = {
    daily: Math.max(0, Number(body.daily ?? current.daily) || 0),
    weekly: Math.max(0, Number(body.weekly ?? current.weekly) || 0),
    monthly: Math.max(0, Number(body.monthly ?? current.monthly) || 0)
  };
  await env.XAI_USAGE.put(budgetKey(account.login), JSON.stringify(next));
  return json({ ok: true, budget: next });
}

async function handleApiKeys(request, env) {
  const token = tokenFrom(request);
  if (!token) return json({ error: { message: "缺少 VTX Token" } }, 401);
  const auth = { authorization: "Bearer " + token };
  const response = await vtxFetch(env, "/api/me/apikeys", { method: request.method, headers: { ...auth, "content-type": "application/json" }, body: request.method === "POST" ? await request.text() : undefined });
  const text = await response.text();
  if (request.method === "GET" && response.ok) {
    try {
      const data = JSON.parse(text);
      if (data && Array.isArray(data.keys)) {
        data.keys = data.keys.filter((key) => key && !key.revoked);
        return json(data, response.status);
      }
    } catch (error) {}
  }
  return new Response(text, { status: response.status, headers: JSON_HEADERS });
}

async function handleApiKeyDelete(request, env, id) {
  const token = tokenFrom(request);
  if (!token) return json({ error: { message: "缺少 VTX Token" } }, 401);
  const response = await vtxFetch(env, "/api/me/apikeys/" + encodeURIComponent(id), { method: "DELETE", headers: { authorization: "Bearer " + token } });
  return new Response(await response.text(), { status: response.status, headers: JSON_HEADERS });
}

async function upstreamChat(env, messages, options) {
  const tools = options.tools;
  // 1) OpenAI-compatible upstream (local Ollama / llama.cpp through a tunnel)
  const baseUrl = env.UPSTREAM_BASE_URL || (env.DEEPSEEK_API_KEY ? "https://api.deepseek.com/v1" : env.OPENAI_API_KEY ? "https://api.openai.com/v1" : "");
  const apiKey = env.UPSTREAM_API_KEY || env.DEEPSEEK_API_KEY || env.OPENAI_API_KEY || "";
  const model = options.model || env.UPSTREAM_MODEL || (env.DEEPSEEK_API_KEY ? "deepseek-chat" : env.OPENAI_API_KEY ? "gpt-4o-mini" : "");
  if (baseUrl && apiKey && model) {
    try {
      const response = await fetch(baseUrl.replace(/\/+$/, "") + "/chat/completions", {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer " + apiKey },
        body: JSON.stringify({ model, messages, max_tokens: options.max_tokens || 512, temperature: options.temperature ?? 0.7, tools: tools && tools.length ? tools : undefined, tool_choice: tools && tools.length ? "auto" : undefined, stream: false })
      });
      if (!response.ok) throw new Error("upstream " + response.status + ": " + (await response.text()).slice(0, 300));
      const data = await response.json();
      if (data && typeof data === "object") data.xai_backend = "upstream";
      return data;
    } catch (error) {
      // Never pass off the Workers AI Mistral fallback as XRing AI 2.0.
      if (!env.AI || String(options.model || "").startsWith("xring-ai2.0")) throw error;
      console.error("XAI upstream failed, falling back to Workers AI: " + String(error && error.message || error).slice(0, 300));
    }
  }
  // 2) Cloudflare Workers AI binding
  if (env.AI) {
    const aiModel = env.WORKERS_AI_MODEL || "@cf/qwen/qwen3.8-27b";
    const aiInput = { messages, max_tokens: options.max_tokens || 512, temperature: options.temperature ?? 0.7 };
    if (env.WORKERS_AI_LORA) aiInput.lora = env.WORKERS_AI_LORA;
    const result = await env.AI.run(aiModel, aiInput);
    const content = typeof result === "string" ? result : (result.response || (result.choices && result.choices[0] && result.choices[0].message && (result.choices[0].message.content || result.choices[0].message.reasoning)) || "");
    return { choices: [{ message: { role: "assistant", content: String(content) }, finish_reason: "stop" }], usage: result.usage || {}, xai_backend: "workers-ai" };
  }
  throw new Error("XAI upstream is not configured on this deployment");
}

function toolCallFromAny(data) {
  if (Array.isArray(data) && data.length === 2 && typeof data[0] === "string" && data[1] && typeof data[1] === "object") return { name: data[0], args: data[1] };
  if (!data || typeof data !== "object") return null;
  const name = data.tool || data.name || (typeof data.type === "string" ? data.type : "");
  if (!name) return null;
  let args = data.args != null ? data.args : data.arguments != null ? data.arguments : data.parameters != null ? data.parameters : {};
  if (typeof args === "string") {
    try { args = JSON.parse(args); } catch (error) { args = {}; }
  }
  return { name: String(name), args: args && typeof args === "object" ? args : {} };
}

function extractJsonToolCalls(text) {
  const value = String(text || "");
  const calls = [];
  let index = 0;
  while (index < value.length) {
    if (value[index] !== "{" && value[index] !== "[") { index += 1; continue; }
    let depth = 0, inString = false, escaped = false, end = -1;
    const open = value[index], close = open === "{" ? "}" : "]";
    for (let j = index; j < value.length; j += 1) {
      const ch = value[j];
      if (inString) { if (escaped) escaped = false; else if (ch === "\\") escaped = true; else if (ch === '"') inString = false; }
      else if (ch === '"') inString = true;
      else if (ch === open) depth += 1;
      else if (ch === close) { depth -= 1; if (depth === 0) { end = j + 1; break; } }
    }
    if (end > index) {
      try {
        const call = toolCallFromAny(JSON.parse(value.slice(index, end)));
        if (call) { calls.push(call); index = end; continue; }
      } catch (error) {}
    }
    index += 1;
  }
  return calls;
}

function openAiToolLoop(env, messages, options) {
  const working = messages.slice();
  const events = [];
  return (async () => {
    let last;
    for (let round = 0; round <= 4; round += 1) {
      last = await upstreamChat(env, working, { ...options, tools: round < 4 ? options.tools : [] });
      const message = last.choices && last.choices[0] && last.choices[0].message;
      if (!message) return last;
      let calls = message.tool_calls || [];
      if (!calls.length && round < 4) {
        const fallback = extractJsonToolCalls(message.content || "");
        if (fallback.length) {
          calls = fallback.map((call, index) => ({ id: "json_" + round + "_" + index, type: "function", function: { name: call.name, arguments: JSON.stringify(call.args || {}) } }));
          if (message && typeof message === "object") {
            message.tool_calls = calls;
            message.content = "";
          }
        }
      }
      if (!calls.length || round >= 4) {
        if (last && typeof last === "object") last.xai_tool_events = events;
        return last;
      }
      working.push(message);
      for (const call of calls) {
        const fn = call.function || {};
        let args = {};
        try { args = JSON.parse(fn.arguments || "{}"); } catch (error) { args = {}; }
        const result = await runTool(fn.name, args);
        events.push(makeToolEvent(fn.name, args, result));
        working.push({ role: "tool", tool_call_id: call.id, content: result });
      }
    }
    if (last && typeof last === "object") last.xai_tool_events = events;
    return last;
  })();
}

function anthropicToOpenAI(body) {
  const messages = [];
  const system = typeof body.system === "string" ? body.system : Array.isArray(body.system) ? body.system.map((part) => part.text || "").join("\n") : "";
  if (system) messages.push({ role: "system", content: system });
  for (const message of body.messages || []) {
    if (typeof message.content === "string") {
      messages.push({ role: message.role === "assistant" ? "assistant" : "user", content: message.content });
      continue;
    }
    const parts = Array.isArray(message.content) ? message.content : [];
    const toolResults = parts.filter((part) => part.type === "tool_result");
    const text = parts.filter((part) => part.type === "text").map((part) => part.text || "").join("");
    if (toolResults.length) {
      for (const result of toolResults) {
        messages.push({ role: "tool", tool_call_id: result.tool_use_id, content: typeof result.content === "string" ? result.content : JSON.stringify(result.content || "") });
      }
    } else if (text) {
      messages.push({ role: message.role === "assistant" ? "assistant" : "user", content: text });
    }
  }
  const tools = (body.tools || []).map((tool) => ({ type: "function", function: { name: tool.name, description: tool.description || "", parameters: tool.input_schema || { type: "object", properties: {} } } }));
  return { messages, tools };
}

async function handleOpenAI(request, env) {
  const body = await request.json().catch(() => null);
  if (!body || !Array.isArray(body.messages)) return json({ error: { message: "messages is required", type: "bad_request" } }, 400);
  const modelId = normalizeModel(body.model);
  if (PENDING_MODEL_IDS.includes(modelId)) return json({ error: { message: `${modelId} 尚未发布（模型尚未训练）`, type: "model_not_available" } }, 400);
  if (!MODEL_IDS.includes(modelId)) return json({ error: { message: `未知模型：${body.model}`, type: "model_not_found" } }, 404);
  const token = tokenFrom(request);
  if (!token) return json({ error: { message: "缺少 VTX Token：请使用 Authorization: Bearer <token>", type: "unauthorized" } }, 401);
  const account = await getAccount(token, env);
  if (!account) return json({ error: { message: "VTX Token 无效或已过期", type: "unauthorized" } }, 401);
  const serviceAccount = Boolean(account.service);
  const freeChat = isFreeChatRequest(request, token) && isFreeNow();
  const budgetHit = (freeChat || serviceAccount) ? null : await checkBudget(env, account.login, 1);
  if (budgetHit) return json({ error: { message: `已超过${budgetHit.period === "daily" ? "每日" : budgetHit.period === "weekly" ? "每周" : "每月"}预算（${budgetHit.limit} VTX），当前已消费 ${budgetHit.spent.toFixed(2)} VTX`, type: "budget_exceeded" } }, 402);
  const context = shouldInjectUsage(body.messages) && !serviceAccount ? await usageContext(env, account, freeChat, modelId) : "";
  const sentMessages = prepareMessages(body.messages, context, modelId);
  const tools = Array.isArray(body.tools) && body.tools.length ? body.tools : (env.XAI_TOOLS_DEFAULT !== "false" ? TOOL_SPECS : []);
  const options = { model: modelId, max_tokens: Number(body.max_tokens || body.max_completion_tokens || 512), temperature: Number(body.temperature ?? 0.7), tools };
  // XAI Desktop (and other local agents) can ask the Worker to return tool
  // calls instead of executing them in the cloud. The caller then runs the
  // user's local tools under its own permission/approval rules and sends the
  // results back. This header is deliberately opt-in: normal API clients keep
  // the Worker's built-in web-search/web-fetch loop.
  const clientTools = String(request.headers.get("x-xai-client-tools") || "") === "1";
  let result;
  try {
    result = clientTools ? await upstreamChat(env, sentMessages, options) : await openAiToolLoop(env, sentMessages, options);
  } catch (error) {
    return json({ error: { message: String(error.message || error), type: "upstream_error" } }, 502);
  }
  const responseMessage = (result.choices && result.choices[0] && result.choices[0].message) || {};
  const content = responseMessage.content || "";
  const toolCalls = Array.isArray(responseMessage.tool_calls) ? responseMessage.tool_calls : [];
  const usage = result.usage || {};
  const pricing = priceUsage(messageChars(body.messages), String(content).length, Number(usage.prompt_tokens) || 0, Number(usage.completion_tokens) || 0, Number(usage.prompt_tokens_details && usage.prompt_tokens_details.cached_tokens) || 0, isPeak(), freeChat, modelId, serviceAccount);
  let billingResult = null;
  try { billingResult = await bill(token, pricing, env); } catch (error) { billingResult = { error: String(error.message || error) }; }
  const billing = { ...pricing, billed: Boolean(billingResult && !billingResult.error && !billingResult.skipped), skipped: Boolean(billingResult && billingResult.skipped), error: billingResult && billingResult.error ? billingResult.error : undefined };
  if (!pricing.free && pricing.charge_cents > 0) {
    await appendUsage(env, account.login, {
      at: Date.now(), model: modelId, prompt_tokens: Number(usage.prompt_tokens) || 0,
      completion_tokens: Number(usage.completion_tokens) || 0, cached_tokens: Number(usage.prompt_tokens_details && usage.prompt_tokens_details.cached_tokens) || 0,
      input_chars: messageChars(body.messages), output_chars: String(content).length, cost_cents: pricing.charge_cents,
      peak: pricing.peak, period: pricing.period, billed: billing.billed
    });
  }
  if (body.stream) {
    const id = "chatcmpl-" + crypto.randomUUID();
    const created = Math.floor(Date.now() / 1000);
    const events = [
      `data: ${JSON.stringify({ id, object: "chat.completion.chunk", created, model: modelId, choices: [{ index: 0, delta: { role: "assistant", content }, finish_reason: null }] })}\n\n`,
      `data: ${JSON.stringify({ id, object: "chat.completion.chunk", created, model: modelId, choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: { prompt_tokens: Number(usage.prompt_tokens) || 0, completion_tokens: Number(usage.completion_tokens) || 0, total_tokens: (Number(usage.prompt_tokens) || 0) + (Number(usage.completion_tokens) || 0) } })}\n\n`,
      `data: ${JSON.stringify({ id, object: "xai.billing", xai_billing: billing, xai_backend: result.xai_backend || "", xai_tool_events: result.xai_tool_events || [] })}\n\n`,
      "data: [DONE]\n\n"
    ].join("");
    return new Response(events, { headers: { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-cache", "access-control-allow-origin": "*" } });
  }
  return json({
    id: "chatcmpl-" + crypto.randomUUID(), object: "chat.completion", created: Math.floor(Date.now() / 1000), model: modelId,
    choices: [{ index: 0, message: { role: "assistant", content, ...(toolCalls.length ? { tool_calls: toolCalls } : {}) }, finish_reason: toolCalls.length ? "tool_calls" : "stop" }],
    usage: { prompt_tokens: Number(usage.prompt_tokens) || 0, completion_tokens: Number(usage.completion_tokens) || 0, total_tokens: (Number(usage.prompt_tokens) || 0) + (Number(usage.completion_tokens) || 0) },
    xai_billing: billing,
    xai_backend: result.xai_backend || "",
    xai_tool_events: result.xai_tool_events || []
  });
}

async function handleAnthropic(request, env) {
  const body = await request.json().catch(() => null);
  if (!body || !Array.isArray(body.messages)) return json({ type: "error", error: { type: "invalid_request_error", message: "messages is required" } }, 400);
  const modelId = normalizeModel(body.model);
  if (PENDING_MODEL_IDS.includes(modelId)) return json({ type: "error", error: { type: "invalid_request_error", message: `${modelId} 尚未发布（模型尚未训练）` } }, 400);
  if (!MODEL_IDS.includes(modelId)) return json({ type: "error", error: { type: "invalid_request_error", message: `未知模型：${body.model}` } }, 404);
  const token = tokenFrom(request);
  if (!token) return json({ type: "error", error: { type: "authentication_error", message: "缺少 VTX Token" } }, 401);
  const account = await getAccount(token, env);
  if (!account) return json({ type: "error", error: { type: "authentication_error", message: "VTX Token 无效或已过期" } }, 401);
  const serviceAccount = Boolean(account.service);
  const budgetHit = serviceAccount ? null : await checkBudget(env, account.login, 1);
  if (budgetHit) return json({ type: "error", error: { type: "rate_limit_error", message: "预算已用完" } }, 402);
  const context = shouldInjectUsage(body.messages) && !serviceAccount ? await usageContext(env, account, false, modelId) : "";
  const converted = anthropicToOpenAI(body);
  const inputChars = messageChars(converted.messages);
  converted.messages = prepareMessages(converted.messages, context, modelId);
  if (!converted.tools.length && env.XAI_TOOLS_DEFAULT !== "false") converted.tools = TOOL_SPECS;
  let result;
  try {
    result = await openAiToolLoop(env, converted.messages, { model: modelId, max_tokens: Number(body.max_tokens || 512), temperature: Number(body.temperature ?? 0.7), tools: converted.tools });
  } catch (error) {
    return json({ type: "error", error: { type: "api_error", message: String(error.message || error) } }, 502);
  }
  const message = (result.choices && result.choices[0] && result.choices[0].message) || {};
  const content = message.content || "";
  const usage = result.usage || {};
  const pricing = priceUsage(inputChars, String(content).length, Number(usage.prompt_tokens) || 0, Number(usage.completion_tokens) || 0, 0, isPeak(), false, modelId, serviceAccount);
  let billing = null;
  try { billing = await bill(token, pricing, env); } catch (error) { billing = { error: String(error.message || error) }; }
  if (!serviceAccount) {
    await appendUsage(env, account.login, {
      at: Date.now(), model: modelId, prompt_tokens: Number(usage.prompt_tokens) || 0,
      completion_tokens: Number(usage.completion_tokens) || 0, cached_tokens: 0,
      input_chars: inputChars, output_chars: String(content).length, cost_cents: pricing.charge_cents,
      peak: pricing.peak, period: pricing.period, billed: Boolean(billing && !billing.error && !billing.skipped)
    });
  }
  const blocks = [];
  if (message.tool_calls && message.tool_calls.length) {
    for (const call of message.tool_calls) {
      let args = {};
      try { args = JSON.parse(call.function.arguments || "{}"); } catch (error) {}
      blocks.push({ type: "tool_use", id: call.id, name: call.function.name, input: args });
    }
    blocks.push({ type: "text", text: content || "" });
  } else {
    blocks.push({ type: "text", text: content });
  }
  return json({
    id: "msg_" + crypto.randomUUID().replace(/-/g, ""), type: "message", role: "assistant", model: modelId,
    content: blocks, stop_reason: message.tool_calls && message.tool_calls.length ? "tool_use" : "end_turn", stop_sequence: null,
    usage: { input_tokens: Number(usage.prompt_tokens) || 0, output_tokens: Number(usage.completion_tokens) || 0 },
    xai_billing: { ...pricing, billed: Boolean(billing && !billing.error && !billing.skipped), skipped: Boolean(billing && billing.skipped), error: billing && billing.error ? billing.error : undefined },
    xai_backend: result.xai_backend || "",
    xai_tool_events: result.xai_tool_events || []
  });
}

/* ---------------------------------------------------------------------------
 * Chat-data improvement upload: POST /api/improve/chat
 * Public (no login), best-effort opt-in upload from first-party clients
 * (Vitual XRing / XSchoolWork / XAI Desktop). Stored in the XAI_USAGE KV
 * namespace under improve:<ts>:<uuid> with a 90-day TTL. The endpoint only
 * accepts user/assistant text; system messages, tokens and extra fields are
 * not accepted/stored.
 * ------------------------------------------------------------------------- */
const IMPROVE_SOURCES = new Set(["vitual", "xschoolwork", "xai-desktop", "qq-bot"]);
const IMPROVE_MAX_BODY_BYTES = 100 * 1024;
const IMPROVE_MAX_MESSAGES = 20;
const IMPROVE_MAX_CONTENT_CHARS = 4000;
const IMPROVE_MAX_TOTAL_CHARS = 32000;
const IMPROVE_MAX_INSTALL_ID = 64;
const IMPROVE_MAX_APP_VERSION = 32;
const IMPROVE_MAX_MODEL = 64;
const IMPROVE_TTL_SECONDS = 90 * 24 * 60 * 60;
const IMPROVE_RATE_LIMIT = 20;
const IMPROVE_RATE_WINDOW_MS = 60 * 1000;
const IMPROVE_RATE_MAX_BUCKETS = 5000;
const improveRateBuckets = new Map(); // cf-connecting-ip -> { count, resetAt }
const IMPROVE_TEXT_DECODER = new TextDecoder();

function improveError(message, type = "bad_request", status = 400, extraHeaders = {}) {
  return new Response(JSON.stringify({ error: { message, type } }), {
    status,
    headers: { ...JSON_HEADERS, ...extraHeaders }
  });
}

/* Fixed 60-second window, ~20 requests per IP; best-effort and per isolate.
 * Lazy cleanup: expired buckets are dropped once the map exceeds the cap, then
 * the oldest entries are evicted so a distributed flood cannot grow memory
 * without bound. */
function improveRateLimited(ip, now = Date.now()) {
  if (improveRateBuckets.size > IMPROVE_RATE_MAX_BUCKETS) {
    for (const [key, bucket] of improveRateBuckets) {
      if (!bucket || bucket.resetAt <= now) improveRateBuckets.delete(key);
    }
    for (const key of improveRateBuckets.keys()) {
      if (improveRateBuckets.size <= IMPROVE_RATE_MAX_BUCKETS) break;
      improveRateBuckets.delete(key);
    }
  }
  const key = String(ip || "unknown");
  const bucket = improveRateBuckets.get(key);
  if (!bucket || bucket.resetAt <= now) {
    improveRateBuckets.set(key, { count: 1, resetAt: now + IMPROVE_RATE_WINDOW_MS });
    return null;
  }
  bucket.count += 1;
  if (bucket.count > IMPROVE_RATE_LIMIT) return Math.max(1, Math.ceil((bucket.resetAt - now) / 1000));
  return null;
}

/* Read the request body with a hard 100KB cap (bytes). Content-Length is a
 * fast path; the streaming count also covers chunked bodies and spoofed
 * headers. */
async function readImproveBody(request) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (Number.isFinite(declared) && declared > IMPROVE_MAX_BODY_BYTES) return { tooLarge: true };
  if (!request.body) return { text: "" };
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value) continue;
      total += value.byteLength;
      if (total > IMPROVE_MAX_BODY_BYTES) {
        try { await reader.cancel(); } catch (error) {}
        return { tooLarge: true };
      }
      chunks.push(value);
    }
  } finally {
    try { reader.releaseLock(); } catch (error) {}
  }
  if (!total) return { text: "" };
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  return { text: IMPROVE_TEXT_DECODER.decode(bytes) };
}

function improveOptionalString(value, max, label) {
  if (value === undefined || value === null) return { value: "" };
  if (typeof value !== "string") return { error: `${label} 必须是字符串` };
  const trimmed = value.trim();
  if (trimmed.length > max) return { error: `${label} 不能超过 ${max} 字符` };
  return { value: trimmed };
}

async function handleImproveChat(request, env) {
  if (!env.XAI_USAGE) return improveError("改进数据存储暂不可用", "service_unavailable", 503);

  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  const retryAfter = improveRateLimited(ip, Date.now());
  if (retryAfter != null) {
    return improveError("上传过于频繁，请稍后再试", "rate_limited", 429, { "retry-after": String(retryAfter) });
  }

  let raw;
  try { raw = await readImproveBody(request); } catch (error) { return improveError("读取请求体失败", "bad_request", 400); }
  if (raw.tooLarge) return improveError("请求体不能超过 100KB", "payload_too_large", 413);
  if (!raw.text) return improveError("请求体必须是 JSON 对象", "bad_request", 400);

  let body;
  try { body = JSON.parse(raw.text); } catch (error) { return improveError("请求体不是合法 JSON", "bad_request", 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return improveError("请求体必须是 JSON 对象", "bad_request", 400);

  if (body.consent !== true) return improveError("需要明确同意上传（consent: true）", "bad_request", 400);
  if (typeof body.source !== "string" || !IMPROVE_SOURCES.has(body.source)) {
    return improveError("source 必须是 vitual、xschoolwork、xai-desktop 或 qq-bot", "bad_request", 400);
  }
  if (!Array.isArray(body.messages) || body.messages.length < 1 || body.messages.length > IMPROVE_MAX_MESSAGES) {
    return improveError(`messages 必须是 1–${IMPROVE_MAX_MESSAGES} 条的数组`, "bad_request", 400);
  }

  const messages = [];
  let totalChars = 0;
  for (let index = 0; index < body.messages.length; index += 1) {
    const item = body.messages[index];
    if (!item || typeof item !== "object" || Array.isArray(item)) return improveError(`messages[${index}] 格式错误`, "bad_request", 400);
    if (item.role !== "user" && item.role !== "assistant") {
      return improveError("messages 仅支持 user / assistant 角色（不接受 system）", "bad_request", 400);
    }
    if (typeof item.content !== "string" || item.content.length < 1 || item.content.length > IMPROVE_MAX_CONTENT_CHARS) {
      return improveError(`messages[${index}].content 必须是 1–${IMPROVE_MAX_CONTENT_CHARS} 字符的字符串`, "bad_request", 400);
    }
    totalChars += item.content.length;
    if (totalChars > IMPROVE_MAX_TOTAL_CHARS) {
      return improveError(`messages 总字符数不能超过 ${IMPROVE_MAX_TOTAL_CHARS}`, "bad_request", 400);
    }
    messages.push({ role: item.role, content: item.content });
  }

  const model = improveOptionalString(body.model, IMPROVE_MAX_MODEL, "model");
  if (model.error) return improveError(model.error, "bad_request", 400);
  const installId = improveOptionalString(body.installId, IMPROVE_MAX_INSTALL_ID, "installId");
  if (installId.error) return improveError(installId.error, "bad_request", 400);
  const appVersion = improveOptionalString(body.appVersion, IMPROVE_MAX_APP_VERSION, "appVersion");
  if (appVersion.error) return improveError(appVersion.error, "bad_request", 400);

  const now = Date.now();
  const id = crypto.randomUUID();
  const record = {
    id,
    source: body.source,
    model: model.value,
    messages,
    installId: installId.value,
    appVersion: appVersion.value,
    receivedAt: now
  };
  try {
    await env.XAI_USAGE.put(`improve:${now}:${id}`, JSON.stringify(record), { expirationTtl: IMPROVE_TTL_SECONDS });
  } catch (error) {
    console.error("XAI improve upload failed: " + String((error && error.message) || error).slice(0, 300));
    return improveError("保存失败，请稍后再试", "service_unavailable", 503);
  }
  return json({ ok: true, id });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-headers": "authorization, content-type, x-api-key, anthropic-version, x-xai-token, x-xai-channel", "access-control-allow-methods": "GET, POST, DELETE, OPTIONS" } });
    if (url.pathname === "/api/improve/chat" && request.method === "POST") return await handleImproveChat(request, env);
    if (url.pathname === "/index.html" || url.pathname === "/") return new Response(dashboardHtml, { headers: { "content-type": "text/html; charset=utf-8" } });
    if (url.pathname === "/install.ps1") return new Response(installPs, { headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-cache" } });
    if (url.pathname === "/health") return json({ name: "XAI", version: XAI_VERSION, model: DEFAULT_MODEL_ID, family: "XRing AI 2.0", models: MODEL_IDS, ok: true, backend: env.UPSTREAM_BASE_URL ? "upstream" : "workers-ai" });
    if (url.pathname === "/api-docs" || url.pathname === "/api-docs/") return new Response(docsHtml, { headers: { "content-type": "text/html; charset=utf-8", "access-control-allow-origin": "*" } });
    if (url.pathname === "/v1/models" && request.method === "GET") return json({ object: "list", data: MODEL_IDS.map((id) => ({ id, object: "model", owned_by: "xring", created: 0 })) });
    if (url.pathname === "/api/me/usage" && request.method === "GET") return await handleUsage(request, env);
    if (url.pathname === "/api/me/budget") return await handleBudget(request, env);
    if (url.pathname === "/api/me/apikeys") return await handleApiKeys(request, env);
    const keyMatch = url.pathname.match(/^\/api\/me\/apikeys\/([^/]+)$/);
    if (keyMatch && request.method === "DELETE") return await handleApiKeyDelete(request, env, keyMatch[1]);
    if (url.pathname === "/v1/chat/completions" && request.method === "POST") return await handleOpenAI(request, env);
    if (url.pathname === "/v1/messages" && request.method === "POST") return await handleAnthropic(request, env);
    if (url.pathname === "/v1/chat/completions" && request.method === "OPTIONS") return new Response(null, { status: 204 });
    return json({ error: { message: "not found" } }, 404);
  }
};
