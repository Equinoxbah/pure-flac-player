# FLAC播放器 · 无损音乐播放器

一个专为 FLAC（以及其它无损/常见格式）打造的桌面播放器：原生 Windows 窗口质感、自定义深色界面、
高解析音频直出、专辑无缝播放、随封面变色的强调色、频段实时可视化、歌词与桌面歌词。

## 功能

**音频**
- FLAC 24bit / 96kHz 等高解析音频**按源采样率直出**（声卡支持就直接 96kHz，不做多余重采样）
- 同一专辑内曲目**无缝接续**（gapless），采样率变化时自动重建输出流
- 解码在线程里跑，有界缓冲队列，UI 永不卡顿
- 支持 FLAC / WAV / AIFF / APE / WavPack / MP3 / M4A / AAC / OGG / Opus
- 音量平滑渐变（避免爆音）、拖动进度条时不卡顿

**界面**
- 无边框窗口：可拖动、四边/四角缩放、双击最大化、圆角 + 外阴影
- 左下角实时**频谱可视化**，进度条背景是整曲**波形图**（首次解码后缓存）
- **强调色随专辑封面自动提取**（播放按钮、进度条、频谱、选中行、导航高亮同步变色）
- 三栏布局：正在播放（封面/标题/频谱/控制）、曲库列表（虚拟化、悬停/播放动画）、顶部搜索
- **迷你模式**（F11）：只留标题、控制和波形，像个小挂件

**实用**
- 拖拽文件/文件夹即可导入，自动递归扫描、读取标签与内嵌封面
- 曲库持久化（重启后保留曲目、音量、上次曲目与播放位置、窗口位置）
- 搜索（标题/艺术家/专辑/流派/年份）、右键菜单（下一首播放 / 复制路径 / 在资源管理器显示 / 移除）
- 全局**媒体键**支持（键盘上的 ⏯ ⏭ ⏮）
- 系统托盘（关闭窗口最小化到托盘，托盘菜单可控制播放）
- 损坏文件检测（如下载失败留下的 HTML 页）：标记"无法播放"，不会崩溃

