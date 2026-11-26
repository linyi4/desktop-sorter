# 桌面整理器 · Desktop Sorter

<img src="assets/icon.png" width="96" alt="icon" align="right">

把桌面上散着的文件按类型归进文件夹。**先看清单再动手，动完随时撤销。**

![界面](docs/screenshot.png)

## 它做什么

桌面根目录上的文件，按扩展名分进 13 个类别文件夹：

| 文件夹 | 收什么 |
|---|---|
| 图片 | png / jpg / jpeg / gif / bmp / webp / svg / ico / tif / heic / psd / ai / raw |
| 视频 | mp4 / mkv / avi / mov / wmv / flv / webm / m4v / mpg / rmvb / ts |
| 音频 | mp3 / wav / flac / aac / ogg / m4a / wma / ape / mid |
| 文档 | doc(x) / pdf / txt / md / rtf / odt / wps / tex / epub / mobi |
| 表格 | xls(x) / csv / tsv / ods / numbers |
| 演示 | ppt(x) / key / odp |
| 代码 | py / js / ts / c / h / cpp / cs / java / go / rs / php / rb / sh / bat / ps1 / html / css / json / xml / yml / sql / ipynb |
| 压缩包 | zip / rar / 7z / tar / gz / bz2 / xz / iso |
| 安装包 | exe / msi / appx / msix / apk / dmg / deb / rpm |
| 快捷方式 | lnk / url / website |
| 字体 | ttf / otf / woff / woff2 / fon |
| 数据 | db / sqlite / mdb / accdb / dat / bin / log |
| 其他 | 没有扩展名，或者上面都不认识 |

**所有文件都归**，包括 `.lnk` 和 `.exe`；不想动快捷方式就把界面上那行「快捷方式留在桌面」勾上。

## 三条安全线

1. **不覆盖**：目标里已经有同名文件，自动改名成 `图1-2.png`、`图1-3.png`
2. **不删除**：只做移动，从头到尾没有删除操作（重复文件也只搬不删）
3. **能撤销**：每次整理写一份 JSON 记录到 `%LOCALAPPDATA%\DesktopSorter\logs`，点「撤销上一次」原样搬回去（连 `-2` 的名字也还原）

另外默认跳过：`desktop.ini`、`thumbs.db`、隐藏/系统属性文件、**所有子文件夹**（只动桌面根部躺着的东西）。

## 界面

- 四张数据卡：待整理数量 / 合计大小 / 扫描位置 / 保持不动
- 三个开关：用户桌面 · 公共桌面 · 快捷方式留在桌面
- 分类卡片：每条一个色带，带数量、体积和前几个文件名
- 第二排动作：**规则文件 · 查重 · 撤销历史 · 导出报告**

## 高级功能

### 1. 规则可改（`rules.json`）

第一次运行会在程序旁边生成 `rules.json`，点「规则文件」直接打开编辑：

```json
{
  "categories": {
    "剪贴板": [".clip", ".ditto"],
    "代码": [".py", ".js", ".ts", ".go", ".rs"]
  },
  "exclude_names": ["desktop.ini", "thumbs.db"],
  "exclude_exts": [".tmp", ".crdownload"],
  "keep_recent_days": 0,
  "keep_shortcuts": false
}
```

- `categories`：加新类、改某一类的扩展名；同名的类会整体覆盖默认
- `exclude_names` / `exclude_exts`：这些文件/类型永不动
- `keep_recent_days`：最近 N 天内改过的不动（0 = 都收）
- `keep_shortcuts`：默认是否把快捷方式留在桌面
- 改完保存，点「重新扫描」生效

### 2. 内容查重

点「查重」：先按文件大小分桶，再算 sha256，找出**内容完全相同**的文件。
每组保留改动时间最早的一份，其余搬进「重复文件/」——不删除，和普通整理共用同一套撤销记录。

命令行：`python desktop_sorter.py --dups`

### 3. 撤销历史

点「撤销历史」列出最近 12 份记录（时间、类型、涉及几个文件），选任意一份点「撤销这份」，那一次移动的文件全部搬回原位。撤销成功的记录会被改名成 `.undone`，不会重复撤销。

### 4. 整理报告

点「导出报告」生成 Markdown：时间、耗时、移动数量、按分类统计、明细（前 200 条）、失败原因、重复文件分组。
存在 `%LOCALAPPDATA%\DesktopSorter\logs\report-YYYYmmdd-HHMMSS.md`。

### 5. 命令行全都能干

```powershell
python desktop_sorter.py --scan     # 只预览，一个文件都不动
python desktop_sorter.py --apply    # 真整理
python desktop_sorter.py --dups     # 只查重复，不动
python desktop_sorter.py --undo     # 撤销最近一次
python desktop_sorter.py --scan --keep-shortcuts   # 快捷方式留着
```

## 会整理哪些桌面

- `C:\Users\<你>\Desktop`（用户桌面）
- `C:\Users\Public\Desktop`（公共桌面，安装器建的快捷方式大多在这里）

**两处都扫**，只查用户桌面会漏掉一半图标——这是实测出来的坑。

## 自检

```powershell
python desktop_sorter.py --selftest
python desktop_sorter.py --smoke      # 界面真按钮路径，临时目录，不碰真桌面
```

`--selftest` **38 项**，覆盖：13 类分类、无扩展名/未知扩展名、自定义分类与排除规则、子文件夹不进、`desktop.ini` 与隐藏文件跳过、同名不覆盖、落点正确、重扫为空、撤销还原、撤销后日志打标、查重分组、重复文件搬进「重复文件/」并可撤销、报告生成与内容。

`--smoke` **3 项**：扫描 → 点「开始整理」 → 点「撤销上一次」，三条真界面路径都不断。

## 隐私

纯本地，纯标准库：不联网、不上传、不读文件内容（只有查重时读内容算哈希，结果不外发）。整理记录存在本机 `%LOCALAPPDATA%\DesktopSorter\logs`。

## 已知限制

- 只在 Windows 上验证（隐藏属性判断、公共桌面路径都是 Windows 概念）
- 公共桌面的文件夹属主可能是 SYSTEM，个别情况移动会失败——失败会如实报出来，不会静默丢文件
- 正在被程序占用的文件会移动失败并列出
- 只整理桌面根部；子文件夹里的东西一律不碰
- 查重按内容全量比对，桌面文件特别大时第一次会慢一点（体量相同的才会算哈希，所以通常是秒级）

## 许可

MIT，见 [LICENSE](LICENSE)。
