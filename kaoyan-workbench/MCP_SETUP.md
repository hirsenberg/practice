已新增今日/明日计划转待办，刷新插件工具列表后使用；见 [PLAN_AUTOMATION.md](PLAN_AUTOMATION.md)。

# ChatGPT Work → 考研平台：文字与公式录入

服务端已部署并通过公网验证；尚待你在ChatGPT账号中安装并授权。没有读取或导入用户的Notion内容。

## 一次性连接

1. 在ChatGPT网页版打开“插件”，选择“＋ → 添加自定义MCP服务器”。
2. 名称填写“考研知识工作台”。服务器地址填写：

   `https://forgotten-district-suggests-strong.trycloudflare.com/mcp`

3. 认证选择 **OAuth**。若有注册方式选项，选择 **动态客户端注册（DCR）**；不要选择“无认证”，不需要自己填写API Key或客户端密钥。
4. 创建为个人插件并安装。根据界面提示连接网站；在网站授权页输入原网站账号和密码，点击“允许连接”。密码不需要交给聊天或Notion。
5. 在手机Work新建或继续任务，同时启用Notion插件和“考研知识工作台”插件。工具列表应包含search_knowledge、get_knowledge、save_knowledge、import_vocabulary_cards。

OpenAI官方说明：[添加自定义MCP服务器](https://developers.openai.com/api/docs/guides/custom-mcp-server)、[插件在Chat/Work及手机上的使用](https://learn.chatgpt.com/docs/plugins)。账户权限和客户端支持仍以你的实际界面为准。

## 日常拍照做题

你在GPT中完成拍照识题与解答后，可以说：

> 使用考研知识工作台，把刚才这道题的文字版原题、完整解析和我的卡点保存为数学错题，标记K类，创建独立重做卡。公式保留为LaTeX，不上传照片。保存后读取条目核对。

GPT负责识题和组织文本，工具负责真实写入数据库；不操控云端Codex，不执行SQL或Shell。仅保存文字，不传原照片。

## Notion原始单词 → 复习卡

可向同时接入两端插件的Work下达指令：

> 读取这个Notion笔记中的单词：【粘贴指定笔记链接】。按我的规则制卡：【正面、背面、提示、例句等要求】。保留原始词项和来源，明确区分原文与GPT补充；不确定的释义先标记，不编造。使用考研知识工作台的import_vocabulary_cards分批保存知识条目和关联复习卡，每批最多100条。以Notion页/块ID和词项形成稳定source_key，跳过已导入的来源，最后汇报新增、跳过和失败数量。不要修改Notion原笔记。

无需先在Notion制卡。GPT读取原始文本后按要求生成正反面，再调用平台工具。平台端不会自行从Notion抓取，也不在后台调用模型生成内容；流程由你当前的GPT任务完成。

支持的个性化字段包括词项、释义、例句、提示、标签、章节、来源、提问和答案。可设为英→中、中→英拼写等；单词、短语、句式分类保存。导入成功后卡片进入平台已有的间隔重复复习队列，新卡默认当天到期，后续日期由实际复习评价更新。

## 重复与失败处理

- 单条录入按request_id保证重试不重复；同一ID不能提交不同内容。
- 批量录入按稳定来源键去重。同一来源已存在时跳过并保留原记录，不静默覆盖。
- 每批最多100条；该批任何一条无效会整批回滚。
- 单词批量工具强制创建关联卡片；空答案不能形成空卡。
- 去重以来源为单位，不擅自把不同笔记中的同词不同语境合并。
- 新建来源和批次记录同样包含在SQLite备份中。已保存条目可用get_knowledge核对。

## 数学、物理公式

数据库以UTF-8原样保存Markdown和LaTeX，不将分式、积分或矩阵改成简陋普通文本。网站使用本地KaTeX显示：

```text
行内：$\alpha_i = \frac{a}{b}$
独立：$$\int_0^1 x^2\,dx = \frac{1}{3}$$
矩阵：$$A=\begin{pmatrix}1&2\\3&4\end{pmatrix}$$
单位：$p=10^5\,\mathrm{Pa}$
```

也支持 `\(...\)` 和 `\[...\]`。JSON字符串正常转义反斜线，传输解码后数据库保存原文。代码块中的公式示例不会被误渲染。不支持的LaTeX会保留可见原文，不丢弃公式。

## 权限和撤销

OAuth采用PKCE，短期访问令牌与旋转刷新令牌；持久化授权信息加密保存，未在源码或聊天中放置明文访问令牌。改网站密码会使旧令牌失效。

MCP暴露检索、读取、新增知识、批量单词制卡、读取学习计划和创建待办六个工具；没有删除、任意SQL、服务器命令或密码管理工具。

网站“资料与设置”可复制MCP地址或撤销全部连接。撤销后已有学习资料和卡片保留。

当前使用临时公网域名；隧道或服务器重启导致域名变化后，须更新服务器.env中的PUBLIC_BASE_URL、重启kaoyan-workbench，并在ChatGPT重新配置连接。只重启网站应用不会更换隧道网址。

## 同时完成的交互优化

- 页面不再每次清空后等待接口；保留内容并即时显示轻量加载反馈。
- 近期数据只在浏览器内存缓存20秒，合并相同请求，空闲时预取常用页；写入和退出会清理缓存。
- 切回网站会重新读取数据；不会让后台旧响应覆盖当前页面。
- 全库搜索和“加载更多”支持超过200条的词汇库，避免只搜索当前已加载内容。
- 低动态效果偏好受到尊重，手机布局已验证。

在额外注入800ms网络延迟的隔离对比中，重复切页由约812—822ms降到约3—12ms。正式公网的云端浏览器也验证了近期页面快速切换；这不是你手机实际网络的测速结果，首次加载仍受公网网络影响。

## 验证与运维

已完成38项MCP/授权/数据测试、原功能回归、手机尺寸授权页面、公式与分页浏览器测试，以及正式公网OAuth→工具调用→SQLite→读取验证。专用公网测试资料及授权已清理，原学习数据保留。

真实手机ChatGPT插件安装与真实Notion笔记导入，尚待你完成上述连接并指定来源后验收，不能把服务端协议测试当成这一步已经完成。

代码新增integration.py，仍随原kaoyan-workbench服务运行，无新增公网监听端口。数据库新增OAuth授权、录入回执和来源去重表，未删改旧业务表。

```bash
sudo systemctl restart kaoyan-workbench
sudo journalctl -u kaoyan-workbench -n 80 --no-pager
python3 /home/ubuntu/kaoyan-site/kaoyan_workbench/public_url.py
```

部署前验证备份：`/home/ubuntu/kaoyan-site/kaoyan_workbench/backups/kaoyan-20261106T143643347488Z.zip`

原代码：`/home/ubuntu/kaoyan-site/kaoyan_workbench/deployment-history/smooth-mcp-20261106T143643Z/`

恢复学习数据沿用原maintenance.py流程；若迁移到新服务器且没有原SECRET_KEY，重新授权ChatGPT连接即可，不影响学习条目和复习卡恢复。
