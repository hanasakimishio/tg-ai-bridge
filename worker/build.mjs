// Build only the worker and the designated project's MCP capability.
import {
  mkdir,
  copyFile,
  lstat,
  readFile,
  readdir,
  writeFile,
} from "node:fs/promises";

const file = (name) => new URL("../" + name, import.meta.url);
const manifest = JSON.parse(
  await readFile(file(".openai/hosting.json"), "utf8"),
);
if (typeof manifest.project_id !== "string" || !manifest.project_id.trim()) {
  throw new Error("Set your own project_id in the local .openai/hosting.json.");
}
// Refuse a mixed output tree instead of bundling old files or deleting user data.
for (const [dir, allowed] of [
  ["dist", ["server", ".openai"]],
  ["dist/server", ["index.js"]],
  ["dist/.openai", ["hosting.json"]],
]) {
  await mkdir(file(dir), { recursive: true });
  if (!(await lstat(file(dir))).isDirectory())
    throw new Error("Invalid output directory");
  for (const item of await readdir(file(dir), { withFileTypes: true })) {
    if (
      !allowed.includes(item.name) ||
      !(dir === "dist" ? item.isDirectory() : item.isFile())
    ) {
      throw new Error(
        "Use a clean dist directory for the private worker build.",
      );
    }
  }
}
await copyFile(file("worker/index.js"), file("dist/server/index.js"));
await writeFile(
  file("dist/.openai/hosting.json"),
  JSON.stringify(
    { project_id: manifest.project_id, capabilities: ["mcp"] },
    null,
    2,
  ) + "\n",
);
