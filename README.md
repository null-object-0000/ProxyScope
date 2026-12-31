# ProxyScope

**节点延迟只有 50 ms，为什么上传文件还是很慢？** ProxyScope 把上传、下载和延迟分开测，再和这个节点过去一周的表现对比。你可以看到慢的是哪个方向、从什么时候开始，以及换个节点值不值得。

[npm 主页](https://www.npmjs.com/package/proxyscope) · [下载独立程序](#下载独立程序) · [测速流量](#测速要用多少流量) · [进阶指南](docs/guide.md)

## 首次启动

先启动 Clash 兼容的代理客户端，开启本地外部控制器（External Controller）。如果已安装 Node.js 18 或更新版本，在终端运行

```sh
npx proxyscope
```

ProxyScope 会自动查找本机控制器并打开[本地面板](http://127.0.0.1:9109/)。默认只读，不会自动切换节点或定时测速。浏览网页或下载文件后，面板会显示实际使用峰值。按 Ctrl+C 停止采集，历史记录保留在本机。

- **Linux FlClash 增强模式**　首次启动时运行 `npx proxyscope --tools`，可使用节点测速、选优和巡检。已启动只读面板时，请先停止旧进程。
- **仅启动服务**　运行 `npx proxyscope --no-open`，浏览器不会自动打开。
- **手动指定客户端**　按[通用模式](#通用模式)创建配置后，运行 `npx proxyscope --config clients.local.json --open`。

![线路质量页示例，东京节点上传下降 80%，新加坡节点下载下降 65%](docs/quality.png)

*图中使用示例数据。东京 01 的下载速度没变，上传却从 4 MB/s 降到约 820 KB/s。点「查看」就能对照每次测速记录。*

## 通过 npm 安装

希望在任意目录直接运行 `proxyscope`，可全局安装或更新到最新版。

```sh
npm install -g proxyscope@latest
proxyscope
```

离线安装可从 [GitHub Releases](https://github.com/null-object-0000/ProxyScope/releases/latest) 下载 npm 压缩包，在下载目录运行 `npm install -g ./proxyscope-0.6.0.tgz`。文件名以实际版本为准。

## 下载独立程序

Go 程序内嵌 TypeScript 编译后的面板，无需安装 Node.js 或 Go。按系统和处理器选择一个文件。Intel Mac 选 x64，苹果芯片选 ARM64。

| 系统 | x64 | ARM64 |
| --- | --- | --- |
| Windows | [ProxyScope-Windows-X64.exe](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-Windows-X64.exe) | [ProxyScope-Windows-ARM64.exe](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-Windows-ARM64.exe) |
| macOS | [ProxyScope-macOS-X64](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-macOS-X64) | [ProxyScope-macOS-ARM64](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-macOS-ARM64) |
| Linux | [ProxyScope-Linux-X64](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-Linux-X64) | [ProxyScope-Linux-ARM64](https://github.com/null-object-0000/ProxyScope/releases/latest/download/ProxyScope-Linux-ARM64) |

在下载目录打开终端，按所选文件名调整命令。Windows 使用 PowerShell。

```powershell
.\ProxyScope-Windows-X64.exe
```

Linux 和 macOS 需先赋予执行权限。以 Linux x64 为例：

```sh
chmod +x ProxyScope-Linux-X64
./ProxyScope-Linux-X64
```

### 以后只用一条命令

Linux 和 macOS 用户可下载并检查 [install.sh](https://github.com/null-object-0000/ProxyScope/releases/latest/download/install.sh)，运行 `bash install.sh` 安装最新版。确保 `~/.local/bin` 在 PATH 中。Windows 用户可将下载的程序改名为 `proxyscope.exe`，放入 PATH 中的目录。以后在任意目录运行

```sh
proxyscope
```

自动识别会读取常见配置目录，并尝试本机 9090 和 9097 两个控制端口。找不到客户端时，请检查外部控制器是否开启，或使用下方的[手动配置](#通用模式)。详见[自动识别与安装](docs/guide.md#自动识别与安装)。

## Linux 上的 FlClash

ProxyScope 可以直接读取本机 FlClash 的配置，免填端口和密钥。

```sh
chmod +x ProxyScope-Linux-X64
./ProxyScope-Linux-X64 --flclash --tools --open
```

打开 [本机面板](http://127.0.0.1:9109/) 后，通过顶部导航切换「节点测速」「活跃连接」「质量与巡检」。进入 **节点测速 → 节点选优**，先选「目标线路」，再选订阅和节点。想知道另一个订阅快不快，可以先选「仅延迟」，再用「省流」比较上下行。默认只比较，当前线路保持不变。需要自动切换时，打开「自动切换到第一名」。在「结果」中查看进度、排名和切换状态。

跨订阅比较还需要 Linux 的 `ip` 命令和 [Mihomo](https://github.com/MetaCubeX/mihomo/releases)。将解压后的 Mihomo 可执行文件放在 `~/.local/lib/proxyscope/mihomo`，并赋予执行权限。勾选自动应用后，如果第一名属于另一个订阅，FlClash 会重启，连接会短暂中断。

## 通用模式

适用于提供 Clash 兼容控制接口的客户端。支持查看使用峰值、记录当前线路测速和发现降速。跨订阅选优、定时巡检和自动切换目前仅在 Linux 的 FlClash 模式提供。

**1. 在当前目录新建 `clients.local.json`**，把下面的端口改成客户端设置里显示的值。

```json
[
  {
    "name": "Mihomo",
    "controller": "127.0.0.1:9090",
    "proxy_port": 7890,
    "secret_env": "MIHOMO_SECRET"
  }
]
```

- `9090` 是外部控制器端口，用于读取连接。只在本机开启即可。
- `7890` 是 HTTP 或混合代理端口，用于主动测速。只看使用峰值时可以省略 `proxy_port`。
- 如果控制器设置了密钥，在同一个终端里设置环境变量 `MIHOMO_SECRET`。PowerShell 用 `$env:MIHOMO_SECRET = '你的密钥'`，macOS 和 Linux 用 `export MIHOMO_SECRET='你的密钥'`。没有密钥就跳过这一步。

**2. 运行对应系统的命令。**

Windows PowerShell

```powershell
.\ProxyScope-Windows-X64.exe --config clients.local.json --open
```

macOS

```sh
chmod +x ProxyScope-macOS-ARM64
./ProxyScope-macOS-ARM64 --config clients.local.json --open
```

Linux

```sh
chmod +x ProxyScope-Linux-X64
./ProxyScope-Linux-X64 --config clients.local.json --open
```

**3. 测一次当前线路。** 保持原终端运行，在同一目录另开终端，按需再次设置密钥。把启动命令末尾的 `--open` 换成 `--probe Mihomo`。这里的 `Mihomo` 对应配置里的 `name`。测速会按客户端规则访问 speed.cloudflare.com，结果会自动出现在面板中。

## 看懂第一份结果

- **页面是空的？** 确认右上角已连接，再通过代理浏览网页或下载文件。面板会显示实际使用峰值。浏览器没有自动打开时，访问 [本机面板](http://127.0.0.1:9109/)。
- **峰值很低，说明节点慢吗？** 峰值只代表当时实际用了多少带宽。想知道节点能跑多快，请主动测速。
- **什么时候能看到降速？** 同一个节点至少需要两次同模式测速。默认情况下，最近 24 小时内的最新结果比此前七天的基准下降至少 50% 时，首页会标出下降方向。点「查看」可以回看历史。
- **为什么换了 AI 节点，浏览器出口没变？** 规则模式下，ChatGPT 和普通网页可能走不同的线路。在 Linux FlClash 的「节点测速」页点「核验出口」，分别查看默认代理和 ChatGPT 的出口。
- **如何退出？** 关掉网页后采集仍会继续。在启动程序的终端按 Ctrl+C 即可停止，历史记录留在本机。

## 测速要用多少流量

平时看面板只读取本机连接。通用模式测一次上下行约用 **0.75 MiB**。Linux FlClash 的「节点选优」可以先填预算，查看预计能测多少个节点。

| 你的目标 | 建议模式 | 预计测试流量 |
| --- | --- | --- |
| 先排除连不上的节点 | 仅延迟 | 少量请求，不传测速文件 |
| 流量有限，快速比较 | 省流 | 每个节点 0.75 MiB，10 个约 7.5 MiB |
| 从很多节点中挑几个表现好的 | 智能 | 每个轻测 192 KiB，入围后每次精测或复测 8 MiB |
| 尽量测遍所有候选 | 全面 | 每个节点 8 MiB，10 个约 80 MiB |

以上按 1× 估算。倍率、握手和重传会影响实际扣量。预算有限时，第一名只代表本轮测过且成功的节点。开启定时巡检后，按默认间隔全天约用 36 MiB，自动选优另计。

## 更多说明

[多个客户端、独立测速组、巡检与数据存储](docs/guide.md) · [从源码运行](docs/guide.md#从源码启动) · [Docker、构建与更新](docs/guide.md#构建和更新) · [MIT 许可证](LICENSE)

请勿将本地面板暴露到公网。分享截图前注意隐藏订阅名、出口 IP 和访问记录。
