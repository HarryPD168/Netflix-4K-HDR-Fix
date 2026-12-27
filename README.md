# Netflix & 跨平台流媒体 Windows 10 4K HDR10 / Dolby Atmos 硬件直通与纯鼠标傻瓜式套件 (`v4.1`)

本套件是一套**完全自包含、零第三方 Python 依赖、零系统/浏览器磁盘文件修改**的独立工程项目，专为 **Windows 10 / 11 + Microsoft Edge / Netflix PWA + 支持 PlayReady SL3000 硬件 DRM 的独立/核心显卡（AMD / NVIDIA / Intel）** 打造：

1. **彻底根治 Windows 10 Netflix 4K 报错**：闭合 `mfsvr.dll` 硬件保护双向 DComp 竞态（彻底消除 `D7361-1253-887A0001`、`D7361-1254-8007139F`、`D7353-5101`、`D7355-1204`、`E100`），满血解锁 **`3840×2160` 4K UHD HEVC Main10 + 真 10-bit HDR10 + `768 kbps` Dolby Atmos 全景声 / `640 kbps` 5.1 环绕声**。
2. **⚡ 零快捷键「防闪黑鼠标一键切 HDR + 看完自动回原生 SDR」（默认模式）**：**当屏幕处于 SDR 时打开支持 HDR 的影片，绝不擅自黑屏切屏**，而是在播放页右上角直接浮现醒目的 **`⚡ 一键开启 HDR（看完自动回 SDR）`** 鼠标按钮（同时彻底清除历史残留锁 SDR 陷阱、免记任何 `Alt+H` / `Alt+Q` / `F5` 快捷键）；一旦点击开启，**连续追剧切下一集保持 HDR 不闪屏，看完退出播放页、切换至纯 SDR 片源或关闭播放器后全自动还原纯净原生 SDR 桌面**！（胶囊与托盘亦提供可选的 **`🤖 自动 HDR`** 开关供需要全自动开 HDR 的用户随时切换。）
3. **跨平台流媒体与本地原盘全覆盖**：内置跨平台助手脚本与本地容器嗅探器，支持 **YouTube、Bilibili、腾讯视频（网页 + PC 客户端 `10-bit SDR` 防发灰保护）、夸克网盘（网页 + 客户端）** 以及 **Windows 媒体播放器 / PotPlayer / MPV / VLC / MPC** 本地 4K HDR10 / 杜比视界原盘联动。
4. **原生右下角系统托盘（System Tray）、纯鼠标网页胶囊与免装 Python 便携分发**：网页右上角鼠标移入即自动唤醒胶囊，纯鼠标一键点按 **`⚡ 一键开启 HDR / 切 SDR`**、**`📊 详情`**、**`👆 自动 HDR: 关/开`**；外部切换显示器 HDR 时网页**自动无缝续播刷新（免按 `F5`）**；守护进程静默过滤 `--extension-process` 浏览器扩展进程，并提供官方数字签名嵌入式 Python 一键便携打包器。

---

## 1. 项目目录结构

