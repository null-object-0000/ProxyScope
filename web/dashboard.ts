function $(id: "detail" | "setup" | "bestDialog"): HTMLDialogElement;
function $(id: "trends"): HTMLElement & { refresh(): void };
function $(
  id:
    | "group"
    | "choose"
    | "direction"
    | "duration"
    | "cap"
    | "order"
    | "bestRole"
    | "bestMetric"
    | "bestProfile"
    | "bestNode"
    | "bestMode"
    | "filter",
): HTMLSelectElement;
function $(id: "form" | "bestForm"): HTMLFormElement;
function $(
  id:
    | "query"
    | "pattern"
    | "limit"
    | "allow"
    | "host"
    | "bestBudget"
    | "bestAuto"
    | `check${number}`,
): HTMLInputElement;
function $(
  id:
    | "go"
    | "verify"
    | "bestGo"
    | "route"
    | "batch"
    | "ping"
    | `${string}Switch`
    | `${string}Test`,
): HTMLButtonElement;
function $(id: string): HTMLElement;
function $(id: string) {
  return document.getElementById(id);
}
const esc = (v: unknown) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const time = (t: number) =>
  t ? new Date(t * 1000).toLocaleString("zh-CN", { hour12: false }) : "—";
function rate(v: number, speed = true, hero = false) {
  if (v == null) return '<span class="dim">—</span>';
  let i = 0;
  while (v >= 1024 && i < 3) {
    i++;
    v /= 1024;
  }
  let unit = ["B", "KB", "MB", "GB"][i] + (speed ? "/s" : "");
  return (
    v.toFixed(i ? 2 : 0) + " " + (hero ? "<small>" + unit + "</small>" : unit)
  );
}
function notice(msg: string, bad = false, stop = false) {
  $("notice").hidden = !msg;
  $("message").textContent = msg;
  $("notice").classList.toggle("bad", bad);
  $("stop").hidden = !stop;
  $("dismiss").hidden = stop;
}
$("dismiss").onclick = () => notice("");
async function api(path: string, body?: object) {
  let r = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  let data = await r.json();
  if (!r.ok) throw Error(data.error);
  return data;
}
let groups: Group[] = [],
  hist: Record<string, SpeedHistory> = {},
  statusInfo: {
    economy?: boolean;
    speedtest_probe?: { group: string; ready: boolean };
  } = {},
  sort: "" | "name" | "delay" | keyof SpeedHistory = "",
  asc = false,
  busy = false,
  mode: string,
  node: string,
  visible: (Member & SpeedHistory)[] = [],
  connections: LiveConnection[] = [];
const group = () => groups.find((g) => g.name === $("group").value);
const icons: Record<string, string> = {
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  network: "M9 3h6v5H9z M3 16h6v5H3z M15 16h6v5h-6z M12 8v4 M6 16v-4h12v4",
  gauge:
    "M3 18a10 10 0 1 1 18 0H3Z M12 14l5-6 M11 14a1 1 0 1 0 2 0a1 1 0 1 0-2 0",
  layers: "M2 7 12 2l10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5",
  globe:
    "M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0 M2 12h20 M12 2q-8 10 0 20 8-10 0-20",
  swap: "M3 7h17l-4-4 M21 17H4l4 4",
  up: "M12 20V4m-7 7 7-7 7 7",
  down: "M12 4v16m-7-7 7 7 7-7",
  search: "M3 10a7 7 0 1 0 14 0a7 7 0 1 0-14 0 M15 15l6 6",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  sort: "m8 9 4-4 4 4m-8 6 4 4 4-4",
};
function icon(k: string) {
  return (
    '<svg aria-hidden="true" class="icon ' +
    k +
    '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    icons[k] +
    '"/></svg>'
  );
}
document
  .querySelectorAll<HTMLElement>("[data-icon]")
  .forEach((e) => e.insertAdjacentHTML("afterbegin", icon(e.dataset.icon)));
// Decorative wave field. The adjacent chart uses only controller samples.
function drawMesh(c: HTMLCanvasElement) {
  const w = c.clientWidth,
    h = c.clientHeight,
    d = Math.min(devicePixelRatio, 2);
  if (!w || !h) return;
  c.width = w * d;
  c.height = h * d;
  const ctx = c.getContext("2d");
  ctx.scale((w * d) / 640, (h * d) / 225);
  for (let x = 12; x < 650; x += 19)
    for (let y = 10; y < 225; y += 19) {
      ctx.fillStyle = "#c4bcff30";
      ctx.fillRect(x, y, 1.1, 1.1);
    }
  function point(u: number, t: number): [number, number] {
    const x = 640 * u,
      y =
        142 +
        110 * t -
        109 * Math.exp(-Math.pow((u - 0.815 - 0.23 * t) / 0.165, 2)) -
        48 * Math.exp(-Math.pow((u - 0.35 + 0.35 * t) / 0.16, 2)) +
        32 * Math.sin(8 * u + 4.5 * t - 2.8);
    return [x, y];
  }
  ctx.lineWidth = 0.85;
  for (let j = 0; j <= 63; j++) {
    let t = j / 63;
    ctx.beginPath();
    for (let i = 0; i <= 190; i++) ctx.lineTo(...point(i / 190, t));
    let grad = ctx.createLinearGradient(230, 0, 640, 0);
    grad.addColorStop(0, "#8680ff");
    grad.addColorStop(0.55, c.id === "defaultMesh" ? "#51d2c8" : "#a491ff");
    grad.addColorStop(1, "#76eadc");
    ctx.strokeStyle = grad;
    ctx.globalAlpha = 0.3 + 0.56 * Math.pow(Math.cos(t * 6.28), 4);
    ctx.stroke();
  }
  ctx.lineWidth = 0.55;
  ctx.globalAlpha = 0.24;
  ctx.strokeStyle = "#b9caff";
  for (let i = 0; i <= 96; i++) {
    ctx.beginPath();
    for (let j = 0; j <= 63; j++) ctx.lineTo(...point(i / 96, j / 63));
    ctx.stroke();
  }
}
document
  .querySelectorAll<HTMLCanvasElement>(".hero canvas")
  .forEach((c) => new ResizeObserver(() => drawMesh(c)).observe(c));
