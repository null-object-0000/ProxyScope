## 一条命令打开本地面板

先启动代理客户端并开启本地外部控制器。ProxyScope 现在会自动识别可用的 Clash 兼容客户端，在浏览器里打开面板。已启动的面板会直接复用。

### 首次使用

从下方 Assets 下载对应文件，在下载目录打开终端。无需安装 Python。

| 系统 | 启动命令 |
| --- | --- |
| Windows x64（PowerShell） | `.\ProxyScope-Windows-X64.exe` |
| macOS 苹果芯片 | `chmod +x ProxyScope-macOS-ARM64 && ./ProxyScope-macOS-ARM64` |
| Linux x64 | `chmod +x ProxyScope-Linux-X64 && ./ProxyScope-Linux-X64` |

Linux 和 macOS 也可下载并检查 `install.sh`，运行 `bash install.sh` 安装或更新。将 `~/.local/bin` 加入 PATH 后，直接运行 `proxyscope`。Windows 可将程序改名为 `proxyscope.exe` 并放到 PATH 目录。

### 使用提示

- 启动时读取 FlClash、Clash Verge、Clash Party、Mihomo 和 Clash 的常见配置，验证控制器是否在线。多个客户端可同时监控，同一端口只采集一次。
- 默认只读。Linux FlClash 用户首次启动加 `--tools` 可开启节点测速和选优。仅在终端运行可加 `--no-open`。
- 升级后请先停止旧进程，再运行新程序。直接复用旧面板不会改变已有采集范围或权限。
- 自定义路径、仅使用管道或套接字的客户端可能无法识别。可开启本地 HTTP 控制器并沿用 `--config clients.local.json`。已有手动配置继续有效。

[配置和使用说明](https://github.com/null-object-0000/ProxyScope/blob/v0.3.0/README.md) · 程序未做平台代码签名，可用 SHA256SUMS 校验下载文件。