| 路径 | 版本 / 类型 | 核心职责说明 |
| :--- | :--- | :--- |
| **`Netflix_4K_控制中心.cmd`** | `v4.1` 主入口 | **日常交互主入口**（优先调用内置便携 `runtime\python.exe`，自动回退系统 Python；支持任意目录命令行调用）。 |
| **`netflix_4k_ctl.py`** | `v4.1` 核心控制 | `<1s` 8 层全栈深度体检 (`--doctor`)、状态巡检 (`--status`)、全自动傻瓜 HDR 模式开关、观影/虚拟屏模式切换、`PT0S` 任务编排、双油猴脚本一键安装 (`--install-userscripts`)。 |
| **`netflix_win10_dcomp_companion.py`** | `v4.1` 后台守护 | `25ms` 纯网页渲染器 (`RENDERER_WEB`) 2-Hook DComp 内存补丁 + PE64 动态特征码引擎 + 右下角系统托盘 + **全自动 HDR 观影租约与本地原盘自动开/回 SDR** + `:18924` (`/status` · `/hdr` · `/hdr/lease` · `/prefs`) 安全接口。 |
| **`Netflix_Win10_4K_HDR_Fix.user.js`** | `v3.1.1` 核心脚本 | **Netflix 专属底层脚本**：Win10 4K/HDR10/Atmos 能力协商、**切屏 HDCP 2.2 硬件重握手双次就绪屏障 + 瞬态 `E100` 单次自愈 + 免 `F5` 自动刷新 + 纯鼠标右上角胶囊**、三锚点 DComp 闸门与退出自动回 SDR。 |
| **`Streaming_HDR_Assistant.user.js`** | `v1.1.0` 跨平台脚本 | **跨平台全自动 HDR 助手**：适配 **YouTube / Bilibili / 腾讯视频网页 / 夸克网盘网页**，自动识别真 HDR10/杜比/SDR 母带、全自动开 HDR 带秒数续播（智能排除 Shorts）、纯鼠标胶囊开关与 SDR 防发灰保护。 |
| **`toggle_virtual_displays.py`** | `v4.1` 拓扑管理 | 原生 Win32 `SetupAPI` + `CfgMgr32` 虚拟显示适配器（`ROOT\*` / `SWD\*` / `UMB\*`）识别与开关，内置 3 层 `PCI\*` 物理显卡硬锁保护。 |
| **`start_netflix_4k_companion.cmd`** | `v4.1` 快捷启动 | 执行机器码与动态特征码自检 (`--self-test`) 后重启守护进程与系统托盘。 |
| **`tools/build_portable_release.py`** | `v4.1` 便携打包 | 拉取 Python 官方数字签名 `python-embed-amd64` 构建免装 Python、零防毒误报的绿色便携发布包 (`.zip` + `.sha256`)。 |
| **`tests/run_regression_suite.py`** | `v4.1` 验证门禁 | `<6s` 零闪屏 **13 大自动化质量、全自动 HDR 状态机、DisplayPort HDCP 2.2 重握手屏障、慢速 CDN 混沌测试、并发模糊测试、句柄零泄漏与性能基准门禁**。 |
| **`tests/js_harness_runner.js`** | `v4.1` 沙箱测试 | 零依赖 Node.js `vm` 虚拟时钟、MSE/EME 与轻量 DOM 沙箱，验证双油猴脚本全自动防死循环、纯鼠标胶囊交互与热路径性能基准。 |
| **`tests/verify_live_deployment.py`** | `v4.1` 实机取证 | 只读零模拟实机部署与 Edge 渲染器私有内存 (`PROCESS_VM_READ`) 取证审计器（核验守护 PID、托盘 `HWND`、`:18924` SHA-256、内存生效脚本版本与实时 `LIVE:3840x2160` 状态）。 |

> *注：运行期自动生成的 `companion_daemon.log`（`512 KB` 自动轮转）、`rva_cache.json`、`virtual_display_state.json`、`companion_prefs.json` 均已纳入 `.gitignore` 隔离，且全项目启用 `-B` 零 `__pycache__` 保护。*

---

## 2. 日常使用、系统托盘与快捷键速查

### 2.1 右下角系统托盘（System Tray）与全局热键
后台守护启动后，Windows 右下角通知区域会常驻动态状态图标（悬停可查看当前显示器 HDR/租约与渲染补丁状态）：
- **图标颜色含义**：
  - **青蓝 `4K`**：原生 SDR 桌面就绪（日常浏览、办公与观看 10-bit SDR 视频色准最佳）。
  - **琥珀金 `HD`（带绿点）**：观影 HDR10 租约生效中（退出播放页或关闭本地播放器后将**自动切回原生 SDR**）。
  - **紫蓝 `HD`**：手动常驻 HDR10 模式（不自动还原）。
  - **红点告警**：检测到虚拟显卡未停用或 Edge GPU 进程降级，左键点开菜单即可一键修复。
- **快捷交互**：
  - **左键 / 右键单击托盘图标**：打开完整中文快捷控制菜单（开关观影 HDR、开关「退出自动回 SDR」、切换观影/虚拟屏模式、一键安装双油猴脚本、满血重启 Edge、弹窗查看 `--doctor` 体检报告）。
  - **双击托盘图标** 或 按全局热键 **`Ctrl + Alt + H`**（可在托盘菜单随时开关）：一键开启/关闭「带退出自动回 SDR 租约的观影 HDR10」（若当前正打开本地播放器看 HDR 原盘，租约自动绑定该播放器进程，关播放器即回 SDR）。

### 2.2 网页端（零快捷键 · 纯鼠标悬浮胶囊交互）