function parts(name: string) {
  let flag = name.match(/^\p{Regional_Indicator}{2}/u)?.[0] || "",
    m =
      name.match(/[丨|]\s*(\d+(?:\.\d+)?)\s*[x×]\s*([A-Z]{2})?\s*$/i) ||
      name.match(/\[倍率[:：]\s*([\d.]+)\]$/);
  return {
    flag,
    label: name.slice(flag.length, m?.index ?? name.length).trim(),
    factor: m ? Number(m[1]) : null,
    code: m?.[2] || "",
  };
}
function displayName(name: string) {
  let { flag, label, factor } = parts(name);
  return (
    (flag ? '<span class="flag">' + esc(flag) + "</span>" : "") +
    '<span class="text">' +
    esc(label) +
    "</span>" +
    (factor !== null ? '<span class="factor">' + factor + "×</span>" : "")
  );
}
function amount(mib: number) {
  return Number((Math.ceil(mib * 100) / 100).toFixed(2)) + " MiB";
}
function estimate() {
  let switching = mode === "switch",
    batch = mode === "batch",
    eco = $("duration").value === "eco",
    dir = $("direction").value;
  $("estimate").hidden = switching;
  $("go").disabled = false;
  $("limit").disabled = !batch;
  if (switching) return;
  let g = group(),
    terms = $("pattern")
      .value.toLowerCase()
      .split("|")
      .map((x) => x.trim())
      .filter(Boolean);
  let probe = groups.find((x) => x.name === statusInfo.speedtest_probe.group);
  let allowed = new Set(probe?.nodes.map((n) => n.name));
  let candidates = batch
    ? g.nodes
        .filter(
          (n) =>
            n.is_real &&
            (!+$("cap").value ||
              (parts(n.name).factor ?? Infinity) <= +$("cap").value) &&
            (!statusInfo.speedtest_probe.ready || allowed.has(n.name)) &&
            (!terms.length ||
              terms.some((t) => n.name.toLowerCase().includes(t))),
        )
        .map((n) => n.name)
    : [mode === "single" ? node : null];
  let count = batch
    ? Math.max(
        0,
        Math.min(candidates.length, 30, Math.floor(+$("limit").value)),
      )
    : 1;
  let up = dir === "down" ? 0 : eco ? 0.25 : 4.125,
    down = dir === "up" ? 0 : eco ? 0.5 : 4,
    each = up + down;
  $("budget").textContent = count
    ? "最多 " + amount(each * count)
    : "无匹配节点";
  $("go").disabled = !count;
  $("breakdown").textContent =
    (batch ? "最多 " + count + " 个节点，每个" : "单节点") +
    "上传 " +
    up * 1024 +
    " KiB，下载 " +
    down * 1024 +
    " KiB。";
  let factors = candidates.map((n) => (n ? parts(n).factor : null));
  let cost = "出口倍率未知，请以订阅扣量为准。";
  if (count && factors.every((x) => x !== null)) {
    factors.sort((a, b) => a - b);
    let sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0) * each;
    let low = sum(factors.slice(0, count)),
      high = sum(factors.slice(-count));
    cost =
      (batch
        ? "按节点标注倍率，测满预计扣 "
        : "按节点标注的 " + factors[0] + "× 折算，测满预计扣 ") +
      (low === high ? amount(high) : amount(low) + " – " + amount(high)) +
      "。";
  }
  $("cost").textContent = count ? cost : "请修改筛选或节点数。";
  $("extra").textContent =
    (batch ? "先测 " + candidates.length + " 个候选节点的延迟。" : "") +
    "不含延迟检测、协议开销和重传。" +
    (eco ? "省流样本较小，适合初筛。" : "实际传输量可能较少。");
}
for (let id of ["direction", "duration", "limit", "pattern", "cap"])
  $(id).addEventListener("input", estimate);
let scopeNames: Partial<Record<"default" | "ai" | "catchAll", string>> = {},
  profileId = "",
  routeMode = "",
  checkedFor = "",
  exits: Record<
    string,
    {
      chain?: string[];
      error?: string;
      ip?: string;
      country?: string;
      isp?: string;
      ts?: number;
    }
  > = {},
  checkVersion = 0,
  scopeList: Group[] = [];
