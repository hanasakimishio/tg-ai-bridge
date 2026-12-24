import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import http from "node:http";
import { createInterface } from "node:readline";
import test from "node:test";
import { createMuseGateway } from "../gateway/muse.mjs";

const key = () => randomBytes(32).toString("hex");
const hash = (s) => createHash("sha256").update(s).digest("hex");
const host = "bridge.example.invalid";
const origin = "https://" + host;
const api = "/muse/telegram";
const page = "/muse/pair";

test("Muse rejects incomplete or insecure configuration", () => {
  const valid = {
    MUSE_ORIGIN: origin,
    MUSE_PAIR_PASSWORD_SHA256: hash(key()),
    BRIDGE_SOCKET: "/run/example.sock",
  };
  for (const extra of [
    { MUSE_ORIGIN: "http://" + host },
    { MUSE_ORIGIN: origin + "/" },
    { MUSE_ORIGIN: "bad" },
    { MUSE_PAIR_PASSWORD_SHA256: "" },
    { BRIDGE_SOCKET: "relative.sock" },
  ])
    assert.throws(
      () => createMuseGateway({ ...valid, ...extra }),
      /configuration/,
    );
});

test(
  "Muse HTTPS handler to local mailboxes: owner approval, both scopes, revoke",
  { timeout: 15000 },
  async (t) => {
    const child = spawn("python3", ["-B", "-m", "tests.muse_fixture"], {
      stdio: ["pipe", "pipe", "inherit"],
    });
    const ended = once(child, "exit");
    t.after(async () => {
      if (child.exitCode === null) child.stdin.end("end\n");
      assert.equal((await ended)[0], 0);
    });
    const lines = createInterface({ input: child.stdout })[
      Symbol.asyncIterator
    ]();
    const receive = async () => JSON.parse((await lines.next()).value);
    const input = async (line) => {
      child.stdin.write(line + "\n");
      assert.equal((await receive()).ok, true);
    };
    const secret = key();
    const admin = "Basic " + Buffer.from("owner:" + secret).toString("base64");
    const server = createMuseGateway({
      MUSE_ORIGIN: origin,
      MUSE_PAIR_PASSWORD_SHA256: hash(secret),
      BRIDGE_SOCKET: (await receive()).socket,
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    t.after(() => {
      server.close();
      server.closeAllConnections();
    });
    const call = (path, auth, body, extra = {}) =>
      new Promise((resolve, reject) => {
        const headers = {
          Host: host,
          "Content-Type": "application/json",
          ...(auth && { Authorization: auth }),
          ...extra,
        };
        const req = http.request(
          {
            host: "127.0.0.1",
            port: server.address().port,
            path,
            headers,
            method: body ? "POST" : "GET",
          },
          (res) => {
            let text = "";
            res.setEncoding("utf8");
            res.on("data", (s) => (text += s));
            res.on("end", () =>
              resolve({
                code: res.statusCode,
                text,
                headers: res.headers,
                json: () => JSON.parse(text),
              }),
            );
          },
        );
        req.on("error", reject);
        req.end(body ? JSON.stringify(body) : undefined);
      });
    const dm = key(),
      group = key();
    const pair = {
      action: "pair",
      bot: "demo_chat_bot",
      hashes: { dm: hash(dm), group: hash(group) },
    };
    const setup = (body) => call(page, admin, body, { Origin: origin });
    const action = (token, scope, args = {}) =>
      call(api, "Bearer " + token, { action: "tg_status", scope, ...args });
    assert.equal((await call(page)).code, 401);
    assert.equal((await call(page, "Bearer " + dm)).code, 401);
    assert.equal(
      (await call(page, admin, undefined, { Host: "other.invalid" })).code,
      404,
    );
    assert.equal((await call(page + "?key=x", admin)).code, 404);
    const ui = await call(page, admin);
    assert.equal(ui.code, 200);
    assert.match(
      ui.headers["content-security-policy"],
      /frame-ancestors 'none'/,
    );
    assert.match(ui.headers["cache-control"], /no-store/);
    assert.match(ui.text, /custom.muse-telegram-dm/);
    assert.match(ui.text, /custom.muse-telegram-group/);
    assert.ok(!ui.text.includes(secret));
    const guide = await call(api);
    assert.equal(guide.json().endpoint, origin + api);
    assert.doesNotMatch(guide.text, /demo_chat_bot|\/allow /);
    assert.equal((await call(api, admin, pair)).code, 401);
    assert.equal((await call(api, null, { action: "tg_pair" })).code, 401);
    assert.equal((await action(dm, "dm", { action: "tg_pair" })).code, 400);
    assert.equal((await action(dm, undefined)).code, 400);
    assert.equal((await call(page, admin, pair)).code, 403);
    assert.equal(
      (await call(page, admin, pair, { Origin: "https://other.invalid" })).code,
      403,
    );
    assert.equal(
      (
        await call(page, admin, pair, {
          Origin: origin,
          "Content-Type": "text/plain",
        })
      ).code,
      400,
    );
    assert.equal((await setup({ ...pair, dm_key: dm })).code, 400);
    assert.equal(
      (await setup({ ...pair, hashes: { dm: hash(dm), group: hash(dm) } }))
        .code,
      400,
    );
    assert.equal(
      (await setup({ ...pair, hashes: { dm: hash(dm) } })).code,
      409,
    );
    const result = await setup(pair);
    assert.equal(result.code, 200);
    assert.ok(
      [secret, dm, group, hash(dm), hash(group)].every(
        (v) => !result.text.includes(v),
      ),
    );
    const { command, expires_in_seconds } = result.json();
    assert.equal(expires_in_seconds, 600);
    assert.ok(/^\/allow [A-Za-z0-9_-]{32}$/.test(command));
    await input("/allow");
    assert.equal((await action(dm, "dm")).code, 401);
    await input(command);
    assert.deepEqual((await setup({ ...pair, action: "check" })).json(), {
      dm: true,
      group: true,
    });
    assert.equal((await action(dm, "group")).code, 401);
    assert.equal((await action(group, "dm")).code, 401);
    await input("messages");
    for (const [token, scope, op, text] of [
      [dm, "dm", "tg_read", "one"],
      [group, "group", "tg_wait", "two"],
    ]) {
      const status = (await action(token, scope)).json();
      assert.equal(status.bound, true);
      assert.equal(status.online, true);
      const read = await action(token, scope, {
        action: op,
        ...(op === "tg_wait" && { wait_seconds: 1 }),
      });
      if (scope === "group") assert.match(read.json().participation, /无需 @/);
      else assert.ok(!("participation" in read.json()));
      assert.deepEqual(
        read.json().messages.map((m) => m.text),
        [text],
      );
      const sent = await action(token, scope, {
        action: "tg_send",
        request_id: randomUUID(),
        message: "reply",
        room: status.room,
      });
      assert.equal(sent.json().status, "sent");
    }
    await input("/revoke dm");
    assert.equal((await action(dm, "dm")).code, 401);
    assert.equal((await action(group, "group")).code, 200);
    await input("/stop");
    assert.equal((await action(group, "group")).code, 401);
  },
);
