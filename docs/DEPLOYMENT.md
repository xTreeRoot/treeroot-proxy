# 更新、备份与故障处理

所有本机命令从 `/Users/xugenyin/file/treeroot-proxy` 执行，维护目标为 `deploy/server.json`。
仅使用当前 Go 后端、React 前端和当前连接器协议。已移除 Python 后端、旧 Web 资源、
旧订阅入口、旧心跳格式、历史补绑定及旧数据库自动升级代码。

## 发布

```bash
python3 ops/manage.py status
npm --prefix frontend ci
npm --prefix frontend run build
NODE_OPTIONS=--no-experimental-webstorage npm --prefix frontend test
mkdir -p work
(cd gopanel && go test ./... && go build -trimpath -o ../work/treeroot-gopanel .)
NODE_OPTIONS=--no-experimental-webstorage TREEROOT_GO_PANEL_BIN="$PWD/work/treeroot-gopanel" python3 -m unittest discover -s tests -v
python3 ops/manage.py --dry-run go-update
python3 ops/manage.py go-update
python3 ops/manage.py status
```

Node 25 的内置 Web Storage 会与 jsdom 测试环境冲突，测试时关闭该开关；它不影响生产。
`go-update` 构建前端与 Linux amd64 Go 二进制，按 `ops/remote.py` 的 `GO_PACKAGE` 打包。
服务器逐字节核对三份连接器文件，使用生产数据库副本验证候选启动、认证接口、每日备份及身份、
账本和会话不变，然后创建完整在线备份。重启面板时活动代理连接会重连；Xray、Caddy 和 SSH 不重启。
失败恢复上次 Go 程序、资源和单元，保留最新 DB。

当前程序只读取完整的当前数据库结构，不建用户、不建表、不升级历史结构。缺表或缺字段立即拒绝启动。
测试库由 `tests/fixture_db.py` 和仅含结构的 `tests/fixtures/current-schema.sql` 创建，不读取生产记录。
未来若改数据库，必须另行设计和验证显式数据迁移。

修改前端请编辑 `frontend/src/`，运行构建生成根目录 `app.js`、`style.css`、`index.html`。
源码包包含前端源码、锁文件和 Go 源码，排除 node_modules、构建临时目录及私密文件。
`python3 tests/ui_fixture.py` 启动 localhost:19994 的隔离实例，浏览器验收使用 Codex 内浏览器。

## 健康检查与故障回退

```bash
curl -fsS https://proxy.treeroot.top/api/me
curl -fsSI https://proxy.treeroot.top/assets/app.js
curl -fsSI https://proxy.treeroot.top/assets/style.css
```

未登录 `/api/me` 返回 200 和 `authenticated:false`；JS/CSS 必须 200 且 MIME 正确。
验证 SQLite、原身份、累计数不减少、当前连接器心跳、家庭同步和真实 VMess 客户端出口。
`status` 还检查回环 SOCKS5 TCP 监听。涉及配置变更须先备份，执行官方校验后 reload/restart：

```bash
/usr/local/bin/xray run -test -config /usr/local/etc/xray/config.json
/usr/local/bin/caddy validate --config /etc/caddy/Caddyfile
sshd -t
```

失败时检查 `journalctl -u treeroot-panel -n 80 --no-pager`、Xray/Caddy 日志和磁盘空间。
更新器返回的 `rollback_files` 保存上一个 Go 二进制、资源及面板/备份单元，手动恢复时停面板、
还原这些文件、daemon-reload 并启动面板，保持最新数据库。若下载备份失败，先检查线上版本，勿重复盲发。
完整状态恢复使用 `bootstrap --replace` 并按迁移文档核对，不直接覆盖运行中的 SQLite 文件。

## 完整备份与迁移

```bash
python3 ops/manage.py backup
```

在线完整备份包含当前 Go 二进制、当前 Web 资源和连接器、SQLite 一致性副本、面板/Xray/Caddy 配置、
证书、项目 systemd 单元、出口 SSH 配置和 BBRx 审计信息。备份记录每文件 SHA256，下载后还校验压缩包 SHA256。
仅日常数据库备份保留 7 份；完整备份位于 `/var/backups/treeroot`，不自动删除。
原始访问日志、系统镜像、供应商设置、SSH 主机私钥和本机连接器私钥不在完整包内。
新机脚本要求当前完整运行包，缺任意当前文件在改变目标状态前报错，不支持旧 Python 备份运行。
2026-12-25 已实机迁移。多站点附属备份、受限 SSH 通道及恢复顺序见 `MIGRATION.md`。

## 当前接口和记账

