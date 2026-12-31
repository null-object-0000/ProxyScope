## ProxyScope v0.2.0 · 多订阅测速与线路巡检

首次提供 Windows、macOS 和 Linux 单文件可执行程序，无需安装 Python。ProxyScope 配合已有的代理客户端使用，默认只读，定时测速和自动切换默认关闭。

### 选择下载文件

| 系统 | 下载 |
| --- | --- |
| Windows 64 位（Intel / AMD） | `ProxyScope-Windows-X64.exe` |
| macOS（Apple Silicon） | `ProxyScope-macOS-ARM64` |
| Linux 64 位（Intel / AMD） | `ProxyScope-Linux-X64` |

### 首次启动

下载对应程序和 `clients.example.json` 到同一目录。将示例另存为 `clients.local.json`，只保留实际使用的客户端，填写本机控制端口。需要认证时，将令牌放在 `secret_env` 指定的环境变量中。打开该目录下的终端，按系统运行相应命令。

**Windows PowerShell**
```powershell
.\ProxyScope-Windows-X64.exe --config .\clients.local.json --open
```

**macOS**
```sh
chmod +x ProxyScope-macOS-ARM64
./ProxyScope-macOS-ARM64 --config clients.local.json --open
```

**Linux FlClash** 可直接读取本机配置，免填 JSON。使用其他客户端时将 `--flclash --tools` 替换为 `--config clients.local.json`。
```sh
chmod +x ProxyScope-Linux-X64
./ProxyScope-Linux-X64 --flclash --tools --open
```

启动后打开 http://127.0.0.1:9109/ 。保持终端运行，按 Ctrl+C 退出。Linux 和 macOS 也可以下载并检查 `install.sh` 后运行 `bash install.sh` 安装到用户目录。

### 主要功能与限制

- 多客户端监控、上下行测速历史、实际使用峰值、降速提醒和稳定性分析。
- Linux FlClash 工具支持跨订阅比较、分阶段测速、按流量预算分配名额，以及可选的巡检和异常切换。跨订阅测试需另外安装 Mihomo。跨配置应用可能重启 FlClash。
- 带宽测试会消耗订阅流量，预算不含握手、延迟请求和重传。程序未做平台代码签名，下载后可用 `SHA256SUMS` 核对文件。

[详细配置、依赖与隐私说明](https://github.com/null-object-0000/ProxyScope/blob/v0.2.0/README.md)
