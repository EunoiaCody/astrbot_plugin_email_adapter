# AstrBot Email 邮件适配器

通过邮箱与 AstrBot 对话的消息平台适配器。  
支持 **IMAP 接收邮件** + **SMTP 发送回复**，实现用任意邮箱与 AstrBot 进行对话交互。

## ✨ 功能特性

- 📬 **IMAP IDLE 实时监听**：新邮件到达即时处理，无需手动轮询
- ✉️ **SMTP 自动回复**：AstrBot 的回复自动通过邮件发送
- 🔐 **回复模式 + 白名单**：支持 `whitelist`（默认，仅回复白名单）和 `all`（回复所有人）两种模式
- 📝 **智能正文解析**：自动识别纯文本 / HTML 邮件，HTML 自动转 Markdown
- 🖼️ **附件图片支持**：邮件中的图片附件可被 AstrBot 识别
- 🔗 **邮件线程保持**：回复时自动添加 In-Reply-To / References 头，保持邮件对话连贯性
- 🌐 **主流邮箱预置**：内置 Gmail、QQ、163、Outlook 的 IMAP/SMTP 配置
- 🎨 **WebUI 配置**：支持在 AstrBot 管理面板中可视化配置

## 📋 支持的邮箱

| 邮箱 | IMAP | SMTP | 密码要求 |
|------|------|------|----------|
| Gmail | imap.gmail.com:993 | smtp.gmail.com:587 | [应用专用密码](https://support.google.com/accounts/answer/185833) |
| QQ邮箱 | imap.qq.com:993 | smtp.qq.com:587 | [授权码](https://service.mail.qq.com/detail/0/75) |
| 163邮箱 | imap.163.com:993 | smtp.163.com:465 | 授权码 |
| Outlook | outlook.office365.com:993 | smtp.office365.com:587 | 账户密码 / 应用密码 |
| 其他 | 自定义 | 自定义 | — |

> ⚠️ **重要**：Gmail / QQ / 163 等主流邮箱**不能直接使用登录密码**，需要先开启 IMAP/SMTP 并获取「应用专用密码」或「授权码」。

## 📦 安装

```bash
# 1. 进入 AstrBot 插件目录
cd AstrBot/data/plugins

# 2. 克隆插件
git clone https://github.com/AstrBotCommunity/astrbot_plugin_email_adapter.git

# 3. 安装依赖
cd astrbot_plugin_email_adapter
pip install -r requirements.txt

# 4. 重启 AstrBot 或在 WebUI 中重新加载插件
```

## ⚙️ 配置

在 AstrBot WebUI 中：

1. 进入 **平台管理** → **添加平台**
2. 选择 `email` 平台
3. 填写以下必要配置：

| 配置项 | 说明 | 示例 |
|--------|------|------|
| `email_preset` | 邮箱预设 | `gmail` / `qq` / `163` / `outlook` / `custom` |
| `email_address` | 邮箱地址 | `your_bot@gmail.com` |
| `email_password` | 密码/授权码 | `xxxx xxxx xxxx xxxx` |
| `reply_mode` | 回复模式 | `whitelist`（默认）或 `all` |
| `allow_from` | 白名单邮箱列表 | `["friend@email.com"]`（whitelist 模式下生效） |
| `reply_prefix` | 回复前缀（可选） | `🤖 AstrBot 自动回复：` |
| `signature` | 邮件签名（可选） | `-- \nAstrBot` |

4. 启用平台实例

## 🚀 使用

配置完成后，直接用任意邮箱发送邮件到 AstrBot 配置的邮箱地址即可开始对话：

```
发件人: user@gmail.com
收件人: your_bot@gmail.com
主题: 你好

你好，今天天气怎么样？
```

AstrBot 会收到邮件并通过 LLM 生成回复，然后自动发回。

> 💡 同一发件人的邮件会被归入同一会话，支持多轮对话。

## 🏗️ 插件结构

```
astrbot_plugin_email_adapter/
├── main.py                  # 插件入口（Star 子类）
├── email_adapter.py         # 平台适配器核心（Platform 子类）
├── email_event.py           # 消息事件（AstrMessageEvent 子类）
├── metadata.yaml            # 插件元数据
├── _conf_schema.json        # WebUI 配置 Schema
├── requirements.txt         # Python 依赖
└── README.md                # 说明文档
```

## ❓ 常见问题

### 1. 收不到邮件？

- 确认邮箱已开启 IMAP 服务
- 确认使用了正确的授权码/应用密码
- 查看 AstrBot 日志中的 `[Email 适配器]` 相关信息

### 2. 发不出回复？

- 确认邮箱已开启 SMTP 服务
- Gmail 需要开启「允许不够安全的应用」或使用应用专用密码
- 检查 SMTP 端口是否正确（587 需 STARTTLS，465 需要 SSL）

### 3. 如何获取授权码？

- **QQ邮箱**：设置 → 账户 → POP3/IMAP/SMTP 服务 → 生成授权码
- **163邮箱**：设置 → POP3/SMTP/IMAP → 新增授权码
- **Gmail**：Google 账户 → 安全性 → 两步验证 → 应用专用密码

## 📄 许可证

MIT License
