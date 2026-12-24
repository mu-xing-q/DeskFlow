# DeskFlow

DeskFlow 是面向 **Windows 10/11 与 macOS** 的纯本地离线个人桌面助手。当前版本为 **0.6.5**，提供工作台监控、备忘录与可编辑桌面便利贴、待办提醒、常用语与安全剪贴板历史、快捷导航、本地加密个人保险库、全局搜索与可爱桌宠（含番茄钟与喝水/护眼提醒）。应用运行时不连接服务器，也无需管理员权限。

## 核心特性

- **工作台系统概况**显示处理器型号、「已用内存 / 已安装容量」，以及所有本地磁盘的可用百分比和「可用容量 / 总容量」。

- **3 套主题皮肤（浅色 / 深色 / 跟随系统）**：
  - **暖纸手账**（默认 · 简约基础）
  - **森林小红菇**（全站沉浸式卡通插画主题）
  - **海绵海底**（全站沉浸式卡通插画主题）
- **3 只桌面宠物 & 陪伴功能**：像素红蘑菇、小海豹糯糯、阳光小海绵（泡泡宝）；支持拖动贴边吸附、50%–200% 缩放、不透明度、**轻量番茄专注钟**、**喝水/护眼定时提醒气泡**与快捷面板。
- **备忘录 & 可编辑桌面便利贴**：无边框纸张流编辑、极简排版工具栏（标题/加粗/清单/列表/复制全文）、Markdown 预览、回收站；支持一键「贴到桌面」变成 **4 色马卡龙可编辑便利贴**，实时同步并在重启后自动恢复位置。
- **侧边书签**：拖着便利贴顶栏移到屏幕左边或右边，松手即收成窄书签。点书签可展开编辑，点顶栏的「收成侧边书签」可再次折叠。书签可上下拖动，右键可调不透明度。同侧书签会自动错开，重启后恢复位置与折叠状态。
- **指定浏览器**：编辑收藏网址或保险柜的带网址记录时，可在「打开浏览器」选择本机检测到的浏览器，或沿用系统默认浏览器。Windows 会识别桌面上的独立 Chrome 快捷方式，也可以选「选择本机浏览器」添加便携版。登录仍由浏览器自动填充或手动输入。
- **待办事项**：Things 风格单列清单、点击左侧圆圈直接完成、`今天 / 明天` 快捷日期胶囊、到期通知与启动补发。
- **常用语 & 安全剪贴板历史**：自动记录本机最近 30 条普通文本复制，支持钉选收货地址/发票抬头等常用语一键复制；**自动检测并跳过保险库密码**，绝不留明文。
- **快捷导航**：支持网址、软件、文件、文件夹与脚本，**可直接拖入 `.app` / `.exe` / 文件 / 文件夹** 自动添加，名称留空自动补全。
- **个人保险库（纯本地加密）**：使用 Argon2id + AES-256-GCM 保护，主密码 **4–64 位** 即可设置（兼容旧超长密码）；支持 4 位本机 PIN、**macOS 原生 Touch ID 指纹解锁**、锁屏/空闲自动上锁、复制密码 30 秒自动清空剪贴板与 `.dfvault` 加密备份。
- **系统监控 & 运行中的软件**：直观彩色状态胶囊（`很流畅 / 正常 / 空间充足`）、近 5 分钟趋势；「运行中的软件」默认只显示桌面真正打开的应用（macOS 对齐程序坞并显示中文名，Windows 对齐任务栏可见窗口），支持正常退出、强行关掉与防误关名单。
- **一键整包备份（跨端迁移）**：一次打包备忘录、待办、快捷导航、常用语、便利贴、外观偏好与原样加密的保险库（`.zip` + SHA-256 校验），方便在 Windows 与 macOS 之间备份或换机恢复。

## 界面预览

截图均使用演示数据。点击图片查看原图。

[![DeskFlow 工作台](docs/screenshots/workbench.png)](docs/screenshots/workbench.png)

| 像素红蘑菇与番茄钟面板 | 桌面可编辑便利贴 |
| --- | --- |
| [![小红菇快捷面板](docs/screenshots/desktop-pet.png)](docs/screenshots/desktop-pet.png) | [![樱花粉桌面便利贴](docs/screenshots/sticky-note.png)](docs/screenshots/sticky-note.png) |

| 海绵海底 · 常用语与剪贴板 | 全局搜索 |
| --- | --- |
| [![海绵海底主题常用语页面](docs/screenshots/snippets-sponge.png)](docs/screenshots/snippets-sponge.png) | [![全局搜索](docs/screenshots/global-search.png)](docs/screenshots/global-search.png) |

## 下载与运行

### 方式一：直接下载发布包（推荐）

前往本仓库右侧 **Releases** 页面下载对应系统压缩包：

- **Windows 10/11 (x64)**：下载 `DeskFlow-v0.6.5-Windows-x64.zip`，解压后双击 `DeskFlow/DeskFlow.exe`（请保留同目录的 `_internal` 文件夹）。
- **macOS (Apple Silicon arm64)**：下载 `DeskFlow-v0.6.5-macOS-arm64.zip`，解压后将 `DeskFlow.app` 拖入「应用程序」打开（首次若提示未签名开发者，右键「打开」或在「系统设置 → 隐私与安全性」中点击仍要打开）。

### 方式二：从源码运行（Python 3.11）

**Windows（PowerShell）：**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

**macOS（zsh）：**

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./run_mac.sh
```

全局搜索默认快捷键：Windows 为 `Ctrl+Alt+Space`，macOS 为 `⌃⌥Space`（可在「设置 → 高级设置 → 全局快捷键」自定义）。

## 本地数据目录

- **Windows**：`%LOCALAPPDATA%\DeskFlow`
- **macOS**：`~/Library/Application Support/DeskFlow`（支持 `DESKFLOW_HOME` 环境变量覆盖）

| 路径 | 内容 |
| --- | --- |
| `data/workspace.db` | SQLite 普通工作区（备忘录、待办、快捷导航、分类） |
| `data/snippets.json` | 常用语与最近 30 条普通剪贴板历史（自动跳过敏感密码） |
| `data/vault.db` | 独立加密保险库（Argon2id + AES-256-GCM） |
| `data/vault.device-pin` | 本机 4 位 PIN 绑定文件（Windows DPAPI / macOS 钥匙串保护） |
| `data/vault.biometric` | macOS Touch ID 指纹解锁绑定文件（仅 macOS） |
| `config/settings.json` | 外观、桌宠、提醒与常规偏好 |
| `config/sticky_notes.json` | 桌面便利贴的位置、尺寸、纸色与侧边书签状态 |
| `backups/`、`logs/` | 整包备份、工作区恢复点、保险库恢复点与本地轮转日志 |

## 开发、测试与手动打包

```bash
# 运行全部 55 项单元测试
.venv/bin/python -m unittest discover -s tests -v    # macOS
.\.venv\Scripts\python.exe -m unittest discover -s tests -v    # Windows

# 手动构建独立安装包
pip install -r requirements-build.txt
python scripts/package_windows.py    # Windows x64 -> dist/DeskFlow/
python scripts/package_macos.py      # macOS -> dist/DeskFlow.app
```

详细变更记录见 [更新记录](CHANGELOG.md)，安全边界见 [安全说明](SECURITY.md)。

## 许可证

DeskFlow 源码采用 MIT 许可证。第三方依赖按各自的许可证授权。[查看 MIT 许可证](LICENSE)
