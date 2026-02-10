# wx_claw 部署文档

本文档详细说明如何从零开始部署 wx_claw 微信机器人框架。

---

## 1. 环境要求

| 组件 | 版本要求 | 说明 |
|------|---------|------|
| **操作系统** | Windows 10 / 11 | 必须，pywechat 依赖 Windows UI 自动化 |
| **Python** | >= 3.11 | 推荐 3.12+ |
| **uv** | >= 0.4 | Python 包管理器 |
| **微信 PC** | 3.9.x 或 4.0.x | 需已登录 |
| **MongoDB** | >= 4.4 | 可选，不安装则数据持久化不可用 |

---

## 2. 安装步骤

### 2.1 安装 uv（Python 包管理器）

```powershell
# Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

安装后重启终端，验证：

```powershell
uv --version
```

### 2.2 安装 MongoDB（可选）

MongoDB 用于持久化消息日志、会话记录和用户画像。不安装也可运行，但无数据持久化功能。

```powershell
# 通过 winget 安装（推荐）
winget install MongoDB.Server
```

安装后 MongoDB 会作为 Windows 服务自动启动，监听 `localhost:27017`。

验证：

```powershell
# 检查服务状态
Get-Service MongoDB
```

### 2.3 克隆项目

```powershell
git clone https://github.com/<your-org>/wx_claw.git
cd wx_claw
```

### 2.4 克隆 pywechat 依赖

pywechat 是微信 UI 自动化库，需要放在项目根目录下：

```powershell
# 在 wx_claw/ 根目录下执行
git clone https://github.com/Hello-Mr-Crab/pywechat.git
```

克隆后目录结构应为：

```
wx_claw/
├── app/
├── pywechat/       <-- 这里
├── config.yaml
├── ...
```

### 2.5 安装 Python 依赖

```powershell
uv sync
```

此命令会自动创建虚拟环境（`.venv/`）并安装所有依赖。

---

## 3. 配置

### 3.1 系统配置 — config.yaml

`config.yaml` 控制系统级参数，修改后需重启生效：

```yaml
server:
  host: "127.0.0.1"    # API 监听地址
  port: 18790           # API 监听端口

mongo:
  uri: "mongodb://localhost:27017"
  db_name: "wx_claw"    # MongoDB 数据库名

poller:
  interval: 0.5         # 轮询间隔（秒）
  mode: "light"         # light: 仅快照检测 | deep: 快照+深度拉取

sender:
  delay: 0.3            # 消息发送间隔（秒）

wechat:
  send_delay: 0.3       # 微信操作延迟
  virtual_desktop: false # 虚拟桌面隔离（建议关闭）

log:
  dir: "log"
  debug: false
```

### 3.2 运行时设置 — bot_settings.yaml

`bot_settings.yaml` 控制运行时行为，修改后 **自动生效**，无需重启：

```yaml
# 消息监控列表 — 填写需要监控新消息的对话名称
# 名称必须与微信会话列表中显示的完全一致
monitor:
  - 文件传输助手
  # - 某个群聊名称
```

---

## 4. 启动

### 4.1 前置条件

1. **微信已登录** — 确保微信 PC 客户端已启动并登录
2. **微信窗口可见** — 微信主窗口不能最小化到托盘
3. **聊天面板打开** — 微信应停留在聊天主界面（左侧有会话列表）

### 4.2 启动命令

```powershell
cd wx_claw
uv run wx-claw
```

启动成功后会看到类似输出：

```
17:12:11 I main | wx_claw started on http://127.0.0.1:18790
17:12:11 I main | Swagger docs: http://127.0.0.1:18790/docs
```

### 4.3 验证

- **Swagger 文档**: 浏览器打开 http://127.0.0.1:18790/docs
- **健康检查**: 

```powershell
Invoke-RestMethod http://127.0.0.1:18790/api/health
```

- **发送测试消息**:

```powershell
$body = [System.Text.Encoding]::UTF8.GetBytes('{"chat_name":"文件传输助手","messages":["部署测试"]}')
Invoke-RestMethod -Uri "http://127.0.0.1:18790/api/messages/send" -Method POST -ContentType "application/json; charset=utf-8" -Body $body
```

---

## 5. API 接口速查

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/health` | 健康检查 |
| `POST` | `/api/messages/send` | 发送消息 |
| `GET` | `/api/sessions` | 获取会话列表 |
| `GET` | `/api/sessions?source=live` | 实时会话快照 |
| `POST` | `/api/monitor` | 设置监控列表 |
| `WS` | `/ws` | WebSocket 事件推送 |

### 发送消息请求体

```json
{
  "chat_name": "好友昵称或群名",
  "messages": ["消息1", "消息2"],
  "at_members": ["群成员昵称"],
  "at_all": false
}
```

### WebSocket 事件格式

连接 `ws://127.0.0.1:18790/ws` 后自动接收：

```json
{
  "event": "new_message",
  "data": {
    "chat_name": "群名",
    "sender_name": "发送者",
    "content": "消息内容",
    "mode": "light"
  }
}
```

---

## 6. 常见问题

### Q: 启动报错 "微信进程未运行"

确保微信 PC 客户端已启动并登录。wx_claw 通过 UI 自动化操控微信，需要微信窗口存在。

### Q: 启动报错 "MongoDB 连接失败"

MongoDB 是可选依赖。如果不需要数据持久化，可以忽略此警告，框架会降级运行。

如需安装：`winget install MongoDB.Server`

### Q: 消息监控没有反应

1. 检查 `bot_settings.yaml` 中的对话名称是否与微信会话列表中显示的 **完全一致**
2. 确保微信主窗口停留在聊天界面（左侧有会话列表）
3. 检查日志文件 `log/wx_claw.log`

### Q: 发送消息失败

1. 确保目标对话名称正确（好友昵称或群名）
2. 微信窗口不能被其他窗口完全遮挡
3. 发送过程中不要手动操作微信窗口

### Q: 如何后台运行

```powershell
# 使用 nohup 等效方式
Start-Process -NoNewWindow -FilePath "uv" -ArgumentList "run wx-claw" -RedirectStandardOutput "log\stdout.log" -RedirectStandardError "log\stderr.log"
```

### Q: 如何更换底层操控方案

wx_claw 的传输层采用适配器模式。只需：

1. 实现 `app/transport/base.py` 中的 `MessageTransport` 接口
2. 在 `app/main.py` 中替换适配器实例化代码

详见 README.md 中的「扩展传输层」章节。

---

## 7. 日志

日志文件位于 `log/` 目录：

| 文件 | 内容 |
|------|------|
| `wx_claw.log` | 主日志（JSON 格式） |
| `modules/poller.log` | 轮询器专用日志 |
| `modules/sender.log` | 发送器专用日志 |
| `debug/` | DEBUG 级别详细日志 |

控制台输出为人类可读格式，文件日志为结构化 JSON 格式。
