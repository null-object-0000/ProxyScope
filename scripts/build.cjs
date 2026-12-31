const { execFileSync } = require("node:child_process");
const ext = process.platform === "win32" ? ".exe" : "";
execFileSync("go", ["build", "-trimpath", "-o", "dist/ProxyScope" + ext, "."], {
  stdio: "inherit",
});
