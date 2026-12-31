# ProxyScope

[![License: MIT](https://img.shields.io/badge/license-MIT-6253ce.svg)](LICENSE)

在本机对比代理节点的上下行、延迟与稳定性，发现线路降速。默认只读，代理、订阅、规则和 TUN 继续由原客户端管理。

[下载最新版本和配置示例](https://github.com/null-object-0000/ProxyScope/releases/latest) · 预编译程序无需安装 Python。

## 快速开始

Python 3.10+。通用监控只用标准库。复制 `clients.example.json` 为 `clients.local.json`，填写本机 Clash 兼容控制端地址。每个来源使用唯一、稳定的 name。secret_env 是存放密钥的环境变量名，proxy_port 是按需测速用的 HTTP 或混合端口。

```sh
python3 scope.py --config clients.local.json --open
# 只测该客户端当前到 speed.cloudflare.com 的实际路线
python3 scope.py --config clients.local.json --probe Mihomo
```

通用模式可同时采集多个客户端的 /connections，按来源与节点区分。客户端切换订阅后，同名节点可能共用历史。单次主动测速核对 CONNECT 源端口和节点，下载 512 KiB、上传 256 KiB。代理侧没有可核对的连接就跳过。

## Linux FlClash

只监控可运行 `python3 scope.py --flclash`。与其他客户端同时监控时追加 `--config clients.local.json`，同一控制端只添加一次。要使用本地工具，在已有 FlClash 且启用本地 external-controller 的机器上运行以下命令。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scope.py --flclash --tools --alias 9099 --open
```

- [线路质量](http://127.0.0.1:9109/quality) 可看趋势、降速、流量预算、诊断和巡检。[节点测速](http://127.0.0.1:9109/nodes) 可查看分流、节点、峰值和活跃连接。可选的 9099 端口打开同一服务的节点页。
- 默认数据目录为 ~/.local/share/com.follow.clash，程序目录为 /opt/FlClash。可用 FLCLASH_DATA_DIR、FLCLASH_INSTALL_DIR 覆盖。只使用可信的本地配置。切勿将面板转发到其他机器。
- 独立测速组默认为「⚡ 测速专用」，可通过 FLCLASH_SPEED_GROUP 指定。巡检要求测速域名已由 FlClash 规则指向该组。跨配置比较另外需要 Linux 的 ip 命令，以及自行安装到 ~/.local/lib/proxyscope/mihomo 的可执行程序。Mihomo 不随本项目分发。
- 跨配置选优读取各订阅本地 YAML，为候选启动临时回环内核，绑定默认网卡，不启动 TUN。可选单个订阅、单个节点或全部。只比较时保持当前选择。支持直接列出节点的 select 组、普通域名规则和默认规则。外部提供器、链式代理、复杂规则集可能无法解析。站点探测只检查网络连通性，无法验证账号权限。
- 默认线路与 ChatGPT、Claude、Gemini、Copilot 依据各自域名解析。未识别出独立 AI 组时可核验当前站点路径，不自动改写默认组。手动切换影响新连接。勾选自动应用后，跨配置会重启 FlClash，可能启用其自动运行并引起短暂断网。应用后核验连接链，失败尝试恢复原订阅与选择。原选择在选优期间发生变化时放弃应用。

## 测速和预算

| 方式 | 流程 | 每个节点的测试载荷 |
| --- | --- | --- |
| 只测延迟 | 检测目标候选，不切换 | 仅探测请求 |
| 省流 | 参考历史缩小范围，按延迟筛选 | 768 KiB |
| 智能 | 全候选延迟预筛，预算内轮流轻测，最多 15 个精测、5 个复测 | 192 KiB + 每轮精测或复测 8 MiB |
| 全面 | 逐个测试延迟可用且预算允许的节点 | 8 MiB |

按节点标注倍率预留，未知和低于 1× 按 1×，失败不退。日、月余额和本轮预算共同限制带宽测试，默认每天 500 MiB、每月 5000 MiB，按本机自然日历重置。延迟请求、握手、站点检查和重传另计。预览按测速前的候选顺序估算，实测按延迟重新排序，节点倍率和失败情况会改变名额。运营商扣费可能更高。

精测优先，复测取中位数。可按纯上传、下载、延迟或场景排名。AI 编程偏重上传和延迟，视频看下载，游戏看延迟和抖动，网页关注连接耗时，文件取上下行调和平均，性价比考虑倍率。场景分还参考历史可用率和稳定性。排名只覆盖当次成功样本。

## 巡检与历史

定时巡检、桌面通知和自动切换各自默认关闭。开启后默认每 30 分钟测一次选定线路，单次 0.75 MiB，全天 48 次约 36 MiB（1×）。连续 3 次失败或上传低于 128 KiB/s 后触发，冷却 60 分钟。可调整阈值、间隔、次数及自动选优预算。自动切换使用省流模式，要求候选上传达到阈值。桌面通知依赖 notify-send。重启服务会重置连续计数和冷却。

- 被动采样约每两秒读取连接增量，保留七天分钟峰值，质量页显示最近一小时。节点页另保留实际使用的历史峰值。短连接可能漏采，空闲并不代表降速。
- 每节点质量页读取最近 100 次测速，同一方向和样本类型与前七天内最多五次结果的中位数比较。稳定分按同模式上下行变异系数折算，越高越稳定。晚高峰为本机 19 至 23 点。可用率为观测请求成功比例，抖动为延迟样本标准差。ICMP 丢包只测本机到 1.1.1.1。
- 历史、预算与事件保存在 ~/.local/state/proxyscope 和 ~/.local/state/flclashctl。订阅名称、节点名和测速时间属于本机隐私。获取实时连接时界面会显示目标地址。
- 主动测试可能访问 gstatic、Cloudflare 和所选站点，临时内核使用 223.5.5.5 DoH。出口核验会将出口 IP 交给 api.iplocation.net 查询归属。8 MiB 上传和 90 秒 WebSocket 回显分别走 speed.cloudflare.com 和 echo.websocket.org，遵循当前分流。

## 构建和更新

```sh
python3 -m unittest -v
node test_quality.cjs
python3 -m pip install -r requirements.txt pyinstaller
python3 build.py
```

在目标系统上构建，生成 dist/ProxyScope（Windows 为 .exe），参数与源码一致。GitHub Actions 为 Linux、Windows、macOS 构建，推送 v 开头的版本标签时创建 Release 和 SHA256SUMS。只有 Linux 提供 FlClash 写操作。

Linux x64 和 macOS ARM64 可运行 `bash install.sh` 安装或更新到 ~/.local/bin。Linux 可选 `bash install.sh --auto-update` 安装每周检查的用户定时器，重启程序后使用新版本。运行 `systemctl --user disable --now proxyscope-update.timer` 关闭。预览版不参与自动更新。

Linux Docker 仅提供通用监控，使用宿主网络访问回环控制端。按需透传密钥环境变量。确保容器用户 10001 可读配置文件。

```sh
docker build -t proxyscope .
docker run --rm --network host -e MIHOMO_SECRET -v "$PWD/clients.local.json:/config/clients.json:ro" -v proxyscope-data:/data proxyscope
```

## 许可证

本仓库使用 [MIT](LICENSE)。外部 Mihomo 程序遵循其自身许可证。
