# NAS 访问与维护

## 入口

- 网页：`https://nas.treeroot.top/NAS`，使用原 OpenList 账号和密码。
- 管控：`https://proxy.treeroot.top/#nas`，使用原 TreeRoot 管理员登录。
- 公司 Mac：在管控页下载私有“Mac 连接包”，解压后双击“连接 NAS.command”。访达选择注册用户，输入 NAS 的 macOS 账号 `xugenyin` 和系统密码；不是 OpenList 网页密码。
- 远程挂载地址：`smb://127.0.0.1:1445/NAS`。须先运行连接包，不能直接挂载公网 SMB。
- 局域网挂载地址仍为 `smb://192.168.1.12/NAS`。
- 管控页「实时同步」打开 NAS 的同步配对页面；「Mac 同步助手」下载公网可用的原生同步应用。这与含私钥的「Mac 连接包」不同，不能互相替代。同步应用下载本身不包含账户或设备凭据。
- 同步助手 0.2.0 必须先选本地目录、再从 NAS 目录树选择完整目标，并确认保存。例如 `/NAS/桌面壁纸`，直接写入该目录内，不自动套电脑名或源文件夹名。旧版隐式目标映射暂停等待重新选择，旧目录与资料不搬移、不删除。

连接包包含专用受限 SSH 密钥，不要转发或公开。连接器会安装当前用户 LaunchAgent，登录桌面后自动运行，掉线重连。“断开连接.command”停止当前通道。公司网络必须允许 SSH TCP22；本机1445被占用时需先处理冲突。公司 Mac 的实际挂载仍需在那台电脑执行并输入系统密码，不能以维护机协议测试替代。

## 2026-12-25 迁移

新机网页与 SSH 入口均为 `nas.treeroot.top`。原 Mac 挂载包固定旧机主机密钥，需要从 NAS 管控页重新下载并运行连接包。已保留原受限挂载身份。旧机继续接收 NAS 的反向连接，新机通过 `treeroot-link.service` 转接。两个入口之间的端口关系见 [迁移记录](MIGRATION.md)。

## 路径和流向

网页走 VPS Caddy HTTPS → Go `/api/nas/gate` 开关鉴权 → VPS loopback19944 → NAS反向SSH → OpenList5244。Caddy直接传输文件，避免面板10秒请求超时截断大文件。OpenList仍使用原有登录和文件权限，不恢复旧数据。

SMB走公司Mac loopback1445 → 专用SSH账号 → VPS loopback19946 Go桥 → loopback19945 NAS反向SSH → NAS445。公网不监听445，也不公开19944—19946。两个SSH账号仅允许各自端口转发，不提供Shell，不改原SSH认证。

| 对象 | 路径 |
| --- | --- |
| NAS 原生服务 | `/Library/LaunchDaemons/local.openlist.nas.plist` |
| OpenList 程序 | `/usr/local/libexec/openlist/openlist` |
| OpenList 状态 / 桌面前端 | `/Users/Shared/OpenList/data` / `/Users/Shared/OpenList/desktop-v1` |
| 业务共享 | `/Users/Shared/NAS` |
| NAS反向通道 / 每分钟重连 | `/Users/Shared/OpenList/.nas-tunnel/connect.sh` / 当前用户crontab |
| VPS连接包（仅管理员接口下载） | `/var/lib/treeroot/nas/TreeRoot-NAS-Mac.zip` |
| VPS SSH限制 | `/etc/ssh/sshd_config.d/45-treeroot-nas.conf` |
| 公司Mac密钥与日志 | `~/.treeroot-nas` |
| 公司Mac用户服务 | `~/Library/LaunchAgents/local.treeroot.nas.mount.plist` |

管控页的公网网页与远程SMB开关独立保存在已有SQLite `state` 表的 `nas_public_web_enabled`、`nas_remote_smb_enabled`。关闭网页拒绝后续请求；不会强制中断已经开始的Caddy下载。关闭SMB会断开现有桥接连接并拒绝新连接。开关不修改局域网服务或OpenList权限。

## 合盖与供电

