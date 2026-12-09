# DeskFlow

DeskFlow 是面向 Windows 10/11 的本地个人桌面助手。当前版本为 **0.5.1**，提供全局搜索、桌宠快捷操作、个人保险库和 Windows 独立运行版。应用运行时不连接服务器，也无需管理员权限。

## 界面预览

截图使用演示数据。点击图片查看原图。

[![DeskFlow 工作台，显示系统概况、今日待办和快捷入口](docs/screenshots/workbench.png)](docs/screenshots/workbench.png)

| 像素红蘑菇与快捷面板 | 全局搜索 |
| --- | --- |
| [![小红菇桌宠与今日待办、进程和快捷操作面板](docs/screenshots/desktop-pet.png)](docs/screenshots/desktop-pet.png) | [![全局搜索中的备忘录、快捷入口和待办结果](docs/screenshots/global-search.png)](docs/screenshots/global-search.png) |

## 安装和启动

可以从发布目录打开 `dist/DeskFlow/DeskFlow.exe`。请保留同目录的 `_internal` 文件夹。从 0.4.x 升级时，先从托盘退出旧版，再打开新版。同一工作区再次启动会唤回已有窗口。

从源码运行需要 64 位 Python 3.11。本项目使用 Python 3.11.9 和 PySide6 Essentials 6.12.1 验证。Windows 11 已实测，Windows 10 1809 及以上是兼容目标。

在项目根目录打开 PowerShell，执行以下命令。创建虚拟环境后直接使用其中的解释器，无需更改 PowerShell 执行策略。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

首次安装依赖需要联网或提前准备对应的 wheel。依赖就绪后，可在断网状态启动。

## 使用

- 按 `Ctrl+Alt+Space` 打开全局搜索。搜索结果覆盖备忘录、待办、快捷入口和进程。保险库只有解锁时才参与标题搜索。也可以从左侧导航、桌宠或托盘打开搜索。
- 在「设置 → 全局快捷键」可自定义搜索、工作台、快速备忘录、快速待办和锁库的组合键。「通用」可选择登录 Windows 后在托盘启动。应用会记住主窗口位置和大小。
- 像素风红蘑菇随 DeskFlow 默认显示。右键「换造型」可在红蘑菇和小海豹糯糯之间切换，也可在「设置 → 桌宠」选择。拖动可移动，接近屏幕边缘会吸附，松手后保存位置。它会在主窗口收进托盘后继续显示。
- 点击桌宠查看 CPU、内存、今日待办、占用较高的进程及收藏网站。也可以直接打开全局搜索或快速记录。右键选「调整大小」可在 50%–200% 之间拖动滑块或输入百分比，实时预览后保存。右键也可隐藏，从托盘「显示桌宠」恢复。不透明度和显示开关位于「设置 → 桌宠」。
- 工作台显示本地时间、CPU、内存、C 盘可用空间及 CPU 占用前五的应用。
- 在「系统监控」中可查看 CPU 型号与核心数、内存、磁盘和网络速度、运行时间、存储卷以及近五分钟趋势。CPU 和流量速度需要连续两次采样。首个样本只提供当前可直接读取的数值。
- 在「进程管理」中可搜索名称、PID 和路径，按 CPU 或内存排序，展开同路径的父子进程、查看详情、打开所在文件夹以及管理保护名单。正常关闭可让应用自行处理保存提示。强制结束进程及进程树需要确认，并在执行时复核其身份。
- 在「设置」中可保存主题、启动页、托盘行为、采集频率及持续高 CPU 告警。托盘默认每 15 秒采集系统数据并停止进程扫描，可在设置中改为暂停。托盘菜单也可暂停或恢复采集。
- 默认关闭窗口会将应用隐藏到托盘。通过托盘图标恢复窗口，或在右键菜单选择「打开工作台」「设置」「退出程序」。系统托盘不可用时，关闭窗口会退出应用。
- 在「备忘录」输入后会自动保存。可以用分类、标签和收藏筛选，预览 Markdown 或把单条笔记悬浮在桌面。回收站支持恢复和永久删除。
- 「待办事项」可按 Enter 快速添加，也可以设置优先级、截止时间和 Windows 提醒。完成的待办自动进入归档。应用关闭期间到期且仍未处理的提醒会在下次启动时补发。
- 「快捷导航」可保存网站、本地软件、文件、文件夹和命令。全部视图可拖动排序，置顶保持在前。脚本与命令执行前需要确认。
- 「设置 → 本地数据目录」可以导出普通工作区 JSON、合并导入或恢复。合并和恢复前会把已有数据保存到备份目录。JSON 是明文，不包含保险库。
- 「个人保险库」首次使用或更换时需要至少 12 个字符的主密码。解锁后可设置四位本机 PIN。旧版四位主密码仍可解锁，改成长主密码之后才能设置本机 PIN。
- 保险库默认闲置五分钟锁定，复制的敏感内容默认三十秒后清除。可在「设置 → 保险库安全」调整时长，或从托盘手动锁定。Windows 剪贴板历史和云同步可能保留副本。
- 加密备份使用 `.dfvault`。恢复时输入该备份的主密码，DeskFlow 会先保留已有密文作为恢复点。各模块的交付范围见 [开发进度](PROGRESS.md)。

## 本地数据

默认目录为 `%LOCALAPPDATA%\DeskFlow`，可通过「设置 → 本地数据目录」打开。

| 路径 | 内容 |
| --- | --- |
| `data/workspace.db` | SQLite 普通工作区，包含备忘录、待办、快捷入口和分类 |
| `data/vault.db` | 首次设置主密码或恢复备份后创建的独立加密保险库 |
| `data/vault.device-pin` | 启用本机 PIN 后生成，用当前 Windows 用户的 DPAPI 保护 |
| `config/settings.json` | 首次保存后生成的非敏感设置 |
| `logs/deskflow.log` | 本地轮转日志 |
| `backups/`、`cache/` | 普通工作区备份、保险库加密恢复点和可重建缓存 |

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

在 Windows x64 上可用以下命令构建发布目录。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe scripts\package_windows.py
```

托盘和正常关闭测试需要带 Windows 资源管理器托盘的交互式桌面。进程操作测试只启动并操作专用测试进程。项目结构、技术选型和各阶段验收条件见 [开发计划](DEVELOPMENT_PLAN.md)。本地数据及保险库的安全边界见 [安全说明](SECURITY.md)。

## 许可证

DeskFlow 源码采用 MIT 许可证。第三方依赖按各自的许可证授权。[查看 MIT 许可证](LICENSE)
