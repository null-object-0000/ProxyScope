#!/usr/bin/env node
"use strict";
const { spawn } = require("node:child_process");
const { join } = require("node:path");
const { existsSync } = require("node:fs");

const platform = process.platform + "-" + process.arch;
const suffix = process.platform === "win32" ? ".exe" : "";
const binary = join(__dirname, "..", "dist", "npm", platform + suffix);
if (!existsSync(binary)) {
  console.error("ProxyScope 未提供当前平台的程序 " + platform);
  process.exit(1);
}
const child = spawn(binary, process.argv.slice(2), { stdio: "inherit" });
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    if (!child.killed) child.kill(signal);
  });
}
child.on("error", (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
child.on("exit", (code, signal) => {
  process.exitCode = code ?? (signal === "SIGINT" ? 130 : 143);
});
