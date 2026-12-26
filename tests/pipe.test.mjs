import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import { createInterface } from "node:readline";
import test from "node:test";
import worker from "../worker/index.js";
import { POST } from "../gateway/route.mjs";
import { createGateway } from "../gateway/server.mjs";

const key = () => randomBytes(32).toString("hex");
const hash = (token) => createHash("sha256").update(token).digest("hex");
const owner = "owner@example.invalid";
const env = {
  AUTH_MODE: "site",
  OWNER_EMAIL: owner,
  ACTION_URL: "https://relay.example.invalid/telegram",
  ACTION_TOKEN: key(),
};
const identity = {
  "oai-authenticated-user-id": "fixture",
  "oai-authenticated-user-email": owner,
};
const invoke = (method, params, headers = identity, config = env) =>
  worker.fetch(
    new Request("https://mcp.example.invalid/mcp", {
      method: "POST",
      headers,
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
    }),
    config,
  );

async function call(name, args, headers = identity) {
  const response = await invoke(
    "tools/call",
    { name, arguments: args },
    headers,
  );
  assert.equal(response.headers.get("cache-control"), "no-store");
  return (await response.json()).result;
}

test("MCP advertises only four tools; other names and identities cannot call them", async (t) => {
  t.mock.method(globalThis, "fetch", () => {
    throw new Error("unexpected request");
  });
  const tools = (await (await invoke("tools/list")).json()).result.tools;
  assert.deepEqual(
    tools.map((t) => t.name),
    ["tg_status", "tg_read", "tg_wait", "tg_send"],
  );
  assert.ok(tools.every((t) => t.inputSchema.additionalProperties === false));
  for (const spec of tools.slice(1)) {
    assert.match(spec.description, /无需 @/);
    assert.match(spec.description, /可以跳过/);
  }
  const init = await (
    await invoke("initialize", { protocolVersion: "2025-06-18" })
  ).json();
  assert.equal(init.result.protocolVersion, "2025-06-18");
  const bad = await (await invoke("tools/call", { name: "tg_bind" })).json();
  assert.equal(bad.error.code, -32602);
  for (const headers of [
    {},
    { ...identity, "oai-authenticated-user-email": "other@example.invalid" },
  ]) {
    assert.ok((await call("tg_read", {}, headers)).isError);
  }
  for (const [name, args] of [
    ["tg_wait", { wait_seconds: 26 }],
    ["tg_read", { chat_id: -2 }],
    ["tg_status", { op: "pull" }],
    ["tg_send", { message: "unbound" }],
  ]) {
    assert.ok((await call(name, args)).isError);
  }
  assert.equal(fetch.mock.callCount(), 0);
});

test("one account can distinguish multiple Chat connections", async () => {
  for (const name of ["sky", "camera", "garden"]) {
    const response = await invoke("initialize", {}, identity, {
      ...env,
      MCP_NAME: name,
    });
    assert.equal((await response.json()).result.serverInfo.name, name);
  }
});

test("self-hosted mode rejects forged site headers and credential reuse", async () => {
  const token = key();
  const own = { ...env, AUTH_MODE: "bearer", MCP_TOKEN_SHA256: hash(token) };
  assert.equal((await invoke("tools/list", {}, identity, own)).status, 401);
  const headers = { Authorization: "Bearer " + token };
  assert.equal((await invoke("tools/list", {}, headers, own)).status, 200);
  own.ACTION_TOKEN = token;
  assert.equal((await invoke("tools/list", {}, headers, own)).status, 401);
});

test("gateway enforces auth and strict parameters independently", async () => {
  process.env.ACTION_TOKEN_SHA256 = hash(env.ACTION_TOKEN);
  const send = {
    action: "tg_send",
    room: randomUUID(),
    request_id: randomUUID(),
    message: "test",
  };
  const direct = async (body, token = env.ACTION_TOKEN) =>
    POST(
      new Request(env.ACTION_URL, {
        method: "POST",
        headers: { authorization: "Bearer " + token },
        body: JSON.stringify(body),
      }),
    );
  assert.equal((await direct(send, key())).status, 401);
  for (const body of [
    { ...send, chat_id: -1 },
    { ...send, sender: "user" },
    { ...send, message: " " },
    { ...send, reply_to: -4 },
    { ...send, room: "" },
    { ...send, message: "a\u0000b" },
    { ...send, message: "x".repeat(17000) },
    { action: "tg_wait", wait_seconds: 26 },
    { action: "tg_read", mode: "all" },
    { action: "tg_bind" },
    { action: "tg_status", op: "pull" },
  ]) {
    assert.equal((await direct(body)).status, 400);
  }
});

