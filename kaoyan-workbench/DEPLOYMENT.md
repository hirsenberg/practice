> 后续更新：已授权并启用公网HTTPS临时网址，当前访问方式以同目录的《公网访问说明.md》为准。下文“仅本机访问”为初始验收阶段记录。

# 2027 考研初试知识工作台：部署交付

验收日期：2026-11-06（北京时间）。网站已在当前 Ubuntu 26.04 服务器实际运行，使用 Python 3.14 虚拟环境 + Uvicorn + systemd，开机自启。

## 访问与首次登录

服务器地址：`http://127.0.0.1:18070`，仅回环地址监听。它不是可以直接从 Windows 或 iPhone 访问的公网地址。

Windows PowerShell（替换“你的服务器SSH地址”为你原来 SSH 使用的 IP 或主机名）：

```powershell
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:8080:127.0.0.1:18070 ubuntu@你的服务器SSH地址
```

保持终端运行，然后在该 Windows 电脑打开 `http://127.0.0.1:8080`。密码和网页数据经过 SSH 加密传输；电脑和服务器的 HTTP 端点都只绑定回环地址。如果电脑的 8080 被占用，可将左侧 8080 改为 8081。

用户名为 `admin`。部署前 `.env` 中的原密码已保留其登录效果并转换为 scrypt 哈希，未在聊天或交付文件中输出明文。若你没有保存原密码，请在已有 SSH 会话中交互设置：

```bash
cd /home/ubuntu/kaoyan-site/kaoyan_workbench
python3 password_reset.py
```

输入时终端不回显，至少 12 字符。无需重启，原会话立即失效。登录后也可在“资料与设置 → 修改密码”中更改。

iPhone 暂时使用支持本地端口转发的 SSH 客户端，连接同一个 `ubuntu@服务器SSH地址`，将手机本地 `127.0.0.1:8080` 转发到服务器 `127.0.0.1:18070`，然后在 Safari 打开 `http://127.0.0.1:8080`。保持 SSH 客户端连接；iOS 后台挂起可能使隧道断开。私钥应留在你自己的设备上。也可以后续另行配置私有网络或域名 HTTPS 入口。

未配置公网 HTTPS、域名、VPN入口或防火墙放行。本次没有修改现有 SSH 密钥和登录配置，没有安装 Docker，也没有修改其他服务。原 `127.0.0.1:8000` 是 `/home/ubuntu/maibot-migration/...` 的 MaiBot 进程 PID 134117，不属于本项目，保留运行。

## 实际路径与运行命令

| 内容 | 服务器路径 |
|---|---|
| 代码、运维脚本、配置 | `/home/ubuntu/kaoyan-site/kaoyan_workbench` |
| Python虚拟环境 | `/home/ubuntu/kaoyan-site/kaoyan_workbench/.venv` |
| 数据库 | `/home/ubuntu/kaoyan-site/kaoyan_workbench/data/study.sqlite3` |
| 上传附件 | `/home/ubuntu/kaoyan-site/kaoyan_workbench/data/uploads/` |
| 密码哈希 | `/home/ubuntu/kaoyan-site/kaoyan_workbench/data/.password_hash` |
| 配置（无明文密码） | `/home/ubuntu/kaoyan-site/kaoyan_workbench/.env` |
| 自动备份 | `/home/ubuntu/kaoyan-site/kaoyan_workbench/backups/` |
| 原代码留档（不含.env） | `/home/ubuntu/kaoyan-site/kaoyan_workbench/deployment-history/` |
| 服务单元 | `/etc/systemd/system/kaoyan-workbench.service` |
| 备份单元与定时器 | `/etc/systemd/system/kaoyan-backup.service`、`kaoyan-backup.timer` |

```bash
sudo systemctl start kaoyan-workbench
sudo systemctl stop kaoyan-workbench
sudo systemctl restart kaoyan-workbench
sudo systemctl status kaoyan-workbench --no-pager
sudo journalctl -u kaoyan-workbench -n 80 --no-pager
sudo journalctl -u kaoyan-workbench -f
curl --fail http://127.0.0.1:18070/health
```

启动无需手工激活虚拟环境。不要再运行原 README 的 8000 端口命令，也不要同时运行 Docker Compose。当前部署已替换 README，旧版说明仅在 deployment-history 中留档。

