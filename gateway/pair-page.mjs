// No analytics, remote assets, browser storage, URL secrets or clipboard reads.
function run() {
  "use strict";
  const el = (id) => document.getElementById(id);
  const bot = el("bot").textContent.slice(1);
  const buttons = Array.from(document.querySelectorAll("[data-scope]"));
  const names = { dm: "私信", group: "群聊" };
  const keys = new Map();
  const copied = new Set();
  const hex = (bytes) =>
    Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  const info = (message) => {
    el("message").textContent = message;
  };
  let hashes,
    command,
    expiry,
    timer,
    busy = false;
  const missing = () => buttons.filter((b) => !copied.has(b.dataset.scope));
  function progress() {
    const left = missing();
    el("next").textContent = left.length
      ? "还需复制" + left.map((b) => names[b.dataset.scope]).join("和") + "密钥"
      : "已填好安全卡，生成确认指令";
    el("next").classList.toggle("outline", left.length > 0);
  }
  function panel(name) {
    for (const id of ["cards", "approval", "done"]) el(id).hidden = id !== name;
    el(name).querySelector("h2").focus();
  }
  function forget() {
    clearInterval(timer);
    command = undefined;
    el("copy").hidden = el("open").hidden = true;
  }
  function tick() {
    const seconds = Math.max(0, Math.ceil((expiry - Date.now()) / 1000));
    el("time").textContent =
      Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    if (!seconds) {
      forget();
      el("retry").hidden = false;
      info(
        "确认指令已过期。若已发送，请先查授权。未发送可以在本页重新生成，不用重填卡。",
      );
    }
  }
  async function post(action) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch("/muse/pair", {
        method: "POST",
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        headers: { "content-type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({ action, hashes, bot }),
      });
      if (response.status === 401) throw Error("login");
      if (response.status === 403) throw Error("origin");
      const data = await response.json();
      if (!response.ok) throw Error(data.error);
      return data;
    } finally {
      clearTimeout(timeout);
    }
  }
  async function generate() {
    const start = Date.now();
    const data = await post("pair");
    if (
      !/^\/allow [A-Za-z0-9_-]{32}$/.test(data.command) ||
      data.expires_in_seconds !== 600
    )
      throw Error();
    keys.clear();
    forget();
    command = data.command;
    expiry = start + 600000;
    el("copy").hidden = false;
    el("retry").hidden = true;
    panel("approval");
    timer = setInterval(tick, 1000);
    tick();
  }
  function tap(button, action) {
    button.onclick = async () => {
      if (busy) return;
      busy = true;
      button.disabled = true;
      info("");
      try {
        await action();
      } catch (error) {
        const messages = {
          bind_group_first:
            "请由配置者在目标群发送 /bind@" + bot + "，再回本页重试。",
          login: "登录已过期。请保留本页，在另一标签页登录后重试。",
          origin: "提交被拒绝。请核对配对域名和代理的 Origin 转发。",
          listener_offline: "机器人还未就绪。请检查监听器，稍后重试。",
          check_config: "机器人或信箱设置有变，请先核对配置。",
          busy: "等待确认的请求过多。可在机器人私聊发送 /cancel 后重试。",
          clipboard:
            "无法写入剪贴板。请用系统浏览器打开 HTTPS 页面并允许复制。",
        };
        info(
          Object.hasOwn(messages, error.message)
            ? messages[error.message]
            : "暂时无法连接，请保留本页，稍后重试。",
        );
      } finally {
        button.disabled = false;
        busy = false;
      }
    };
  }
  async function write(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      throw Error("clipboard");
    }
  }
  for (const button of buttons) {
    const scope = button.dataset.scope;
    tap(button, async () => {
      if (!keys.has(scope))
        keys.set(scope, hex(crypto.getRandomValues(new Uint8Array(32))));
      await write(keys.get(scope));
      copied.add(scope);
      button.textContent = "再次复制";
      el("clear").hidden = false;
      progress();
      info(names[scope] + "密钥已复制。只填对应安全卡，保存后回本页。");
    });
  }
  tap(el("clear"), async () => {
    await write("");
    el("clear").hidden = true;
    info("已清空当前剪贴板。");
  });
  tap(el("next"), async () => {
    if (missing().length) {
      const target = missing()[0];
      info(
        "本页尚未复制" +
          names[target.dataset.scope] +
          "密钥。若已换页，请在 Muse 重新出示安全卡并覆盖原值。",
      );
      target.focus();
      return;
    }
    await write("");
    el("clear").hidden = true;
    hashes = {};
    for (const [scope, key] of keys) {
      const result = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(key),
      );
      hashes[scope] = hex(new Uint8Array(result));
    }
    await generate();
  });
  tap(el("copy"), async () => {
    if (!command || Date.now() >= expiry) return tick();
    await write(command);
    if (command) {
      el("open").hidden = false;
      info("已复制。请在机器人私聊粘贴整条指令。");
    }
  });
  tap(el("check"), async () => {
    const result = await post("check");
    if (buttons.every((b) => result[b.dataset.scope] === true)) {
      forget();
      hashes = undefined;
      panel("done");
    } else {
      info("仍在等待确认。若机器人提示失效，可重新生成确认指令。");
      el("retry").hidden = false;
    }
  });
  tap(el("retry"), generate);
  window.addEventListener("pagehide", () => {
    keys.clear();
    hashes = undefined;
    forget();
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });
  progress();
}