const lookup = (name: string) => groups.find((x) => x.name === name);
const routeKeys = ["default", "ai"] as const;
const routeLabels = { default: "默认代理", ai: "ChatGPT" };
function signature() {
  return JSON.stringify([
    profileId,
    routeMode,
    ...routeKeys.map((k) => lookup(scopeNames[k])?.chain),
  ]);
}
function resolvedAI() {
  if (routeMode !== "rule") return null;
  const chain = exits.ai?.chain;
  const target = chain?.length ? chain.at(-1) : scopeNames.ai;
  if (
    !target ||
    target === scopeNames.default ||
    target === scopeNames.catchAll
  )
    return null;
  return lookup(target);
}
function routeGroup(key: string) {
  return key === "ai" ? resolvedAI() : lookup(scopeNames.default);
}
function showRoutes() {
  const ai = resolvedAI(),
    chain = exits.ai?.chain;
  const shared =
    chain?.length &&
    (chain.includes(scopeNames.default) ||
      chain.at(-1) === scopeNames.catchAll);
  $("aiPath").textContent =
    routeMode !== "rule"
      ? "当前未使用分流规则"
      : ai
        ? lookup(ai.now)
          ? "跟随 " + ai.now
          : "独立选择 · " + ai.name
        : shared
          ? "共用默认线路 · 无独立组"
          : chain?.length
            ? "实际出口 · 无独立可切换组"
            : "未确认独立策略组";
  $("aiPath").title =
    chain?.slice().reverse().join(" → ") || ai?.chain.join(" → ") || "";

  for (const key of routeKeys) {
    const g = routeGroup(key),
      leaf =
        g?.leaf ||
        exits[key]?.chain?.[0] ||
        scopeNames[key] ||
        "未匹配到策略组",
      p = parts(leaf),
      d = exits[key];
    $(key + "Title").textContent = (p.flag ? p.flag + " " : "") + p.label;
    $(key + "Title").title = g?.chain.join(" → ") || leaf;
    $(key + "Group").textContent = g?.name || "";
    $(`${key}Switch`).disabled =
      busy || (key === "ai" && $("verify").disabled) || g?.type !== "Selector";
    $(`${key}Test`).disabled =
      busy ||
      !g ||
      !groups.some((x) => x.nodes.some((n) => n.name === leaf && n.is_real));
    const el = $(key + "Exit"),
      isp = $(key + "Isp");
    el.textContent = d?.error || "点击「核验出口」查看 IP";
    isp.textContent = key === "ai" ? "chatgpt.com" : "www.cloudflare.com";
    isp.title = "";
    if (!d?.ip) continue;
    let region = d.country;
    try {
      region = new Intl.DisplayNames(["zh-CN"], { type: "region" }).of(
        d.country,
      );
    } catch {}
    el.textContent = (region || "未知地区") + " · " + d.ip;
    const match = (!g || d.chain.includes(g.name)) && d.chain[0] === leaf;
    isp.textContent =
      (match ? "" : "实际走 " + (d.chain[0] || "未知线路") + " · ") +
      (d.isp || "运营商未知");
    isp.title = [isp.textContent, d.chain.join(" → "), time(d.ts)].join(" / ");
    isp.classList.toggle("mismatch", !match);
  }
  $("modeInfo").textContent =
    routeMode === "rule"
      ? "规则模式 · 分组生效"
      : routeMode === "global"
        ? "全局模式 · 分组选择暂不生效"
        : "直连或其他模式 · 以实测为准";
}
async function verifyRoutes() {
  const seq = ++checkVersion,
    snapshot = signature();
  const viewingAI = group()?.name === resolvedAI()?.name && !!group();
  checkedFor = snapshot;
  exits = {};
  $("verify").disabled = true;
  showRoutes();
  try {
    const res = await fetch("/api/exits", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-FlClash": "exits" },
      body: "{}",
    });
    if (!res.ok) throw Error();
    const d = await res.json();
    if (seq === checkVersion && signature() === snapshot) {
      exits = d;
      if (
        viewingAI &&
        resolvedAI() &&
        group()?.name === scopeNames.ai &&
        resolvedAI().name !== scopeNames.ai
      ) {
        $("group").value = resolvedAI().name;
        $("group").dispatchEvent(new Event("change"));
      }
    }
  } catch {
    if (seq === checkVersion)
      exits = {
        default: { error: "检测失败，请重新核验" },
        ai: { error: "检测失败，请重新核验" },
      };
  } finally {
    if (seq === checkVersion) {
      $("verify").disabled = false;
      showRoutes();
    }
  }
}
$("verify").onclick = verifyRoutes;
for (const key of routeKeys) {
  for (const op of ["Switch", "Test"])
    $(key + op).onclick = () => {
      const g = routeGroup(key);
      if (!g || busy) return;
      if (group() !== g) {
        $("group").value = g.name;
        $("group").dispatchEvent(new Event("change"));
      }
      if (op === "Test") setup("single", g.leaf);
      else setup("switch");
    };
}
function selectedScopes() {
  return scopeList.filter((g, i) => $(`check${i}`).checked);
}
function formatScope(g: Group) {
  const key = routeKeys.find((k) => routeGroup(k)?.name === g.name);
  return key ? routeLabels[key] + "（" + g.name + "）" : g.name;
}
function scopePreview() {
  let target = $("choose").value;
  scopeList.forEach((g, i) => {
    let cb = $(`check${i}`);
    cb.disabled = !g.nodes.some((n) => n.name === target);
    if (cb.disabled) cb.checked = false;
    $("description" + i).textContent = cb.disabled
      ? "此组不包含该节点"
      : "当前选择 · " + g.now;
  });
  const selected = selectedScopes(),
    names = selected.map((x) => x.name);
  const following = groups.filter(
    (g) =>
      !names.includes(g.name) &&
      g.name !== statusInfo.speedtest_probe.group &&
      g.chain.some((n) => names.includes(n) && lookup(n).now !== target),
  );
  $("followers").textContent = following.length
    ? "跟随这些组的线路也会变化，包括 " +
      following.map((g) => g.name).join("、") +
      "。"
    : "";
  $("go").disabled =
    !selected.length || selected.every((x) => x.now === target);
  $("go").textContent =
    "确认切换" + (names.length ? " " + names.length + " 个组" : "");
}
function makeScopes(g: Group) {
  scopeList = [...new Set([g, ...routeKeys.map(routeGroup)])].filter(
    (x) => x?.type === "Selector",
  );
  $("checks").innerHTML = scopeList
    .map(
      (x, i) =>
        '<label><input id="check' +
        i +
        '" type="checkbox" ' +
        (i === 0 ? "checked" : "") +
        "><span>" +
        esc(formatScope(x)) +
        '<small id="description' +
        i +
        '"></small></span></label>',
    )
    .join("");
  scopePreview();
}
$("checks").onchange = scopePreview;
$("choose").onchange = scopePreview;

