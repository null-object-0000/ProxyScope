# ProxyScope 进阶指南

[返回下载和首次使用说明](../README.md)

## 自动识别与安装

按下文构建后，Linux 和 macOS 可运行以下命令（确保 ~/.local/bin 在 PATH 中）。

```sh
mkdir -p ~/.local/bin
install -m 755 dist/ProxyScope ~/.local/bin/proxyscope
proxyscope
```

Windows 可将构建出的 ProxyScope.exe 放到 PATH 中的目录，再运行 `proxyscope`。从 v0.3.1 开始，下载版也支持自动识别。

启动时会检查 Linux FlClash 偏好文件、Clash Verge、Clash Party、Mihomo 和 Clash 的常见 YAML 路径。客户端版本、目录和配置格式会影响识别。只连接本机 HTTP 控制端，使用版本和连接接口验证，同一端口只采集一次。配置之外的 9090 和 9097 探测不附带密钥。仅使用 Unix 套接字、命名管道的客户端需要先开启本地 HTTP 控制器。

显式指定 `--config` 或 `--flclash` 会跳过自动识别。新增或切换客户端后需要重新启动采集进程，复用已有面板不会更改其监控范围和权限。端口冲突可用 `proxyscope --port 9110`。

## 从源码启动

需要 Go 1.25+ 和 Node.js 18+。先运行 `npm ci` 和 `npm run web`，生成 Go 内嵌的前端脚本。修改 TypeScript 后需重新编译前端。复制 `clients.example.json` 为 `clients.local.json`，填写本机 Clash 兼容控制端地址。每个来源使用唯一、稳定的 name。secret_env 是存放密钥的环境变量名，proxy_port 是按需测速用的 HTTP 或混合端口。

```sh
go run . --config clients.local.json --open
# 只测该客户端当前到 speed.cloudflare.com 的实际路线
go run . --config clients.local.json --probe Mihomo
```

通用模式可同时采集多个客户端的 /connections，按来源与节点区分。客户端切换订阅后，同名节点可能共用历史。单次主动测速核对 CONNECT 源端口和节点，下载 512 KiB、上传 256 KiB。代理侧没有可核对的连接就跳过。

## Linux FlClash

以下命令在仓库根目录执行。只监控可运行 `go run . --flclash`。与其他客户端同时监控时追加 `--config clients.local.json`，同一控制端只添加一次。要使用本地工具，在已有 FlClash 且启用本地 external-controller 的机器上运行以下命令。

```sh
go run . --flclash --tools --open
```

