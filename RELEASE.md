## 一个页面，一个端口

Linux FlClash 增强模式下，打开 [本机面板](http://127.0.0.1:9109/) 即可在「节点测速」「活跃连接」「质量与巡检」之间切换。切换无需刷新页面，节点搜索和未保存的巡检设置都会保留。

### 从旧版本升级

1. 停止旧版 ProxyScope，替换程序后重新启动。无需重启代理客户端，原有测速历史和设置继续使用。
2. 如果之前收藏了 9099 端口，请将书签改为 http://127.0.0.1:9109/ 。旧的 `--alias` 参数会被忽略。使用自定义端口时请以 `--port` 为准。
3. Linux FlClash 用户运行 `proxyscope --tools` 打开完整面板。默认只读模式仍然只显示线路质量。

### 首次使用

先启动代理客户端并开启本地外部控制器。从下方 Assets 下载对应文件，在下载目录打开终端。无需安装 Python。

| 系统 | 启动命令 |
| --- | --- |
| Windows x64（PowerShell） | `.\ProxyScope-Windows-X64.exe` |
| macOS 苹果芯片 | `chmod +x ProxyScope-macOS-ARM64 && ./ProxyScope-macOS-ARM64` |
| Linux x64 | `chmod +x ProxyScope-Linux-X64 && ./ProxyScope-Linux-X64` |

Linux 和 macOS 也可下载并检查 `install.sh`，运行 `bash install.sh` 安装或更新。将 `~/.local/bin` 加入 PATH 后，直接运行 `proxyscope`。Windows 可将程序改名为 `proxyscope.exe` 并放到 PATH 目录。

### 使用提示

- 启动时读取 FlClash、Clash Verge、Clash Party、Mihomo 和 Clash 的常见配置，验证控制器是否在线。多个客户端可同时监控，同一端口只采集一次。
- 默认只读。Linux FlClash 用户首次启动加 `--tools` 可开启节点测速和选优。仅在终端运行可加 `--no-open`。
- 自定义路径、仅使用管道或套接字的客户端可能无法识别。可开启本地 HTTP 控制器并沿用 `--config clients.local.json`。已有手动配置继续有效。

[配置和使用说明](https://github.com/null-object-0000/ProxyScope/blob/v0.4.0/README.md) · 程序未做平台代码签名，可用 SHA256SUMS 校验下载文件。