部署时约 2.4 GiB 内存可用、磁盘余量 41 GiB；网站进程常驻约 41 MiB。原 Compose 的容器 UID 10001 需要匹配挂载权限，且旧依赖与系统 Python 3.14 不匹配。现采用原生虚拟环境，避免安装 Docker 和 Caddy 两个额外守护服务。主依赖已升级并锁定，完整运行依赖在 requirements.lock。

## 真实功能与修复

- 保留原 SQLite 表结构，启用 WAL、外键和事务。数据库是服务器文件，浏览器刷新不会清除。没有执行破坏性迁移。
- 四科共用知识档案：标题、类别、章节、来源、正文、问题、答案、提示、完整解析、个人卡点、R/K/C、标签、附件。英语文章/单词/短语/句式、政治概念与大题、813公式与问答、数学原题和解析均有对应类型和字段。
- 补全搜索范围：答案、解析、来源、提示也参与搜索；保留学科和类型筛选。关联卡片跟随源条目编辑，相同条目的同类型卡片去重。回测答案包含完整解析与个人卡点。
- 回忆先隐藏答案，再揭示并自评。服务器根据 again/hard/good/easy 更新日期、间隔、成功次数和遗忘次数，并保存每次日期、结果与输入尝试。again 当天再次到期，并在本轮队列重新出现。反复遗忘进入薄弱点。
- 数学 redo 卡显示原题附件，在纸上独立重做后核对；不自动识别手写或判分。原题附件应只上传题目；若上传的图片本身含解答，系统无法自动遮挡图片中的答案。
- 日历每天一格；有任务时按真实任务完成比例着色，无任务时使用手动完成程度。心情、完成勾选、完成程度及复盘分别保存，支持历史日期补记。心情低落不会抹去学习完成情况。
- 首页显示到期复习、未完成任务、今日完成数、待独立重做数、薄弱点和快速录入。统计来自数据库，包括模拟成绩曲线、近7天效果、任务进度和四科卡片掌握数。“掌握”目前定义为成功积累至少3次且遗忘不超过1次，不代表完成全部考试大纲。
- Markdown、DOMPurify、KaTeX和字体全部本地提供，不再依赖公共 CDN。
- 密码使用随机盐 scrypt；修改密码、退出均使旧会话失效。私有 API 和附件需认证，Cookie为HttpOnly、SameSite=Strict；当前通过SSH隧道使用HTTP，因此未开启Secure Cookie。后续启用HTTPS时需要同时调整该配置。
- 上传只允许 PNG/JPEG/WEBP/GIF/PDF，限制12 MiB并校验类型签名；无数据库或上传目录的静态映射。增加跨站写入拦截、安全响应头与私有API禁止缓存。

## 十二项验收

| 项目 | 实测结果 |
|---|---|
| 1. 网站正常启动、HTTP有效 | 通过：systemd运行，首页和health为200，未认证私有API为401 |
| 2. 登录、退出 | 通过：正确密码登录，错误密码拒绝；退出后旧Cookie也失效；浏览器测试修改密码后重新登录 |
| 3. 英语单词刷新持久化 | 通过：真实HTTP读写和浏览器表单录入后刷新读取 |
| 4. 数学错题图片 | 通过：上传、关联、重新GET；浏览器实际解码显示图片，独立重做可看题 |
| 5. 政治概念与813问答编辑删除 | 通过：四科创建、检索、编辑；验收条目最后精确清理 |
| 6. 记忆结果与下次日期 | 通过：again间隔0天，good后1天，四条复习历史及输入尝试保存 |
| 7. 到期卡进入今日复习 | 通过：新卡立即到期，good后移出到期队列，again本轮重新排队 |
| 8. 日历程度、勾选、心情刷新 | 通过：心情sad与完成4级、勾选同时保留，刷新/重新登录/服务重启后读取 |
| 9. 任务完成统计更新 | 通过：任务总数和完成数准确加1，首页和分析均读数据库 |
| 10. 服务重启数据不丢失 | 通过：重启正式systemd服务后读取四科、图片及日历 |
| 11. 备份恢复 | 通过：ZIP解压、SHA256、SQLite integrity_check/foreign_key_check、附件检查，并启动恢复目录的应用登录读取 |
| 12. Windows与手机页面 | 桌面Chromium 1440×1000、触摸手机390×844九模块无JS异常/横向溢出；未用真实Windows或iPhone设备测试 |