默认采用 **「防意外闪黑 · 纯鼠标一键切 HDR + 看完自动回 SDR」** 模式：在 SDR 桌面打开支持 HDR 的影片时**不会擅自黑屏切换**，而是自动浮现醒目的一键切换按钮；全程无需记任何快捷键，**鼠标移到播放画面右上角**即可随时唤醒状态胶囊：

| 网页鼠标胶囊按钮 / 可选快捷键 | 功能说明 |
| :--- | :--- |
| **`⚡ 一键开启 HDR (看完自动回 SDR)` / `⚡ 切 SDR`** | **核心默认交互**：当片源支持真 HDR10 / 杜比而当前桌面为 SDR 时高亮浮现，鼠标一键点按即零弹窗开启系统 HDR 并自动续播刷新（免按 `F5`）；**连续追剧切集保持不闪屏，看完退出后自动切回原生 SDR**。 |
| **`📊 详情` / `收起`** | **纯鼠标一键展开/收起底层流媒体诊断面板**（无需记忆 `Alt+Q`）。 |
| **`👆 自动 HDR: 关` / `🤖 自动 HDR: 开`** | 可选偏好开关（默认 **关**，防 SDR 桌面意外切屏；若开启则遇长视频 HDR 母带自动切 HDR，与托盘及控制中心 `[9]` 实时同步）。 |
| **`🔄 一键重启 Netflix 恢复 4K 硬件加速`** | 仅当 Edge GPU 进程崩溃降级时自动浮现：专为无地址栏 Netflix PWA 设计，一键恢复满血硬件加速并回到当前剧集。 |
| *(可选)* `Ctrl + Alt + H` / `Alt + Q` | 保留给键盘发烧友的可选热键（日常无需使用）。 |

### 2.3 控制中心 (`Netflix_4K_控制中心.cmd`) 菜单与命令行
双击 **`Netflix_4K_控制中心.cmd`** 打开中文交互式面板（选项 `[1] ~ [9]`），或直接在任意目录调用命令行：
```bat
Netflix_4K_控制中心.cmd --doctor
Netflix_4K_控制中心.cmd --status
Netflix_4K_控制中心.cmd --restart-companion
Netflix_4K_控制中心.cmd --install-userscripts
Netflix_4K_控制中心.cmd --restart-edge
Netflix_4K_控制中心.cmd --test
```

---

## 3. 全平台观影联动策略速查

| 平台 / 播放器场景 | 默认傻瓜式联动行为（零快捷键 · 防意外黑屏 · 一键开启 · 看完自动回 SDR） | 最佳画质 / 音质体验 |
| :--- | :--- | :--- |
| **Netflix（有 HDR / 杜比母带）** | SDR 桌面不擅自黑屏，浮现 **`⚡ 一键开启 HDR`** 鼠标按钮 → 点击即开 HDR 并自动刷新 → 追剧切集保持 → **退出 `/watch` 或关窗自动回 SDR**（亦可选开启自动开 HDR） | `3840×2160` 4K HDR10 (`hevc-hdr-main10-L51`) + `768 kbps` Dolby Atmos / `640 kbps` 5.1 |
| **Netflix（仅 4K SDR / 1080p SDR 母带）** | 原生 SDR 桌面直接满血播放；若携上一部观影 HDR 租约切入纯 SDR 影片，**自动退回原生 SDR 桌面防发灰** | `3840×2160` 10-bit SDR (`hevc-main10-L51`) |
| **YouTube / Bilibili（4K HDR10 / 真彩 HDR / 杜比）** | 探测到 `SMPTEST2084` / `HLG` / B站 `125/126` 母带时高亮浮现 **`⚡ 一键开启系统 HDR`**（保留播放秒数续播），**退回普通视频或关页自动回 SDR** | YouTube `4K60 HDR (VP9.2 / AV1 10-bit)` · B站 `4K 真彩 HDR / 杜比视界 & 全景声` |
| **腾讯视频 / 夸克网盘（`臻彩MAX` / 原盘弹窗）** | 夸克 HDR 原盘弹窗提供一键开 HDR、关弹窗自动回 SDR；遇腾讯 `臻彩MAX` 等 `BT.709 10-bit SDR` **自动退回原生 SDR 防发灰** | 原生 SDR 通透直出 10-bit SDR · HDR 原盘直通 |
| **本地播放器（Media Player / PotPlayer / MPV / VLC）** | 二进制嗅探 `.mkv` / `.mp4` 头：SDR 桌面遇真 HDR 原盘弹出托盘轻提示，点通知/托盘即开 HDR 并绑定播放器进程，**关播放器 2.5 秒自动还原原生 SDR** | 满血本地 4K HDR10 / 杜比视界硬解直通 |
| **UU远程 (`GameViewerService`) 日常远控** | 普通物理桌面远控采用 `IDXGIOutputDuplication` 采集，停用 `ROOT\DISPLAY` 虚拟显卡后仍 24/7 随时可连 | 与 Netflix 4K `SL3000` 零冲突共存 |