订阅仅保留 `/sub/{token}/clash.yaml`、`/sub/{token}/shadowrocket`，按用户注入 VMess/WS/TLS 身份。
Clash 模板保存在 SQLite `state.clash_subscription_yaml`，未发布时读取 `subscription-template.json`。
删除代理用户仍为逻辑归档、停用并隐藏，身份及历史保留；删除用户查询与恢复接口已经移除。
家庭网关在创建事务中生成独立 VPS 用户，所有网关必须已绑定，不保留补绑定和共享身份降级入口。

账号配额及共享 Mbps 限速在 Go 进程内执行，监听 `127.0.0.1:10002`。额度先持久化后转发，
不能把 Xray 预读字节重复记入中继账本，故障不回退直连。总/日额度按 GB、带宽按十进制 Mbps，
上传下载合计，北京时间零点切日，0 表示不限。SQLite 唯一写连接和容量 64 的队列串行提交。

电脑连接器必须携带 `connector_version.py` 当前版本和有效 `traffic` 样本，旧格式返回 422；
在 2026-12-02 发布前已核实两个启用设备都是当前版本。配对、凭据和连接器源码保持不变。
每 5 秒采样活动连接累计字节，15 秒过期；连接完成记录与累计检查点同事务提交，重试去重。
累计数不受七天明细清理或电脑删除影响。电脑删除/恢复是当前产品功能，继续保留，恢复后需重新配对。

家庭程序必须提交当前 WAN `traffic` 样本；发布前已核实当前网关持续上报并已绑定独立身份。
直连/VPS 的 nft WAN 计数口径与代理有效载荷不同，不能混加，详见 `HOME-GATEWAY.md`。

## 原机 BBRx 网络拥塞控制

2026-12-25 新机保留内核 BBR。以下为原机操作记录。

2026-11-11 起使用独立拥塞控制模块 `bbrx`，上游为
<https://github.com/nivrrex/bbrx>，固定源码提交与逐文件 SHA256 见
`deploy/bbrx.json`。这是基于 BBR v1 的外部内核模块，不是内核自带的 `bbr`。
当前已在 Ubuntu 24.04 的 `6.8.0-48-generic`、`6.8.0-151-generic` 编译和加载验证；上游列明的验证内核为
6.6/6.12，不能据此承诺其他内核可用。保留 `fq_codel` 和其他 TCP 参数，只切换拥塞控制。

运维脚本为 `ops/bbrx.py`，在服务器 `/root/treeroot-ops/` 单独运行，不进 Web 发布白名单。
它从固定提交下载 Makefile、源码与许可证，先校验哈希，再针对当前运行内核编译，
校验模块名、vermagic 和模块 SHA256；不执行上游安装脚本，不换内核，也不重启代理服务。
生产安装了 `gcc-13`、`make`，使用现有内核头文件；没有升级原有软件包。

初次部署顺序（本机上传脚本使用 `ops/manage.py` 的严格 SSH 配置）：

1. `python3 ops/manage.py backup`，验证完整包 SHA256、包内逐文件哈希和 SQLite 完整性。
2. 将 `ops/bbrx.py`、`ops/remote.py` 和 `deploy/bbrx.json` 分别上传为服务器
   `/root/treeroot-ops/bbrx.py`、`remote.py`、`bbrx.json`。
3. 服务器执行以下命令，替换实际构建记录、完整备份和试运行快照路径：

```bash
python3 /root/treeroot-ops/bbrx.py build
python3 /root/treeroot-ops/bbrx.py trial --build /root/treeroot-ops/bbrx/运行内核/源码提交/build.json --backup /var/backups/treeroot/完整备份.tar.gz
python3 /root/treeroot-ops/bbrx.py status
# 通过原有 VMess 节点从客户端实测出口、网页和下载，确认改善后：
python3 /root/treeroot-ops/bbrx.py confirm --snapshot /var/backups/treeroot/bbrx-时间戳/state.json
systemctl is-enabled treeroot-bbrx
systemctl is-active treeroot-bbrx
```

`trial` 先保存原算法、原持久化文件和服务状态，并建立 10 分钟自动回退定时器，
再加载模块和切换；加载失败立即回退。`confirm` 才写入并启用
`/etc/systemd/system/treeroot-bbrx.service`，确认成功后撤销定时器。
单次构建配置使用 `bbrx_floor_mbps=1`，降低对原本只有几 Mbps 线路的启动过冲；
不启用上游默认关闭的补偿开关。构建目录包含锁定源码、许可证、模块和 `build.json`。

开机服务先检查当前内核和模块哈希，再加载模块并设置算法。**内核升级后必须重编译**；
若模块不匹配、丢失或加载失败，保留正常内核默认算法，不阻断网站和代理启动。
已安装但尚未启动的其他内核未经过 BBRx 验证；不要为了启用 BBRx 重启服务器。
当前不使用 DKMS，也不向通用 sysctl 文件写入一个可能在新内核不存在的算法。

手动回退（使用同一次试运行返回的快照）：

