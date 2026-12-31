## ProxyScope v0.5.0 已在 npm 上线

先打开代理客户端并启用本地外部控制器。安装了 Node.js 18 或更新版本的用户可直接启动本版。

```sh
npx proxyscope@0.5.0
```

打开[本地面板](http://127.0.0.1:9109/)后即可查看线路质量。默认只读。Linux FlClash 用户可在首次启动时加上 `--tools`，启用节点测速、选优和巡检。

### 本次更新

- 用 Go 重写采集、测速和本地服务，内嵌 TypeScript 编译后的面板。
- 增加 [npm 安装方式](https://www.npmjs.com/package/proxyscope/v/0.5.0)。全局安装可运行 `npm install -g proxyscope@0.5.0`，之后直接执行 `proxyscope`。
- 为 Windows、macOS 和 Linux 提供 x64、ARM64 共六个独立程序。无需额外运行时。

### 升级和离线安装

先停止旧版 ProxyScope，再启动新版。沿用原有客户端配置、SQLite 历史和预算设置，无需迁移数据。旧版 9099 端口书签请改用 9109。

在下方 Assets 中选择适合自己平台的独立程序，或下载 `proxyscope-0.5.0.tgz` 后运行 `npm install -g ./proxyscope-0.5.0.tgz`。独立程序未做平台代码签名，可用 `SHA256SUMS` 校验下载文件。

[安装和使用说明](https://github.com/null-object-0000/ProxyScope/blob/v0.5.0/README.md) · [进阶指南](https://github.com/null-object-0000/ProxyScope/blob/v0.5.0/docs/guide.md)
