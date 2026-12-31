function setupConsole(root: ShadowRoot) {
  const el = (id: string) => root.getElementById(id);
  const panel = el("controls");
  if (!panel) return () => {};
  const numbers = {
    day: ["每日额度 · MiB", 1, 100000],
    month: ["每月额度 · MiB", 1, 1000000],
    interval: ["巡检间隔 · 分钟", 5, 1440],
    minimum: ["最低上传 · KiB/s", 1, 100000],
    consecutive: ["连续异常次数", 2, 10],
    cooldown: ["冷却 · 分钟", 10, 1440],
    budget: ["切换选优 · MiB", 1, 256],
  };
  const options =
    '<option value="ai">ChatGPT</option><option value="claude">Claude</option><option value="gemini">Gemini</option><option value="copilot">Copilot</option><option value="default">默认代理</option>';
  panel.innerHTML = `<summary><strong>巡检与流量预算</strong><span id="balance"></span></summary>
 <div class="row modeTabs"><button data-tab="policyBox" class="on">巡检设置</button><button data-tab="diagnostics">线路诊断</button><button data-tab="recentEvents">最近事件</button></div>
 <div id="policyBox">
 <form id="policy"><div class="settings"><label>监测线路<select name="role">${options}</select></label>${Object.entries(
   numbers,
 )
   .map(
     ([key, [label, min, max]]) =>
       `<label>${label}<input required type="number" min="${min}" max="${max}" name="${key}"></label>`,
   )
   .join("")}</div>
 <details><summary>流量计算方式</summary><p>每次巡检下载 512 KiB、上传 256 KiB。按倍率预扣，失败不退。预算不含握手、延迟与站点探测、重传。额度按本机自然日和月重置。</p></details>
 <div class="row"><label><input name="enabled" type="checkbox"> 定时巡检</label><label><input name="notify" type="checkbox"> 桌面通知</label><label><input name="failover" type="checkbox"> 连续异常后自动跨订阅切换（可能重启 FlClash、启用自动运行并短暂断网）</label><button>保存设置</button></div></form>
 <p id="saved" role="status"></p></div><div id="diagnostics" hidden>
 <div class="row"><strong>当前路由诊断</strong><select aria-label="验证站点" id="target">${options}</select><button data-kind="route">验证站点</button><button data-kind="upload">上传 8 MiB</button><button data-kind="ws">WebSocket · 90 秒</button><button data-kind="ping">本机丢包</button></div>
 <p>站点选择只用于验证站点。上传走 Cloudflare 测速域名，长连接走 echo.websocket.org，均按当前规则分流。</p>
 <p id="report" role="status"></p></div><div id="recentEvents" hidden><p id="events" style="white-space:pre-line"></p></div>`;
  let ready = false;
  const form = el("policy") as HTMLFormElement;
  async function post(path: string, body: object) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw Error(data.error);
    return data;
  }
  function refresh({ settings: s, usage: u, events }: Health) {
    el("balance").textContent =
      (s.enabled ? "巡检中" : "未开启") +
      "　今日 " +
      (u.day / 1048576).toFixed(2) +
      " / " +
      s.day +
      " MiB　当月 " +
      (u.month / 1048576).toFixed(2) +
      " / " +
      s.month +
      " MiB";
    el("events").textContent =
      events
        .map(([ts, msg]) => new Date(ts * 1000).toLocaleString() + "　" + msg)
        .join("\n") || "暂无事件";
    if (!ready) {
      for (const [k, v] of Object.entries(s)) {
        const input = form.elements.namedItem(k) as HTMLInputElement;
        if (!input) continue;
        if (input.type === "checkbox") input.checked = !!v;
        else input.value = String(v);
      }
      ready = true;
    }
  }
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (!ready) return;
    const body: Health["settings"] = {};
    for (const f of form.elements)
      if (
        (f instanceof HTMLInputElement || f instanceof HTMLSelectElement) &&
        f.name
      )
        body[f.name] =
          f instanceof HTMLInputElement && f.type === "checkbox"
            ? f.checked
            : f.type === "number"
              ? +f.value
              : f.value;
    try {
      refresh(await post("/policy", body));
      el("saved").textContent = "设置已保存";
    } catch (e) {
      el("saved").textContent = e.message;
    }
  };
  panel.onclick = async (e) => {
    const button = e.target;
    if (!(button instanceof HTMLButtonElement)) return;
    if (button.dataset.tab) {
      for (const tab of panel.querySelectorAll<HTMLButtonElement>(
        "[data-tab]",
      )) {
        el(tab.dataset.tab).hidden = tab !== button;
        tab.classList.toggle("on", tab === button);
      }
      return;
    }
    const kind = button.dataset.kind;
    if (!kind) return;
    button.disabled = true;
    el("report").textContent = "正在检测…";
    try {
      el("report").textContent = (
        await post("/diagnostic", {
          role: (el("target") as HTMLSelectElement).value,
          kind,
        })
      ).message;
    } catch (err) {
      el("report").textContent = err.message;
    } finally {
      button.disabled = false;
    }
  };
  return refresh;
}