```bash
python3 /root/treeroot-ops/bbrx.py rollback --snapshot /var/backups/treeroot/bbrx-时间戳/state.json
```

回退恢复原默认算法和启动配置，保留最新数据库、用户、日志及内核模块。
不强制卸载模块或断开用户连接：**切换仅影响新建 TCP 连接**，旧连接继续使用原算法，
客户端断开重连后才全部应用新算法。完整备份额外保存 `network/` 下的脚本、锁定配置、
安装记录和启动单元用于审计；迁移脚本不会把内核专属模块或服务盲目恢复到新机器，
需在新机另行构建和验证。

BBRx 只能缓解丢包下的吞吐下降，不会修复运营商线路或消除物理往返延迟。
性能记录见 `docs/NETWORK-20261111.md`，不能把单次测速当作长期带宽保证。

2026-12-02 已在 `6.8.0-151-generic` 恢复 BBRx，实测仍有严重低吞吐，见
`docs/NETWORK-20261202.md`。重启后除检查服务状态，还应执行 `bbrx.py status`，
核对当前内核、已安装模块内核及 `congestion_control`；服务正常退出也可能只是安全回退。

## 源码备份包

先提交源码，再运行 `python3 ops/releases.py pack vYYYY.MM.DD.N --ref 源码提交`，提交生成包、校验文件和清单。
本地及服务器只留最新两份源码包；归档内记录来源提交和每文件哈希，不能当运行发布白名单包直接部署。
历史源码归档作为恢复证据保留，不加入当前运行依赖；归档验证只检查安全、清单完整性及文件哈希。

```bash
python3 ops/releases.py list
python3 ops/releases.py sync
python3 ops/manage.py cleanup
python3 ops/manage.py cleanup --apply
python3 ops/manage.py status
```

清理前先验证两份服务器源码包，之后只清理本项目过时发布/布局包与可重建 apt/pip 缓存，
保留其他项目、当前程序、数据库、配置、证书、日志和所有完整运维备份。


## NAS 公网与远程挂载

NAS域名、访问开关、加密SMB连接包、OpenList桌面右键和验收边界见 [NAS使用与维护](NAS.md)。保留当前Go-only运行时，不重新启用旧协议、旧限流服务或Python后端。

## DDYS 的 Clash 直连规则（2026-12-07）

Clash 规则模式下，模板最前面新增 22 条显式 `DIRECT`：`ddys.io`、`ddys.cloud`
及已确认的视频 CDN 使用 `DOMAIN-SUFFIX`，同时覆盖图片、播放清单、密钥与分片的同域子域；
二维码脚本只精确匹配共享域名 `cdn.jsdelivr.net`，不扩大到整个 `jsdelivr.net`。
该共享主机上其他网站的资源也会直连，这是域名规则的适用范围。

CDN 后缀为 `360zyx.vip`、`baofeng9.com`、`bfeng10.com`、`bfllvip.com`、
`bvvvvvvv7f.com`、`bvvvvvvvvv1f.com`、`ddbbffcdn.com`、`fengbao14.com`、`fengbao8.com`、
`kkzycdn.com`、`maowushi.com`、`modujx11.com`、`modujx15.com`、`modujx16.com`、
`modujx17.com`、`ppqrrs.com`、`rrcdnbf2.com`、`rrcdnbf4.com`、`rrcdnbf6.com`。
清单来自 DDYS NAS 研究记录，以及当日 49 个详情页面和多级 HLS 清单；包括页面之外的
`bf.modujx*.com`、`vod.360zyx.vip` 与 `kkzycdn.com:65` 分片来源。不把 IMDb、社交分享链接、
结构化数据里的网址当作自动加载依赖。

当前请求域名和规则测试样本在 `tests/fixtures/ddys-request-hosts.json`。
未来影片可能更换 CDN；域名列表不能保证未枚举影片及未来新域名也直连。
部分 `ppqrrs.com` 清单当日直连超时，显式直连不等于视频源一定可用。

生产修改复用 `/api/vps/subscription` 的 GET、POST `/preview`、PUT，带管理员会话、CSRF
及当前 `revision`，只写 `state.clash_subscription_yaml`，不重启服务、不重置身份。
保留已有自定义规则、`GEOIP,CN,DIRECT` 和最后的 `MATCH,美国自建`。
本地 `subscription-template.json` 同步相同新增规则，供未发布模板的隔离实例及后续源码维护使用；
已发布的生产模板以数据库状态为准，不能用默认模板覆盖它。

下发后逐个检查所有启用用户的原订阅，节点与凭据须保持不变；用隔离 Mihomo 检查实际请求命中
`DIRECT`，并检查非 DDYS 请求仍经原 VMess 节点出站。客户端需要刷新原订阅并保持规则模式；
服务器不能强制刷新离线设备，Clash 全局代理模式也不会执行这些域名规则。
