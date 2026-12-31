function quality(tests: Sample[], direction: 1 | 2, threshold = 50) {
  const valid = tests.filter((t) => t[direction] != null);
  if (!valid.length) return null;
  const last = valid.at(-1);
  const older = valid
    .slice(0, -1)
    .filter((t) => t[3] === last[3] && last[0] - t[0] <= 7 * 86400)
    .slice(-5);
  const v = older.map((t) => t[direction]).sort((a, b) => a - b);
  const base = v.length
    ? (v[Math.floor((v.length - 1) / 2)] + v[Math.floor(v.length / 2)]) / 2
    : null;
  const change = base ? 100 * (last[direction] / base - 1) : null;
  return {
    value: last[direction],
    ts: last[0],
    base,
    count: v.length,
    change,
    alert: change != null && change <= -threshold,
  };
}