**歌词**
- 四种来源，自动按优先级找：**内嵌标签 → 同名 `.lrc` → 在线搜索 → 手动粘贴**
- 在线搜索有**两个来源互为备份**，按顺序尝试：
  1. **网易云音乐**（国内快，通常直接给逐行时间轴）
  2. [LRCLIB](https://lrclib.net)（免费、无需 Key，覆盖国际曲目）

  采用**严格匹配**：歌名相似度、歌手匹配、时长一致性 是硬性条件，任一关不过就丢弃该候选；
  Live / 翻唱 / 伴奏等版本标记不拒绝，只是在多条合格候选里降低优先级（有些新歌目前只有 Live 版）。
  两个来源都没有合格结果时，明确显示「未收录该歌曲的歌词」，
  绝不拿同名不同歌手、时长对不上的别的歌的歌词硬凑。
  拿不到带时间轴的版本时退回纯文本并自动均分时间。在线歌词统一转成**简体**显示，
  并会去掉开头的「作词 : xxx」这类制作人员行。
- 当前歌词来自哪个源，歌词页左上角会标出来（如「在线 · 网易云音乐」）
- 没有标签的下载歌曲，会**从文件名推断** `歌名 - 歌手`，保证搜索和标题显示正确
- **右侧「歌词」页**：当前行**始终居于垂直正中**，开头几句上方留白、结尾几句下方留白；
  逐句平滑上推，其余行按距离渐隐，点任意一行直接跳到那句
- **桌面歌词窗**（F10）：置顶浮在桌面，拖动移动、滚轮缩放字号、双击放大；底部有进度线
- 歌词校准：滚轮或 `Ctrl+[` / `Ctrl+]` 微调偏移，某首歌整体快/慢都能对齐
- 一键**保存为同名 `.lrc`**，下次就直接本地读取，不用再走网络


## 安装

### 用安装包（推荐，普通用户）

下载 `PureFLAC-Setup-x.y.z.exe` 双击运行即可，向导会引导你完成：

1. **选择安装位置** —— 默认 `%LOCALAPPDATA%\flac-player`（即 `C:\Users\<你>\AppData\Local\flac-player`），可自行改到任意目录
2. **创建桌面快捷方式** —— 默认勾选，可取消
3. **关联 FLAC 等音频文件** —— 默认勾选，可取消（之后右键 FLAC 就能看到「用 FLAC播放器 打开」）
4. **个人数据** —— 选择卸载时是保留还是删除曲库与播放记录，默认保留

安装完成后：

- 「设置 → 应用 → 已安装的应用」里会出现带图标的 **FLAC播放器** 条目
- 开始菜单里有程序入口和 **卸载 FLAC播放器**
- 安装目录里带有 `unins000.exe`，双击也能卸载

> 安装包写入的是当前用户（HKCU），不需要管理员权限、不弹 UAC。

### 从源码运行（开发者）

首次运行需要安装依赖：

```bash
pip install -r requirements.txt
```

运行播放器：

```bash
python run.pyw                                   # 双击也可运行
python run.pyw "Default track\某首歌.flac"       # 直接播放指定文件
```

### 自己打安装包

仓库不提交二进制产物，需要自己构建：

```bash
tools\build_installer.bat     # 先打 exe，再编译安装包
                              # → dist\installer\PureFLAC-Setup-1.0.2.exe
```

依赖：Python 3.10+（含 `PySide6`、`numpy`、`PyInstaller`、`Pillow`）+ [Inno Setup 6](https://jrsoftware.org/isdl.php)。

> 若 `python` 指向的解释器没装这些依赖，用环境变量指定：
> ```bat
> set FLACPY=D:\Python\Python314\python.exe
> tools\build_installer.bat
> ```

### 只打 exe（绿色版）

```bash
tools\build_exe.bat                        # → dist\FLAC Player\FLAC Player.exe
python tools\deploy.py "D:/FLAC播放器"       # 部署到指定目录 + 建快捷方式 + 注册关联
```

> 所有脚本路径都相对**项目根目录**解析，把项目整体搬到任意盘/目录都能直接运行。

> exe 文件名保持 ASCII（`FLAC Player.exe`）：PyInstaller 启动器在中文 exe 名下会
> 找不到 `_internal` 导致进程静默崩溃。目录名、快捷方式名、窗口标题都是中文。

### 默认曲库目录 `Default track`

程序同级的 `Default track/` 就是默认曲库目录：

- 把音乐文件（可以带子文件夹）丢进去，启动时会**自动收录**新出现的曲目
- 菜单「⋯ → 打开默认曲库目录」可直接打开它
- 菜单「⋯ → 文件关联」里可以
  - 注册「用 FLAC播放器 播放」（之后右键 FLAC → 打开方式里就能看到）
  - 设为 `.flac` 默认播放器（写 HKCU，无需管理员；双击即播并自动打开歌词页）
  - 打开系统「默认应用」设置
  - 取消关联

> Windows 的 `UserChoice`（用户在设置里选的默认应用）带防篡改哈希，程序无法改写。
> 若双击 FLAC 仍走系统音乐应用，请到「设置 → 默认应用」里手动把 `.flac` 指定给 FLAC播放器。

## 快捷键

| 按键 | 功能 |
| --- | --- |
| `空格` | 播放 / 暂停 |
| `Ctrl+←` / `Ctrl+→` | 上一首 / 下一首 |
| `Up` / `Down` | 音量 ±5% |
| `M` | 静音 |
| `S` | 随机播放开关 |
| `R` | 循环模式（关 → 列表 → 单曲） |
| `Ctrl+O` | 添加文件夹 |
| `Ctrl+Shift+O` | 打开文件 |
| `Ctrl+F` | 搜索框 |
| `Ctrl+1` / `Ctrl+2` | 曲库 / 队列 |
| `L` | 切到歌词页 / 切回曲库 |
| `F10` | 桌面歌词开关 |
| `Ctrl+[` / `Ctrl+]` | 歌词提前 / 延后 0.5 秒 |
| `F11` | 迷你模式 |
| `Esc` | 清空搜索 |

键盘媒体键：⏯ 播放暂停、⏭ 下一首、⏮ 上一首、⏹ 停止。

## 技术说明

| 模块 | 作用 |
| --- | --- |
| `flacplayer/audio.py` | 解码线程 + PortAudio 输出流 + 无缝接续 + 频谱计算 |
| `flacplayer/metadata.py` | 标签读取、内嵌封面提取与缓存、损坏文件识别 |
| `flacplayer/library.py` | 曲库持久化、后台扫描、波形峰值缓存 |
| `flacplayer/mainwindow.py` | 主窗口、无边框窗口/缩放/拖动、托盘、媒体键、快捷键 |
| `flacplayer/widgets.py` | 播放按钮、进度条（含波形）、音量条、封面、频谱 |
| `flacplayer/tracklist.py` | 虚拟化列表（只画可见行，上万首也不卡） |
| `flacplayer/lyrics.py` | LRC 解析、多来源查找（内嵌/.lrc/在线/手动）、在线搜索任务 |
| `flacplayer/lyricswidget.py` | 歌词页视图、桌面歌词窗 |
| `flacplayer/fileassoc.py` | Windows 文件关联（HKCU，无需管理员） |
| `flacplayer/theme.py` | 配色、字体、图标、封面主色提取 |

配套脚本：

| 文件 | 作用 |
| --- | --- |
| `tools/build_exe.bat` | PyInstaller 打包 → `dist\FLAC Player\` |
| `tools/build_installer.bat` | 打包 + 编译单文件安装包 → `dist\installer\` |
| `installer/pureflac.iss` | Inno Setup 安装脚本（安装位置、快捷方式、文件关联、卸载） |
| `tools/deploy.py` | 绿色版部署（复制到指定目录 + 快捷方式 + 注册关联） |

- 解码：`libsndfile`（经 `soundfile`），FLAC/无损格式原生支持
- 输出：PortAudio（`sounddevice`），默认跟随源采样率，失败时回退 48k + soxr 重采样
- 界面：PySide6（Qt 6），全部控件自绘

数据目录：`%APPDATA%\FlacPlayer\`（`library.json` 曲库与设置、`cache\` 波形缓存、`covers\` 封面缓存）

## 已知限制

- Windows 平台的窗口定制（无边框阴影、媒体键、托盘）依赖 Win32 API，其它系统可运行但外观/媒体键会降级
- 不支持 DSD（.dsf/.dff）
- `.flac` 默认程序的最终选择权在 Windows 设置的「用户选择」，程序只能用菜单引导
- exe 文件名必须是 ASCII，见上文说明

## 开发 / 测试

所有脚本的相对路径都以**项目根目录**为基准，项目整体移动到任意位置都能直接运行；
需要音频的脚本会从项目内的 `Default track/` 自动找曲目，也可以用参数指定。

```bash
python tools/make_demo_music.py      # 生成演示 FLAC（可选，输出到 示例专辑/）
python tools/make_screenshot.py      # 生成界面截图 → docs/
python tools/test_e2e.py             # 端到端回归（播放/切歌/循环/搜索/持久化…）
python tools/test_detail.py          # 细节交互（拖拽进度、滚轮、双击、快捷键）
python tools/test_restore.py         # 重启恢复与损坏文件容错
python tools/test_lyrics.py "某首歌.flac"   # 歌词（解析/本地/在线/高亮/桌面歌词/保存 .lrc）
python tools/test_lyric_center.py    # 歌词滚动是否始终居中
python tools/shot_lyrics.py "某首歌.flac"   # 生成歌词页与桌面歌词截图
python tools/test_exe.py             # 验证 dist/ 下打包好的 exe 能否正常启动
```

> 仓库不含任何音乐或歌词文件。`Default track/` 只作为空占位目录存在，
> 音频与 `.lrc` 均已在 `.gitignore` 中忽略，请勿提交第三方来源的内容。

