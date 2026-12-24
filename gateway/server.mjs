import http from "node:http";
import { Readable } from "node:stream";
import { pathToFileURL } from "node:url";
import { POST } from "./route.mjs";

export function createGateway() {
  return http.createServer({ requestTimeout: 10000 }, async (req, res) => {
    if (req.method !== "POST" || req.url !== "/telegram") {
      return res.writeHead(404).end();
    }
    try {
      const result = await POST(
        new Request("http://127.0.0.1/telegram", {
          method: "POST",
          headers: req.headers,
          body: Readable.toWeb(req),
          duplex: "half",
        }),
      );
      res
        .writeHead(result.status, Object.fromEntries(result.headers))
        .end(await result.text());
    } catch {
      res.writeHead(500).end();
    }
  });
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const keys = [
    process.env.ACTION_TOKEN_SHA256,
    process.env.DM_ACTION_TOKEN_SHA256,
  ].filter(Boolean);
  if (
    !keys.length ||
    new Set(keys).size !== keys.length ||
    !keys.every((key) => /^[a-f0-9]{64}$/.test(key)) ||
    !process.env.BRIDGE_SOCKET?.startsWith("/")
  ) {
    throw new Error(
      "Set distinct gateway key hashes and an absolute BRIDGE_SOCKET.",
    );
  }
  createGateway().listen(Number(process.env.PORT || 8787), "127.0.0.1");
}