function consumption(results: Measurement[]) {
  let ok = results.filter((r) => r.ok && typeof r.payload_bytes === "number");
  if (!ok.length) return "";
  let total = ok.reduce((sum, r) => sum + r.payload_bytes, 0);
  return "　成功样本传输 " + amount(total / 1048576);
}

const columns = [
  ["name", "节点"],
  ["delay", "延迟"],
  ["up", "↑ 最近上传"],
  ["down", "↓ 最近下载"],
  ["pu", "上传峰值"],
  ["pd", "下载峰值"],
  ["ts", "最近测速"],
];
function render() {
  const g = group();
  if (!g) return;
  $("groupSwitch").hidden = g.type !== "Selector";
  if (signature() !== checkedFor) exits = {};
  showRoutes();
  const q = $("query").value.trim().toLowerCase(),
    f = $("filter").value;
  let list = g.nodes
    .filter((n) => n.is_real)
    .map((n) => ({ ...n, ...hist[n.name], delay: n.delay || null }));
  visible = list.filter(
    (n) =>
      n.name.toLowerCase().includes(q) &&
      (f === "all" ||
        (f === "ts" ? n.ts : f === "used" ? n.pu || n.pd : !n.ts)),
  );
  visible.sort((a, b) => {
    if (!sort)
      return (
        +(b.name === g.leaf) - +(a.name === g.leaf) ||
        (b.ts || 0) - (a.ts || 0) ||
        (b.pu || b.pd || 0) - (a.pu || a.pd || 0)
      );
    if (a[sort] == null || b[sort] == null)
      return +(a[sort] == null) - +(b[sort] == null);
    return (
      (asc ? 1 : -1) *
      (sort === "name" ? a.name.localeCompare(b.name, "zh") : a[sort] - b[sort])
    );
  });
  $("count").textContent =
    visible.length === list.length
      ? String(list.length)
      : visible.length + " / " + list.length;
  const maxima = (["up", "down"] as const).map((k) =>
    Math.max(1, ...list.map((n) => n[k] || 0)),
  );
  $("columns").innerHTML =
    "<tr>" +
    columns
      .map(
        ([k, v]) =>
          '<th data-key="' +
          k +
          '" class="sortable ' +
          (k === "delay" ? "latency" : "") +
          '">' +
          v +
          (sort === k ? (asc ? " ↑" : " ↓") : icon("sort")) +
          "</th>",
      )
      .join("") +
    "<th>操作</th></tr>";
  $("rows").innerHTML =
    visible
      .map((n, i) => {
        let active = n.name === g.leaf;
        return (
          '<tr class="' +
          (active ? "active" : "") +
          '" data-i="' +
          i +
          '"><td><button class="name link" title="' +
          esc(n.name) +
          '">' +
          displayName(n.name) +
          "</button>" +
          (n.sample === 2 ? '<span class="tag">轻测</span>' : "") +
          (active ? '<span class="tag">本组选中</span>' : "") +
          '</td><td class="latency">' +
          (n.delay ? n.delay + " ms" : "—") +
          "</td>" +
          (["up", "down", "pu", "pd"] as const)
            .map(
              (k, j) =>
                '<td title="' +
                time(n[(["up_ts", "down_ts", "tu", "td"] as const)[j]]) +
                '" class="' +
                (["up", "down"][j] || "") +
                '">' +
                rate(n[k] || null) +
                dropBadge(n.name, j) +
                (j < 2 && n[k]
                  ? '<span class="meter"><i style="width:' +
                    Math.max(2, (100 * n[k]) / maxima[j]) +
                    '%"></i></span>'
                  : "") +
                "</td>",
            )
            .join("") +
          '<td class="muted" title="' +
          time(n.ts) +
          '">' +
          (n.ts
            ? time(n.ts)
                .replace(/^\d+\//, "")
                .slice(0, -3)
            : "—") +
          '</td><td><div class="op"><button class="link test">' +
          icon("gauge") +
          "测速</button>" +
          (g.type !== "Selector"
            ? ""
            : '<button class="link switch">切换</button>') +
          "</div></td></tr>"
        );
      })
      .join("") ||
    '<tr><td class="empty" colspan="8">' +
      (list.length
        ? "没有匹配的节点，请调整搜索或筛选条件。"
        : "该策略组没有独立节点，请选择其他策略组。") +
      "</td></tr>";
}
$("columns").onclick = (e) => {
  let k = (e.target as HTMLElement).dataset.key;
  if (k) {
    asc = k === sort ? !asc : ["name", "delay"].includes(k);
    sort = k as typeof sort;
    render();
  }
};
$("group").onchange = () => {
  sort = "";
  $("filter").value = "all";
  $("query").value = "";
  render();
};
$("query").oninput = $("filter").onchange = render;
let refreshId = 0;
let drops = new Map();
function renderQuality(series: Pick<Snapshot, "nodes">) {
  const warnings: string[] = [];
  drops.clear();
  for (const n of series.nodes) {
    const qs = ([1, 2] as const).map((k) =>
      quality(n.tests, k, Number(localStorage.threshold) || 50),
    );
    if (n.profile === profileId) drops.set(n.name, qs);
    qs.forEach((q, i) => {
      if (q?.alert && Date.now() / 1000 - q.ts < 86400)
        warnings.push(
          n.label +
            " · " +
            parts(n.name).label +
            " " +
            (i ? "下载" : "上传") +
            " ↓ " +
            (-q.change).toFixed(1) +
            "%",
        );
    });
  }
  $("quality").classList.toggle("warn", !!warnings.length);
  $("qualityText").textContent = warnings.length
    ? "近 24 小时测速降幅　" +
      warnings.slice(0, 2).join("　") +
      (warnings.length > 2 ? " 等 " + warnings.length + " 项" : "")
    : "近 24 小时 · 暂无达到 " +
      (Number(localStorage.threshold) || 50) +
      "% 降幅的可比测速记录";
}
function dropBadge(name: string, k: number) {
  const q = drops.get(name)?.[k];
  return q?.alert
    ? '<span class="drop" title="此前 ' +
        q.count +
        " 次同模式中位数 " +
        rate(q.base) +
        '">↓ ' +
        (-q.change).toFixed(1) +
        "%</span>"
    : "";
}
async function refresh() {
  const id = ++refreshId;
  try {
    let [series, s, p, h] = await Promise.all([
      api("quality").catch((): null => null),
      api("status"),
      api("proxies"),
      api("history"),
    ]);
    if (id !== refreshId) return;
    let old = $("group").value;
    const changed = profileId && profileId !== p.profile;
    const role = routeKeys.find((k) => routeGroup(k)?.name === old);
    if (changed) {
      exits = {};
      checkVersion++;
      checkedFor = "";
      $("query").value = "";
      $("filter").value = "all";
      sort = "";
      if ($("setup").open) $("setup").close();
      if ($("detail").open) $("detail").close();
      notice("");
    }
    groups = p.groups;
    scopeNames = p.scopes || {};
    profileId = p.profile;
    routeMode = p.mode;
    if (changed && role) old = routeGroup(role)?.name || scopeNames.default;
    if (!groups.some((g) => g.name === old))
      old = scopeNames.default || groups.find((g) => g.real_count)?.name;

    statusInfo = s;
    hist = h.data;
    if (series?.nodes) renderQuality(series);
    else $("qualityText").textContent = "趋势数据暂不可用";
    if (
      changed ||
      !$("group").matches(":focus") ||
      !groups.some((g) => g.name === old)
    ) {
      $("group").replaceChildren(
        ...groups.map((g) => new Option(g.name, g.name, false, g.name === old)),
      );
    }
    $("state").textContent = (s.profile.label || "本机") + " · 已连接";
    $("state").className = "online";
    render();
  } catch (e) {
    if (id !== refreshId) return;
    $("state").textContent = "连接失败";
    $("state").className = "";
    notice(e.message, true);
  }
}
async function details(n: Member & SpeedHistory) {
  $("detailName").textContent = n.name;
  $("peaks").innerHTML = (["pu", "pd"] as const)
    .map(
      (k, i) =>
        "<div><small>" +
        ["上传峰值", "下载峰值"][i] +
        "</small><b>" +
        rate(n[k] || null) +
        "</b><small>" +
        time(n[i ? "td" : "tu"]) +
        "</small></div>",
    )
    .join("");
  $("historyBody").textContent = "读取中…";
  $("detail").showModal();
  try {
    let h = await api("history?node=" + encodeURIComponent(n.name));
    $("historyBody").innerHTML = h.data.length
      ? "<table><thead><tr><th>测速时间</th><th>上传</th><th>下载</th><th>建连</th><th>测试数据</th></tr></thead><tbody>" +
        h.data
          .map(
            (t: {
              ts: number;
              up: number;
              down: number;
              ms: number;
              payload: number;
              economy: number;
            }) =>
              "<tr><td>" +
              time(t.ts) +
              "</td><td>" +
              rate(t.up) +
              "</td><td>" +
              rate(t.down) +
              "</td><td>" +
              t.ms +
              " ms</td><td>" +
              (t.payload == null
                ? "—"
                : (t.economy === 2 ? "轻测 " : t.economy ? "省流 " : "") +
                  amount(t.payload / 1048576)) +
              "</td></tr>",
          )
          .join("") +
        "</tbody></table>"
      : '<div class="empty">这个节点还没有成功的测速记录。</div>';
  } catch (e) {
    $("historyBody").textContent = e.message;
  }
}
function setup(kind: string, name?: string) {
  if (busy || !group()) return;
  mode = kind;
  node = name;
  let g = group(),
    switching = kind === "switch",
    batch = kind === "batch",
    route = kind === "route";
  $("actionTitle").textContent = {
    switch: "切换节点",
    batch: "批量测速",
    route: "测当前路由",
    single: "单节点测速",
  }[kind];
  $("target").textContent = route
    ? "测试 speed.cloudflare.com 实际经过的节点，可能与当前策略组不同。"
    : g.name + (name && !switching ? " · " + name : "");
  $("picker").hidden = !switching;
  $("multi").hidden = !batch;
  $("options").hidden = switching;
  $("pattern").value = $("query").value;
  $("choose").replaceChildren(
    ...g.nodes.map(
      (n) => new Option(n.name, n.name, false, n.name === (name || g.now)),
    ),
  );
  $("warning").hidden = switching || route || statusInfo.speedtest_probe.ready;
  $("allow").checked = false;
  $("allow").required = !$("warning").hidden;
  $("go").textContent = switching ? "确认切换" : "开始测速";
  $("duration").querySelector<HTMLOptionElement>('[value="eco"]').disabled =
    !statusInfo.economy;
  if (!statusInfo.economy && $("duration").value === "eco")
    $("duration").value = "3.5";
  estimate();
  $("scopePanel").hidden = !switching;
  if (switching) {
    $("target").textContent =
      routeMode === "rule" ? "规则模式" : "当前非规则模式，分组选择可能不生效";
    makeScopes(g);
  }
  $("setup").showModal();
}
$("rows").onclick = (e) => {
  let b = (e.target as HTMLElement).closest("button");
  if (!b) return;
  let n = visible[Number(b.closest("tr").dataset.i)];
  if (b.classList.contains("name")) details(n);
  else setup(b.classList.contains("test") ? "single" : "switch", n.name);
};

$("groupSwitch").onclick = () => setup("switch");
$("route").onclick = () => setup("route");
$("batch").onclick = () => setup("batch");
function summary(r: Measurement) {
  if (!r.ok) throw Error(r.error || "测速失败");
  return (
    (r.node || "未知出口") +
    "　↑ " +
    (r.up_bps ? rate(r.up_bps) : "—") +
    "　↓ " +
    (r.down_bps ? rate(r.down_bps) : "—") +
    consumption([r]) +
    (r.saved ? "　已保存" : "　未保存，请检查实际出口和历史库")
  );
}
async function batchTest(params: URLSearchParams) {
  let response = await fetch("/api/speed/batch/stream?" + params, {
    headers: { "X-FlClash": "speed" },
  });
  if (!response.ok) throw Error((await response.json()).error);
  let reader = response.body.pipeThrough(new TextDecoderStream()).getReader(),
    buf = "";
  while (true) {
    let { done, value } = await reader.read();
    if (done) throw Error("测速连接中断");
    buf += value;
    while (buf.includes("\n\n")) {
      let i = buf.indexOf("\n\n"),
        [event, line] = buf.slice(0, i).split("\n");
      buf = buf.slice(i + 2);
      let d = JSON.parse(line.slice(6));
      switch (event.slice(7)) {
        case "error":
          throw Error(d.error);
        case "stage":
          notice(
            "正在检查 " + d.total_candidates + " 个节点的延迟…",
            false,
            true,
          );
          break;
        case "testing":
          notice(
            "正在测速 " + d.index + " / " + d.total + "　" + d.node,
            false,
            true,
          );
          break;
        case "result":
          hist = (await api("history")).data;
          render();
          break;
        case "done":
          if (d.cancelled) return notice("已停止，已完成的记录保留。");
          if (mode === "single") return notice(summary(d.results[0]));
          sort = params.get("down_only") === "1" ? "down" : "up";
          asc = false;
          let saved = d.results.filter(
            (r: Measurement) => r.ok && r.saved,
          ).length;
          return notice(
            "已保存 " +
              saved +
              " / " +
              d.tested +
              " 个节点的测速结果。" +
              (d.best ? "本轮最快 · " + d.best.node : "请检查线路。") +
              consumption(d.results),
            !saved,
          );
      }
    }
  }
}
async function run(fn: () => Promise<void>) {
  if (busy) return;
  busy = true;
  refreshId++;
  showRoutes();
  const controls = ["route", "group", "batch", "ping"] as const;
  controls.forEach(
    (k) =>
      ((
        document.getElementById(k) as HTMLButtonElement | HTMLSelectElement
      ).disabled = true),
  );
  try {
    await fn();
  } catch (e) {
    notice(e.message, true);
  } finally {
    await refresh();
    busy = false;
    controls.forEach(
      (k) =>
        ((
          document.getElementById(k) as HTMLButtonElement | HTMLSelectElement
        ).disabled = false),
    );
    showRoutes();
  }
}
$("form").onsubmit = (e) => {
  e.preventDefault();
  $("setup").close();
  run(async () => {
    let g = group().name,
      dir = $("direction").value,
      economy = $("duration").value === "eco",
      duration = economy ? 3.5 : +$("duration").value;
    if (mode === "switch") {
      const chosen = selectedScopes();
      const d = await api("proxies/use", {
        groups: chosen.map((x) => x.name),
        profile: profileId,
        expected: Object.fromEntries(chosen.map((x) => [x.name, x.now])),
        node: $("choose").value,
      });
      checkedFor = "";
      return notice(
        "内核已确认 · " +
          chosen.map(formatScope).join("、") +
          " → " +
          d.now +
          (d.related.length ? "。跟随变化的组有 " + d.related.join("、") : "") +
          "。已有连接可能沿用原线路。",
      );
    }
    notice("正在测速，请稍候…");
    if (mode === "route")
      return notice(
        summary(
          await api("speed/current", {
            duration,
            economy,
            up_only: dir === "up",
            down_only: dir === "down",
          }),
        ),
      );
    let params = new URLSearchParams(
      Object.entries({
        group: g,
        top: mode === "single" ? 1 : $("limit").value,
        economy: +economy,
        max_factor: mode === "batch" ? $("cap").value : 0,
        duration,
        allow_live: +$("allow").checked,
        up_only: +(dir === "up"),
        down_only: +(dir === "down"),
        sort: dir === "down" ? "down" : "up",
      }).map(([k, v]) => [k, String(v)]),
    );
    if (mode === "single") params.set("node", node);
    else
      params.set(
        "filter",
        $("pattern")
          .value.split("|")
          .map((x) => x.trim().replace(/[.*+?^$(){}[\]\\]/g, "\\$&"))
          .filter(Boolean)
          .join("|"),
      );
    await batchTest(params);
  });
};
$("stop").onclick = async () => {
  await api("speed/cancel", {});
  notice("正在停止，等待当前请求结束…");
};
$("ping").onclick = () =>
  run(async () => {
    if (
      !confirm(
        "将对组内 " +
          group().real_count +
          " 个节点发起小请求，仅测延迟。握手和响应也会消耗流量，继续吗？",
      )
    )
      return;
    notice("正在测量组内节点延迟…");
    let r = await api("proxies/delay", { group: group().name });
    notice(r.available + " / " + r.total + " 个节点可用");
    sort = "delay";
    asc = true;
  });
function showLinks() {
  let k = $("order").value as "up_rate" | "down_rate" | "upload" | "download",
    q = $("host").value.toLowerCase();
  let list = connections
    .filter((c) => (c.host + c.node).toLowerCase().includes(q))
    .sort((a, b) => b[k] - a[k]);
  $("total").textContent = list.length + " 条";
  $("links").innerHTML = list
    .map(
      (c) =>
        '<tr><td title="' +
        esc(c.rule) +
        '">' +
        esc(c.host) +
        '</td><td title="' +
        esc(c.chains.join(" → ")) +
        '">' +
        esc(c.node) +
        '</td><td class="up">' +
        rate(c.up_rate) +
        '</td><td class="down">' +
        rate(c.down_rate) +
        "</td><td>" +
        rate(c.upload, false) +
        "</td><td>" +
        rate(c.download, false) +
        '</td><td><button data-id="' +
        esc(c.id) +
        '" class="link">断开</button></td></tr>',
    )
    .join("");
}
async function poll() {
  if (!$("connections").hidden && !document.hidden) {
    try {
      connections = (await api("connections")).connections;
      showLinks();
    } catch (e) {
      notice(e.message, true);
    }
  }
}
$("order").onchange = $("host").oninput = showLinks;
$("links").onclick = async (e) => {
  let id = (e.target as HTMLElement).dataset.id;
  if (id && confirm("断开这条连接？")) {
    try {
      await api("connections/close", { id });
      poll();
    } catch (e) {
      notice(e.message, true);
    }
  }
};
const pages: Record<string, string> = {
  nodes: "home",
  quality: "health",
  connections: "live",
};
function showPage() {
  const route = location.hash.slice(1);
  const id = Object.hasOwn(pages, route) ? pages[route] : "home";
  const health = id === "health",
    live = id === "live";
  for (const key of Object.values(pages)) {
    $(key).classList.toggle("on", key === id);
    if (key === id) $(key).setAttribute("aria-current", "page");
    else $(key).removeAttribute("aria-current");
  }
  $("overview").hidden = health;
  $("trends").hidden = !health;
  $("connections").hidden = !live;
  $("nodes").hidden = id !== "home";
  $("title").textContent = $(id).textContent;
  document.title = "ProxyScope · " + $(id).textContent;
  if (health) $("trends").refresh();
  else {
    poll();
    if (!busy) refresh();
  }
}
for (const [key, id] of Object.entries(pages))
  $(id).onclick = () => {
    location.hash = key;
  };
window.addEventListener("hashchange", showPage);
const series: Record<string, number[]> = { up: [], down: [] },
  stream = new EventSource("/api/traffic/stream");
stream.addEventListener("traffic", (e) => {
  let d = JSON.parse(e.data);
  for (let k of ["up", "down"]) {
    series[k].push(d[k]);
    if (series[k].length > 60) series[k].shift();
  }
  for (let k of ["up", "down"]) {
    let a = series[k];
    $(k).innerHTML = rate(d[k], true, true);
    let max = Math.max(...series.up, ...series.down, d.up, d.down, 1),
      points = a
        .map((v, i) => (60 - a.length + i) * 10 + "," + (52 - (v / max) * 48))
        .join(" "),
      color = k === "up" ? "#795be2" : "#0cac98",
      svg = $(k + "Chart");
    svg.setAttribute("viewBox", "0 0 590 56");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.innerHTML =
      '<polygon fill="' +
      color +
      '" opacity=".09" points="' +
      (60 - a.length) * 10 +
      ",56 " +
      points +
      ' 590,56"/><polyline fill="none" stroke="' +
      color +
      '" vector-effect="non-scaling-stroke" stroke-width="2" stroke-linejoin="round" points="' +
      points +
      '"/>';
  }
});
stream.onerror = () => {
  for (let k of ["up", "down"]) {
    series[k] = [];
    $(k + "Chart").replaceChildren();
    $(k).textContent = "—";
  }
};
showPage();
setInterval(poll, 2000);
setInterval(() => {
  if (
    $("trends").hidden &&
    !busy &&
    !document.hidden &&
    !document.querySelector("dialog[open]")
  )
    refresh();
}, 15000);
let bestTimer: number,
  previewTimer: number,
  previewSeq = 0,
  canRun = false,
  comparing = false;
function bestBody() {
  return {
    profile: $("bestProfile").value,
    node: $("bestNode").value,
    mode: $("bestMode").value,
    role: $("bestRole").value,
    metric: $("bestMetric").value,
    budget: +$("bestBudget").value,
    auto: $("bestAuto").checked,
  };
}
function bestButton() {
  $("bestGo").textContent = comparing
    ? "选优进行中…"
    : $("bestAuto").checked
      ? "一键选优并应用"
      : "只比较，不切换";
  $("bestGo").disabled = comparing || !canRun;
}
function bestOptions() {
  const latency = $("bestMode").value === "latency";
  $("bestAuto").disabled =
    $("bestMetric").disabled =
    $("bestBudget").disabled =
      latency;
  $("presets").hidden = latency;
  if (latency) $("bestAuto").checked = false;
  const seq = ++previewSeq;
  clearTimeout(previewTimer);
  canRun = false;
  bestButton();
  if (!$("bestBudget").checkValidity()) {
    $("bestCost").textContent = "请输入 0.25 到 16384 MiB，步长 0.25";
    return;
  }
  $("bestCost").textContent = "计算名额中…";
  previewTimer = setTimeout(async () => {
    try {
      const r = await fetch("/api/best/preview", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-FlClash": "best",
        },
        body: JSON.stringify(bestBody()),
      });
      const d = await r.json();
      if (seq !== previewSeq) return;
      if (!r.ok) throw Error(d.error);
      canRun = d.count > 0;
      if (latency) {
        $("bestCost").textContent = d.probes
          ? "仅检测 " + d.probes + " 个节点的延迟，会产生少量请求流量。"
          : "没有匹配的节点或独立分组";
        bestButton();
        return;
      }
      $("bestCost").innerHTML =
        "<b>" +
        (canRun
          ? "首轮预计 " + d.count + " 个 · 预留 " + amount(d.reserved / 1048576)
          : "没有可用名额，请检查独立分组、候选与日月额度") +
        "</b>" +
        d.groups
          .map(
            (g: { label: string; count: number }) =>
              '<div style="display:flex;justify-content:space-between;gap:6px;margin-top:5px;overflow-wrap:anywhere;color:' +
              (g.count ? "#414865" : "#994316") +
              '"><span>' +
              esc(g.label) +
              '</span><b style="white-space:nowrap">' +
              g.count +
              " 个</b></div>",
          )
          .join("") +
        "<small>本轮有效上限 " +
        amount(d.limit / 1048576) +
        " · 延迟预筛 " +
        d.probes +
        " 个 · 首轮全测约 " +
        amount(d.full / 1048576) +
        " · 追加阶段按余额分配" +
        " · 计划中 " +
        d.unknown +
        " 个倍率未知</small>";
      bestButton();
    } catch (err) {
      if (seq === previewSeq) $("bestCost").textContent = err.message;
    }
  }, 200);
}
function drawBest(d: Comparison) {
  clearTimeout(bestTimer);
  comparing = !!d.running;
  bestButton();
  $("halt").hidden = !d.running;
  $("bestUsage").textContent = d.limit
    ? (d.running ? "当前" : "上轮") +
      "已尝试 " +
      d.attempts +
      " 个 · 计入预算 " +
      amount(d.charged / 1048576) +
      " / " +
      amount(d.limit / 1048576)
    : "";
  $("bestStatus").textContent = d.message || "";
  $("bestStatus").style.color = d.error ? "#ad3424" : "#47426b";
  $("bestResults").innerHTML =
    (d.results || [])
      .map(
        (r, i) =>
          '<div style="padding:12px 0;border-bottom:1px solid #e6e8ee;overflow-wrap:anywhere"><b>' +
          (d.running ? "" : i + 1 + ". ") +
          esc(r.node) +
          '</b><small style="display:block">' +
          esc(r.label) +
          " · " +
          (r.stage === "latency"
            ? "延迟检测</small>" + r.delay + " ms</div>"
            : ({
                quick: "省流",
                light: "轻测",
                full: "精测",
                repeat: "复测",
              }[r.stage] || "") +
              " × " +
              r.rounds +
              '</small><span class="up">↑ ' +
              rate(r.up_bps) +
              '</span>　<span class="down">↓ ' +
              rate(r.down_bps) +
              "</span>　" +
              r.delay +
              " ms</div>"),
      )
      .join("") +
    "<p>" +
    esc((d.skipped || []).join(" · ")) +
    "</p>";
  if (d.running) bestTimer = setTimeout(() => pollBest(true), 1100);
  else if (d.message) {
    notice(d.message, d.error);
    refresh();
  }
}
async function pollBest(ongoing: boolean) {
  try {
    const d = await api("best");
    if (ongoing || d.running || d.message) drawBest(d);
  } catch (e) {
    $("bestStatus").textContent = e.message;
    if (ongoing) bestTimer = setTimeout(() => pollBest(true), 2500);
  }
}
let inventory: Subscription[] = [],
  invSeq = 0;
