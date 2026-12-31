"use strict";
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { mkdirSync, copyFileSync, chmodSync, rmSync } = require("node:fs");
const run = promisify(execFile);
const systems = { linux: "Linux", darwin: "macOS", win32: "Windows" };
const arches = { x64: "X64", arm64: "ARM64" };

async function build(os, arch) {
  const env = {
    ...process.env,
    CGO_ENABLED: "0",
    GOOS: os === "win32" ? "windows" : os,
    GOARCH: arch === "x64" ? "amd64" : arch,
    GOMAXPROCS: "4",
  };
  const ext = os === "win32" ? ".exe" : "";
  const file = `dist/npm/${os}-${arch}${ext}`;
  console.log("Building", file);
  await run("go", ["build", "-trimpath", "-ldflags=-s -w", "-o", file, "."], {
    env,
  });
  chmodSync(file, 0o755);
  copyFileSync(file, `dist/ProxyScope-${systems[os]}-${arches[arch]}${ext}`);
}
async function main() {
  rmSync("dist/npm", { recursive: true, force: true });
  mkdirSync("dist/npm", { recursive: true });
  await Promise.all(
    Object.keys(systems).map(async (os) => {
      for (const arch of Object.keys(arches)) await build(os, arch);
    }),
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