- 打开 [ProxyScope](http://127.0.0.1:9109/)，通过顶部导航切换「节点测速」「活跃连接」「质量与巡检」。同一页面只使用一个端口，切换时会保留筛选条件和未保存的表单。
- 默认数据目录为 ~/.local/share/com.follow.clash，程序目录为 /opt/FlClash。可用 FLCLASH_DATA_DIR、FLCLASH_INSTALL_DIR 覆盖。只使用可信的本地配置。切勿将面板转发到其他机器。
- 独立测速组默认为「⚡ 测速专用」，可通过 FLCLASH_SPEED_GROUP 指定。巡检要求测速域名已由 FlClash 规则指向该组。跨配置比较另外需要 Linux 的 ip 命令，以及自行安装到 ~/.local/lib/proxyscope/mihomo 的可执行程序。Mihomo 不随本项目分发。
- 跨配置选优读取各订阅本地 YAML，为候选启动临时回环内核，绑定默认网卡，不启动 TUN。可选单个订阅、单个节点或全部。只比较时保持当前选择。支持直接列出节点的 select 组、普通域名规则和默认规则。外部提供器、链式代理、复杂规则集可能无法解析。站点探测只检查网络连通性，无法验证账号权限。
- 默认线路与 ChatGPT、Claude、Gemini、Copilot 依据各自域名解析。未识别出独立 AI 组时可核验当前站点路径，不自动改写默认组。手动切换影响新连接。勾选自动应用后，跨配置会重启 FlClash，可能启用其自动运行并引起短暂断网。应用后核验连接链，失败尝试恢复原订阅与选择。原选择在选优期间发生变化时放弃应用。

## 测速和预算

| 方式 | 流程 | 每个节点的测试载荷 |
| --- | --- | --- |
| 仅延迟 | 检测目标候选，不切换 | 仅探测请求 |
| 省流 | 参考历史缩小范围，按延迟筛选 | 768 KiB |
| 智能 | 全候选延迟预筛，预算内轮流轻测，最多 15 个精测、5 个复测 | 192 KiB + 每轮精测或复测 8 MiB |
| 全面 | 逐个测试延迟可用且预算允许的节点 | 8 MiB |

按节点标注倍率预留，未知和低于 1× 按 1×，失败不退。日、月余额和本轮预算共同限制带宽测试，默认每天 500 MiB、每月 5000 MiB，按本机自然日历重置。延迟请求、握手、站点检查和重传另计。预览按测速前的候选顺序估算，实测按延迟重新排序，节点倍率和失败情况会改变名额。运营商扣费可能更高。

精测优先，复测取中位数。可按纯上传、下载、延迟或场景排名。AI 编程偏重上传和延迟，视频看下载，游戏看延迟和抖动，网页关注连接耗时，文件取上下行调和平均，性价比考虑倍率。场景分还参考历史可用率和稳定性。排名只覆盖当次成功样本。

## 巡检与历史

定时巡检、桌面通知和自动切换各自默认关闭。开启后默认每 30 分钟测一次选定线路，单次 0.75 MiB，全天 48 次约 36 MiB（1×）。连续 3 次失败或上传低于 128 KiB/s 后触发，冷却 60 分钟。可调整阈值、间隔、次数及自动选优预算。自动切换使用省流模式，要求候选上传达到阈值。桌面通知依赖 notify-send。重启服务会重置连续计数和冷却。

- 节点表的下载、上传分别采用该方向最近一次成功的主动测速，单位为 MiB/s。时间或模式不同会分两行标记。横条以当前策略组对应方向的最高测值为基准。点击表头可排序，第三次点击恢复默认顺序。
- 被动采样约每两秒读取连接增量，保留七天分钟峰值，质量页显示最近一小时。点击节点名可查看日常使用峰值和测速历史。短连接可能漏采，空闲并不代表降速。
- 每节点质量页读取最近 100 次测速，同一方向和样本类型与前七天内最多五次结果的中位数比较。稳定分按同模式上下行变异系数折算，越高越稳定。晚高峰为本机 19 至 23 点。可用率为观测请求成功比例，抖动为延迟样本标准差。ICMP 丢包只测本机到 1.1.1.1。
- 历史、预算与事件保存在 ~/.local/state/proxyscope 和 ~/.local/state/flclashctl。订阅名称、节点名和测速时间属于本机隐私。获取实时连接时界面会显示目标地址。
- 主动测试可能访问 gstatic、Cloudflare 和所选站点，临时内核使用 223.5.5.5 DoH。出口核验会将出口 IP 交给 api.iplocation.net 查询归属。8 MiB 上传和 90 秒 WebSocket 回显分别走 speed.cloudflare.com 和 echo.websocket.org，遵循当前分流。

## 构建和更新

```sh
npm ci
npm test
npm run build
npm pack
npm run smoke
```

`npm run build` 在 dist 下生成当前平台的 ProxyScope 程序（Windows 为 .exe）。`npm pack` 会先编译前端，再交叉编译六个平台的独立程序，并在仓库根目录生成一个包含全部平台的 npm 压缩包。`npm run smoke` 在临时目录离线安装压缩包，通过模拟控制器验证 CLI 和实时采集。可用 `npm install -g ./proxyscope-0.6.0.tgz` 安装本地构建。

## 发布版本

在 [Test and release](https://github.com/null-object-0000/ProxyScope/actions/workflows/release.yml) 选择 **Run workflow**，分支选 `main`，填写新版本号（如 `0.5.1`）并运行。留空只测试和打包。也可以在本地更新 package.json 和锁文件，再推送对应的 `v0.5.1` 标签。两种方式任选其一。

1. Linux、Windows、macOS 测试通过后，构建六个平台的程序，离线安装 npm 包并检查实时采集。
2. 手动发布会自动提交版本号并同时推送 main 和标签。推送标签触发时会校验版本号。
3. 通过 npm Trusted Publishing 发布已测试的压缩包并核对 SHA-512。正式版使用 `latest`，预发布版（如 `0.6.0-beta.1`）使用 `next`。
4. 自动生成 GitHub Release 说明，上传独立程序、npm 包、配置示例、安装脚本和 SHA256SUMS，再公开 Release。预发布版会标记为 Pre-release。

发布中断时在原运行记录中选择 **Re-run failed jobs**，复用已测试的产物。同版本已存在时仅接受校验一致的包。仓库迁移或重命名工作流时，需要同步更新 [npm 受信任发布者](https://docs.npmjs.com/trusted-publishers/)中的仓库和文件名 `release.yml`。工作流无需保存 npm 令牌。

## 安装与自动更新

Linux 和 macOS 的 x64、ARM64 用户均可运行 `bash install.sh` 安装或更新到 ~/.local/bin。Linux 可选 `bash install.sh --auto-update` 安装每周检查的用户定时器，重启程序后使用新版本。运行 `systemctl --user disable --now proxyscope-update.timer` 关闭。预览版不参与自动更新。

Linux Docker 仅提供通用监控，使用宿主网络访问回环控制端。按需透传密钥环境变量。确保容器用户 10001 可读配置文件。

```sh
docker build -t proxyscope .
docker run --rm --network host -e MIHOMO_SECRET -v "$PWD/clients.local.json:/config/clients.json:ro" -v proxyscope-data:/data proxyscope
```
