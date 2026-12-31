# ProxyScope

[![License: MIT](https://img.shields.io/badge/license-MIT-6253ce.svg)](LICENSE)

**监控代理节点的上传和下载速度，找出近期突然变慢的线路。**

ProxyScope is a local-first, read-only quality dashboard for Clash-compatible controllers. It separates observed traffic from active speed tests and highlights upload and download regressions.

## 当前版本

- 支持多个本地控制端，按客户端和节点区分历史。
- 在浏览器中查看使用峰值、手动测速记录和降速提醒。
- 提供可选的跨配置候选测速模块。当前仅比较入围节点，尚未实现全量分阶段选优。
- 公开版本不包含个人 FlClash 控制面板、自动切换适配器、代理内核或订阅数据。

本地只读线路监控工具。Python 3.10+，运行时只依赖标准库。默认绑定 127.0.0.1:9109，不切换节点，不修改客户端配置，不接管系统代理和 TUN。

## 运行

下载并解压 [最新预览版源码](https://github.com/null-object-0000/ProxyScope/releases)，在源码目录执行下列命令。

Linux FlClash 用户运行 `python3 scope.py --flclash`。程序从 ~/.local/share/com.follow.clash 读取当前配置标识、订阅名称和控制端鉴权。若本机已有 flclashctl 的 tests 表，还会只读加载各订阅每节点最近 100 次成功测速。原版 FlClash 不提供该表。

其他提供 Clash 兼容 /connections 接口的客户端，可复制 clients.example.json 为 clients.local.json，按实际情况配置一个或多个本机控制端。name 必须唯一且保持稳定，secret_env 填存放令牌的环境变量名称。不要把令牌写入仓库。controller 是控制端口，proxy_port 是可选的 HTTP 或混合代理端口。

    python3 scope.py --config clients.local.json
    python3 scope.py --flclash --config clients.local.json

打开 http://127.0.0.1:9109/ 。同一个控制端不必重复添加。通用接口以客户端名称和节点名区分历史，切换无关订阅时建议使用不同客户端名称。

## 按需测速

    python3 scope.py --config clients.local.json --probe Mihomo

只测 speed.cloudflare.com 实际路由。通过 HTTP CONNECT 的源端口与控制端核对节点，使用同一 TLS 连接下载 512 KiB、上传 256 KiB。每次共 0.75 MiB 测试数据，另计握手、重传和订阅倍率。小样本计入请求往返时间，适合初筛。直连、未知路径、失败样本跳过。此命令不改变代理选择，不支持离线配置测速。

## 口径与隐私

- 后台约每两秒请求一次本机连接计数，按节点汇总同一连接的正向增量，在 ~/.local/state/proxyscope/samples.sqlite 保存每分钟上下行峰值七天，显示最近一小时。短连接可能漏采。无流量不表示降速。不会将连接目标或控制端令牌写入历史库。
- 通用客户端手动测速长期保存在同一库。按客户端、节点、方向、省流模式分开比较，取本次之前七天内最多五次可比测速的中位数为基准。界面默认提醒最近 24 小时内、最近一次下降至少 50% 的方向。一个参照只能说明前后差异。持续性、丢包和故障原因需要另行核实。
- 页面约每十秒刷新，提醒只在页面显示。服务仅供可信个人电脑使用，不要将接口转发至公网。
- 自动采样只访问本机。手动测速会连接 Cloudflare，不触发订阅下载。

## 测试

    python3 -m unittest -v
    node test_quality.cjs

通用接口使用模拟控制端测试，实际兼容性取决于客户端提供的字段。

## 跨配置比较引擎

tournament.py 供本地客户端适配器调用，依赖 Linux 的 ip 命令和 ~/.local/lib/proxyscope/mihomo。调用方提供节点列表。临时内核只监听回环地址，不开启 TUN，不导入订阅规则，绑定系统默认出口网卡，使用 223.5.5.5 的 DoH 服务解析。测速会请求 gstatic、Cloudflare 和可选的 ChatGPT 连通性端点，不代表账号功能可用。每个入围节点测试载荷为 0.75 MiB，另有预筛、握手和重传成本，订阅可能有流量倍率。内核与临时配置在比较后释放。客户端配置切换由独立的 FlClash 面板负责，ProxyScope 监控服务仍只读。


## 许可证

本仓库代码使用 [MIT](LICENSE) 许可证。可选的外部 Mihomo 程序由用户另行安装，遵循其项目许可证。

### 按预算分配名额

`budget.allocate(pools, limit)` 接收按优先级排列的节点名列表字典和字节预算，返回各配置分配结果和预留字节数。先按最低成本尽量覆盖每个配置，再按轮次分配剩余名额。每个名额按 0.75 MiB 乘以节点名中的倍率预留，倍率未知或低于 1 时按 1 估算。将各配置的名额成本从小到大传入 `tournament.compare` 的 `ceilings`，可避免延迟预筛后用高倍率节点超额替换。尝试失败不退额。

预算只约束测速载荷和按标记推算的费用，不包含延迟请求、握手、重传、站点核验等流量，不能作为订阅商的账单上限。分配界面由本地 FlClash 适配器提供。
