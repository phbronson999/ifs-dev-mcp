// Starts ifs-dev-mcp.exe the way Claude Code and VS Code start an MCP server (Node,
// stdin/stdout pipes, no console window) and checks that it answers: initialize, the
// tool and prompt lists, one rendered prompt (so the bundled prompt files are found)
// and the status tool. Needs only node.exe, no Python.
//   node packaging\smoke.mjs dist\ifs-dev-mcp.exe [timeout seconds per request]
//
// Windows PowerShell's Process class isn't used: with the exe's launcher process in
// between, its pipes never deliver the server's answer.
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

const [exe, timeoutArg] = process.argv.slice(2);
if (!exe) {
  console.error("usage: node smoke.mjs <ifs-dev-mcp.exe> [timeout seconds]");
  process.exit(2);
}
const timeoutMs = Number(timeoutArg ?? 120) * 1000;

const server = spawn(exe, [], { stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
let stderr = "";
server.stderr.on("data", (d) => (stderr += d));
server.on("error", (e) => fail(`couldn't start ${exe}: ${e.message}`));

const waiting = new Map();
createInterface({ input: server.stdout }).on("line", (line) => {
  const m = JSON.parse(line);
  if (m.id !== undefined && waiting.has(m.id)) waiting.get(m.id)(m);
});

function fail(why) {
  console.log(`FAILED: ${why}\nserver stderr:\n${stderr}`);
  if (server.pid) spawn("taskkill", ["/T", "/F", "/PID", String(server.pid)]);
  process.exit(1);
}

function send(msg) {
  server.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...msg }) + "\n");
}

function request(id, method, params) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => fail(`no answer to request ${id} (${method}) within ${timeoutMs / 1000} s`), timeoutMs);
    waiting.set(id, (m) => {
      clearTimeout(timer);
      waiting.delete(id);
      if (m.error) fail(`request ${id} (${method}) failed: ${m.error.message}`);
      resolve(m.result);
    });
    send({ id, method, ...(params ? { params } : {}) });
  });
}

console.log(`started ${exe} (pid ${server.pid})`);
const init = await request(1, "initialize", {
  protocolVersion: "2025-06-18",
  capabilities: {},
  clientInfo: { name: "smoke", version: "0" },
});
console.log(`server: ${init.serverInfo.name} ${init.serverInfo.version}`);
send({ method: "notifications/initialized" });

const { tools } = await request(2, "tools/list");
console.log(`tools: ${tools.length}`);
if (tools.length < 10) fail(`expected the server's tools, got ${tools.length}`);

const { prompts } = await request(3, "prompts/list");
console.log(`prompts: ${prompts.map((p) => p.name).join(", ")}`);
if (prompts.length < 1) fail("no prompts: the prompt files weren't bundled");

const prompt = await request(4, "prompts/get", {
  name: "extend-enumeration",
  arguments: { enumeration: "ExampleType", values: "Extra" },
});
const text = prompt.messages?.[0]?.content?.text ?? "";
if (text.length < 200) fail("the extend-enumeration prompt didn't render");
console.log(`prompt: ${text.length} characters`);

const status = (await request(5, "tools/call", { name: "status", arguments: {} })).content[0].text;
if (!status.startsWith("ifs-dev-mcp ")) fail(`unexpected status: ${status}`);
console.log("status:");
for (const line of status.split("\n").slice(0, 3)) console.log(`  ${line}`);

const exitTimer = setTimeout(() => fail("the server didn't exit after stdin closed"), 60000);
server.on("exit", (code) => {
  clearTimeout(exitTimer);
  console.log(`exit: ${code}`);
  if (code !== 0) fail(`the server exited with ${code}`);
  console.log("OK");
});
server.stdin.end();