2026-12-05实测原电池模式发生 `Clamshell Sleep`，已用系统原生 `pmset -a disablesleep 1` 设置 `SystemPowerSettings.SleepDisabled=true`。随后真实合盖、电池供电80%，四次采样跨90秒，SSH均exit0，22/445/5244可达，HTTP200 `pong`。实际保持修改态。未修改SIP、NVRAM、FileVault或SSH认证。

电池耗尽、关机、断网仍会离线。长期NAS应接电、通风；此项测试不代表耗尽后自动开机、合盖散热、FileVault冷启动解锁或公司Mac实际挂载已验收。需要恢复正常睡眠时由管理员执行 `sudo pmset -a disablesleep 0`；不要在远程合盖使用中误执行。

## 运维

在项目目录运行 `python3 ops/manage.py status`；标准更新仍为 `python3 ops/manage.py go-update`。Go-only机器没有旧 `treeroot-limits.service` 时不再尝试停止不存在的服务；候选实例禁用生产NAS桥监听和私有包读取。失败恢复旧程序及单元，保留最新数据库和新增state。

`python3 ops/nas.py dns`仅维护阿里云 nas 子域 A 记录。公网以 Cloudflare 为准。旧版 publish 会替换整个 NAS 区块，不可用于现行多路由配置。不要重复执行prepare轮换正在使用的密钥，不要把私有配置打印到日志。

NAS网页故障先分开检查：NAS5244、VPS19944、Go开关、DNS/TLS。SMB检查NAS445、VPS19945/19946、公司Mac1445，再查系统SMB授权；不通过修改原系统密码解决。

同步 API 路由 `/sync/api/*` 使用独立回环中继 `19947`，NAS 管理上游为 `127.0.0.1:5278`。局域网原生传输为带证书指纹校验的 `192.168.1.12:5277`。维护 NAS Caddy 站点时须保留现有同步路由，不能把它覆盖成单个 OpenList reverse_proxy。同步源项目为 `/Users/xugenyin/file/OpenList-Sync`；本面板只提供公网入口和安装包链接，不接管文件同步凭据。


## 桌面与文件管理

OpenList Desktop 的右键菜单支持文件/文件夹：新建文件夹；新建 TXT/Markdown/RTF/XML/JSON/CSV 与空白 Word/Excel/PPTX；上传；复制、剪切、粘贴、制作副本；重命名；共享链接（接收者仍需登录）；ZIP 下载打包；标签、隐藏、加入收藏；桌面目录快捷方式；简介、快速预览、下载；移入可恢复废纸篓、放回原处或永久删除。目录空白区可切换图标/列表、显示隐藏文件、排序/分组、调整图标大小、粘贴、查看常用目录和打开废纸篓。桌面快捷方式也有独立右键操作。

键盘支持 `⌘/Ctrl+C/X/V`、`⌘/Ctrl+D`、`⌘/Ctrl+I`、`F2` 重命名，以及 `⌘/Ctrl+Delete` 移入废纸篓。手机没有物理右键，文件工具栏“更多操作”提供同一空白区菜单；长按文件弹出文件操作。

标签、隐藏状态、排序/分组、视图显示选项与目录快捷方式存于用户私有的NAS桌面JSON，不写入共享目录。文件操作只调用OpenList现有认证API，不提升权限。废纸篓默认存于用户 `base_path` 下 `.openlist-desktop/trash-<用户ID>`；普通删除先移动进去，可恢复；“永久删除”才执行不可逆删除。对象存储不支持原生rename/copy时，OpenList可能异步提交任务，界面会等待读回并在超时后提示，不覆盖同名对象。

打包是浏览器端 ZIP Store（不压缩），限制单次总量100MiB、最多1000个项目、32层目录；超限用SMB在访达压缩。空白Word/Excel/PPTX由本地内置最小OOXML模板创建，不能保证Office兼容所有高级功能。Mac客户端的iPhone导入、Terminal、iTerm、VS Code、Finder Quick Actions、显示简介原生插件、隐藏/取消隐藏系统文件等权限功能并未提供，也不会伪造桌面权限或系统菜单。

右键回归在临时隔离OpenList账号的真实API完成：九种文件、DOCX/XLSX/PPTX OOXML和ZIP完整性、复制/剪切/粘贴、副本、重名阻止、废纸篓还原；仅清除了自动创建的测试目录。未访问或改写任何原NAS用户内容。
