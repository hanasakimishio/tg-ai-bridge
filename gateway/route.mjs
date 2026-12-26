// A Web Request handler, usable by the standalone server or a Node.js app route.
import { createHash, timingSafeEqual } from "node:crypto";
import net from "node:net";
import { parseAction } from "../worker/index.js";

const MAX_REQUEST = 16384;
const MAX_REPLY = 2 * 1024 * 1024;
function reply(data, status = 200) {
  return Response.json(data, {
    status,
    headers: { "cache-control": "private, no-store" },
  });
}

function authorizedScope(request) {
  const group = process.env.ACTION_TOKEN_SHA256;
  const dm = process.env.DM_ACTION_TOKEN_SHA256;
  const token = /^Bearer ([a-f0-9]{64})$/.exec(
    request.headers.get("authorization") || "",
  )?.[1];
  if (!token || (group && group === dm)) return null;
  const digest = createHash("sha256").update(token).digest();
  for (const [scope, key] of [
    ["group", group],
    ["dm", dm],
  ]) {
    if (
      /^[a-f0-9]{64}$/.test(key) &&
      timingSafeEqual(digest, Buffer.from(key, "hex"))
    )
      return scope;
  }
  return null;
}

export async function readJson(request) {
  const reader = request.body.getReader();
  let size = 0;
  const chunks = [];
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if ((size += value.length) > MAX_REQUEST) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const data = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  return data;
}

async function payload(request, allowed) {
  const data = await readJson(request);
  if (!data) return null;
  const { action, scope = "group", ...args } = data;
  if (scope !== allowed) return null;
  const parsed = parseAction(action, args);
  return parsed ? { op: allowed, ...parsed } : null;
}

// One JSON request per socket, half-close, one line of JSON in response.
export function callStore(action, path = process.env.BRIDGE_SOCKET) {
  const body = JSON.stringify(action);
  if (!path?.startsWith("/") || Buffer.byteLength(body) > MAX_REQUEST)
    throw Error();
  return new Promise((resolve, reject) => {
    const socket = net.createConnection({ path });
    const timer = setTimeout(() => socket.destroy(new Error("timeout")), 35000);
    const chunks = [];
    let size = 0;
    socket.on("connect", () => socket.end(body));
    socket.on("data", (chunk) => {
      if ((size += chunk.length) > MAX_REPLY)
        return socket.destroy(new Error("oversize"));
      chunks.push(chunk);
    });
    socket.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8");
        if (!raw.endsWith("\n")) throw Error();
        resolve(JSON.parse(raw));
      } catch {
        reject(new Error("invalid_reply"));
      }
    });
    socket.on("error", reject);
    socket.on("close", () => {
      clearTimeout(timer);
      reject(new Error("closed"));
    });
  });
}

export async function POST(request) {
  const allowed = authorizedScope(request);
  if (!allowed) return reply({ error: "unauthorized" }, 401);
  const action = await payload(request, allowed).catch(() => null);
  if (!action) return reply({ error: "invalid_arguments" }, 400);
  if (request.signal.aborted) return reply({ error: "cancelled" }, 408);
  try {
    const result = await callStore(action);
    if (!result || typeof result !== "object" || Array.isArray(result))
      throw Error();
    return result.error ? reply({ error: result.error }, 409) : reply(result);
  } catch {
    return reply({ error: "unavailable" }, 503);
  }
}