---

## 4. 底层核心架构摘要

1. **Windows 10 `mfsvr.dll` 双向 DComp 硬件保护竞态闭合（纯网页渲染器精确隔离）**：
   - Windows 10 `mfsvr.dll` 在 `SL3000` 硬件保护重建阶段存在双向死锁：目标矩形过晚到达触发 `0x887A0001`，DComp 表面过早请求触发 `0x8007139F`。
   - `Companion v4.1` 严格跳过 `MF_CDM`、`GPU`、`Browser` 以及所有 `--extension-process` 浏览器扩展进程（零无效系统调用、零扩展唤醒日志噪音），仅在 `RENDERER_WEB` 网页渲染进程的 `msedge.dll` `.text` 尾部对齐填充区写入 192 字节双跳板（写后立即恢复 `0x20 PAGE_EXECUTE_READ`）：**Hook #1 (`OnVideoNaturalSizeChange`)** 预置 `64×36` 哨兵矩形消除 `0x887A0001`；**Hook #2 (`InitializeDCOMP`)** 单次延迟 `200 ms` 消除 `0x8007139F` 并重装 `[+0x84]=0` 确保真实窗口尺寸零延迟同步。
2. **零版本锁定 PE64 动态特征码引擎**：
   - 通过 `mmap` 动态扫描当前渲染进程加载的 `msedge.dll` `.text` / `.pdata` / `.rdata`，自动推导全部 7 处锚点 RVA 与结构体偏移（冷扫 `~250 ms`，`rva_cache.json` 命中 `<0.3 ms`），Edge 静默更新后零重启自动适配。
3. **跨平台安全回环控制桥 (`127.0.0.1:18924`) 与防抖租约状态机 (`HdrLeaseManager`)**：
   - 实施 5 层防 CSRF + Chromium Private Network Access (`PNA`) 校验，严格校验多平台 HTTPS Origin 白名单与自定义请求头。
   - 租约状态机区分「播前预热宽限（`90s`）」、「连续追剧切集宽限（`18s`）」、「SDR 覆盖快退（`3.5s`）」与「本地播放器进程生命周期绑定（`2.5s`）」，并与手动 `Win+Alt+B` 互不抢占。
4. **DisplayPort `HDR10 ↔ SDR` 物理链路 HDCP 2.2 重认证双端屏障与瞬态 `E100` 自愈**：
   - 物理高刷显示器在 `HDR10 ↔ SDR` 模式翻转期间，DisplayPort 链路会断开并耗时约 `1.5 ~ 2.5s` 重新训练与完成 PlayReady `SL3000` **HDCP 2.2 Type 1** 握手（期间 `hdcp=2` 探测为空字符串，若提前刷新会触发 `D7111-1331` / `E100`）。守护端（纯 WinRT `ProtectionCapabilities`）与油猴脚本端（`MSMediaKeys.isTypeSupportedWithFeatures`）均实施 `120 ms` 步进、连续 2 次 `"probably"` 硬就绪屏障，并对切屏黑屏期误按 `F5` 引发的瞬态 `E100` 提供单次防死循环自愈重连。
5. **纯标准库 MKV / MP4 HDR 元数据嗅探与原生 Win32 GDI 托盘**：
   - 内置 `<1 ms` ISO-BMFF (`moov/stsd/colr/dvcC/mdcv`) 与 Matroska EBML (`0x55B0 Colour / 0x55BA TransferCharacteristics`) 头解析器（支持 `moov` 后置大体积原盘 `O(1)` 跳转）；内置 `CreateDIBSection` 动态图标渲染与 `TaskbarCreated` 资源管理器重启自愈。

---

## 5. 新电脑部署、构建免装 Python 便携包、目录搬迁与彻底卸载

