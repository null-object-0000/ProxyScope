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
    | "viewBest"
    | "editBest"
    | "halt"
    | "again"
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
  sort: "" | NodeKey = "",
  asc = false,
  busy = false,
  mode: string,
  node: string,
  visible: NodeRow[] = [],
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
  let { flag, label } = parts(name);
  return (
    (flag ? '<span class="flag">' + esc(flag) + "</span>" : "") +
    '<span class="text">' +
    esc(label) +
    "</span>"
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
          : "独立分流"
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
    el.textContent = d?.error || "";
    isp.classList.remove("mismatch");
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

type NodeRow = Member & SpeedHistory & { factor: number; delayFailed: boolean };
type NodeKey = "name" | "factor" | "delay" | "up" | "down" | "ts";
let lastHeader = "";
const columns: [NodeKey, string, string][] = [
  ["name", "节点", "点击节点名称查看测速历史与日常使用峰值"],
  ["factor", "倍率", "节点标注的流量倍率，未知不按 1× 显示"],
  ["down", "下载测速", "最近一次成功的下载测试，横条相对组内最高下载速度"],
  ["up", "上传测速", "最近一次成功的上传测试，横条相对组内最高上传速度"],
  ["delay", "延迟", "本页最近探测结果，未探测时显示内核记录"],
  ["ts", "测速时间", "按最近一次成功的速度测试排序"],
];
const delaySamples = new Map<string, { ms: number; ts: number }>();
const failures = new Map<string, { message: string; ts: number }>();
function stamp(ts: number) {
  const t = new Date(ts * 1000),
    now = new Date();
  if (now.toDateString() === t.toDateString())
    return t.toTimeString().slice(0, 5);
  return (
    (now.getFullYear() === t.getFullYear() ? "" : t.getFullYear() + "/") +
    (t.getMonth() + 1) +
    "/" +
    t.getDate() +
    " " +
    t.toTimeString().slice(0, 5)
  );
}
function testRecord(n: NodeRow) {
  const failed = failures.get(n.name);
  const failure =
    failed && (!n.ts || failed.ts > n.ts)
      ? '<span class="failed" title="' +
        esc(time(failed.ts) + " · " + failed.message) +
        '">上次失败</span>'
      : "";
  if (!n.ts) return failure || '<span class="dim">未测带宽</span>';
  const split =
    n.down_ts &&
    n.up_ts &&
    (n.down_ts !== n.up_ts || n.down_sample !== n.up_sample);
  const lines = split
    ? (["down", "up"] as const)
    : ([n.down != null ? "down" : "up"] as const);
  return (
    failure +
    lines
      .map((k) => {
        const ts = (k === "down" ? n.down_ts : n.up_ts) || n.ts;
        const kind = (k === "down" ? n.down_sample : n.up_sample) ?? n.sample;
        const label = kind === 2 ? "轻测" : kind === 1 ? "省流" : "标准";
        return (
          '<span class="record" title="' +
          time(ts) +
          '">' +
          (split ? (k === "down" ? "↓ " : "↑ ") : "") +
          stamp(ts) +
          " <small>" +
          label +
          "</small></span>"
        );
      })
      .join("")
  );
}
function speedCell(n: NodeRow, k: "down" | "up", max: number) {
  const value = n[k];
  if (value == null) return '<span class="dim">—</span>';
  const ts = k === "down" ? n.down_ts : n.up_ts;
  const mib = value / 1048576;
  const display = mib > 0 && mib < 0.01 ? "&lt;0.01" : mib.toFixed(2);
  return (
    '<span class="speedValue" title="' +
    time(ts) +
    " · " +
    value +
    ' B/s">' +
    display +
    "</span>" +
    dropBadge(n.name, k === "up" ? 0 : 1, ts) +
    '<span class="meter"><i style="width:' +
    (100 * value) / max +
    '%"></i></span>'
  );
}
function render() {
  const g = group();
  if (!g) return;
  $("groupSwitch").hidden = g.type !== "Selector";
  if (signature() !== checkedFor) exits = {};
  showRoutes();
  const q = $("query").value.trim().toLowerCase(),
    f = $("filter").value;
  const list: NodeRow[] = g.nodes
    .filter((n) => n.is_real)
    .map((n) => {
      const probe = delaySamples.get(n.name);
      const ms = probe ? probe.ms : n.delay;
      return {
        ...n,
        ...hist[n.name],
        factor: n.factor ?? parts(n.name).factor,
        delay: ms > 0 ? ms : null,
        delayFailed: ms === 0 || (!!probe && ms == null),
      };
    });
  const shown = columns.filter(([k]) =>
    k === "delay"
      ? list.some((n) => n.delay != null || n.delayFailed)
      : k !== "factor" || list.some((n) => n.factor != null),
  );
  if (sort && !shown.some(([k]) => k === sort)) sort = "";
  visible = list.filter((n) => {
    if (!n.name.toLowerCase().includes(q)) return false;
    switch (f) {
      case "ts":
        return !!n.ts;
      case "used":
        return !!(n.pu || n.pd);
      case "drop":
        return !!(
          recentDrop(n.name, 0, n.up_ts) || recentDrop(n.name, 1, n.down_ts)
        );
      case "new":
        return !n.ts;
      default:
        return true;
    }
  });
  visible.sort((a, b) => {
    if (!sort)
      return (
        +(b.name === g.leaf) - +(a.name === g.leaf) || (b.ts || 0) - (a.ts || 0)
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
  const max = {
    up: Math.max(1, ...list.map((n) => n.up || 0)),
    down: Math.max(1, ...list.map((n) => n.down || 0)),
  };
  const head = shown
    .map(([k, label, help]) => {
      const state = sort === k ? (asc ? "ascending" : "descending") : "none";
      return (
        '<th scope="col" class="sortable ' +
        k +
        'Col" aria-sort="' +
        state +
        '"><button class="link" data-key="' +
        k +
        '" title="' +
        help +
        '">' +
        (label.length > 2
          ? '<span class="longLabel">' +
            label +
            '</span><span class="shortLabel">' +
            label.replace("测速", "") +
            "</span>"
          : label) +
        (k === "up" || k === "down" ? "<small>MiB/s</small>" : "") +
        (sort === k ? (asc ? " ↑" : " ↓") : icon("sort")) +
        "</button></th>"
      );
    })
    .join("");
  const header = "<tr>" + head + "<th>操作</th></tr>";
  if (lastHeader !== header) {
    $("columns").innerHTML = header;
    lastHeader = header;
  }
  $("rows").innerHTML =
    visible
      .map((n, i) => {
        const active = n.name === g.leaf;
        const probe = delaySamples.get(n.name);
        const cells = shown
          .map(([k, label]) => {
            let value: string;
            switch (k) {
              case "name":
                value =
                  '<button class="name link" title="' +
                  esc(n.name) +
                  ' · 查看详情">' +
                  displayName(n.name) +
                  "</button>" +
                  (active ? '<span class="tag">当前</span>' : "");
                break;
              case "factor":
                value =
                  n.factor == null
                    ? '<span class="dim">—</span>'
                    : '<span class="factor">' + n.factor + "×</span>";
                break;
              case "up":
              case "down":
                value = speedCell(n, k, max[k]);
                break;
              case "delay":
                value =
                  '<span title="' +
                  (probe ? time(probe.ts) : "内核记录") +
                  '">' +
                  (n.delay
                    ? n.delay + " ms"
                    : n.delayFailed
                      ? '<span class="failed">未通过</span>'
                      : '<span class="dim">未测</span>') +
                  "</span>";
                break;
              case "ts":
                value = testRecord(n);
                break;
            }
            return (
              '<td class="metric-' +
              k +
              '" data-label="' +
              label +
              (k === "up" || k === "down" ? " MiB/s" : "") +
              '">' +
              value +
              "</td>"
            );
          })
          .join("");
        return (
          '<tr class="' +
          (active ? "active" : "") +
          '" data-i="' +
          i +
          '">' +
          cells +
          '<td class="operations"><div class="op"><button class="link test">' +
          icon("gauge") +
          "测速</button>" +
          (g.type !== "Selector"
            ? ""
            : '<button class="link switch">切换</button>') +
          "</div></td></tr>"
        );
      })
      .join("") ||
    '<tr><td class="empty" colspan="' +
      (shown.length + 1) +
      '">' +
      (list.length
        ? "没有匹配的节点，请调整搜索或筛选条件。"
        : "该策略组没有独立节点，请选择其他策略组。") +
      "</td></tr>";
}
$("columns").onclick = (e) => {
  const button = (e.target as Element).closest<HTMLButtonElement>(
    "button[data-key]",
  );
  if (!button) return;
  const k = button.dataset.key as NodeKey;
  const initial = ["name", "delay", "factor"].includes(k);
  if (sort === k && asc !== initial) sort = "";
  else {
    asc = sort === k ? !asc : initial;
    sort = k;
  }
  render();
  $("rows").closest(".scroll").scrollTop = 0;
  $("columns")
    .querySelector<HTMLButtonElement>('[data-key="' + k + '"]')
    .focus({ preventScroll: true });
};
$("group").onchange = () => {
  sort = "";
  $("filter").value = "all";
  $("query").value = "";
  render();
  $("rows").closest(".scroll").scrollTop = 0;
};
$("query").oninput = $("filter").onchange = () => {
  render();
  $("rows").closest(".scroll").scrollTop = 0;
};
let refreshId = 0;
const drops = new Map<string, ReturnType<typeof quality>[]>();
function renderQuality(series: Pick<Snapshot, "nodes">) {
  let affected = 0;
  drops.clear();
  for (const n of series.nodes) {
    const qs = ([1, 2] as const).map((k) =>
      quality(n.tests, k, Number(localStorage.threshold) || 50),
    );
    if (n.profile === profileId) drops.set(n.name, qs);
    if (qs.some((q) => q?.alert && Date.now() / 1000 - q.ts < 86400))
      affected++;
  }
  $("quality").hidden = !affected;
  $("qualityText").textContent =
    "近 24 小时有 " +
    affected +
    " 个节点测速下降至少 " +
    (Number(localStorage.threshold) || 50) +
    "%";
}
function recentDrop(name: string, k: number, ts: number) {
  const q = drops.get(name)?.[k];
  return q?.alert && q.ts === ts && Date.now() / 1000 - ts < 86400 ? q : null;
}
function dropBadge(name: string, k: number, ts: number) {
  const q = recentDrop(name, k, ts);
  return q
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
      delaySamples.clear();
      failures.clear();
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
    else {
      drops.clear();
      $("quality").hidden = true;
    }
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
let detailSeq = 0;
async function details(n: Member & SpeedHistory) {
  const id = ++detailSeq;
  $("detailName").textContent = n.name;
  $("peaks").innerHTML = (["pd", "pu"] as const)
    .map(
      (k, i) =>
        "<div><small>" +
        ["下载", "上传"][i] +
        "</small><b>" +
        rate(n[k] ?? null) +
        "</b><small>" +
        time(n[i ? "tu" : "td"]) +
        "</small></div>",
    )
    .join("");
  $("historyBody").textContent = "读取中…";
  $("detail").showModal();
  try {
    let h = await api("history?node=" + encodeURIComponent(n.name));
    if (id !== detailSeq) return;
    $("historyBody").innerHTML = h.data.length
      ? "<table><thead><tr><th>测速时间</th><th>下载</th><th>上传</th><th>建连</th><th>测试数据</th></tr></thead><tbody>" +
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
              rate(t.down) +
              "</td><td>" +
              rate(t.up) +
              "</td><td>" +
              (t.ms == null ? "—" : t.ms + " ms") +
              "</td><td>" +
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
    if (id === detailSeq) $("historyBody").textContent = e.message;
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
    route: "测当前线路",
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
        case "result": {
          const item = d.item,
            key = item.requested_node;
          if (item.delay_ms > 0)
            delaySamples.set(key, { ms: item.delay_ms, ts: Date.now() / 1000 });
          if (item.ok) failures.delete(key);
          else
            failures.set(key, {
              message: item.error || "测速失败",
              ts: Date.now() / 1000,
            });
          hist = (await api("history")).data;
          render();
          break;
        }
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
    for (const [name, ms] of Object.entries<number>(r.delays || {}))
      delaySamples.set(name, { ms, ts: Date.now() / 1000 });
    notice(r.available + " / " + r.total + " 个节点可用");
    sort = "delay";
    asc = true;
    $("rows").closest(".scroll").scrollTop = 0;
  });
let frozen = false,
  routeFilter = "all",
  pollId = 0;
const moving = (c: LiveConnection) => c.down_rate + c.up_rate;
function showLinks() {
  const k = $("order").value as
    | "up_rate"
    | "down_rate"
    | "upload"
    | "download"
    | "speed";
  const q = $("host").value.trim().toLowerCase();
  const score = (c: LiveConnection) => (k === "speed" ? moving(c) : c[k]);
  const list = connections
    .filter((c) => {
      if (
        ![c.host, c.node, c.process, ...c.chains]
          .join(" ")
          .toLowerCase()
          .includes(q)
      )
        return false;
      switch (routeFilter) {
        case "moving":
          return moving(c) > 0;
        case "direct":
          return c.node === "DIRECT";
        case "proxy":
          return (
            !!c.node &&
            !["DIRECT", "PASS", "REJECT", "REJECT-DROP", "COMPATIBLE"].includes(
              c.node,
            )
          );
        default:
          return true;
      }
    })
    .sort(
      (a, b) =>
        score(b) - score(a) || b.download + b.upload - a.download - a.upload,
    );
  $("connected").textContent = String(connections.length);
  $("moving").textContent = String(
    connections.filter((c) => moving(c) > 0).length,
  );
  $("liveDown").innerHTML = rate(
    connections.reduce((s, c) => s + c.down_rate, 0),
    true,
    true,
  );
  $("liveUp").innerHTML = rate(
    connections.reduce((s, c) => s + c.up_rate, 0),
    true,
    true,
  );
  $("total").textContent = list.length + " 条";
  const speed = (v: number) =>
    v > 0 ? rate(v) : '<span class="idle">0 B/s</span>';
  $("links").innerHTML =
    list
      .map((c) => {
        const target = c.host || "未知地址";
        const sub = [c.process, c.network?.toUpperCase(), c.port]
          .filter(Boolean)
          .join(" · ");
        const line =
          c.node === "DIRECT"
            ? '<span class="direct">直连</span>'
            : esc(c.node || "未知");
        return `<tr><td><button class="link destination" data-info="${esc(c.id)}" title="${esc(target)} · 连接详情"><i class="${moving(c) > 0 ? "flowing" : ""}"></i>${esc(target)}</button><small>${esc(sub)}</small></td>
 <td title="${esc(c.chains.join(" → "))}">${line}</td>
 <td class="down">${speed(c.down_rate)}</td><td class="up">${speed(c.up_rate)}</td>
 <td title="下载 ${rate(c.download, false)} · 上传 ${rate(c.upload, false)}">${rate(c.download + c.upload, false)}</td>
 <td><button class="link disconnect" data-id="${esc(c.id)}">断开</button></td></tr>`;
      })
      .join("") ||
    '<tr><td colspan="6" class="empty">' +
      (connections.length ? "没有符合条件的连接" : "暂无活跃连接") +
      "</td></tr>";
}
async function poll() {
  if ($("connections").hidden || document.hidden || frozen) return;
  const id = ++pollId;
  try {
    const data = await api("connections");
    if (id !== pollId) return;
    connections = data.connections;
    $("updated").textContent =
      "已刷新 " + new Date().toTimeString().slice(0, 8);
    showLinks();
  } catch (e) {
    if (id === pollId) $("updated").textContent = "刷新失败，正在重试";
  }
}
$("freeze").onclick = () => {
  frozen = !frozen;
  ++pollId;
  $("freeze").textContent = frozen ? "继续刷新" : "暂停刷新";
  $("freeze").setAttribute("aria-pressed", String(frozen));
  if (!frozen) poll();
};
$("routes").onclick = (e) => {
  const b = (e.target as Element).closest("button");
  if (!b) return;
  routeFilter = b.dataset.route;
  for (const item of $("routes").querySelectorAll("button"))
    item.setAttribute("aria-pressed", String(item === b));
  showLinks();
  $("links").closest(".scroll").scrollTop = 0;
};
$("order").onchange = $("host").oninput = showLinks;
$("links").onclick = async (e) => {
  const b = (e.target as Element).closest("button");
  if (!b) return;
  const c = connections.find((x) => x.id === (b.dataset.info ?? b.dataset.id));
  if (!c) return;
  if (b.dataset.info) {
    $("targetName").textContent = c.host || "连接详情";
    $("connectionData").innerHTML = [
      ["进程", c.process],
      ["协议", c.network],
      ["目标端口", c.port],
      ["来源端口", c.source_port],
      ["路由链", c.chains.join(" → ")],
      ["匹配规则", [c.rule, c.rule_payload].filter(Boolean).join(" · ")],
      ["建立时间", c.start ? new Date(c.start).toLocaleString() : ""],
      ["累计下载", rate(c.download, false)],
      ["累计上传", rate(c.upload, false)],
    ]
      .map(([key, v]) => "<dt>" + key + "</dt><dd>" + esc(v || "—") + "</dd>")
      .join("");
    ($("connectionInfo") as HTMLDialogElement).showModal();
  } else if (confirm("断开到 " + c.host + " 的这条连接？")) {
    try {
      await api("connections/close", { id: c.id });
      ++pollId;
      connections = connections.filter((x) => x.id !== c.id);
      showLinks();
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
  $("overview").classList.toggle("liveOnly", live);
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
const picker = $("bestDialog"),
  modeInput = () =>
    $("bestForm").querySelector<HTMLInputElement>("input[name=mode]:checked")
      .value;
let bestTimer: number,
  previewTimer: number,
  previewSeq = 0,
  pollSeq = 0,
  invSeq = 0;
let canRun = false,
  comparing = false,
  loading = false,
  checking = false;
let inventory: Subscription[] = [];
function bestBody() {
  const mode = modeInput();
  return {
    profile: $("bestProfile").value,
    node: $("bestNode").value,
    mode,
    role: $("bestRole").value,
    metric: mode === "latency" ? "delay" : $("bestMetric").value,
    budget: mode === "latency" ? 4.5 : +$("bestBudget").value,
    auto: mode !== "latency" && $("bestAuto").checked,
  };
}
async function pickPost(path: string, body: object) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-FlClash": "best" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw Error(data.error || "请求失败");
  return data;
}
function bestButton(error = "") {
  const { auto, mode } = bestBody();
  $("bestGo").textContent = comparing
    ? "选优中…"
    : auto
      ? "比较并切换"
      : mode === "latency"
        ? "测延迟"
        : "开始比较";
  $("bestGo").disabled = comparing || checking || loading || !canRun;
  $("autoWarning").hidden = !auto;
  $("pickHint").classList.toggle("bad", !!error);
  $("pickHint").textContent =
    error || (auto ? "完成后核验出口" : "保持当前线路");
}
function showResults(show: boolean) {
  $("bestForm").hidden = show;
  $("resultPane").hidden = !show;
  $("editBest").setAttribute("aria-pressed", String(!show));
  $("viewBest").setAttribute("aria-pressed", String(show));
  if (show) $("resultList").scrollTop = 0;
}
$("editBest").onclick = $("again").onclick = () => {
  if (comparing) return;
  if (!$("resultPane").hidden) $("bestAuto").checked = false;
  showResults(false);
  bestOptions();
};
$("viewBest").onclick = () => showResults(true);
$("closeBest").onclick = () => picker.close();
function bestOptions() {
  const opts = bestBody(),
    latency = opts.mode === "latency";
  $("budgetLine").hidden =
    $("autoPanel").hidden =
    $("bestBudget").disabled =
    $("bestMetric").disabled =
      latency;
  if (latency) $("bestAuto").checked = false;
  $("metricLabel").hidden = latency;
  $("smartNote").hidden = opts.mode !== "smart";
  for (const b of $("presets").querySelectorAll("button"))
    b.setAttribute("aria-pressed", String(+b.textContent === opts.budget));
  const seq = ++previewSeq;
  clearTimeout(previewTimer);
  canRun = false;
  bestButton();
  $("allocation").hidden = true;
  if (loading) {
    $("bestCost").textContent = "读取订阅中…";
    return;
  }
  if (!$("bestBudget").checkValidity()) {
    $("bestCost").textContent = "请输入 0.25 至 16384 MiB，以 0.25 为步长";
    return;
  }
  $("bestCost").textContent = "正在估算…";
  previewTimer = setTimeout(async () => {
    try {
      const d: Preview = await pickPost("/api/best/preview", opts);
      if (seq !== previewSeq) return;
      canRun = d.count > 0;
      if (!canRun)
        $("bestCost").textContent = d.probes
          ? "预算不足，请增加预算或检查剩余额度"
          : "没有可测节点，请更换线路或订阅";
      else if (latency)
        $("bestCost").textContent =
          "检测 " + d.probes + " 个节点的延迟，仅发送小请求";
      else {
        $("bestCost").innerHTML =
          "<span>预筛 <b>" +
          d.probes +
          "</b>个</span><span>首轮 <b>" +
          d.count +
          "</b>个</span><span>预留 <b>" +
          amount(d.reserved / 1048576) +
          "</b></span>";
        $("allocation").hidden = false;
        $("shares").innerHTML = d.groups
          .map(
            (g) =>
              '<div><span title="' +
              esc(g.label) +
              '">' +
              esc(g.label) +
              '</span><progress aria-label="' +
              esc(g.label) +
              '" value="' +
              g.count +
              '" max="' +
              d.count +
              '"></progress><b>' +
              g.count +
              " 个</b></div>",
          )
          .join("");
        $("budgetNote").textContent =
          "有效预算 " +
          amount(d.limit / 1048576) +
          " · 首轮全测 " +
          amount(d.full / 1048576) +
          " · " +
          d.unknown +
          " 个倍率未知";
      }
      bestButton();
    } catch (e) {
      if (seq === previewSeq) $("bestCost").textContent = e.message;
    }
  }, 180);
}
function listNodes() {
  const profile = inventory.find((p) => p.id === $("bestProfile").value);
  const last = $("bestNode").value;
  $("bestNode").replaceChildren(
    new Option("全部节点", ""),
    ...(profile?.nodes || []).map((n) => new Option(n, n)),
  );
  if (profile?.nodes.includes(last)) $("bestNode").value = last;
  $("nodeLabel").hidden = $("bestNode").disabled = !profile;
  bestOptions();
}
async function loadProfiles() {
  const seq = ++invSeq,
    previous = $("bestProfile").value;
  loading = true;
  $("bestProfile").disabled = $("bestNode").disabled = true;
  $("nodeLabel").hidden = true;
  bestOptions();
  try {
    const items: Subscription[] = await pickPost("/inventory", {
      role: $("bestRole").value,
    });
    if (seq !== invSeq) return;
    inventory = items;
    $("bestProfile").replaceChildren(
      new Option("全部订阅", ""),
      ...items.map((v) => new Option(v.label + " · " + v.nodes.length, v.id)),
    );
    if (items.some((v) => v.id === previous)) $("bestProfile").value = previous;
    loading = $("bestProfile").disabled = false;
    listNodes();
  } catch (e) {
    if (seq === invSeq) {
      $("bestCost").textContent = e.message;
      bestButton("读取失败，请重新选择线路");
    }
  }
}
function drawBest(d: Comparison, open: boolean) {
  clearTimeout(bestTimer);
  const finished = comparing && !d.running;
  comparing = !!d.running;
  $("viewBest").disabled = false;
  $("viewBest").textContent = comparing ? "进行中" : "结果";
  $("editBest").disabled = comparing;
  $("again").hidden = comparing;
  $("halt").hidden = !comparing;
  $("best").innerHTML = icon("gauge") + (comparing ? "选优中…" : "节点选优");
  bestButton();
  const rows = d.results || [],
    latency = rows[0]?.stage === "latency";
  $("bestStatus").parentElement.dataset.state = comparing
    ? "running"
    : d.error
      ? "error"
      : "done";
  const stages: Record<string, string> = {
    quick: "省流",
    light: "轻测",
    full: "精测",
    repeat: "复测",
    latency: "延迟",
  };
  $("bestStatus").textContent = (d.message || "正在选优…").replace(
    /^(quick|light|full|repeat)(?= )/,
    (key) => stages[key],
  );
  $("bestUsage").textContent =
    "已尝试 " +
    (d.attempts || 0) +
    " 次 · 通过 " +
    rows.length +
    " 个" +
    (d.limit && !latency
      ? " · 已用 " +
        amount(d.charged / 1048576) +
        " / " +
        amount(d.limit / 1048576)
      : "");
  $("resultHint").textContent = comparing
    ? "关闭后继续运行"
    : "按本轮实测结果排序";

  $("bestResults").innerHTML = rows.length
    ? "<table><thead><tr><th>#</th><th>节点 / 订阅</th>" +
      (latency ? "" : "<th>上传</th><th>下载</th>") +
      "<th>延迟</th></tr></thead><tbody>" +
      rows
        .map(
          (r, i) =>
            "<tr><td>" +
            (i + 1) +
            "</td><td><b>" +
            esc(r.node) +
            "</b><small>" +
            esc(r.label) +
            " · " +
            stages[r.stage] +
            (r.rounds > 1 ? " × " + r.rounds : "") +
            "</small></td>" +
            (latency
              ? ""
              : '<td class="up">' +
                rate(r.up_bps) +
                '</td><td class="down">' +
                rate(r.down_bps) +
                "</td>") +
            "<td>" +
            r.delay +
            " ms</td></tr>",
        )
        .join("") +
      "</tbody></table>"
    : "<p>" + (comparing ? "等待首个测速结果…" : "没有通过检测的节点") + "</p>";
  const skipped = d.skipped || [];
  $("skipped").hidden = !skipped.length;
  $("skipped").querySelector("summary").textContent =
    "跳过 " + skipped.length + " 个订阅";
  $("skipped").querySelector("div").textContent = skipped.join("\n");
  if (open) showResults(true);
  if (comparing) bestTimer = setTimeout(() => pollBest(false), 1100);
  else if (finished) {
    if (!picker.open) notice(d.message, d.error);
    refresh();
  }
}
async function pollBest(open: boolean) {
  const seq = ++pollSeq;
  try {
    const d: Comparison = await api("best");
    if (seq !== pollSeq) return;
    checking = false;
    if (d.running || d.message) drawBest(d, open && !!d.running);
    else bestButton();
  } catch (e) {
    if (seq !== pollSeq) return;
    if (comparing) $("bestStatus").textContent = "连接中断，正在重试…";
    else $("bestCost").textContent = "正在重新连接…";
    bestTimer = setTimeout(() => pollBest(open), 2500);
  }
}
$("halt").onclick = async () => {
  $("halt").disabled = true;
  try {
    await pickPost("/stop", {});
    $("halt").textContent = "正在停止…";
  } catch (e) {
    $("halt").disabled = false;
    $("bestStatus").textContent = e.message;
  }
};
$("best").onclick = () => {
  if (busy) return;
  clearTimeout(bestTimer);
  checking = true;
  $("bestAuto").checked = false;
  $("allocation").removeAttribute("open");
  showResults(comparing);
  picker.showModal();
  $("pickSettings").scrollTop = 0;
  loadProfiles();
  pollBest(true);
};
$("bestProfile").onchange = listNodes;
$("bestNode").onchange = bestOptions;
$("bestRole").onchange = loadProfiles;
$("bestBudget").value = localStorage.getItem("bestBudget") || "4.5";
$("bestBudget").oninput =
  $("bestMode").onchange =
  $("bestMetric").onchange =
    bestOptions;
$("bestAuto").onchange = () => {
  bestButton();
  if ($("bestAuto").checked)
    $("autoWarning").scrollIntoView({ block: "nearest" });
};
$("presets").onclick = (e) => {
  if (e.target instanceof HTMLButtonElement) {
    $("bestBudget").value = e.target.textContent;
    bestOptions();
  }
};
$("bestForm").onsubmit = async (e) => {
  e.preventDefault();
  if ($("bestGo").disabled) return;
  const body = bestBody();
  if (body.mode !== "latency")
    localStorage.setItem("bestBudget", String(body.budget));
  ++pollSeq;
  comparing = true;
  bestButton();
  $("halt").disabled = false;
  $("halt").textContent = "停止选优";
  try {
    drawBest(await pickPost("/api/best", body), true);
  } catch (err) {
    comparing = false;
    bestButton(err.message);
  }
};