function listNodes() {
  const profile = inventory.find((v) => v.id === $("bestProfile").value);
  $("bestNode").replaceChildren(
    new Option("全部候选", ""),
    ...(profile?.nodes || []).map((n) => new Option(n, n)),
  );
  $("bestNode").disabled = !profile;
  bestOptions();
}
async function loadProfiles() {
  const seq = ++invSeq;
  ++previewSeq;
  clearTimeout(previewTimer);
  canRun = false;
  bestButton();
  $("bestCost").textContent = "读取候选中…";
  $("bestProfile").disabled = $("bestNode").disabled = true;
  try {
    const r = await fetch("/inventory", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role: $("bestRole").value }),
    });
    const items: Subscription[] & { error?: string } = await r.json();
    if (seq !== invSeq) return;
    if (!r.ok) throw Error(items.error);
    inventory = items;
    $("bestProfile").replaceChildren(
      new Option("全部订阅", ""),
      ...items.map((v) => new Option(v.label + " · " + v.nodes.length, v.id)),
    );
    $("bestProfile").disabled = false;
    listNodes();
  } catch (e) {
    $("bestCost").textContent = e.message;
  }
}
$("bestProfile").onchange = listNodes;
$("bestNode").onchange = bestOptions;
$("bestRole").onchange = loadProfiles;
$("best").onclick = () => {
  if (busy) return;
  $("bestAuto").checked = false;
  loadProfiles();
  $("bestDialog").showModal();
  pollBest(false);
};
$("bestBudget").value = localStorage.getItem("bestBudget") || "4.5";
$("bestBudget").oninput =
  $("bestMode").onchange =
  $("bestMetric").onchange =
    bestOptions;
$("bestAuto").onchange = bestButton;
$("presets").onclick = (e) => {
  if ((e.target as HTMLElement).tagName === "BUTTON") {
    $("bestBudget").value = (e.target as HTMLElement).textContent;
    bestOptions();
  }
};
$("bestForm").onsubmit = async (e) => {
  e.preventDefault();
  if (!canRun || comparing) return;
  comparing = true;
  bestButton();
  localStorage.setItem("bestBudget", $("bestBudget").value);
  try {
    const r = await fetch("/api/best", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-FlClash": "best" },
      body: JSON.stringify(bestBody()),
    });
    const result = await r.json();
    if (!r.ok) throw Error(result.error);
    drawBest(result);
  } catch (err) {
    $("bestStatus").textContent = err.message;
    comparing = false;
    bestButton();
  }
};