### 5.1 常规部署（已装 Python 3.10+ 的电脑，4 步完成）
1. **系统组件**：确认已从 Microsoft Store 安装「HEVC 视频扩展」（以及可选的「Dolby Access」开启 *Dolby Atmos for Headphones*）。
2. **Edge 设置**：确认 `edge://settings/system` 开启「使用图形加速」，`edge://flags/#edge-playready-drm-win10` 设为 `Enabled`，并安装 **Tampermonkey** 扩展。
3. **启动守护与观影模式**：双击 **`Netflix_4K_控制中心.cmd`**，依次输入 **`4`**（注册 `PT0S` 永不限时守护与托盘）、**`1`**（停用冲突虚拟显卡）。
4. **一键安装双油猴脚本**：在控制中心输入 **`7`**（或右键托盘点「🌐 一键安装 / 更新浏览器双油猴脚本」），在弹出的两个 Tampermonkey 标签页点击安装即可（如早先装过旧版脚本，请在 Tampermonkey 面板关闭或删除旧条目）。

### 5.2 构建免装 Python 绿色便携分发包（供无 Python 环境电脑解压即用）
在开发机执行以下命令，打包器会自动下载 Python 官方数字签名 `python-3.12.10-embed-amd64.zip`（零 PyInstaller/Nuitka 杀软误报）并生成独立 `.zip` 发布包：
```bat
python -B tools\build_portable_release.py
```
生成的便携包位于 `dist\Netflix-4K-HDR-Fix-v4.1-Portable-Win10-x64.zip`（含 `.sha256` 校验文件与 `一键安装部署_Install.cmd`），在任何 Windows 10/11 x64 电脑解压即可直接运行，无需安装 Python。

