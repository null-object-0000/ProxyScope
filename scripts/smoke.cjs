// Run the packaged CLI against a loopback controller with an isolated home.
const { createServer, get } = require("node:http");
const { mkdtempSync, writeFileSync, rmSync } = require("node:fs");
const { execFileSync, spawn } = require("node:child_process");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");
const { once } = require("node:events");
const assert = require("node:assert/strict");
const { setTimeout: delay } = require("node:timers/promises");
const pkg = require("../package.json");
const home = mkdtempSync(join(tmpdir(), "proxyscope-test-"));
const env = {
  ...process.env,
  HOME: home,
  USERPROFILE: home,
  MOCK_TOKEN: "mock",
};
const controller = createServer((req, res) => {
  if (req.headers.authorization !== "Bearer mock")
    return res.writeHead(403).end();
  res.end(
    JSON.stringify({
      connections: [
        { id: "one", chains: ["test"], upload: Date.now(), download: 0 },
      ],
    }),
  );
});
async function listen(s) {
  s.listen(0, "127.0.0.1");
  await once(s, "listening");
  return s.address().port;
}
function read(url) {
  return new Promise((resolve, reject) => {
    get(url, { agent: false }, (res) => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => (body += chunk));
      res.on("end", () =>
        res.statusCode === 200 ? resolve(body) : reject(Error(body)),
      );
    }).on("error", reject);
  });
}
async function main() {
  const tar = resolve(process.argv[2] || `proxyscope-${pkg.version}.tgz`);
  let child;
  try {
    const npm = process.env.npm_execpath;
    execFileSync(
      process.execPath,
      [
        npm,
        "install",
        "--offline",
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        tar,
      ],
      { cwd: home, env },
    );
    const cli = join(
      home,
      "node_modules",
      "proxyscope",
      "bin",
      "proxyscope.cjs",
    );
    assert.equal(
      execFileSync(process.execPath, [cli, "--version"], { env })
        .toString()
        .trim(),
      pkg.version,
    );
    const port = await listen(controller);
    const panel = createServer();
    const panelPort = await listen(panel);
    panel.close();
    writeFileSync(
      join(home, "clients.json"),
      JSON.stringify([
        {
          name: "mock",
          controller: "127.0.0.1:" + port,
          secret_env: "MOCK_TOKEN",
        },
      ]),
    );
    child = spawn(
      process.execPath,
      [
        cli,
        "--no-open",
        "--config",
        "clients.json",
        "--port",
        String(panelPort),
      ],
      { cwd: home, env, stdio: "inherit" },
    );
    const base = "http://127.0.0.1:" + panelPort;
    let data;
    for (let i = 0; i < 100; i++) {
      if (child.exitCode !== null) throw Error("CLI exited unexpectedly");
      await delay(100);
      try {
        data = JSON.parse(await read(base + "/data"));
      } catch {
        continue;
      }
      // A saved activity row may appear one poll before the live snapshot.
      if (data.nodes[0]?.live?.[0] > 0) break;
    }
    assert.ok(data.status.mock.online);
    assert.equal(data.nodes[0].profile, "client/mock");
    assert.ok(data.nodes[0].live?.[0] > 0, "No live upload sample within 10s");
    const page = await read(base + "/");
    for (const [, src] of page.matchAll(/<script src="([^"]+)"/g))
      assert.ok((await read(base + src)).length);
    console.log("Packaged CLI and live samples OK");
  } finally {
    if (child && child.exitCode === null) {
      const exit = once(child, "exit");
      child.kill("SIGTERM");
      await exit;
    }
    controller.close();
    rmSync(home, { recursive: true, force: true });
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
