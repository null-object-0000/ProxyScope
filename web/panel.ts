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
      function $(id: "source" | "threshold"): HTMLSelectElement;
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
            ? (v / 1048576).toFixed(2) + " MiB/s"
            : (v / 1024).toFixed(2) + " KiB/s";
      const date = (t: number) =>
        t
          ? new Date(t * 1000)
              .toLocaleString("zh-CN", { hour12: false })
              .slice(5, -3)
          : "—";
      let data: Snapshot,
        selected: QualityNode,
        passive = false;
      $("threshold").value = localStorage.threshold || "50";
      let view = "all",
        lastRows = "";
      function recent(q: ReturnType<typeof quality>) {
        return q?.alert && Date.now() / 1000 - q.ts < 86400;
      }
      function cell(q: ReturnType<typeof quality>) {
        if (!q) return '<span class="soft">—</span>';
        const delta =
          q.change == null
            ? ""
            : '<span class="' +
              (recent(q) ? "bad" : "soft") +
              '">' +
              (q.change > 0 ? "+" : "") +
              q.change.toFixed(1) +
              "%</span>";
        return (
          '<b title="' + date(q.ts) + '">' + rate(q.value) + "</b>" + delta
        );
      }
      function render() {
        if (!data) return;
        $("threshold").hidden = view === "network" || view === "live";
        $("q").classList.toggle("push", $("threshold").hidden);
        const items = data.nodes.filter(
          (n) => !$("source").value || n.profile === $("source").value,
        );
        for (const n of items) {
          n.label = data.profiles[n.profile] || n.profile;
          n.q = ([1, 2] as const).map((k) =>
            quality(n.tests, k, +$("threshold").value),
          );
          n.warn = n.q.some(recent);
          n.peak = ([1, 2] as const).map((k) =>
            n.activity.length ? Math.max(...n.activity.map((t) => t[k])) : null,
          );
        }
        const groups: Record<string, QualityNode[]> = {
          all: items,
          warn: items.filter((n) => n.warn),
          live: items.filter((n) => n.activity.length),
          network: items.filter((n) => n.quality?.network),
        };
        for (const b of root.querySelectorAll<HTMLButtonElement>(
          "[data-view]",
        )) {
          b.setAttribute("aria-pressed", String(b.dataset.view === view));
          b.querySelector("b").textContent = String(
            groups[b.dataset.view].length,
          );
        }
        const query = $("q").value.trim().toLowerCase();
        const indices = new Map(data.nodes.map((n, i) => [n, i]));
        const list = groups[view].filter((n) =>
          (n.name + " " + n.label).toLowerCase().includes(query),
        );
        const severity = (n: QualityNode) =>
          Math.min(0, ...n.q.filter(recent).map((q) => q.change));
        list.sort((a, b) => {
          if (view === "live")
            return b.peak[1] - a.peak[1] || b.peak[0] - a.peak[0];
          if (view === "network")
            return (
              a.quality.network.available - b.quality.network.available ||
              b.quality.network.latency - a.quality.network.latency
            );
          return (
            severity(a) - severity(b) ||
            (b.tests.at(-1)?.[0] || 0) - (a.tests.at(-1)?.[0] || 0)
          );
        });
        const labels =
          view === "live"
            ? ["下载峰值", "上传峰值", "活跃分钟", "最后活动"]
            : view === "network"
              ? ["可用率", "平均延迟", "抖动", "探测次数"]
              : ["下载测速", "上传测速", "7 天稳定性", "测速时间"];
        $("qHead").innerHTML =
          "<tr><th>节点 / 订阅</th>" +
          labels.map((l) => "<th>" + l + "</th>").join("") +
          "<th>详情</th></tr>";
        $("count").textContent = list.length + " 个节点";
        $("listTitle").textContent = (
          {
            all: "节点观测",
            warn: "24 小时降速",
            live: "近 1 小时使用",
            network: "7 天网络探测",
          } as Record<string, string>
        )[view];
        const html =
          list
            .map((n) => {
              const id = indices.get(n),
                net = n.quality?.network,
                s = n.quality?.stability;
              const split = n.q[0] && n.q[1] && n.q[0].ts !== n.q[1].ts;
              const measured = split
                ? "↓ " +
                  date(n.q[1].ts) +
                  "<small>↑ " +
                  date(n.q[0].ts) +
                  "</small>"
                : date(n.tests.at(-1)?.[0]);
              const cells =
                view === "live"
                  ? [
                      rate(n.peak[1]),
                      rate(n.peak[0]),
                      n.activity.length + " 分钟",
                      date(n.activity.at(-1)[0]),
                    ]
                  : view === "network"
                    ? [
                        net.available + "%",
                        net.latency ? net.latency + " ms" : "—",
                        net.jitter == null ? "—" : net.jitter + " ms",
                        net.count + " 次",
                      ]
                    : [
                        cell(n.q[1]),
                        cell(n.q[0]),
                        s == null
                          ? '<span class="soft">样本不足</span>'
                          : s +
                            ' 分<meter min="0" max="100" value="' +
                            s +
                            '"></meter>',
                        measured,
                      ];
              const node =
                '<td><button class="link" data-item="' +
                id +
                '">' +
                esc(n.name) +
                "</button><small>" +
                esc(n.label) +
                "</small></td>";
              const metrics =
                view === "all" && !n.tests.length
                  ? '<td class="only" colspan="4">' +
                    (net
                      ? "网络探测 · " +
                        net.count +
                        " 次 · 可用率 " +
                        net.available +
                        "%"
                      : "近 1 小时有使用记录") +
                    "</td>"
                  : cells
                      .map(
                        (v, i) =>
                          '<td data-label="' +
                          labels[i] +
                          '" class="' +
                          (view === "network"
                            ? ""
                            : i === 0
                              ? "down"
                              : i === 1
                                ? "up"
                                : "") +
                          '">' +
                          v +
                          "</td>",
                      )
                      .join("");
              return (
                '<tr class="' +
                (n.warn ? "warning" : "") +
                '">' +
                node +
                metrics +
                '<td><button class="link more" data-item="' +
                id +
                '">查看 ›</button></td></tr>'
              );
            })
            .join("") ||
          '<tr><td class="empty" colspan="6">' +
            (query
              ? "没有匹配的节点"
              : view === "warn"
                ? "近 24 小时没有达到阈值的降速记录"
                : "暂无相关记录") +
            "</td></tr>";
        if (lastRows !== html) {
          $("rows").innerHTML = html;
          lastRows = html;
        }
      }
      $("views").onclick = (e) => {
        const b = (e.target as HTMLElement).closest<HTMLButtonElement>(
          "[data-view]",
        );
        if (!b) return;
        view = b.dataset.view;
        render();
        $("observations").scrollTop = 0;
      };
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
        passive =
          view === "live" ||
          (!selected.tests.length && !!selected.activity.length);
        $("name").textContent = selected.name;
        const pair = (a: number[]) =>
          a?.[0] ? a.map(rate).join(" / ") : "暂无样本";
        $("subscription").textContent =
          !selected.quality?.evening && !selected.quality?.daytime
            ? selected.label
            : selected.label +
              " · 近 7 天同模式中位速度 ↑ / ↓　晚高峰（19–23 点）" +
              pair(selected.quality?.evening) +
              "　其他时段 " +
              pair(selected.quality?.daytime);
        const net = selected.quality?.network;
        const notes = selected.q
          .map((q, i) =>
            q?.base
              ? (i ? "下载" : "上传") +
                "基准 " +
                rate(q.base) +
                "（" +
                q.count +
                " 次）"
              : "",
          )
          .filter(Boolean);
        if (net)
          notes.push(
            "7 天可用率 " +
              net.available +
              "% · " +
              net.count +
              " 次" +
              (net.latency ? " · 平均延迟 " + net.latency + " ms" : "") +
              (net.jitter != null ? " · 抖动 " + net.jitter + " ms" : ""),
          );
        $("networkInfo").textContent = notes.join("　");
        const empty = !selected.activity.length && !selected.tests.length;
        for (const key of ["historyTabs", "graph", "history", "note"])
          $(key).hidden = empty;
        $("active").hidden = !selected.tests.length;
        $("passive").hidden = !selected.activity.length;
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
      $("source").onchange = $("q").oninput = () => {
        render();
        $("observations").scrollTop = 0;
      };
      $("threshold").onchange = () => {
        localStorage.threshold = $("threshold").value;
        render();
      };
      const refreshHealth = setupConsole(root);
      async function update() {
        try {
          const res = await fetch("/data");
          if (!res.ok) throw Error();
          data = await res.json();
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