### 5.3 任意盘符自由搬迁
所有脚本均采用 `%~dp0` / `SCRIPT_DIR` 动态相对路径：将文件夹**整体移动**到任意新路径（如 `D:\Apps\Netflix-4K-HDR-Fix\`）后，双击一次新目录下的 **`Netflix_4K_控制中心.cmd`** 按 **`4`** 回车，即可自动将计划任务与登录自启重绑至新位置。

### 5.4 彻底卸载与 100% 原生状态还原
本套件从未修改任何系统 DLL 或浏览器磁盘文件：
1. （可选）双击 `Netflix_4K_控制中心.cmd` 输入 **`2`** 恢复虚拟显示适配器。
2. 在 `cmd.exe` 执行以下命令还原渲染器内存并移除自启任务：
   ```bat
   python -B "%USERPROFILE%\Desktop\Netflix-4K-HDR-Fix\netflix_win10_dcomp_companion.py" --unpatch
   schtasks /End /TN "NetflixWin10DcompCompanion"
   schtasks /Delete /F /TN "NetflixWin10DcompCompanion"
   reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "NetflixWin10DcompCompanion" /f
   ```
3. 在 Tampermonkey 删除两个脚本并删除本项目文件夹即可，零任何系统或注册表残留。

---

## 6. 13 大自动化质量、混沌测试、句柄泄漏与实机内存取证门禁 (`--test`)

套件内置**完全离线、零显示器黑屏闪烁、`< 6 秒` 完成**的 13 层端到端自动化门禁与微基准测试套件，以及零模拟实机 Edge 渲染进程内存取证校验器：

```bat
Netflix_4K_控制中心.cmd --test
:: 或直接调用离线回归门禁与 Node 沙箱测试器：
python -B tests\run_regression_suite.py
node tests\js_harness_runner.js --gate=all
:: 实机后台守护、托盘 HWND、:18924 脚本 SHA-256 与活跃 Edge 渲染进程 RAM 取证核验：
python -B tests\verify_live_deployment.py
python -B tests\verify_live_deployment.py --require-updated-ram
python -B tests\verify_live_deployment.py --probe-json
```

| 门禁编号 | 验证维度与性能 / 安全红线指标 |
| :--- | :--- |
| **Gate 1** | **全工作区与 `git log -p` 历史隐私脱敏门禁**：扫描所有追踪文件与完整 Git 提交历史，断言 `0` 个人路径、邮箱或特定硬件型号残留。 |
| **Gate 2** | **编码、无 BOM、零 `__pycache__` 与批处理纯 ASCII 头门禁**：断言全部文本为无 BOM UTF-8、`0` 字节码残留、`.cmd` 在 `chcp 65001` 前为纯 7-bit ASCII。 |
| **Gate 3** | **PE64 动态特征码、偏移位移 (`+8 disp32`) x64 跳板硬件实跑、`--extension-process` 隔离与缓存基准**：断言 `L1 < 0.5 ms`、`L2 < 5 ms`。 |
| **Gate 4** | **24 线程并发回环 HTTP 模糊测试、`POST /prefs` 持久化与 5 层防 CSRF / PNA 安全压测**：覆盖全白名单 Origin、`auto_enable_hdr` 偏好持久化、恶意 Origin/DNS 重绑定拦截、越界 JSON/路径穿越拦截，断言 `0` 异常、`0` 死锁、连接信号量精确归位 `16`。 |
| **Gate 5** | **`HdrLeaseManager` 与本地播放器全自动 Autopilot 9 场景穷举矩阵**：验证 `90s` 播前预热、`22s` 观影心跳、`18s` 追剧切集零掉 SDR、`3.5s` `sdr_override` 快退、托盘转网页接管、**本地 HDR 原盘单次自动开 HDR + 关播放器 `2.5s` 自动回 SDR** 及手动 `Win+Alt+B` 互不干扰。 |
| **Gate 6** | **二进制媒体容器 HDR 嗅探语料库与延迟基准**：覆盖前置 `moov`、64 位 `largesize == 1` 后置 `moov` `O(1)` 跳转、`dvhe`/`dvcC` 杜比视界、`vp09`/`vpcC`、MKV EBML PQ/HLG/SDR/杜比及畸形截断输入，断言单文件 `< 2 ms`。 |
| **Gate 7** | **Win32 GDI / USER 句柄零泄漏与轮询微基准**：`GetGuiResources` 验证 100 轮动态托盘 `HICON` 创建销毁句柄净增严格为 `0`；`10,000` 次进程分类 `< 60 ms`，空闲本地播放器轮询 `< 1 ms`。 |
| **Gate 8** | **虚拟显卡 3 层 `PCI\*` 物理显卡硬锁与 `pnputil` 负向拦截门禁**：验证多厂商物理总线硬锁与未知驱动默认闭锁保护。 |
| **Gate 9** | **`Netflix_Win10_4K_HDR_Fix.user.js` (`v3.1.1`) Node `vm` 全自动与热路径基准**：验证启动自动清除历史 `nf4k_range_pref=force_sdr` 陷阱、`/watch` 真 HDR 全自动开 HDR 单次防死循环、外部切 HDR 免 `F5` 自动刷新、纯鼠标点击 `📊 详情` / `🤖 自动 HDR` 胶囊与 `2,000` 次 `JSON.parse < 30 ms`。 |
| **Gate 10** | **`Streaming_HDR_Assistant.user.js` (`v1.1.0`) Node `vm` 全自动与零克隆基准**：验证 YouTube `/watch` HDR10 全自动开 HDR 带 `?t=95s` 续播防死循环、`/shorts/` 短视频智能排除、纯鼠标胶囊交互、B站 `125/126` + 全景声 + SPA 脏状态失效、腾讯 `臻彩MAX` `sdr_override` 去重、夸克弹窗关闭释放，断言 `2,000` 次分片 `fetch` `0` 响应克隆且 `< 25 ms`。 |
| **Gate 11** | **官方签名嵌入式 Python 便携打包端到端门禁** (`tools/build_portable_release.py --self-test`)：验证 PE64 `Authenticode` 签名目录、`._pth` 隔离、隐私闭锁拦截与确定性 `.zip` 归档。 |
| **Gate 12** | **慢速 CDN (`>3.5s` ~ `12s`) 4K UHD 书签续播混沌门禁 (`D7353-5101` 防护)**：验证 `topRoot` 在 `3.6s`、`6.5s` (`GATE:MOOF`)、`7.2s` (Akira 接管) 及 `12s` 长缓冲全周期保持 `videoElementInDom === true`，并在 `MediaSource` 关闭/异常后的 `5s` 巡检中无残留回收。 |
| **Gate 13** | **DisplayPort `HDR↔SDR` HDCP 2.2 重认证屏障与切屏瞬态 `E100` 单次自愈门禁 (`D7111-1331` 防护)**：模拟切屏后 `1,800 ms` `hdcp=2` 重握手空窗，断言一键切屏与外部 `matchMedia` 刷新均严格等待连续 2 次 `hdcp=2 === "probably"`（`T >= 1,920 ms`，空窗期与单次探测 `0` 抢跑刷新），且黑屏期误触刷新触发 `E100` 时单次自愈恢复、绝不死循环，同时只读核验 WinRT `probe_playready_hdcp22_ready`。 |
