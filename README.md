# Slicer Studio MCP · 切片工作台

[下载 Windows x64 版](https://github.com/HQH-jpg/slicer-studio-mcp/releases/latest) · [B 站横版演示](https://www.bilibili.com/video/BV1o22uzREpd/) · [抖音竖版演示](https://www.douyin.com/video/7724778329479351593) · [给 AI 的操作指南](docs/给AI的操作指南.md) · [打印项目管理](docs/打印项目管理.md) · [排期示例](examples/pickup) · [MIT 许可](LICENSE)

> 明早 8 点来收菜。12 个笔筒验收了 10 个，H2D 和 Kobra 4 各打一件。帮我算算最晚几点开打，先别发机。

用 Codex 对账、切片和排期。指定取件时间后，`plan_pickup` 把切片估时、冷却、缓冲和人工换盘时间一起算进去。**排期只给计划。** 逐盘授权并核对现场后，工作台才会通过官方客户端在后台派单，日常操作可以继续使用前台键鼠。

![双品牌切片工作台预览](film/screenshots/工作台预览.png)

## 跟着笔筒示例算一次

示例保留 20 分钟缓冲和 10 分钟冷却。时长来自[示例模型](film/demo/Spiral_Pen_Cup.stl)的两份本地切片记录。数字随机型、预设和模型变化。

| 设备 | 切片估时 | 最晚启动 | 若 Kobra 4 到 05:00 才可用 |
| --- | ---: | ---: | ---: |
| H2D | 4 小时 58 分 24 秒 | 02:31 | 08:00 可取 |
| Kobra 4 | 3 小时 52 分 03 秒 | 03:37 | 09:23 可取 |

打开[四组输入与结果](examples/pickup)，让 Codex 用 `plan_pickup` 复算。还有一件待验时先锁住该件，防止重复排产。同机连打两盘要留人换盘。实际项目请替换示例日期、已验收数和设备空闲时间。

<details>
<summary>在工作台中找到项目指南和台账模板</summary>

![项目资料预览](film/screenshots/项目资料预览.png)

</details>

## 接入 Codex

两种方式选一种。需要 Windows x64 和所用品牌的官方切片器。启动 Codex 新会话后先问「只调用 `slicer_status`，列出版本、已接入的品牌和工具数」。已有工作台用户请用方式一，避免重复注册服务。

### 方式一 · 带图形工作台，可选品牌

1. 从[发布页](https://github.com/HQH-jpg/slicer-studio-mcp/releases/latest)下载 `Slicer-Studio-MCP-Setup-2.1.1-x64.exe`。包含示例和教程的版本是 `Slicer-Studio-MCP-2.1.1-Windows-x64.zip`，里面是相同的安装程序。
2. 选择 Anycubic Slicer Next、Bambu Studio 或两者。在工作台的「接入设置」中注册 Codex。安装程序和插件中的程序为未签名构建，请对照发布页的 `SHA256SUMS.txt` 核验文件。
3. 如需让 Codex 同时加载项目管理指南，用以下命令添加本仓库中的技能。GitHub 上的插件源只附带指南、模板和技能，使用工作台已注册的 `slicer_studio` 服务。

```powershell
codex plugin marketplace add HQH-jpg/slicer-studio-mcp
codex plugin add slicer-studio@slicer-tools
```

### 方式二 · 独立 Codex 插件，内置两个品牌的服务组件

下载 `Slicer-Studio-Codex-2.1.1-win-x64.zip`，在下载目录中执行以下命令。请用一个全新目录，解压后保留 `.agents` 和 `plugins` 两个文件夹。这个版本通过 Codex 加载服务，无须运行图形工作台安装程序。

```powershell
Get-FileHash -Algorithm SHA256 .\Slicer-Studio-Codex-2.1.1-win-x64.zip
Expand-Archive .\Slicer-Studio-Codex-2.1.1-win-x64.zip -DestinationPath .\SlicerStudio-2.1.1
codex plugin marketplace add (Resolve-Path .\SlicerStudio-2.1.1).Path
codex plugin add slicer-studio@slicer-tools
```

插件源与独立包使用相同的 `slicer-tools` 名称。切换前在 Codex 的插件管理中移除旧来源，并核实原有工作台是否已注册服务。安装与排期都不会自动开打。

## 后台发机的条件

这是面向 Windows 的独立第三方桥接工具。Anycubic Slicer Next、Bambu Studio 可以单选或一起安装。两边使用同一个 stdio 服务 `slicer_studio` 和同一份运行环境。运行时不需要安装 Python 或农场版。用户仍须另行安装相应的官方切片器。

正常发送无需让 AI 通过 Computer Use 接管前台。服务会操作隔离桌面中的官方客户端，仍依赖登录状态、受支持的界面和设备检查。请在客户端保持登录并保持电脑唤醒。状态不明时查询原单，禁止重发。设备已接单、打印完成和人工验收分别记录。

工作台也可为其他 MCP 客户端复制 JSON 配置。下载后在本机打开[使用说明](docs/使用说明.html)，或先阅读[打印项目管理](docs/打印项目管理.md)。

## 目录

| 目录 | 用途 |
| --- | --- |
| `src` | 工具路由、统一 stdio 服务、安装组件验证和配置迁移 |
| `adapters/anycubic` 与 `adapters/bambu` | 各自的预设、文件处理、官方 CLI、后台桌面、回执与取消核对 |
| `ui` | WPF 工作台与两款打印机矢量插画 |
| `tests` | 不连接实际设备的模拟、协议、文档、桌面和打包检查 |
| `tools` | 编译、验证、系统隔离和安装测试 |
| `film` | 工作台渲染所需的脱敏样例、原始盘面缩略图与自制 STL |

## 构建环境

Windows x64、.NET Framework 4.8、Windows SDK 10、Inno Setup 6、Python 3.13 x64。需要完整的 Python 安装及许可文件。切片验收使用两款已在本机安装的官方切片器。`requirements.lock` 记录本版本构建时的依赖版本。

在全新的源码目录中执行以下 PowerShell 命令。使用 `-WithVerification` 会额外生成独立 AppId 的 QA 安装包、运行模拟界面和自动测试。构建过程不会安装正式版。

```powershell
python.exe -m venv .testenv
$python = (Resolve-Path -LiteralPath '.\.testenv\Scripts\python.exe').Path
& $python -m pip install -r .\requirements.lock
.\tools\make.ps1 -Python $python -WithVerification
```

如编译器不在默认目录，通过 `-Compiler` 指向 `ISCC.exe`。成品保存在 `dist`。编译时间和工具链会影响新构建文件的散列，交付校验文件仅对应原发布包。

如需构建自带 MCP 的独立插件，换一个全新的源码目录并使用相同的 Python 环境，执行 `.\tools\build_plugin.ps1 -Python $python`。输出中 `Slicer-Studio-Codex-*.zip` 带插件源索引，供本机直接安装。`Slicer-Studio-Plugin-*.zip` 只含单个插件目录内容，供单独检查。

## 接口与运行约束

- 2.1.1 为拓竹 H2C 左外挂单料 PA 增加逐盘核对。高温关门与左喷软化提示分别核实，装料和门状态均限 120 秒内，软化风险须经本盘明确授权。详见[给 AI 的操作指南](docs/给AI的操作指南.md)。
- 原预览意外退出时，确认没有提交记录、没有手动派单后才可用原请求恢复预览。恢复使旧核对编号失效，不触发提交。

- 注册入口为 `engine\2.1.1\SlicerBridge.exe --serve`。`SlicerMCP.exe --status` 可以把本机诊断写入标准输出。`--snapshot`、`--preview` 供工作台读取本地历史和盘面。控制台没有接收任意打印操作的命令行入口。
- `slicer_status`、`list_jobs`、`list_print_requests` 省略 `brand` 时查看所有已装组件。`plan_pickup` 是跨品牌只读排期工具，按台账和目标取件时间倒排，每一盘分别指定品牌。其他工具必须指定 `anycubic` 或 `bambu`。品牌、原请求号和原盘号一起追溯。
- 后台预览、真实提交、取消都在登录用户的隔离桌面上操作官方程序。需使用当前版本支持的界面语言，保持客户端登录和电脑唤醒。没有后台环境时流程停止。`open_in_slicer` 专用于用户明确要求的前台查看，和发送路径分离。
- 提交前核对最新预览、设备空闲、清盘、实际装料、料路和本盘授权。只有原请求与活动任务匹配才尝试取消。发送回执不等于打印成功。未知结果请查原单。
- 安装到当前用户的应用程序目录。程序文件、切片记录、临时后台预览与 Codex 配置分别管理。更改配置前保留备份，自定义同名配置不会被改写。卸载时尝试仅恢复本工具管理的条目。

## 验证

`tools/verify_install.py` 限定 QA AppId 和新建临时目录，运行独立的安装与卸载检查。可按需传入 `a b both add manual conflict`。`both` 需要本机 Codex CLI，`migrate` 只适用于有原版标准安装的电脑。`tools/verify_mcp.py` 仅调用白名单中的本地工具。`tools/check_isolation.py` 在合成窗口测试时观察前台窗口句柄和剪贴板序号，不读取内容。所有模拟均不作为实机验收。

安装本版双品牌组件、两款官方切片器并准备好 Codex CLI 后，执行以下命令可在独立配置内重切示例笔筒并倒排。脚本逐个调用官方切片器，核对时长、重量、盘面和延误场景。参考数字来自文中注明的本机版本，对其他版本不作保证。

```powershell
& $python .\tools\codex_proof.py "$env:LOCALAPPDATA\Programs\SlicerMCPSuite\engine\2.1.1\SlicerBridge.exe"
```

## 分发边界

本仓库自有的程序代码和配套文档（包括 v2.1.1 首发内容）使用 [MIT 许可](LICENSE)。可修改、再分发和商用，请保留版权及许可声明。第三方组件按各自许可使用。

本源码包不包含官方切片器、个人配置、登录数据、用户任务、打印机标识或可直接发机的生产文件。文档中的示例不授予实际操作授权。随安装包附带相关第三方组件的许可文件。

参阅[第三方组件与品牌](THIRD_PARTY.md)和[数据与隐私](PRIVACY.md)。提交问题请用可公开的最小样例，并移除账号、设备标识、完整路径和客户订单。