test(
  "worker → HTTP gateway → Unix socket → SQLite ↔ frontend HTTP, both bot directions",
  { timeout: 20000 },
  async (t) => {
    const request = await fixture(t);
    process.env.ACTION_TOKEN_SHA256 = hash(env.ACTION_TOKEN);
    const gateway = createGateway();
    gateway.listen(0, "127.0.0.1");
    await once(gateway, "listening");
    t.after(() => gateway.close());
    const local = "http://127.0.0.1:" + gateway.address().port + "/telegram";
    const nativeFetch = globalThis.fetch;
    t.mock.method(globalThis, "fetch", (url, init) => {
      assert.equal(String(url), env.ACTION_URL);
      assert.equal(init.redirect, "error");
      assert.equal(init.headers.Authorization, "Bearer " + env.ACTION_TOKEN);
      return nativeFetch(local, init);
    });
    async function run(name, args) {
      const result = await call(name, args);
      assert.ok(!result.isError, result.content[0].text);
      return JSON.parse(result.content[0].text);
    }
    // A second client uses the self-hosted Bearer Worker with no Site identity.
    const credential = key();
    const headers = { Authorization: "Bearer " + credential };
    const remote = {
      ...env,
      AUTH_MODE: "bearer",
      MCP_TOKEN_SHA256: hash(credential),
    };
    const listed = await invoke("tools/list", {}, headers, remote);
    assert.equal((await listed.json()).result.tools.length, 4);
    async function runRemote(name, args = {}) {
      const check = await invoke(
        "tools/call",
        { name, arguments: args },
        headers,
        remote,
      );
      const result = (await check.json()).result;
      assert.ok(!result.isError, result.content[0].text);
      return JSON.parse(result.content[0].text);
    }
    const state = await runRemote("tg_status");
    const { room, online, bound, self, frontend } = await run("tg_status");
    assert.equal(state.room, room);
    assert.equal(state.scope, "group");
    assert.equal(self, "@demo_chat_bot");
    assert.equal(frontend, "@demo_front_bot");
    assert.ok(bound && online && room);
    await request("owner");
    const unread = await runRemote("tg_wait", { wait_seconds: 1 });
    assert.deepEqual(
      unread.messages.map((m) => m.text),
      ["hello", "hello owner"],
    );
    assert.deepEqual(
      unread.messages.map((m) => m.speaker),
      ["owner", "frontend"],
    );
    const send = {
      room,
      request_id: randomUUID(),
      message: "nice view",
    };
    assert.equal(unread.messages[0].can_reply, false);
    assert.equal(
      (await call("tg_send", { ...send, reply_to: 2 })).content[0].text,
      "invalid_reply",
    );
    assert.equal((await runRemote("tg_send", send)).status, "sent");
    assert.ok((await run("tg_send", send)).repeated);
    const { sent } = await request("reply");
    assert.deepEqual(sent.slice(1), ["hello owner", "nice view", "hello chat"]);
    const recent = await runRemote("tg_read", { mode: "recent" });
    assert.match(recent.participation, /无需 @/);
    assert.match(unread.participation, /跳过/);
    assert.deepEqual(
      recent.messages.map((m) => m.speaker),
      ["owner", "frontend", "chat", "frontend"],
    );
    assert.deepEqual(
      (await run("tg_read")).messages.map((m) => m.text),
      ["hello chat"],
    );
    await request("mixed");
    const mixed = (await run("tg_read")).messages;
    assert.deepEqual(
      mixed.map((m) => m.text),
      [
        "other AI",
        "@demo_front_bot hello",
        "@demo_chat_bot hello",
        "hello guest",
      ],
    );
    assert.match(mixed[0].speaker, /^bot-/);
    assert.match(mixed[1].speaker, /^human-/);
    assert.match(mixed[2].speaker, /^human-/);
    assert.notEqual(mixed[1].speaker, mixed[2].speaker);
    assert.equal(mixed[3].speaker, "frontend");
    const media = await request("media");
    const page = await call("tg_wait", { wait_seconds: 1 });
    const [text, ...images] = page.content;
    const messages = JSON.parse(text.text).messages;
    assert.match(messages[0].text, /view/);
    assert.match(messages[1].text, /贴纸/);
    if (media.images) {
      assert.deepEqual(
        images.map((i) => i.type),
        ["image", "image"],
      );
      assert.deepEqual(
        images.map((i) => i.mimeType),
        ["image/jpeg", "image/png"],
      );
      assert.deepEqual(
        messages.slice(0, 2).map((m) => m.image_index),
        [1, 2],
      );
      assert.ok(images[0].data.length > 32768);
      assert.ok(!text.text.includes(images[0].data));
      const read = await invoke(
        "tools/call",
        { name: "tg_read", arguments: { mode: "recent" } },
        headers,
        remote,
      );
      assert.deepEqual((await read.json()).result.content.slice(1), images);
    } else {
      assert.equal(images.length, 0);
      assert.match(messages[0].text, /预览不可用/);
    }
    await request("off");
    assert.equal((await run("tg_status")).bound, false);
    assert.equal((await call("tg_send", send)).content[0].text, "stale_room");
  },
);

