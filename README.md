<div align="center">

# L4D2 模组管理器

**给《求生之路 2》的 `addons` 文件夹配一个真正好用的界面。**

缩略图墙 · 搜索筛选 · 一键启停 · 冲突检测 · 批量导入 · 零依赖 · 完全离线

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![Platform](https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white)
![Offline](https://img.shields.io/badge/network-offline-lightgrey)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![界面预览](docs/screenshot-grid.png)

</div>

---

## 这是什么

一个跑在本机的 L4D2 模组管理工具：双击 `启动管理器.bat`，浏览器里就会打开一个管理界面，把 `left4dead2\addons` 里那堆 VPK 变成带封面的卡片墙。

它解决的是很具体的问题——订阅了几十上百个模组之后，游戏内的「附加内容」菜单只剩一列文件名：看不到缩略图，分不清哪个是地图、哪个是武器皮肤，更不知道哪两个模组在偷偷覆盖同一批文件。管理器直接读 VPK 内嵌的元数据和 `addonimage.jpg`，为每个模组建立档案，再用可视化方式管理。

**只依赖 Python 3.9+ 标准库**，不需要 `pip install` 任何东西，不联网，不上传任何数据到云端。前端是原生 JS，没有框架、没有构建步骤，整个项目就是一堆可以直接读的源码。

## 为什么好用

| | 游戏内菜单 | 本管理器 |
| --- | --- | --- |
| 看 | 一列文件名 | 缩略图墙 / 列表，封面来自 VPK 里的 `addonimage.jpg` |
| 找 | 只能滚动 | 按名称、文件名、作者、工坊 ID 搜索；按分类、来源、状态筛选 |
| 认 | 不知道替换了什么 | 武器细分到槽位和目标（如「冲锋枪 · MAC-10」「步枪 · SCAR」） |
| 管 | 一个个点 | 批量启用 / 禁用 / 删除，全选、反选 |
| 查 | 无 | 冲突检测（哪些模组覆盖同一批文件）、疑似重复、体积统计 |
| 装 | 手动解压、找目录、改文件名 | 导入 `.vpk` / `.zip` / `.7z` / 整个模组文件夹 / 下载目录，先检查再写入 |

## 功能

| 功能 | 说明 |
| --- | --- |
| 缩略图墙 | 读取 VPK 内嵌的 `addonimage.jpg`，创意工坊模组读取同名 `.jpg` 预览图 |
| 搜索 / 筛选 | 按名称、文件名、作者、工坊 ID 搜索；按状态、分类（战役 / 地图素材 / 角色 / 武器 / 材质 / 音效 / 特效 / HUD / 脚本）、来源筛选 |
| 武器细分 | 读取 VPK 里的 `v_`/`w_` 模型名判断替换的武器槽：步枪、冲锋枪、手枪、霰弹枪、狙击枪、机枪、近战、投掷物、医疗道具、发射器；并显示具体目标（如 MAC-10、SCAR、撬棍） |
| 导入模组 | 选文件或选文件夹，先解析内容：单 VPK、`.zip` / `.7z` 压缩包（可含多个 VPK 或旧式文件夹模组）、成堆的模组目录都能识别，自动放到 `addons`，插件 DLL 则提示放到 `bin` |
| 启用 / 禁用 | 写入游戏自己的 `addonlist.txt`，与游戏内「附加内容」菜单完全等价，**不移动、不改名文件** |
| 批量操作 | 勾选多个模组后一键启用、禁用、删除 |
| 详情面板 | 体积、文件数、作者、版本、目录构成、包含文件列表、创意工坊链接 |
| 冲突检测 | 解析每个 VPK 的文件清单，找出多个模组覆盖同一批文件的组合（已排除 `addoninfo.txt` 等样板文件） |
| 疑似重复 | 文件结构完全相同的模组会被标记 |
| 删除 | 移入 Windows 回收站，可还原；同时清理 `addonlist.txt` 条目 |
| 重命名 | 改名后自动同步 `addonlist.txt` 中的键名 |

## 界面预览

| 导入模组 | 武器细分 |
| --- | --- |
| ![导入模组](docs/screenshot-import.png) | ![武器细分](docs/screenshot-weapon.png) |

| 详情面板 | 7z 导入 |
| --- | --- |
| ![详情面板](docs/screenshot-detail.png) | ![7z 导入](docs/screenshot-import-7z.png) |

## 快速开始

1. 安装 [Python 3.9+](https://www.python.org/downloads/)（安装时勾选 *Add python.exe to PATH*）。
2. 双击 **`启动管理器.bat`**。
3. 程序会扫描 addons 文件夹，并自动用浏览器打开 `http://127.0.0.1:8765/`。
4. 关闭黑色命令行窗口即退出。

第一次运行会自动识别 Steam 库里的 L4D2 路径；识别不到时用参数指定：

```bat
python app.py --addons "D:\SteamLibrary\steamapps\common\Left 4 Dead 2\left4dead2\addons"
```

路径会记到 `config.json`，下次直接双击即可（也可以复制 `config.example.json` 改名后自己填）。

### 发给别人 / 换电脑

- **不用手写路径**。查找顺序是：`--addons` 参数 → `config.json` → 环境变量 `L4D2_ADDONS_DIR` → 自动探测（Steam 注册表 `SteamPath` / `SteamExe` / `InstallPath` → `libraryfolders.vdf` 里的所有库 → 各盘符的 `Steam`、`SteamLibrary`、`Games\SteamLibrary` → 游戏被单独拷到某盘根目录的情况）。
- 全都找不到时，启动器会提示**把 `Left 4 Dead 2\left4dead2` 文件夹直接拖进窗口回车**；输入 `?` 可以打开文件夹选择框。识别成功后自动写回 `config.json`，下次不用再输。
- 打包给别人时**不要带上**自己的 `config.json`、`data\`（缓存、缩略图、`addonlist.txt` 历史备份）——否则对方会先拿到你的路径和订阅清单。删掉后程序会自动重建。
- 程序要往自己目录写 `config.json` 和 `data\`，所以别解压到 `C:\Program Files` 这类受保护目录，否则会提示「程序目录不可写」，换到桌面或 D 盘即可。

## 它是怎么工作的

- **单进程本地服务**：`http.server.ThreadingHTTPServer` + 三个静态文件，只监听 `127.0.0.1`，请求来自非本机 Host 时直接拒绝（防 DNS rebinding）。
- **只读解析 VPK**：`vpk.py` 解析 VPK 目录树（v1 的 12 字节头 / v2 的 28 字节头），`archive.py` 把 VPK 和 ZIP 统一成"能列出文件名、能取文件"的接口，从不整包解压。封面图是按需从 VPK 里抽出来缓存成缩略图的。
- **状态只有一个源头**：启用状态永远以 `addonlist.txt` 为准，读写使用 GBK 编码保持原样，写入走"临时文件 + 原子替换"，改之前先备份到 `data\backups\`（保留最近 12 份）。
- **增量扫描**：每个模组的解析结果按「路径 + 修改时间 + 大小」缓存在 `data\cache.json`，第二次启动只处理变化的文件，几百个模组也能秒开。
- **分类靠证据不靠猜**：先看包内实际文件构成（`maps/*.bsp`、模型路径、`materials/vgui` 占比……），命中即停，名字只作兜底。

## 分类标准

分类按「文件证据优先，命名兜底」的顺序判定，命中即停：

| # | 判定 | 依据 |
| --- | --- | --- |
| 1 | 战役地图 | 含 `maps/*.bsp` 或 `missions/` |
| 2 | 角色模型 | 幸存者 / 特感模型特征（`models/survivors\|infected\|humans`、`models/weapons/arms/`、`v_arms_*`）≥ 全包 2% |
| 3 | 武器模型 | `v_`/`w_` 模型名能映射到武器槽，或 `materials/models/…/weapons/<槽位>/` 贴图皮肤，≥ 全包 2% |
| 4 | 特效粒子 | 采样 `.vmt` 里 ≥ 60% 是 `SpriteCard` 粒子着色器；或 `particles/` ≥ 2%；或名字含「粒子 / 特效」且无武器、角色模型 |
| 5 | 模型包 | 名字含角色 → 角色；含武器 → 武器；`models/props*`、`models/effects`、`models/gibs` ≥ 50% → 地图素材；其余模型占多数 → 角色模型 |
| 6 | 脚本插件 | 有 `bin/`，或 `l4n/` ≥ 20%，或 `scripts\|cfg` ≥ 30% |
| 7 | 界面 HUD | `resource/` + `materials/vgui/` ≥ 30% |
| 8 | 音效音乐 | `sound/` ≥ 50% |
| 9 | 名字线索 | 材质、音效、特效、插件、HUD 等关键词 |
| 10 | 材质贴图 | `materials/` ≥ 40% |
| 11 | 其他 | 按最大目录兜底 |

两条补充规则：

- **系列归并**：标题或文件名归一化后相同的分卷（`Pack 2`、`_p3`、`(2)`），只要其中一卷含可玩地图，其余素材卷一起归入「战役地图」，避免同一张图的材质包散落在材质 / 角色分类里。
- **武器再细分**：槽位与具体目标来自模型 / 贴图路径；没有 `v_`/`w_` 模型的纯贴图皮肤，从 `materials/models/…/weapons/<槽位>/` 反推槽位，再从名字补具体武器名。

百分比阈值不是随手定的：3000 个道具模型里夹 6 个人类模型、260 张地图贴图里夹 1 条近战贴图，都不应该改变整包分类——之前就是这两处把 `not_alone part3` 和一张战役贴图包判错了。

## 导入模组

点右上角 **导入模组**，可以「选择文件」「选择文件夹」或「粘贴路径」。程序会先检查、再让你确认，最后才写入。

| 你选中的东西 | 检查结果 | 放哪里 |
| --- | --- | --- |
| 单个 `.vpk` | 解析标题、类型、武器槽、与现有模组的文件重叠 | `addons\<文件名>.vpk` |
| `.zip` 内含 VPK | 列出每个 VPK，`left4dead2/addons/` 这类前缀会自动剥掉 | `addons\`（多个则全部放入） |
| `.7z` 内含 VPK | 同上，用 Windows 自带的 `tar.exe`（bsdtar / libarchive）读取，无需装 7-Zip | `addons\`（多个则全部放入） |
| `.zip` / `.7z` 内含 `addoninfo.txt` | 识别为旧式文件夹模组 | `addons\<模组名>\` |
| `.zip` / `.7z` 内含 `bin\*.dll` | 识别为插件 | `left4dead2\bin\`（会提示） |
| 下载目录（含多个模组） | **递归扫描**，每个 VPK / ZIP / 7Z / 旧式模组单独列一张卡，逐个解析、查冲突 | 各自放进 `addons\` |
| 模组文件夹 | 内含 VPK 就复制 VPK；否则按文件夹模组处理 | 同上 |
| `.rar` | 暂不支持直接读取 | 提示先用解压软件解出 `.vpk` / `.zip` / `.7z` |

> `.7z` 依赖 Windows 10 1803+ / Windows 11 自带的 `C:\Windows\System32\tar.exe`。如果系统里没有（极少数精简版），导入 7z 时会提示改用解压软件。

- 选文件夹时会跳过隐藏目录和 `__MACOSX`，最多扫 6 层；单次最多 200 个模组。
- 同一批里出现同名文件会自动排成 `A.vpk`、`A (2).vpk`，不会互相覆盖。
- 每个文件都能**改保存名**，重名会自动加 ` (2)`，绝不覆盖已有文件。
- 检测到与现有模组共用文件时，会写明「与「XXX」重叠 N 个文件」——同一武器槽的两个替换件通常只会生效一个。
- 可选「导入后删除源文件」「导入后启用」。导入完成后列表自动刷新。
- 游戏运行中也能导入，但要重启游戏才会加载，界面会提示。

## 快捷键

| 按键 | 作用 |
| --- | --- |
| `/` | 聚焦搜索框 |
| `Esc` | 关闭详情面板 / 取消选择 |
| `Ctrl + A` | 全选当前筛选结果 |
| `Ctrl + 单击` | 只勾选，不打开详情 |

地址栏也支持深链接，例如 `http://127.0.0.1:8765/?filter=conflicts`、`?view=list`、`?q=星穹`。

## 安全说明

- **启用 / 禁用只改 `addonlist.txt`**：这是游戏自己维护的文件，游戏内的附加内容菜单改的也是它。程序会先备份到 `data\backups\`（保留最近 12 份），写入采用临时文件 + 原子替换。
- 来回切换不会破坏文件：实测「禁用 → 启用」后 `addonlist.txt` 与原文件哈希完全一致。
- 删除走回收站，不会真正抹掉数据。
- 仅监听 `127.0.0.1`，不对外网开放；不发起任何外部网络请求。
- **建议退出游戏后再调整**：游戏退出时可能用内存中的状态覆盖 `addonlist.txt`，界面检测到游戏运行时会提示。

## 常见问题

**改了开关但游戏里没变化？**

这是引擎机制决定的，不是管理器没写进去：

- 游戏内「附加内容」菜单改的是**内存里的 addon 管理器**，调用引擎接口立刻挂载 / 卸载 VPK；它顺带写回 `addonlist.txt` 只是为了下次启动记住状态。
- 外部工具只能改文件。引擎**只在启动时**读一次 `addonlist.txt` 并按清单挂载，运行中不监视这个文件，也没有公开的控制台命令让它重新扫描、重新挂载。
- 所以外部修改必须重启游戏才能生效。

界面上检测到游戏运行时会显示 **「重启游戏以应用」**：它会先快照 `addonlist.txt`，用 `WM_CLOSE` 优雅关闭游戏（不强杀进程），如果游戏退出时覆盖了文件就恢复回来，再通过 Steam 重新启动。

不建议用模拟按键去点游戏内菜单：分辨率、语言、模组排序任意一项变化都会让坐标 / 顺序失效。

**创意工坊模组改完被还原了？**

Steam 更新订阅内容时可能重写文件。禁用状态本身保存在 `addonlist.txt` 里，一般不受影响。

**能管理子文件夹里的 VPK 吗？**
可以，会递归扫描 `addons` 下的所有 `.vpk`（含 `addons\workshop`）。

**端口 8765 被占用？**
程序会自动往后找可用端口；如果之前的管理器还在运行，会直接打开已有窗口。

**非 VPK 的模组？**
`.vpk` 实际是 zip 包的也能识别（会标记为「ZIP 包」）；以文件夹形式存在的旧式模组不在管理范围内。

**双击没反应 / 窗口一闪而过？**
在文件夹地址栏输入 `cmd` 回车，然后运行 `python app.py`，就能看到具体报错。

- 提示 `Python was not found`：装 Python 3.9+，安装时勾选 *Add python.exe to PATH*。
- 提示 `指定的 addons 文件夹不存在`：用 `python app.py --addons "你的路径"` 指定一次，之后会记住。
- 已有窗口在运行：再次双击只会打开浏览器，不会重复启动服务。

启动器本身是纯 ASCII + CRLF 的批处理，不受系统代码页（936 / 65001）影响；窗口标题和界面文字由 Python 以 UTF-8 输出。

## 目录结构

```
l4d2-addon-manager\
├─ 启动管理器.bat      ← 双击这个
├─ app.py              本地 HTTP 服务与操作接口
├─ scanner.py          VPK 扫描、分类、冲突检测
├─ vpk.py              VPK 格式解析（v1 12 字节头 / v2 28 字节头）
├─ archive.py          VPK / ZIP 统一读取
├─ archive7z.py        用系统 tar.exe 读取 .7z
├─ importer.py         导入流程：识别、查重、落盘
├─ keyvalues.py        addoninfo.txt 用的 KeyValues 解析
├─ addoninfo.py        元数据字段提取
├─ addonlist.py        addonlist.txt 读写（GBK 编码保持原样）
├─ weapontype.py       武器模型名 → 槽位 / 具体武器
├─ winutil.py          回收站、资源管理器定位、Steam 路径探测
├─ static\             前端页面（原生 JS，无框架）
└─ data\               缓存、备份、缩略图缓存（可安全删除，已被 .gitignore）
```

## 命令行参数

```
python app.py [--addons 路径] [--port 8765] [--no-browser] [--test]
```

`--test` 只扫描并打印统计信息，不启动界面，适合排查问题。

## 环境与兼容性

- Windows 10 / 11（依赖 Windows 注册表、回收站、`tar.exe`、`WM_CLOSE`）。
- Python 3.9+，仅标准库。装了 Pillow 的话会自动把封面压成 960px 缩略图，缓存更小（可选）。
- 游戏：Left 4 Dead 2（Steam 版）。创意工坊模组与本地 VPK 都支持。

## 参与贡献

欢迎提 Issue 反馈问题、贴出判错分类的模组文件名（`--test` 的输出很有用），或者直接 PR。改动前端不需要构建，刷新页面即可；改 Python 重启进程生效。

## 许可证

[MIT](LICENSE) © 2026 Mortis-Hope

可以自由使用、修改、分发（含商业用途），保留版权声明即可。模组本身（VPK 内的模型、贴图、音效等）的版权归各自作者所有，本项目不附带任何游戏素材。

---

<sub>本项目与 Valve、Steam 无关联。Left 4 Dead 2 是 Valve Corporation 的商标。</sub>
