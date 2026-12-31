customElements.define(
  "quality-panel",
  class extends HTMLElement {
    refresh: () => Promise<void>;
    constructor() {
      super();
      const root = this.attachShadow({ mode: "open" });
      root.append(
        (
          document.getElementById("qualityTemplate") as HTMLTemplateElement
        ).content.cloneNode(true),
      );
      function $(id: "detail"): HTMLDialogElement;
      function $(id: "source" | "threshold" | "view"): HTMLSelectElement;
      function $(id: "q"): HTMLInputElement;
      function $(id: string): HTMLElement;
      function $(id: string) {
        return root.getElementById(id);
      }
      const esc = (v: unknown) =>
        String(v)
          .replaceAll("&", "&amp;")
          .replaceAll("<", "&lt;")
          .replaceAll(">", "&gt;");
      const rate = (v: number) =>
        v == null
          ? "—"
          : v >= 1048576
            ? (v / 1048576).toFixed(2) + " MB/s"
            : (v / 1024).toFixed(2) + " KB/s";
      const date = (t: number) =>
        t
          ? new Date(t * 1000)
              .toLocaleString("zh-CN", { hour12: false })
              .slice(5, -3)
          : "—";
      let data: Snapshot,
        list = [],
        selected: QualityNode,
        passive = false;
      $("threshold").value = localStorage.threshold || "50";
      function cell(q: ReturnType<typeof quality>) {
        if (!q) return "—";
        return (
          "<b>" +
          rate(q.value) +
          '</b><small title="' +
          date(q.ts) +
          '" class="' +
          (q.alert ? "bad" : "") +
          '">' +
          (q.change == null
            ? "暂无对比"
            : (q.change > 0 ? "+" : "") + q.change.toFixed(1) + "%") +
          "</small>"
        );
      }
      function render() {
        if (!data) return;
        const items = data.nodes.filter(
          (n) => !$("source").value || n.profile === $("source").value,
        );
        for (const n of items) {
          n.label = data.profiles[n.profile] || n.profile;
          n.q = ([1, 2] as const).map((k) =>
            quality(n.tests, k, +$("threshold").value),
          );
          n.warn = n.q.some(
            (x) => x?.alert && Date.now() / 1000 - x.ts < 86400,
          );
          n.peak = ([1, 2] as const).map((k) =>
            n.activity.length ? Math.max(...n.activity.map((t) => t[k])) : null,
          );
        }
        items.sort(
          (a, b) =>
            +b.warn - +a.warn ||
            (b.tests.at(-1)?.[0] || 0) - (a.tests.at(-1)?.[0] || 0),
        );
        list = items.filter(
          (n) =>
            n.name.toLowerCase().includes($("q").value.toLowerCase()) &&
            ($("view").value === "all" ||
              ($("view").value === "warn" ? n.warn : n.activity.length)),
        );
        const warnings = items.filter((n) => n.warn);
        $("headline").textContent =
          "近 24 小时测速降幅 · " + warnings.length + " 个节点";
        $("alerts").innerHTML =
          warnings
            .map((n) =>
              n.q
                .map((q, i) =>
                  !q?.alert || Date.now() / 1000 - q.ts >= 86400
                    ? ""
                    : '<button class="alert" data-item="' +
                      data.nodes.indexOf(n) +
                      '"><div class="row"><h3>' +
                      esc(n.name) +
                      '</h3><span class="badge push">' +
                      (i ? "下载" : "上传") +
                      " ↓ " +
                      (-q.change).toFixed(1) +
                      '%</span></div><div class="big">' +
                      rate(q.value) +
                      " <small> / " +
                      (q.count === 1 ? "上次 " : "基准 ") +
                      rate(q.base) +
                      '</small></div><div class="bar"><div style="width:' +
                      Math.max(1, 100 + q.change) +
                      '%"></div></div><small>' +
                      esc(n.label) +
                      " · " +
                      date(q.ts) +
                      " · " +
                      q.count +
                      " 次参照</small></button>",
                )
                .join(""),
            )
            .join("") ||
          "<p>暂无达到阈值的可比记录。新节点需要至少两次同模式测速。</p>";
        $("count").textContent = list.length + " 个节点";
        $("rows").innerHTML =
          list
            .map(
              (n) =>
                '<tr><td><button class="link" data-item="' +
                data.nodes.indexOf(n) +
                '">' +
                esc(n.name) +
                "</button><small>" +
                esc(n.label) +
                '</small></td><td class="up">' +
                cell(n.q[0]) +
                '</td><td class="down">' +
                cell(n.q[1]) +
                "</td><td>" +
                date(n.tests.at(-1)?.[0]) +
                "</td><td>" +
                n.peak.map(rate).join(" / ") +
                "</td><td>" +
                qualityText(n.quality) +
                '</td><td><button class="link" data-item="' +
                data.nodes.indexOf(n) +
                '">查看 ›</button></td></tr>',
            )
            .join("") ||
          '<tr><td colspan="7" class="empty">没有匹配的记录</td></tr>';
      }
      function chart() {
        const n = selected,
          a = passive ? n.activity : n.tests;
        $("active").classList.toggle("on", !passive);
        $("passive").classList.toggle("on", passive);
        const max = Math.max(1, ...a.flatMap((t) => [t[1], t[2]]));
        const x = (i: number) =>
          a.length === 1 ? 300 : 16 + (568 * i) / (a.length - 1);
        let svg =
          '<svg viewBox="0 0 600 156"><path d="M12 18H588M12 76H588M12 134H588" stroke="#dce1ed"/>';
        for (let k of [1, 2] as const) {
          let last: { x: number; y: number; t: number } | null = null;
          a.forEach((t, i) => {
            if (t[k] == null) return;
            let y = 134 - (t[k] / max) * 116,
              c = k === 1 ? "#7254df" : "#009789";
            if (last && (!passive || t[0] - last.t <= 60))
              svg +=
                '<path stroke="' +
                c +
                '" stroke-width="2.5" d="M' +
                last.x +
                " " +
                last.y +
                "L" +
                x(i) +
                " " +
                y +
                '"/>';
            svg +=
              '<circle cx="' +
              x(i) +
              '" cy="' +
              y +
              '" r="4" fill="' +
              c +
              '"><title>' +
              date(t[0]) +
              " · " +
              rate(t[k]) +
              "</title></circle>";
            last = { x: x(i), y, t: t[0] };
          });
        }
        $("graph").innerHTML = a.length
          ? '<div class="row"><b class="up">↑ 上传</b><b class="down">↓ 下载</b><small class="push">纵轴 0 – ' +
            rate(max) +
            "</small></div>" +
            svg +
            '</svg><div class="row"><small>' +
            date(a[0][0]) +
            '</small><small class="push">' +
            date(a.at(-1)[0]) +
            "</small></div>"
          : "暂无数据";
        $("note").textContent = passive
          ? "近 1 小时有活动的分钟，按采样顺序展示。缺口表示未采到数据。"
          : "按测速顺序展示最近 100 次成功记录。单次下降可能是暂时波动，建议复测。";
        $("history").innerHTML =
          "<table><thead><tr><th>时间</th><th>上传</th><th>下载</th><th>来源</th></tr></thead><tbody>" +
          a
            .slice()
            .reverse()
            .map(
              (t) =>
                "<tr><td>" +
                date(t[0]) +
                "</td><td>" +
                rate(t[1]) +
                "</td><td>" +
                rate(t[2]) +
                "</td><td>" +
                (passive
                  ? "使用峰值"
                  : t[3] === 2
                    ? "轻测"
                    : t[3]
                      ? "省流"
                      : "常规") +
                "</td></tr>",
            )
            .join("") +
          "</tbody></table>";
      }
      root.addEventListener("click", (e) => {
        let el = (e.target as HTMLElement).closest<HTMLElement>("[data-item]");
        if (!el) return;
        selected = data.nodes[Number(el.dataset.item)];
        passive = !selected.tests.length;
        $("name").textContent = selected.name;
        const pair = (a: number[]) =>
          a?.[0] ? a.map(rate).join(" / ") : "暂无样本";
        $("subscription").textContent =
          selected.label +
          " · 近 7 天同模式中位速度 ↑ / ↓　晚高峰（19–23 点）" +
          pair(selected.quality?.evening) +
          "　其他时段 " +
          pair(selected.quality?.daytime);
        chart();
        $("detail").showModal();
      });
      $("active").onclick = () => {
        passive = false;
        chart();
      };
      $("passive").onclick = () => {
        passive = true;
        chart();
      };
      $("source").onchange = $("q").oninput = $("view").onchange = render;
      $("threshold").onchange = () => {
        localStorage.threshold = $("threshold").value;
        render();
      };
      const refreshHealth = setupConsole(root);
      async function update() {
        try {
          data = await (await fetch("/data")).json();
          refreshHealth(data.health);
          $("state").textContent = Object.entries(data.status)
            .map(
              ([name, s]) => name + (s.online ? " · 只读监控中" : " · 未连接"),
            )
            .join("  ");
          const sources = new Set([
            ...Object.keys(data.profiles),
            ...data.nodes.map((n) => n.profile),
          ]);
          for (const p of sources)
            if (!Array.from($("source").options).some((o) => o.value === p))
              $("source").add(new Option(data.profiles[p] || p, p));
          $("error").textContent = "";
          render();
        } catch (e) {
          $("error").textContent = "数据刷新失败，请检查本地服务。";
        }
      }
      this.refresh = update;
      if (!this.hidden) update();
      setInterval(() => {
        if (!this.hidden && !document.hidden && !$("detail").open) update();
      }, 10000);
    }
  },
);