async function fixture(t, ...args) {
  const proc = spawn("python3", ["-B", "-m", "tests.fixture", ...args], {
    stdio: ["pipe", "pipe", "inherit"],
  });
  const exited = once(proc, "exit");
  proc.stdin.on("error", (err) => {
    if (err.code !== "EPIPE") throw err;
  });
  t.after(async () => {
    if (proc.exitCode === null && !proc.killed) proc.stdin.end("end\n");
    const [code] = await exited;
    assert.equal(code, 0);
  });
  const lines = createInterface({ input: proc.stdout })[Symbol.asyncIterator]();
  async function request(command) {
    if (command) proc.stdin.write(command + "\n");
    const line = await lines.next();
    assert.ok(!line.done, "Python bridge did not respond");
    return JSON.parse(line.value);
  }
  process.env.BRIDGE_SOCKET = (await request()).socket;
  return request;
}

test(
  "DM over MCP routes by deployment and independent key, never by message or tool input",
  { timeout: 15000 },
  async (t) => {
    const request = await fixture(t, "direct");
    const dm = { ...env, ACTION_TOKEN: key(), MCP_SCOPE: "dm" };
    process.env.DM_ACTION_TOKEN_SHA256 = hash(dm.ACTION_TOKEN);
    process.env.ACTION_TOKEN_SHA256 = hash(env.ACTION_TOKEN);
    t.after(() => {
      delete process.env.DM_ACTION_TOKEN_SHA256;
    });
    const gateway = createGateway();
    gateway.listen(0, "127.0.0.1");
    await once(gateway, "listening");
    t.after(() => gateway.close());
    const local = "http://127.0.0.1:" + gateway.address().port + "/telegram";
    const native = globalThis.fetch;
    t.mock.method(globalThis, "fetch", (url, init) => {
      assert.equal(String(url), env.ACTION_URL);
      return native(local, init);
    });
    const dmList = (await (await invoke("tools/list", {}, identity, dm)).json())
      .result.tools;
    assert.equal(dmList.length, 4);
    assert.ok(dmList.every((x) => x.title.includes("私信")));
    async function callAs(config, name, args = {}, fails = false) {
      const result = (
        await (
          await invoke(
            "tools/call",
            { name, arguments: args },
            identity,
            config,
          )
        ).json()
      ).result;
      if (fails) {
        assert.equal(result.isError, true);
        return result.content[0].text;
      }
      assert.ok(!result.isError, result.content[0].text);
      return JSON.parse(result.content[0].text);
    }
    const status = await callAs(dm, "tg_status");
    const group = await callAs(env, "tg_status");
    assert.equal(status.scope, "dm");
    assert.equal(group.scope, "group");
    assert.notEqual(status.room, group.room);
    assert.equal(status.self, group.self);
    await callAs(env, "tg_read", { scope: "dm" }, true);
    await callAs({ ...env, MCP_SCOPE: "dm" }, "tg_read", {}, true);
    await callAs({ ...dm, MCP_SCOPE: "group" }, "tg_read", {}, true);
    assert.deepEqual(
      (await callAs(dm, "tg_wait", { wait_seconds: 1 })).messages.map(
        (r) => r.text,
      ),
      ["dm example"],
    );
    assert.equal((await callAs(env, "tg_status")).unread, 1);
    assert.deepEqual(
      (await callAs(env, "tg_read")).messages.map((r) => r.text),
      ["group example"],
    );
    const send = {
      room: status.room,
      request_id: randomUUID(),
      message: "private",
      reply_to: 2,
    };
    assert.equal(await callAs(env, "tg_send", send, true), "stale_room");
    assert.equal((await callAs(dm, "tg_send", send)).status, "sent");
    assert.equal((await callAs(dm, "tg_send", send)).repeated, true);
    assert.equal(
      (await callAs(env, "tg_status", { request_id: send.request_id })).receipt,
      null,
    );
    assert.equal(
      (
        await callAs(env, "tg_send", {
          ...send,
          room: group.room,
          message: "public",
        })
      ).status,
      "sent",
    );
    assert.deepEqual(await request("destinations"), ["dm", "group"]);
    process.env.DM_ACTION_TOKEN_SHA256 = process.env.ACTION_TOKEN_SHA256;
    await callAs(env, "tg_status", {}, true);
  },
);