export function pairingPage(nonce, bot, scopes) {
  const rows = scopes
    .map(
      (
        scope,
      ) => `<div class="row ${scope}"><div><strong>${scope === "dm" ? "私信" : "群聊"}</strong>
    <button data-scope="${scope}" aria-label="复制${scope === "dm" ? "私信" : "群聊"}密钥">复制密钥</button></div>
    <code>custom.muse-telegram-${scope}</code></div>`,
    )
    .join("");
  return `<!doctype html><html lang="zh-Hans"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Muse · TG AI Bridge</title>
<style nonce="${nonce}">
*{box-sizing:border-box} [hidden]{display:none!important}
body{margin:0;background:#f2f5fb;color:#162b50;font:16px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
main{max-width:490px;margin:0 auto;padding:26px 20px 50px}
header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #cad5e6;padding-bottom:18px}
h1,h2,p{margin:0}h1{font-size:26px;letter-spacing:-.6px} h2{font-size:21px;margin:22px 0 5px}
h2:focus{outline:none}p,li{color:#334d70;font-size:15px;margin-bottom:12px}
ol{padding-left:22px}#bot,code{overflow-wrap:anywhere;font:14px/1.6 ui-monospace,monospace}#bot{color:#295486}
svg{flex:none;width:78px;margin-left:12px}
.row{border:1px solid #c7d3e4;padding:14px 16px;border-radius:16px;background:white;margin:12px 0}
.row div{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:7px}
.row strong{font-size:18px}.row code{display:block;color:#374e73}
button,a{background:#163f80;color:white;display:block;width:100%;border:1px solid transparent;text-align:center;font:inherit;font-weight:600;padding:12px;border-radius:13px;margin:12px 0;cursor:pointer;text-decoration:none}
.row button{width:auto;min-height:44px;margin:0;padding:8px 14px;font-size:15px;color:#134988;background:#e5efff}
.group button{background:#ffeadf;color:#913818}.group strong{color:#913818}
button:disabled{opacity:.6;cursor:progress}.outline{color:#1d4078;background:transparent;border-color:#91a7c8}
#message{font-size:15px;font-weight:600;color:#913818}#time{font-variant-numeric:tabular-nums;color:#913818}
:focus-visible{outline:3px solid #b15326;outline-offset:3px}
@media(max-width:350px){main{padding-inline:14px}h1{font-size:23px}svg{width:58px}code{font-size:13px}}
</style></head><body><main>
<header><div><h1>Muse · TG 配对</h1><div id="bot">@${bot}</div></div>
<svg aria-hidden="true" viewBox="0 0 100 83"><circle cx="50" cy="41" r="40" fill="#173468"/>
<circle cx="66" cy="22" r="10" fill="#ffca83"/><path fill="#789ace" d="M10 49 38 23 62 47 77 36 90 52 84 62 16 62Z"/>
<path fill="none" stroke="#ff9666" stroke-width="6" d="M13 55H87M25 68C25 51 75 51 75 68"/>
<path fill="white" d="M8 23 53 7 33 39 29 26 42 15 24 25Z"/></svg></header>
<noscript>请在开启 JavaScript 的浏览器中操作。</noscript>
<section id="cards"><h2 tabindex="-1">1　把密钥填进 Muse 安全卡</h2>
<p>一次复制一把，按卡名粘贴并保存。只填安全卡，不要发进聊天。保留本页，刷新或换页后要重新填卡。</p>
${rows}
<button id="next">检查进度</button><button class="outline" id="clear" hidden>清空当前剪贴板</button></section>
<section id="approval" hidden><h2 tabindex="-1">2　在 TG 私聊批准</h2>
<p>确认指令剩余 <b id="time">10:00</b></p>
<ol><li>复制完整确认指令，再打开上方用户名对应的机器人私聊。出现「开始 / Start」时点一下。</li>
<li>长按输入框粘贴，检查 /allow 后有一整串字符再发送。不要手打或点击蓝色命令。</li></ol>
<p>发送后，Muse 可以读写选定的信箱。重新批准会替换这些信箱的旧授权并清空桥接记录。</p>
<button id="copy">复制完整确认指令</button>
<a hidden id="open" href="https://t.me/${bot}" rel="noopener noreferrer" target="_blank">打开机器人私聊</a>
<button class="outline" id="check">已发送，检查授权</button>
<button class="outline" id="retry" hidden>重新生成确认指令</button></section>
<section id="done" hidden><h2 tabindex="-1">3　授权已确认</h2>
<p>请回到 Muse，让她用对应安全卡各查一次 tg_status。只检查在线与绑定状态，暂不读信或发言。</p></section>
<p id="message" role="status"></p></main><script nonce="${nonce}">(${run.toString()})();</script></body></html>`;
}
