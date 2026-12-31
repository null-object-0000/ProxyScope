// Publish exactly the tarball tested by CI. A failed GitHub release can be retried.
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { setTimeout: sleep } = require("node:timers/promises");
const assert = require("node:assert/strict");

async function metadata(version) {
  const response = await fetch(
    "https://registry.npmjs.org/proxyscope/" + version,
    {
      signal: AbortSignal.timeout(15000),
    },
  );
  if (response.status === 404) return null;
  if (!response.ok) throw Error("npm registry HTTP " + response.status);
  return response.json();
}

async function publish(version) {
  assert.match(version, /^\d+\.\d+\.\d+(-[\w.-]+)?$/);
  const tar = "./proxyscope-" + version + ".tgz";
  const integrity =
    "sha512-" + createHash("sha512").update(readFileSync(tar)).digest("base64");
  let remote = await metadata(version);
  if (!remote) {
    const tag = version.includes("-") ? "next" : "latest";
    if (tag === "latest") {
      const latest = await metadata("latest");
      if (
        latest &&
        latest.version.localeCompare(version, "en", { numeric: true }) > 0
      )
        throw Error("Refusing to move latest back from " + latest.version);
    }
    execFileSync(
      "npm",
      [
        "publish",
        tar,
        "--access",
        "public",
        "--tag",
        tag,
        "--registry=https://registry.npmjs.org",
        "--ignore-scripts",
      ],
      { stdio: "inherit" },
    );
    for (let i = 0; i < 12 && !remote; i++) {
      await sleep(5000);
      remote = await metadata(version);
    }
  }
  assert.equal(
    remote?.dist?.integrity,
    integrity,
    "Registry tarball missing or different from the tested package",
  );
  console.log("Verified proxyscope@" + version, integrity);
}

publish(process.argv[2]).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
