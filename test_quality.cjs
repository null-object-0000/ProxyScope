const assert = require("node:assert/strict");
const quality = require("node:vm").runInNewContext(
  require("fs").readFileSync("web/quality.js", "utf8") + ";quality",
);
const a = [
  [1, 100, 100, false],
  [2, 120, null, false],
  [3, 30, 100, false],
];
assert.equal(quality(a, 1).base, 110);
assert.equal(quality(a, 1).alert, true);
assert.equal(quality(a, 2).alert, false);
assert.equal(quality([...a, [4, 1, 2, true]], 1).alert, false);
assert.equal(quality([...a, [900000, 1, 2, false]], 1).alert, false);
assert.equal(quality([...a, [5, 110, 120, false]], 1).alert, false);