初始检查时data目录尚无数据库或附件。最终正式库七张业务表均为0条，保留了原有空库状态。测试没有预置假学习统计。正式库的专用测试条目、关联卡/历史、任务、日历和图片已精确清理；浏览器测试使用临时隔离数据库。交付截图是隔离验收数据，不能当作个人实际学习成绩。

SSH隧道的客户端端到端验证尚未完成：从服务器登录自身被publickey认证拒绝，服务器未持有你客户端的私钥；没有为了测试而新增密钥或修改sshd。上方命令需要在你原先能登录服务器的Windows或手机SSH客户端执行。

## 备份、导出、恢复

每天北京时间03:30后随机延迟0—5分钟执行一次备份，保留最近14份成功备份。错过时间后会补执行。备份包含完整SQLite知识库、复习历史、任务、日历、成绩以及数据库中全部上传记录对应的原文件。采用SQLite在线快照，适用于WAL；每次备份都会解压到临时新目录、核对SHA256、检查数据库完整性和附件，验证成功才发布文件并清理超额旧备份。

```bash
sudo systemctl start kaoyan-backup.service
sudo systemctl status kaoyan-backup.service --no-pager
sudo systemctl list-timers kaoyan-backup.timer --no-pager
sudo journalctl -u kaoyan-backup.service -n 30 --no-pager
```

最终已实际执行systemd备份任务并以0/SUCCESS退出；最近成功备份为 `backups/kaoyan-20261106T134604632138Z.zip`（恢复验证通过）。备份服务为oneshot，完成后显示inactive (dead)属于正常状态；timer继续保持active。

手动生成与验证：

```bash
cd /home/ubuntu/kaoyan-site/kaoyan_workbench
python3 maintenance.py backup --retain 14
python3 maintenance.py check data
```

网页“资料与设置 → 下载完整备份ZIP”同样可导出整个知识库及附件，使用SQLite在线快照。网页导出文件可被同一个restore命令读取；网页ZIP没有CLI备份的SHA256清单，但恢复时仍检查数据库及附件。

将备份另存到电脑（Windows，替换具体文件名）：

```powershell
scp ubuntu@你的服务器SSH地址:/home/ubuntu/kaoyan-site/kaoyan_workbench/backups/kaoyan-具体时间.zip .
```

服务器上的14份副本不能抵御整机丢失，请定期下载到自己的设备。未配置异地自动上传。备份不含登录哈希、会话密钥或.env；恢复到新服务器需重新设置密码，并生成新密钥。

**恢复第一步不会覆盖当前数据，可以随时安全演练**：

```bash
cd /home/ubuntu/kaoyan-site/kaoyan_workbench
python3 maintenance.py restore backups/kaoyan-具体时间.zip data-restored-唯一日期
python3 maintenance.py check data-restored-唯一日期
```

目标目录必须不存在，否则脚本拒绝执行。只有决定替换正式库时才进入下面的切换操作；现有数据目录被改名保留，不删除：

1. 手动备份当前正式库，并确认成功。
2. `sudo systemctl stop kaoyan-workbench`
3. 将当前 `data` 改名为一个**尚不存在**的 `data-before-restore-唯一日期`。
4. 将已验证的恢复目录改名为 `data`。
5. 在同一服务器恢复时，将旧目录中的 `.password_hash`、`.session_key`（若存在）复制到新的 `data/`，权限保持600；不要复制旧会话nonce。若换服务器，则运行 `python3 password_reset.py` 设置新密码。
6. `sudo systemctl start kaoyan-workbench`，检查health、登录、条目和图片。
7. 如启动或核对失败，停止服务，把恢复目录改为其他名称，并将 `data-before-restore-唯一日期` 改回 `data` 后启动。原库始终保留。

恢复操作会改变正式数据，部署过程只在独立目录演练，没有替换正式库。

## 明确的功能边界

- 政治大题目前支持框架提示和完整答案两阶段揭示，未实现多层关键词逐层展开。
- 独立重做和背诵均为用户自评，无OCR、手写识别、AI自动判分。
- 到期会自动出现在网站的今日队列；没有邮件、手机推送或后台提醒。
- 模拟成绩有真实曲线；四科进度为已录知识/卡片及掌握数，没有虚构大纲完成率。
- 原配置考试日期2026-12-19被保留为可配置值，此次未核验考试公告；可修改.env的EXAM_DAY并重启。
- 单用户系统；不提供多账号权限隔离。未开放公网，后续域名HTTPS需另行配置与验收。
- 未用真实Windows/iPhone硬件测试，未完成用户客户端SSH隧道验收。
