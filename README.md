# Netflix 4K HDR Fix (Windows 10 & Windows 11)

修复 Windows 10 / 11 下 Edge 播放 Netflix 4K HDR10 / 杜比全景声报错，支持多平台网页一键开 HDR、看完自动切回 SDR（免装 Python，解压即用）。

[![CI](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/actions/workflows/ci.yml/badge.svg)](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/HarryPD168/Netflix-4K-HDR-Fix?display_name=tag&logo=github)](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Windows 10 / 11 x64](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64-0078D6?logo=windows)](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/releases/latest)
[![LINUX DO](https://img.shields.io/badge/Community-LINUX%20DO-f09433)](https://linux.do)

在 **Windows 10 / Windows 11** 上用 Microsoft Edge（或新版 Netflix 桌面应用）看 4K，经常会遇到两类糟心问题：一是 Windows 10 容易报 `D7361-1253`、`D7361-1254`、`D7353-5101`，或者在 Win10 / Win11 切换 HDR 与虚拟显示器时撞上 `E100` 报错、画质被悄悄锁回 1080p；二是每次看 HDR 影片都得手动去系统设置开关 HDR，看完忘了关，整个桌面和普通网页就会泛白发灰。

这个小工具在不修改任何系统 DLL 和浏览器磁盘文件的前提下，同时支持 **Windows 10 与 Windows 11（21H2 ~ 24H2）**：后台服务负责消除硬件 DRM 报错与虚拟显卡冲突，网页右上角提供「一键开启 HDR，看完自动切回 SDR」按钮，并顺带覆盖 YouTube、B站、腾讯视频、夸克网盘和本地播放器。

<details>
<summary><strong>English Quick Start (Click to expand)</strong></summary>

<br>

Watching Netflix 4K on **Windows 10 or Windows 11** in Microsoft Edge (or the Netflix PWA) often hits `D7361`, `D7353`, or `E100` hardware DRM / DisplayPort HDCP handshaking errors, or forces you to toggle Windows HDR on and off manually. This lightweight, zero-disk-modification tool unlocks Edge PlayReady SL3000 4K HDR10 + Dolby Atmos playback on Win10/11 and adds a mouse-only **"Enable HDR & auto-restore SDR when done"** button across Netflix, YouTube, Bilibili, Tencent Video, Quark Drive, and local media players.

1. **Prerequisites**: Install **HEVC Video Extensions** from Microsoft Store, enable hardware acceleration in Edge (on Win10 also set `edge://flags/#edge-playready-drm-win10` to `Enabled`; on Win11 it is enabled by default), and install **Tampermonkey**.
2. **Download & Run (No Python required)**: Grab **`Netflix-4K-HDR-Fix-v4.1-Portable-Win10-x64.zip`** from [**GitHub Releases**](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/releases/latest) (works on both Windows 10 & Windows 11 x64; bundles official Microsoft-signed embeddable Python), extract it anywhere, and double-click **`一键安装部署_Install.cmd`**.
3. **Install Userscripts**: Click **Install** on the two Tampermonkey tabs that open in Edge. Open Netflix and enjoy `3840×2160` HDR10 + Dolby Atmos.

</details>

---

## 系统与浏览器支持范围

| 浏览器 / 环境 | Netflix 4K HDR10 & 全景声 | YouTube / B站 / 腾讯 / 夸克（一键切 HDR & 看完自动回 SDR） | 说明 |
| :--- | :--- | :--- | :--- |
| **Microsoft Edge / Netflix 桌面应用**（Win10 & Win11） | **完整支持** | **完整支持** | 唯一内置微软官方 `PlayReady SL3000` 完整硬件 DRM 接口的 Chromium 浏览器，看 Netflix 4K 必选。 |
| **Chrome / Brave / Vivaldi 等**（Win10 & Win11） | 不支持（最高 1080p） | **支持**（网页一键切 HDR & 自动回 SDR） | Chrome 官方未内置微软闭源 PlayReady 模块（仅有软件级 Widevine L3），Netflix 服务器端硬性限制 1080p。 |
| **Mozilla Firefox**（Win10 & Win11） | 暂未适配（建议使用 Edge） | **支持**（网页一键切 HDR & 自动回 SDR） | 跨平台 HDR 切换与退出自动回 SDR 可直接在 Firefox 使用；Netflix 4K 硬件链路目前针对 Edge 深度适配。 |
| **B站 / 腾讯视频 / 夸克网盘 桌面客户端** | — | **支持**（双击托盘绑定 HDR，关窗口自动回 SDR） | 独立 `.exe` 客户端不支持装油猴插件；看 HDR 原盘时双击右下角托盘图标开启观影 HDR，关闭客户端窗口（或收进托盘）自动还原 SDR，并支持 `臻彩MAX` 等纯 SDR 防发灰。若想要画面内悬浮按钮，推荐用浏览器网页版。 |
| **本地播放器**（PotPlayer / 媒体播放器 / MPV / VLC） | — | **支持**（识别本地 MKV/MP4 HDR 原盘，关播放器自动回 SDR） | 无需装任何播放器插件，后台自动按文件头识别 HDR10 / 杜比视界原盘。 |

---

## 30 秒快速上手（免装 Python 绿色版 · Win10 / Win11 通用）

**安装前确认一次即可**：Microsoft Store 已安装「HEVC 视频扩展」（需要全景声可装 Dolby Access）；浏览器装好 **Tampermonkey（篡改猴）** 扩展——**注意：新版 Chrome / Edge 装好篡改猴后，务必在扩展管理页（`chrome://extensions` 或 `edge://extensions`）打开右上角「开发者模式」，并点进篡改猴「详情」开启「允许运行用户脚本」开关，否则脚本即使显示已安装也不会生效**（Windows 10 用户另请在 Edge 打开 `edge://flags/#edge-playready-drm-win10` 设为 `Enabled`；Windows 11 默认已开启，搜不到直接跳过）。

1. 前往 [**Releases 页面**](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/releases/latest) 下载 **`Netflix-4K-HDR-Fix-v4.1-Portable-Win10-x64.zip`**，解压到电脑任意固定位置。
2. 双击运行文件夹里的 **`一键安装部署_Install.cmd`**（会自动启动后台守护与右下角托盘图标，并按提示停用冲突的虚拟显示器）。
3. 安装向导会列出本机已安装的浏览器，**按序号选择你想安装的那个浏览器**（默认回车打开 **Edge**，也可单选 **Chrome / Firefox**），在打开的本地可视化安装页点击 **「⚡ 安装 / 更新此脚本」**；安装页自带实时自检，卡片显示绿色 **「🟢 已真正运行生效」** 就代表权限和脚本都已配置到位。

> **如果你电脑上已经装了 Python 3.10+**：也可以直接 `git clone` 本仓库，双击 `Netflix_4K_控制中心.cmd`，按菜单依次输入 `4`（启动后台与自启）、`1`（停用虚拟显示器，如无虚拟屏可跳过）、`7`（安装双脚本）即可。

---

## 平时怎么用（不用记任何快捷键）

装好之后它会自动在后台安静运行，看片时全程只用鼠标点一下：

- **日常保持舒服的 SDR 桌面，不擅自黑屏**：在 SDR 桌面打开支持 HDR 的电影或剧集时，屏幕不会突然黑一下自动切屏，而是在画面右上角浮现 **「⚡ 一键开启 HDR（看完自动回 SDR）」** 按钮。想看 HDR 时点一下，系统切好 HDR 后会自动刷新续播。
- **连续追剧不闪屏，看完自动切回 SDR**：自动连播下一集 HDR 剧集时会一直保持 HDR；等你退回选片页、关掉标签页或关掉 Netflix 窗口，几秒后屏幕就会自动切回干净的 SDR 桌面。（如果你更喜欢遇到 HDR 片源直接全自动切屏，点一下胶囊或托盘里的「自动 HDR」开关就能改。）
- **右上角悬浮胶囊 & 右下角系统托盘**：
  - 鼠标移到播放画面右上角，就能唤出小胶囊：随时切 HDR / SDR、点「详情」查看当前分辨率与音轨码率。
  - Windows 右下角托盘常驻小图标：青色 `4K` 代表当前是 SDR 桌面，金色 `HD` 代表正处于「看完自动回 SDR」的观影状态；左键或右键点开菜单就能切换模式或做一键体检。
- **其他流媒体与本地视频也能管**：
  - **YouTube / B站 / 夸克网盘网页版**：检测到真 HDR10 / 杜比视界视频时同样浮现一键开 HDR 按钮（YouTube 刷新会保留当前播放秒数，看完退出自动回 SDR）。
  - **普通 SDR 视频防发灰**：如果你刚看完 HDR 影片接着看纯 SDR 影片（包括腾讯视频 `臻彩MAX` 等 10-bit SDR 视频），会自动退回 SDR，避免画面发灰泛白。
  - **本地播放器与桌面客户端（PotPlayer / MPV / VLC / 夸克网盘 PC 端 / B站 PC 端 / 腾讯视频 PC 端）**：打开本地 4K HDR `.mkv` / `.mp4` 原盘或带 HDR / 杜比视界标题的桌面窗口时托盘会给出提示；平时在夸克 / B站 / 腾讯桌面端看 HDR 影片只需**双击一下右下角托盘图标**即可绑定该客户端窗口，看完关掉窗口（哪怕客户端最小化隐藏到系统托盘），2.5 秒后也会自动切回干净的 SDR 桌面。

---

## 常见问题（FAQ）

**Q：脚本明明安装成功了，为什么打开视频网页却完全没效果（右上角没有按钮）？**  
A：这是新版 Chrome / Edge 最常见的问题——浏览器默认关闭了扩展运行用户脚本的权限。请在浏览器地址栏打开 `chrome://extensions`（Edge 打开 `edge://extensions`），先开启右上角的 **「开发者模式」**，再点进 **篡改猴（Tampermonkey）「详情」**，往下滑找到并打开 **「允许运行用户脚本」** 开关（同时确认篡改猴面板「已安装脚本」里的开关是开启状态）。开好后访问 `http://127.0.0.1:18924/install` 即可看到绿色的 **「🟢 已真正运行生效」** 实测标识，再刷新一次视频网页就有了。

**Q：电脑装了 UU 远程、Parsec 或安卓模拟器的虚拟显示器，会影响 Netflix 4K 吗？**  
A：会。只要系统里挂着虚拟显示驱动，Windows 的 PlayReady 硬件 DRM 就会拒绝输出 4K。在 `Netflix_4K_控制中心.cmd` 里选 **`1`**（或在托盘菜单点「切换观影模式」）即可一键停用虚拟显卡，需要时选 **`2`** 随时恢复。普通物理屏幕的 UU 远程桌面控制不受停用虚拟显卡影响，平时依然可以正常远控。

**Q：为什么点「切 HDR / 切 SDR」后，网页会等 1~2 秒才自动刷新？**  
A：显示器在 HDR 和 SDR 之间切换时，DisplayPort / HDMI 物理链路会短暂重连并重新进行 HDCP 2.2 握手（大约 1.5~2.5 秒）。如果在握手完成前抢先刷新，Netflix 就会报 `E100` 错误。脚本会自动等硬件握手稳妥后再刷新续播，不用手动按 `F5`。

**Q：杀毒软件会误报吗？会改我的系统或 Edge 文件吗？**  
A：不会。绿色版内置的是 Python 官方发布的带有 Microsoft 数字签名的嵌入式运行时（不是 PyInstaller 打包的可执行文件），并且工具只对当前网页渲染进程做内存级时序修复，磁盘上的系统文件和 Edge 文件一个字节都不会动。

**Q：想把文件夹挪到别的盘，或者彻底卸载怎么做？**  
A：
- **换位置**：把整个文件夹移到新路径后，双击一次新目录里的 `Netflix_4K_控制中心.cmd` 输入 `4` 回车，自启路径就会自动更新。
- **彻底卸载**：双击 `Netflix_4K_控制中心.cmd`（如果之前停用过虚拟屏可先输入 `2` 恢复），然后在 `cmd` 运行下面四行命令，最后去 Tampermonkey 删掉两个脚本、删除文件夹即可，不留任何注册表或系统垃圾：
  ```bat
  python -B netflix_win10_dcomp_companion.py --unpatch
  schtasks /End /TN "NetflixWin10DcompCompanion"
  schtasks /Delete /F /TN "NetflixWin10DcompCompanion"
  reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "NetflixWin10DcompCompanion" /f
  ```

---

<details>
<summary><strong>进阶：工作原理、目录结构、命令行参数与自动化测试（点击展开）</strong></summary>

### 1. 为什么 Windows 10 Edge 看 Netflix 4K 老报错？

1. **`mfsvr.dll` 硬件保护双向时序竞态（`D7361-1253` / `D7361-1254` / `D7353-5101`）**：Windows 10 的媒体基础服务在创建 PlayReady `SL3000` 硬件保护表面时存在两处竞态——输出尺寸晚到会触发 `0x887A0001`，DirectComposition 表面句柄过早查询会触发 `0x8007139F`。`netflix_win10_dcomp_companion.py` 通过动态扫描当前版本 `msedge.dll` 特征码（Edge 自动更新后无需改偏移），仅在普通网页渲染进程（严格跳过浏览器主进程、GPU 进程、CDM 进程以及 `--extension-process` 扩展进程）植入两处微型跳板：提前预置 `64×36` 初始矩形并对首次句柄查询做 `200 ms` 缓冲，写完立即恢复 `PAGE_EXECUTE_READ (0x20)` 只读执行权限。
2. **切屏期间的 DisplayPort HDCP 2.2 握手空窗（`D7111-1331` / `E100`）**：显示器切换 HDR/SDR 时 HDCP 2.2 状态会短暂掉线。守护端（通过 WinRT `ProtectionCapabilities`）与前端脚本（通过 `MSMediaKeys.isTypeSupportedWithFeatures`）均会按 `120 ms` 间隔连续确认两次 `hdcp=2` 就绪后再放行页面刷新；如果在黑屏瞬间不小心手动按了 `F5` 撞上 `E100`，脚本也会在握手恢复后自动重试一次。
3. **本地防抖观影租约（`127.0.0.1:18924`）**：仅监听本机回环地址，带 Origin 白名单、自定义请求头与 Chromium PNA 校验；统一管理播前预热（`90s`）、剧集连播换集宽限（`18s`）、纯 SDR 视频快退（`3.5s`）与本地播放器进程退出监听（`2.5s`），与用户自己按 `Win+Alt+B` 互不抢权。

### 2. 项目文件说明

| 文件路径 | 说明 |
| :--- | :--- |
| `Netflix_4K_控制中心.cmd` | 交互菜单主入口（优先使用便携版 `runtime\python.exe`，否则回退系统 Python）。 |
| `一键安装部署_Install.cmd` | 便携包解压后的一键初始化与脚本安装向导（由打包脚本生成）。 |
| `netflix_4k_ctl.py` | 8 项环境体检（`--doctor`）、状态查询（`--status`）、计划任务注册与油猴脚本安装引导。 |
| `netflix_win10_dcomp_companion.py` | 后台守护进程：动态 PE64 扫描、网页渲染进程补丁、系统托盘、`127.0.0.1:18924` 接口与本地 MKV/MP4 HDR 头解析。 |
| `Netflix_Win10_4K_HDR_Fix.user.js` | Netflix 前端脚本（`v3.1.2`）：4K HDR10 / Atmos 轨道协商、HDCP 2.2 切屏等待屏障、瞬态 `E100` 自愈与右上角鼠标胶囊。 |
| `Streaming_HDR_Assistant.user.js` | 跨平台脚本（`v1.1.2`）：适配 Edge / Chrome / Firefox 下 YouTube、Bilibili、腾讯视频网页版与夸克网盘网页版的 HDR 识别与租约联动。 |
| `toggle_virtual_displays.py` | 虚拟显示适配器识别与开关，内置 `PCI\*` 物理显卡保护锁，绝不误碰真实显卡。 |
| `tools/build_portable_release.py` | 自动下载官方签名 `python-embed-amd64` 构建免装 Python 绿色版 `.zip` 与 `.sha256`。 |
| `tests/run_regression_suite.py` | 离线回归与性能测试套件（共 13 项检查，耗时约 3 秒，测试过程零切屏黑屏）。 |
| `tests/js_harness_runner.js` | 基于 Node.js `vm` 的双油猴脚本沙箱功能与性能测试。 |
| `tests/verify_live_deployment.py` | 实机只读运行状态与 Edge 渲染进程内存核验工具。 |

### 3. 常用命令行与本地打包 / 测试

```bat
:: 环境深度体检 / 查看当前运行状态
Netflix_4K_控制中心.cmd --doctor
Netflix_4K_控制中心.cmd --status

:: 重启后台守护 / 弹出油猴脚本安装更新页 / 清理并重启 Edge
Netflix_4K_控制中心.cmd --restart-companion
Netflix_4K_控制中心.cmd --install-userscripts
Netflix_4K_控制中心.cmd --restart-edge

:: 运行全部 13 项离线自动化测试（隐私脱敏、编码、PE64 跳板、HTTP 并发安全、HDR 租约、容器解析、GDI 句柄泄漏、Node 沙箱、HDCP 2.2 切屏屏障等）
Netflix_4K_控制中心.cmd --test
python -B tests\run_regression_suite.py
node tests\js_harness_runner.js --gate=all

:: 自行构建免装 Python 绿色发布包（输出至 dist\ 目录）
python -B tools\build_portable_release.py
```

</details>

---

社区交流与反馈：[LINUX DO](https://linux.do) · [GitHub Issues](https://github.com/HarryPD168/Netflix-4K-HDR-Fix/issues)
