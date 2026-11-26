# -*- coding: utf-8 -*-
"""桌面整理器 —— 把桌面上的文件按类型归进文件夹，可预览、可撤销。

用法
    双击 run.bat（界面）
    python desktop_sorter.py --scan             只预览，不动物件
    python desktop_sorter.py --apply            真整理
    python desktop_sorter.py --undo             撤销上一次整理
    python desktop_sorter.py --selftest         自检，不碰真实桌面
"""
import ctypes
import datetime
import hashlib
import json
import os
import shutil
import sys

APP_NAME = "桌面整理器"
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "DesktopSorter", "logs")

CATEGORIES = [
    ("图片", {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".ico",
              ".tif", ".tiff", ".heic", ".psd", ".ai", ".raw", ".cr2", ".nef"}),
    ("视频", {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
              ".mpg", ".mpeg", ".rmvb", ".ts", ".3gp"}),
    ("音频", {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".ape", ".mid"}),
    ("文档", {".doc", ".docx", ".pdf", ".txt", ".md", ".rtf", ".odt", ".pages",
              ".wps", ".tex", ".epub", ".mobi"}),
    ("表格", {".xls", ".xlsx", ".csv", ".tsv", ".ods", ".numbers"}),
    ("演示", {".ppt", ".pptx", ".key", ".odp"}),
    ("代码", {".py", ".js", ".ts", ".c", ".h", ".cpp", ".hpp", ".cs", ".java",
              ".go", ".rs", ".php", ".rb", ".sh", ".bat", ".ps1", ".html",
              ".css", ".json", ".xml", ".yml", ".yaml", ".sql", ".ipynb"}),
    ("压缩包", {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"}),
    ("安装包", {".exe", ".msi", ".appx", ".msix", ".apk", ".dmg", ".deb", ".rpm"}),
    ("快捷方式", {".lnk", ".url", ".website"}),
    ("字体", {".ttf", ".otf", ".woff", ".woff2", ".fon"}),
    ("数据", {".db", ".sqlite", ".mdb", ".accdb", ".dat", ".bin", ".log"}),
]
OTHER = "其他"
EXT_TO_CAT = {}
for _name, _exts in CATEGORIES:
    for _ext in _exts:
        EXT_TO_CAT[_ext] = _name

SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4


# ---------------- 基础工具 ----------------

def is_hidden_or_system(path):
    try:
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    except Exception:
        return False
    if attrs == -1:
        return False
    return bool(attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))


def category_of(filename, rules=None):
    rules = rules or RULES
    ext = os.path.splitext(filename)[1].lower()
    if not ext:
        return OTHER
    for name, exts in rules["categories"].items():
        if ext in exts:
            return name
    return OTHER


def unique_target(folder, filename):
    """目标已存在就加 -2、-3，绝不覆盖任何东西。"""
    stem, ext = os.path.splitext(filename)
    candidate = os.path.join(folder, filename)
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, "{}-{}{}".format(stem, index, ext))
        index += 1
    return candidate


def default_desktops():
    """用户桌面 + 公共桌面；两处都扫，不然会漏一半。"""
    paths = []
    user_desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(user_desktop):
        paths.append(user_desktop)
    public_desktop = os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")
    if os.path.isdir(public_desktop) and os.path.normcase(public_desktop) not in [os.path.normcase(p) for p in paths]:
        paths.append(public_desktop)
    return paths


# ---------------- 扫描 ----------------

def scan(root, skip_recent_days=None, keep_shortcuts=None, rules=None):
    """只扫根目录下躺着的文件；子文件夹一律不进去。"""
    rules = rules or RULES
    if skip_recent_days is None:
        skip_recent_days = rules.get("keep_recent_days", 0)
    if keep_shortcuts is None:
        keep_shortcuts = rules.get("keep_shortcuts", False)
    items, skipped = [], []
    now = datetime.datetime.now().timestamp()
    try:
        names = sorted(os.listdir(root))
    except OSError as exc:
        return items, [("整个目录读不了", str(exc))]
    for name in names:
        full = os.path.join(root, name)
        if not os.path.isfile(full) and not os.path.islink(full):
            continue
        low = name.lower()
        if low in set(rules.get("exclude_names") or []) or low in SKIP_NAMES:
            skipped.append((name, "系统文件"))
            continue
        if os.path.splitext(low)[1] in set(rules.get("exclude_exts") or []):
            skipped.append((name, "规则里排除的类型"))
            continue
        if keep_shortcuts and category_of(name, rules) == "快捷方式":
            skipped.append((name, "快捷方式留在桌面"))
            continue
        if is_hidden_or_system(full):
            skipped.append((name, "隐藏或系统文件"))
            continue
        try:
            stat = os.stat(full)
        except OSError as exc:
            skipped.append((name, "读不到信息：{}".format(exc)))
            continue
        if skip_recent_days > 0 and (now - stat.st_mtime) < skip_recent_days * 86400:
            skipped.append((name, "最近 {} 天动过".format(skip_recent_days)))
            continue
        items.append({
            "src": full,
            "name": name,
            "cat": category_of(name, rules),
            "size": stat.st_size,
            "mtime": stat.st_mtime,
        })
    return items, skipped


def make_plan(items, root):
    plan = {}
    for item in items:
        plan.setdefault(item["cat"], []).append(item)
    return plan


def human_size(size):
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return "{:.1f} {}".format(value, unit) if unit != "B" else "{} B".format(int(value))
        value /= 1024


def summary_text(plan, skipped, roots):
    total = sum(len(v) for v in plan.values())
    size = sum(i["size"] for v in plan.values() for i in v)
    lines = []
    lines.append("扫描了 {} 个位置".format(len(roots)))
    for root in roots:
        lines.append("  · {}".format(root))
    lines.append("")
    if not total:
        lines.append("桌面根部没有可整理的文件（干净的）。")
    else:
        lines.append("将移动 {} 个文件，共 {}".format(total, human_size(size)))
        lines.append("")
        order = [name for name, _ in CATEGORIES] + [OTHER]
        for cat in order:
            bucket = plan.get(cat)
            if not bucket:
                continue
            lines.append("▸ {}/  （{} 个，{}）".format(
                cat, len(bucket), human_size(sum(i["size"] for i in bucket))))
            shown = bucket[:6]
            for item in shown:
                lines.append("    {}".format(item["name"]))
            if len(bucket) > len(shown):
                lines.append("    …还有 {} 个".format(len(bucket) - len(shown)))
            lines.append("")
    if skipped:
        lines.append("不动的 {} 个：".format(len(skipped)))
        for name, why in skipped[:12]:
            lines.append("  - {}（{}）".format(name, why))
        if len(skipped) > 12:
            lines.append("  …还有 {} 个".format(len(skipped) - 12))
    return "\n".join(lines).rstrip()


# ---------------- 执行与撤销 ----------------

def ensure_log_dir(log_dir=None):
    path = log_dir or LOG_DIR
    os.makedirs(path, exist_ok=True)
    return path


def apply_plan(plan, log_dir=None):
    """真移动。返回 (日志路径, 成功列表, 失败列表)。"""
    log_dir = ensure_log_dir(log_dir)
    moves, failed = [], []
    for cat, bucket in plan.items():
        if not bucket:
            continue
        folder = os.path.dirname(bucket[0]["src"])
        target_dir = os.path.join(folder, cat)
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as exc:
                for item in bucket:
                    failed.append((item["name"], "建不了文件夹：{}".format(exc)))
                continue
        for item in bucket:
            dst = unique_target(target_dir, item["name"])
            try:
                shutil.move(item["src"], dst)
                moves.append({"src": item["src"], "dst": dst})
            except (OSError, shutil.Error) as exc:
                failed.append((item["name"], str(exc)))
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = os.path.join(log_dir, "tidy-{}.json".format(stamp))
    payload = {
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
        "moves": moves,
    }
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return log_path, moves, failed


def latest_log(log_dir=None):
    path = log_dir or LOG_DIR
    if not os.path.isdir(path):
        return None
    logs = [os.path.join(path, n) for n in os.listdir(path) if n.startswith("tidy-") and n.endswith(".json")]
    if not logs:
        return None
    return max(logs, key=os.path.getmtime)


def undo_log(log_path):
    """把日志里的每一步原样搬回去；搬不动的留在原地并报出来。"""
    with open(log_path, encoding="utf-8") as f:
        payload = json.load(f)
    restored, failed = [], []
    for move in reversed(payload.get("moves", [])):
        src, dst = move["src"], move["dst"]
        if not os.path.exists(dst):
            failed.append((dst, "原位置已经没有这个文件"))
            continue
        back = src
        if os.path.exists(back):
            back = unique_target(os.path.dirname(src), os.path.basename(src))
        try:
            os.makedirs(os.path.dirname(back), exist_ok=True)
            shutil.move(dst, back)
            restored.append(back)
        except (OSError, shutil.Error) as exc:
            failed.append((dst, str(exc)))
    done = log_path + ".undone"
    try:
        os.replace(log_path, done)
    except OSError:
        pass
    return restored, failed


# ---------------- 规则（rules.json） ----------------

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules.json")
DUPLICATE_DIR = "重复文件"


def default_rules():
    return {
        "categories": {name: sorted(exts) for name, exts in CATEGORIES},
        "exclude_names": sorted(SKIP_NAMES),
        "exclude_exts": [],
        "keep_recent_days": 0,
        "keep_shortcuts": False,
    }


def ensure_rules_file(path=None):
    path = path or RULES_PATH
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(default_rules(), f, ensure_ascii=False, indent=2)
    return path


def load_rules(path=None):
    """用户规则叠在默认规则上：分类可以改名、加新类、加排除。"""
    base = default_rules()
    path = path or RULES_PATH
    if not os.path.exists(path):
        return base
    try:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        return base
    cats = dict(base["categories"])
    for name, exts in (user.get("categories") or {}).items():
        if isinstance(exts, list):
            cats[name] = [e.lower() if str(e).startswith(".") else "." + str(e).lower() for e in exts]
    base["categories"] = cats
    base["exclude_names"] = sorted(set(base["exclude_names"]) | {str(n).lower() for n in user.get("exclude_names", [])})
    base["exclude_exts"] = sorted(set(base["exclude_exts"]) | {str(e).lower() for e in user.get("exclude_exts", [])})
    if "keep_recent_days" in user:
        try:
            base["keep_recent_days"] = int(user["keep_recent_days"])
        except (TypeError, ValueError):
            pass
    if "keep_shortcuts" in user:
        base["keep_shortcuts"] = bool(user["keep_shortcuts"])
    return base


# ---------------- 重复文件 ----------------

def file_digest(path, chunk=1024 * 1024):
    hasher = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                hasher.update(block)
    except OSError:
        return None
    return hasher.hexdigest()


def find_duplicates(items):
    """内容完全一样的一组文件。先按大小分桶，再算 sha256，省时间。"""
    by_size = {}
    for item in items:
        by_size.setdefault(item["size"], []).append(item)
    groups = []
    for size, bucket in by_size.items():
        if size == 0 or len(bucket) < 2:
            continue
        by_hash = {}
        for item in bucket:
            digest = file_digest(item["src"])
            if digest:
                by_hash.setdefault(digest, []).append(item)
        for digest, same in by_hash.items():
            if len(same) > 1:
                groups.append({"hash": digest, "size": size,
                               "items": sorted(same, key=lambda i: i["mtime"])})
    return groups


def quarantine_duplicates(groups, log_dir=None):
    """每组留下最早的那一份，其余搬进「重复文件」文件夹（不删，可撤销）。"""
    moves, failed = [], []
    for group in groups:
        for item in group["items"][1:]:
            folder = os.path.dirname(item["src"])
            target_dir = os.path.join(folder, DUPLICATE_DIR)
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as exc:
                failed.append((item["name"], "建不了文件夹：{}".format(exc)))
                continue
            dst = unique_target(target_dir, item["name"])
            try:
                shutil.move(item["src"], dst)
                moves.append({"src": item["src"], "dst": dst})
            except (OSError, shutil.Error) as exc:
                failed.append((item["name"], str(exc)))
    log_path = None
    if moves:
        log_dir = ensure_log_dir(log_dir)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        log_path = os.path.join(log_dir, "tidy-{}.json".format(stamp))
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump({"time": datetime.datetime.now().isoformat(timespec="seconds"),
                       "kind": "duplicates", "moves": moves}, f, ensure_ascii=False, indent=2)
    return log_path, moves, failed


# ---------------- 报告 ----------------

def write_report(moves, failed, started, groups=None, log_dir=None):
    log_dir = ensure_log_dir(log_dir)
    ended = datetime.datetime.now()
    elapsed = (ended - started).total_seconds() if started else 0
    buckets = {}
    for move in moves:
        cat = os.path.basename(os.path.dirname(move["dst"]))
        buckets[cat] = buckets.get(cat, 0) + 1
    lines = [
        "# 整理报告",
        "",
        "- 时间：{}".format(ended.strftime("%Y-%m-%d %H:%M:%S")),
        "- 耗时：{:.1f} 秒".format(elapsed),
        "- 移动：{} 个文件".format(len(moves)),
        "- 失败：{} 个".format(len(failed)),
        "",
        "## 按分类",
        "",
    ]
    if buckets:
        for cat, count in sorted(buckets.items(), key=lambda x: -x[1]):
            lines.append("- {}：{} 个".format(cat, count))
    else:
        lines.append("- （这次没有移动文件）")
    lines += ["", "## 明细", ""]
    for move in moves[:200]:
        lines.append("- `{}` → `{}`".format(os.path.basename(move["src"]),
                                           os.path.basename(os.path.dirname(move["dst"])) + "/"))
    if len(moves) > 200:
        lines.append("- …还有 {} 个".format(len(moves) - 200))
    if failed:
        lines += ["", "## 没搬动的", ""]
        for name, why in failed:
            lines.append("- {}：{}".format(name, why))
    if groups:
        lines += ["", "## 重复文件（内容完全相同）", ""]
        for group in groups:
            lines.append("- {} 个 · {} KB".format(len(group["items"]), max(1, group["size"] // 1024)))
            for item in group["items"]:
                lines.append("  - {}".format(item["name"]))
    stamp = ended.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(log_dir, "report-{}.md".format(stamp))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


# ---------------- 历史 ----------------

def list_logs(log_dir=None, limit=20):
    path = log_dir or LOG_DIR
    if not os.path.isdir(path):
        return []
    rows = []
    for name in os.listdir(path):
        if name.startswith("tidy-") and name.endswith(".json"):
            full = os.path.join(path, name)
            try:
                with open(full, encoding="utf-8") as f:
                    payload = json.load(f)
                count = len(payload.get("moves", []))
            except (OSError, ValueError):
                continue
            rows.append({
                "path": full,
                "time": datetime.datetime.fromtimestamp(os.path.getmtime(full)),
                "count": count,
                "kind": payload.get("kind", "tidy"),
            })
    rows.sort(key=lambda r: r["time"], reverse=True)
    return rows[:limit]


RULES = load_rules()


# ---------------- 自检 ----------------

def selftest():
    import tempfile

    fails, total = [], [0]

    def check(name, ok):
        total[0] += 1
        print(("PASS  " if ok else "FAIL  ") + name)
        if not ok:
            fails.append(name)

    check("分类认得图片", category_of("a.JPG") == "图片")
    check("分类认得安装包", category_of("setup.exe") == "安装包")
    check("分类认得快捷方式", category_of("微信.lnk") == "快捷方式")
    check("无扩展名进其他", category_of("README") == OTHER)
    check("未知扩展名进其他", category_of("x.zzz") == OTHER)

    base = tempfile.mkdtemp(prefix="desk_")
    log_dir = os.path.join(base, "_logs")
    desk = os.path.join(base, "Desktop")
    os.makedirs(desk)
    samples = {
        "图1.png": "图片", "图2.jpeg": "图片", "片子.MP4": "视频", "歌.mp3": "音频",
        "报告.pdf": "文档", "表.xlsx": "表格", "讲.pptx": "演示", "脚本.py": "代码",
        "包.zip": "压缩包", "安装.exe": "安装包", "微信.lnk": "快捷方式",
        "字体.ttf": "字体", "库存.db": "数据", "神秘.zzz": OTHER,
    }
    for name in samples:
        with open(os.path.join(desk, name), "w", encoding="utf-8") as f:
            f.write("x")
    os.makedirs(os.path.join(desk, "我的文件夹"))
    with open(os.path.join(desk, "我的文件夹", "里面的.txt"), "w", encoding="utf-8") as f:
        f.write("keep")
    with open(os.path.join(desk, "desktop.ini"), "w", encoding="utf-8") as f:
        f.write("keep")
    hidden = os.path.join(desk, "藏起来.txt")
    with open(hidden, "w", encoding="utf-8") as f:
        f.write("keep")
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(hidden), FILE_ATTRIBUTE_HIDDEN)
    except Exception:
        pass
    os.makedirs(os.path.join(desk, "图片"))
    with open(os.path.join(desk, "图片", "图1.png"), "w", encoding="utf-8") as f:
        f.write("old")

    items, skipped = scan(desk)
    names = {i["name"] for i in items}
    check("扫到的数量对（14 个可动文件）", len(items) == len(samples))
    check("子文件夹里的文件没被扫进来", "里面的.txt" not in names)
    check("desktop.ini 被跳过", "desktop.ini" not in names)
    check("隐藏文件被跳过", "藏起来.txt" not in names)
    check("跳过的有原因记录", any("desktop.ini" == n for n, _w in skipped))

    kept_items, kept_skipped = scan(desk, keep_shortcuts=True)
    check("勾了「快捷方式留桌面」就不收 lnk",
          "微信.lnk" not in {i["name"] for i in kept_items}
          and any(n == "微信.lnk" for n, _w in kept_skipped))
    check("勾了之后别的照样收", any(i["name"] == "报告.pdf" for i in kept_items))

    plan = make_plan(items, desk)
    check("计划里每类都对", plan["图片"][0]["cat"] == "图片" and len(plan["图片"]) == 2)

    log_path, moves, failed = apply_plan(plan, log_dir=log_dir)
    check("全部移动成功", not failed and len(moves) == len(items))
    check("图片进图片文件夹", os.path.exists(os.path.join(desk, "图片", "图2.jpeg")))
    check("同名不覆盖，改成 -2", os.path.exists(os.path.join(desk, "图片", "图1-2.png"))
          and os.path.exists(os.path.join(desk, "图片", "图1.png")))
    check("文档进文档文件夹", os.path.exists(os.path.join(desk, "文档", "报告.pdf")))
    check("未知类型进其他", os.path.exists(os.path.join(desk, OTHER, "神秘.zzz")))
    check("子文件夹原封不动", os.path.exists(os.path.join(desk, "我的文件夹", "里面的.txt")))
    check("隐藏文件没动", os.path.exists(hidden))
    check("日志写出来了", os.path.isfile(log_path))

    again, _ = scan(desk)
    check("再扫一次桌面已干净", len(again) == 0)

    restored, undo_failed = undo_log(log_path)
    check("撤销没报错", not undo_failed)
    check("文件回到原处", os.path.exists(os.path.join(desk, "图2.jpeg")))
    check("撤销也把 -2 改回原名", os.path.exists(os.path.join(desk, "图1.png")))
    check("撤销后桌面不再堆类型文件夹里的东西",
          not os.path.exists(os.path.join(desk, "文档", "报告.pdf")))
    check("日志标记为已撤销", os.path.exists(log_path + ".undone"))

    # ---- 规则文件 ----
    rules_path = os.path.join(base, "rules.json")
    with open(rules_path, "w", encoding="utf-8") as f:
        json.dump({"categories": {"剪贴板": [".clip"]},
                   "exclude_exts": [".tmp"],
                   "keep_recent_days": 0}, f, ensure_ascii=False)
    custom = load_rules(rules_path)
    check("规则能加自定义分类", category_of("x.clip", custom) == "剪贴板")
    check("规则不影响原有分类", category_of("a.png", custom) == "图片")

    d2 = os.path.join(base, "Desk2")
    os.makedirs(d2)
    for name in ("a.clip", "b.tmp", "c.png"):
        with open(os.path.join(d2, name), "w", encoding="utf-8") as f:
            f.write("x")
    got2, _skip2 = scan(d2, rules=custom)
    names2 = {i["name"] for i in got2}
    check("规则排除的类型不动", "b.tmp" not in names2)
    check("自定义分类生效", any(i["cat"] == "剪贴板" for i in got2))

    # ---- 重复文件 ----
    d3 = os.path.join(base, "Desk3")
    os.makedirs(d3)
    for name in ("same1.txt", "same2.txt", "other.txt"):
        with open(os.path.join(d3, name), "w", encoding="utf-8") as f:
            f.write("identical" if name != "other.txt" else "different")
    items3, _skip3 = scan(d3)
    groups = find_duplicates(items3)
    check("查重能找出一组", len(groups) == 1 and len(groups[0]["items"]) == 2)

    log_dup, dup_moves, dup_failed = quarantine_duplicates(groups, log_dir=log_dir)
    check("重复的只留一份", not dup_failed and len(dup_moves) == 1)
    check("多出来的搬进重复文件夹", os.path.isdir(os.path.join(d3, DUPLICATE_DIR)))

    hist = list_logs(log_dir)
    check("历史能列出来", len(hist) >= 1 and hist[0]["count"] >= 1)

    report = write_report(dup_moves, dup_failed, datetime.datetime.now(),
                          groups=groups, log_dir=log_dir)
    check("报告写出来了", os.path.isfile(report))
    with open(report, encoding="utf-8") as f:
        report_body = f.read()
    check("报告里有分类和重复两段", "## 按分类" in report_body and "## 重复文件" in report_body)

    restored_dup, failed_dup = undo_log(log_dup)
    check("重复文件能撤销回来",
          not failed_dup and len([n for n in os.listdir(d3) if os.path.isfile(os.path.join(d3, n))]) == 3)

    shutil.rmtree(base, ignore_errors=True)
    print("—" * 30)
    if fails:
        print("自检失败 {} 项：{}".format(len(fails), "、".join(fails)))
        return 1
    print("自检全部通过（{} 项）".format(total[0]))
    return 0


# ---------------- 界面 ----------------

BG = "#0c0f14"
SURFACE = "#141922"
SURFACE2 = "#1b2230"
LINE = "#28313f"
TEXT = "#e9eef7"
MUTED = "#8994a8"
ACCENT = "#5aa0ff"
ACCENT_DIM = "#1d3352"
CHIP_ON = "#1a4370"
GOOD = "#45d19a"
WARN = "#ffb454"
BAD = "#ff6b6b"

CAT_COLOR = {
    "图片": "#5aa0ff", "视频": "#b189ff", "音频": "#4fd1c5",
    "文档": "#ffb454", "表格": "#7ad17a", "演示": "#ff8fa3",
    "代码": "#64d2ff", "压缩包": "#c9a227", "安装包": "#ff7a7a",
    "快捷方式": "#9aa6ff", "字体": "#e8a2ff", "数据": "#8fd1b0",
    OTHER: "#7d8698",
}


def cat_color(name):
    return CAT_COLOR.get(name, MUTED)


class Chip:
    """自绘小开关：点了变蓝。tk.Checkbutton 在深色下太丑，手搓一个。"""

    def __init__(self, parent, text, value=False, command=None):
        import tkinter as tk
        self.value = value
        self.command = command
        self.frame = tk.Frame(parent, bg=SURFACE2, cursor="hand2")
        self.dot = tk.Label(self.frame, text="●", font=("Microsoft YaHei UI", 8),
                            bg=SURFACE2, fg=MUTED)
        self.dot.pack(side="left", padx=(10, 6), pady=6)
        self.label = tk.Label(self.frame, text=text, font=("Microsoft YaHei UI", 10),
                              bg=SURFACE2, fg=MUTED)
        self.label.pack(side="left", padx=(0, 12))
        for widget in (self.frame, self.dot, self.label):
            widget.bind("<Button-1>", self.toggle)
            widget.bind("<Enter>", self._hover)
            widget.bind("<Leave>", lambda _e: self.paint())
        self.paint()

    def _hover(self, _event=None):
        bg = "#1d4066" if self.value else "#222b3a"
        for widget in (self.frame, self.dot, self.label):
            widget.configure(bg=bg)

    def toggle(self, _event=None):
        self.value = not self.value
        self.paint()
        if self.command:
            self.command()

    def paint(self):
        bg = CHIP_ON if self.value else SURFACE2
        fg = TEXT if self.value else MUTED
        dot = ACCENT if self.value else "#3a4454"
        for widget in (self.frame, self.dot, self.label):
            widget.configure(bg=bg)
        self.dot.configure(fg=dot)
        self.label.configure(fg=fg)

    def get(self):
        return self.value


class Panel:
    """带 1px 描边的面板，假装圆角。"""

    def __init__(self, parent, bg=SURFACE):
        import tkinter as tk
        self.frame = tk.Frame(parent, bg=bg, highlightbackground=LINE, highlightthickness=1)


class ScrollColumn:
    """可滚动的卡片列。"""

    def __init__(self, parent):
        import tkinter as tk
        self.outer = tk.Frame(parent, bg=BG)
        self.canvas = tk.Canvas(self.outer, bg=BG, highlightthickness=0, bd=0)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.bar = tk.Scrollbar(self.outer, orient="vertical", command=self.canvas.yview,
                                bg=SURFACE2, troughcolor=BG, activebackground=LINE,
                                bd=0, width=8)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", self._sync)
        self.canvas.bind("<Configure>", self._sync)
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)

    def _sync(self, _event=None):
        """内容高于窗口才显示滚动条，否则藏起来，省得右边一条灰边。"""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        if _event is not None and getattr(_event, "width", None):
            self.canvas.itemconfigure(self.window, width=_event.width)
        self.canvas.update_idletasks()
        overflow = self.inner.winfo_reqheight() > self.canvas.winfo_height() + 4
        if overflow and not self.bar.winfo_ismapped():
            self.bar.pack(side="right", fill="y")
        elif not overflow and self.bar.winfo_ismapped():
            self.bar.pack_forget()

    def _drag_start(self, event):
        self.canvas.scan_mark(event.x, event.y)

    def _drag_move(self, event):
        self.canvas.scan_dragto(event.x, event.y, gain=1)

    def _wheel(self, event):
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except Exception:
            pass

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()

    def add(self, widget):
        widget.pack(fill="x", pady=(0, 8), padx=(0, 4))
        return widget


def set_console_title():
    try:
        ctypes.windll.kernel32.SetConsoleTitleW(APP_NAME)
    except Exception:
        pass


def main_gui(smoke=False):
    import tkinter as tk
    import tempfile

    ensure_rules_file()
    set_console_title()

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title(APP_NAME + " · 按类型归档，能预览能撤销")
            self.geometry("1140x780")
            self.minsize(1000, 680)
            self.configure(bg=BG)
            self.desks = default_desktops()
            self.chip_user = None
            self.chip_public = None
            self.chip_keep = None
            self.skip_days = tk.StringVar(value=str(RULES.get("keep_recent_days", 0)))
            self.plan = {}
            self.skipped = []
            self.roots = []
            self.dup_groups = []
            self.last_result = None
            self.last_started = None
            self.build()
            self.do_scan()

        # ---------- 组件 ----------
        def build(self):
            self.head()
            self.stats_row()
            self.toolrow()
            self.actions_row()
            self.list_area()
            self.footer()

        def actions_row(self):
            row = tk.Frame(self, bg=BG, padx=28)
            row.pack(fill="x", pady=(0, 4))
            self.ghost(row, "规则文件", self.do_open_rules).pack(side="left", padx=(0, 8))
            self.ghost(row, "查重", self.do_duplicates).pack(side="left", padx=(0, 8))
            self.ghost(row, "撤销历史", self.do_history).pack(side="left", padx=(0, 8))
            self.ghost(row, "导出报告", self.do_report).pack(side="left")
            tk.Label(row, text="规则改 rules.json，点「重新扫描」生效",
                     font=("Microsoft YaHei UI", 9), bg=BG, fg="#5b6577").pack(side="right")

        def head(self):
            bar = tk.Frame(self, bg=BG, padx=28)
            bar.pack(fill="x", pady=(18, 8))
            left = tk.Frame(bar, bg=BG)
            left.pack(side="left")
            tk.Label(left, text=APP_NAME, font=("Microsoft YaHei UI", 24, "bold"),
                     bg=BG, fg=TEXT).pack(anchor="w")
            tk.Label(left, text="桌面上的文件按类型归进文件夹 · 先看清单再动手 · 随时撤销",
                     font=("Microsoft YaHei UI", 11), bg=BG, fg=MUTED).pack(anchor="w", pady=(2, 0))
            pill = tk.Frame(bar, bg=SURFACE2, padx=12, pady=6)
            pill.pack(side="right", pady=6)
            tk.Label(pill, text="纯本地 · 不联网 · 纯标准库", font=("Microsoft YaHei UI", 9),
                     bg=SURFACE2, fg=MUTED).pack()

        def stats_row(self):
            row = tk.Frame(self, bg=BG, padx=24)
            row.pack(fill="x", pady=(6, 4))
            self.stat_total = self.stat_card(row, "待整理", "0", "个文件", ACCENT)
            self.stat_size = self.stat_card(row, "合计大小", "0 B", "", GOOD)
            self.stat_roots = self.stat_card(row, "扫描位置", "0", "处桌面", "#b189ff")
            self.stat_skip = self.stat_card(row, "保持不动", "0", "个文件", WARN)

        def stat_card(self, parent, title, value, unit, color):
            card = tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            card.pack(side="left", fill="x", expand=True, padx=(0, 10))
            inner = tk.Frame(card, bg=SURFACE, padx=14, pady=12)
            inner.pack(fill="both", expand=True)
            tk.Label(inner, text=title, font=("Microsoft YaHei UI", 9), bg=SURFACE,
                     fg=MUTED).pack(anchor="w")
            line = tk.Frame(inner, bg=SURFACE)
            line.pack(anchor="w", pady=(4, 0))
            number = tk.Label(line, text=value, font=("Microsoft YaHei UI", 19, "bold"),
                              bg=SURFACE, fg=color)
            number.pack(side="left")
            if unit:
                tk.Label(line, text="  " + unit, font=("Microsoft YaHei UI", 9),
                         bg=SURFACE, fg=MUTED).pack(side="left", pady=(6, 0))
            return number

        def toolrow(self):
            row = tk.Frame(self, bg=BG, padx=28, pady=12)
            row.pack(fill="x")
            chips = tk.Frame(row, bg=BG)
            chips.pack(side="left")
            self.chip_user = Chip(chips, "用户桌面", value=True, command=self.do_scan)
            self.chip_user.frame.pack(side="left", padx=(0, 8))
            self.chip_public = Chip(chips, "公共桌面", value=True, command=self.do_scan)
            self.chip_public.frame.pack(side="left", padx=(0, 8))
            self.chip_keep = Chip(chips, "快捷方式留在桌面", value=bool(RULES.get("keep_shortcuts")),
                                  command=self.do_scan)
            self.chip_keep.frame.pack(side="left", padx=(0, 16))

            days_box = tk.Frame(chips, bg=SURFACE2)
            days_box.pack(side="left")
            tk.Label(days_box, text="最近", font=("Microsoft YaHei UI", 10), bg=SURFACE2,
                     fg=MUTED).pack(side="left", padx=(10, 4), pady=6)
            entry = tk.Entry(days_box, textvariable=self.skip_days, width=3, font=("Consolas", 10),
                             bg=SURFACE2, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
                             justify="center")
            entry.pack(side="left")
            entry.bind("<Return>", lambda _e: self.do_scan())
            tk.Label(days_box, text="天内不动", font=("Microsoft YaHei UI", 10), bg=SURFACE2,
                     fg=MUTED).pack(side="left", padx=(4, 10), pady=6)

            btns = tk.Frame(row, bg=BG)
            btns.pack(side="right")
            self.ghost(btns, "撤销上一次", self.do_undo).pack(side="left", padx=(0, 8))
            self.ghost(btns, "重新扫描", self.do_scan).pack(side="left", padx=(0, 8))
            self.primary(btns, "开始整理", self.do_apply).pack(side="left")

        def ghost(self, parent, text, cmd):
            btn = tk.Button(parent, text=text, command=cmd, font=("Microsoft YaHei UI", 10),
                            bg=SURFACE2, fg=TEXT, activebackground="#26303f", activeforeground=TEXT,
                            relief="flat", bd=0, padx=16, pady=8, cursor="hand2")
            btn.bind("<Enter>", lambda _e: btn.configure(bg="#26303f"))
            btn.bind("<Leave>", lambda _e: btn.configure(bg=SURFACE2))
            return btn

        def primary(self, parent, text, cmd):
            btn = tk.Button(parent, text=text, command=cmd,
                            font=("Microsoft YaHei UI", 10, "bold"), bg=ACCENT, fg="#08101c",
                            activebackground="#7ab8ff", activeforeground="#08101c",
                            relief="flat", bd=0, padx=20, pady=8, cursor="hand2")
            btn.bind("<Enter>", lambda _e: btn.configure(bg="#7ab8ff"))
            btn.bind("<Leave>", lambda _e: btn.configure(bg=ACCENT))
            return btn

        def list_area(self):
            wrap = tk.Frame(self, bg=BG, padx=22)
            wrap.pack(fill="both", expand=True)
            self.column = ScrollColumn(wrap)
            self.column.outer.pack(fill="both", expand=True)

        def footer(self):
            bar = tk.Frame(self, bg=BG, padx=28)
            bar.pack(fill="x", pady=(10, 16))
            self.hint = tk.Label(bar, text="", font=("Microsoft YaHei UI", 10), bg=BG, fg=MUTED)
            self.hint.pack(side="left")
            tk.Label(bar, text="不覆盖 · 不删除 · 整理记录在 %LOCALAPPDATA%\\DesktopSorter\\logs",
                     font=("Microsoft YaHei UI", 9), bg=BG, fg="#5b6577").pack(side="right")

        # ---------- 动作 ----------
        def roots_now(self):
            chosen = []
            if self.chip_user and self.chip_user.get() and len(self.desks) >= 1:
                chosen.append(self.desks[0])
            if self.chip_public and self.chip_public.get() and len(self.desks) >= 2:
                chosen.append(self.desks[1])
            return chosen or self.desks

        def do_scan(self):
            try:
                days = int(self.skip_days.get() or "0")
            except ValueError:
                days = 0
            keep = bool(self.chip_keep and self.chip_keep.get())
            self.roots = self.roots_now()
            items, self.skipped = [], []
            for root in self.roots:
                got, skipped = scan(root, skip_recent_days=days, keep_shortcuts=keep)
                items.extend(got)
                self.skipped.extend(skipped)
            self.plan = make_plan(items, self.roots[0] if self.roots else "")
            self.render()
            total = sum(len(v) for v in self.plan.values())
            size = sum(i["size"] for v in self.plan.values() for i in v)
            self.hint.configure(text="已扫描 {} 处桌面，可整理 {} 个文件".format(len(self.roots), total))
            self.set_stats(total, size)

        def set_stats(self, total, size):
            self.stat_total.configure(text=str(total))
            self.stat_size.configure(text=human_size(size) if total else "0 B")
            self.stat_roots.configure(text=str(len(self.roots)))
            self.stat_skip.configure(text=str(len(self.skipped)))

        def render(self):
            self.column.clear()
            order = [name for name, _ in CATEGORIES] + [OTHER]
            shown_any = False
            for cat in order:
                bucket = self.plan.get(cat)
                if not bucket:
                    continue
                shown_any = True
                self.column.add(self.cat_card(cat, bucket))
            if not shown_any:
                self.column.add(self.empty_card())
            if self.skipped:
                self.column.add(self.skipped_card())
            self.column._sync()

        def cat_card(self, cat, bucket):
            color = cat_color(cat)
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            body = tk.Frame(card, bg=SURFACE)
            body.pack(fill="x")
            stripe = tk.Frame(body, bg=color, width=4)
            stripe.pack(side="left", fill="y")
            inner = tk.Frame(body, bg=SURFACE, padx=16, pady=12)
            inner.pack(side="left", fill="both", expand=True)

            top = tk.Frame(inner, bg=SURFACE)
            top.pack(fill="x")
            tk.Label(top, text=cat, font=("Microsoft YaHei UI", 14, "bold"),
                     bg=SURFACE, fg=TEXT).pack(side="left")
            tk.Label(top, text="  {} 个".format(len(bucket)), font=("Microsoft YaHei UI", 10),
                     bg=SURFACE, fg=color).pack(side="left", padx=(6, 0), pady=(3, 0))
            tk.Label(top, text=human_size(sum(i["size"] for i in bucket)) + "  ",
                     font=("Microsoft YaHei UI", 9), bg=SURFACE, fg=MUTED).pack(side="right")

            for item in bucket[:4]:
                tk.Label(inner, text=item["name"], font=("Consolas", 10), bg=SURFACE,
                         fg=MUTED, anchor="w").pack(fill="x", pady=(2, 0))
            if len(bucket) > 4:
                tk.Label(inner, text="…还有 {} 个".format(len(bucket) - 4), font=("Microsoft YaHei UI", 9),
                         bg=SURFACE, fg="#5b6577", anchor="w").pack(fill="x", pady=(2, 0))
            return card

        def empty_card(self):
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            inner = tk.Frame(card, bg=SURFACE, pady=34)
            inner.pack(fill="both", expand=True)
            tk.Label(inner, text="✓", font=("Microsoft YaHei UI", 30, "bold"),
                     bg=SURFACE, fg=GOOD).pack()
            tk.Label(inner, text="桌面根部是干净的，没有需要归档的文件",
                     font=("Microsoft YaHei UI", 11), bg=SURFACE, fg=MUTED).pack(pady=(6, 0))
            return card

        def skipped_card(self):
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            inner = tk.Frame(card, bg=SURFACE, padx=16, pady=12)
            inner.pack(fill="both", expand=True)
            tk.Label(inner, text="保持不动  {}".format(len(self.skipped)),
                     font=("Microsoft YaHei UI", 12, "bold"), bg=SURFACE, fg=WARN).pack(anchor="w")
            reasons = {}
            for _name, why in self.skipped:
                reasons[why] = reasons.get(why, 0) + 1
            text = "　·　".join("{} {}".format(count, why) for why, count in reasons.items())
            tk.Label(inner, text=text, font=("Microsoft YaHei UI", 9), bg=SURFACE,
                     fg=MUTED, anchor="w", justify="left", wraplength=980).pack(anchor="w", pady=(4, 0))
            return card

        def do_apply(self):
            total = sum(len(v) for v in self.plan.values())
            if not total:
                self.hint.configure(text="没有可整理的文件，桌面是干净的")
                return
            log_path, moves, failed = apply_plan(self.plan)
            self.last_started = datetime.datetime.now()
            self.last_result = (moves, failed)
            self.hint.configure(text="整理完成：动了 {} 个，记录已保存{}".format(
                len(moves), "，{} 个失败".format(len(failed)) if failed else ""))
            self.render_done(log_path, moves, failed)
            self.do_scan_quiet()

        def render_done(self, log_path, moves, failed):
            self.column.clear()
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            inner = tk.Frame(card, bg=SURFACE, padx=18, pady=16)
            inner.pack(fill="both", expand=True)
            tk.Label(inner, text="整理完成", font=("Microsoft YaHei UI", 16, "bold"),
                     bg=SURFACE, fg=GOOD).pack(anchor="w")
            tk.Label(inner, text="动了 {} 个文件{}".format(
                len(moves), "，{} 个没搬动".format(len(failed)) if failed else "，全部成功"),
                font=("Microsoft YaHei UI", 11), bg=SURFACE, fg=TEXT).pack(anchor="w", pady=(4, 8))
            buckets = {}
            for move in moves:
                cat = os.path.basename(os.path.dirname(move["dst"]))
                buckets[cat] = buckets.get(cat, 0) + 1
            for cat, count in buckets.items():
                tk.Label(inner, text="▸ {}/  {} 个".format(cat, count), font=("Microsoft YaHei UI", 10),
                         bg=SURFACE, fg=cat_color(cat)).pack(anchor="w")
            for name, why in failed[:6]:
                tk.Label(inner, text="✗ {}（{}）".format(name, why), font=("Microsoft YaHei UI", 9),
                         bg=SURFACE, fg=BAD).pack(anchor="w")
            tk.Label(inner, text="记录：{}".format(log_path), font=("Consolas", 9),
                     bg=SURFACE, fg="#5b6577").pack(anchor="w", pady=(10, 0))
            tk.Label(inner, text="不满意就点右上「撤销上一次」，全部原样搬回去。",
                     font=("Microsoft YaHei UI", 10), bg=SURFACE, fg=MUTED).pack(anchor="w", pady=(4, 0))
            self.column.add(card)

        def do_open_rules(self):
            path = ensure_rules_file()
            try:
                os.startfile(path)
            except OSError as exc:
                self.hint.configure(text="打不开规则文件：{}".format(exc))
                return
            self.hint.configure(text="规则文件已打开，改完保存再点「重新扫描」")

        def do_duplicates(self):
            items = []
            for root in self.roots:
                got, _sk = scan(root)
                items.extend(got)
            self.dup_groups = find_duplicates(items)
            self.column.clear()
            head = self.panel_card()
            inner = head["inner"]
            if not self.dup_groups:
                tk.Label(inner, text="没有重复文件", font=("Microsoft YaHei UI", 15, "bold"),
                         bg=SURFACE, fg=GOOD).pack(anchor="w")
                tk.Label(inner, text="按内容（sha256）比过一遍，桌面里没有完全相同的文件。",
                         font=("Microsoft YaHei UI", 10), bg=SURFACE, fg=MUTED).pack(anchor="w", pady=(4, 0))
                self.column.add(head["card"])
                self.column._sync()
                return
            extra = sum(len(g["items"]) - 1 for g in self.dup_groups)
            tk.Label(inner, text="找到 {} 组重复，多出 {} 份".format(len(self.dup_groups), extra),
                     font=("Microsoft YaHei UI", 15, "bold"), bg=SURFACE, fg=WARN).pack(anchor="w")
            tk.Label(inner, text="每组保留改动时间最早的一份，其余搬进「重复文件/」，不删除、可撤销。",
                     font=("Microsoft YaHei UI", 10), bg=SURFACE, fg=MUTED).pack(anchor="w", pady=(4, 10))
            self.primary(inner, "每组只留最早一份",
                         lambda: self.quarantine_now(self.dup_groups)).pack(anchor="w")
            self.column.add(head["card"])

            for group in self.dup_groups[:10]:
                card = tk.Frame(self.column.inner, bg=SURFACE,
                                highlightbackground=LINE, highlightthickness=1)
                box = tk.Frame(card, bg=SURFACE, padx=16, pady=10)
                box.pack(fill="x")
                tk.Label(box, text="{} KB · {} 份".format(max(1, group["size"] // 1024), len(group["items"])),
                         font=("Microsoft YaHei UI", 11, "bold"), bg=SURFACE, fg=TEXT).pack(anchor="w")
                for item in group["items"]:
                    mark = "留下" if item is group["items"][0] else "搬走"
                    color = GOOD if item is group["items"][0] else MUTED
                    tk.Label(box, text="{}  {}".format(mark, item["name"]), font=("Consolas", 10),
                             bg=SURFACE, fg=color).pack(anchor="w")
                self.column.add(card)
            if len(self.dup_groups) > 10:
                more = tk.Frame(self.column.inner, bg=BG)
                tk.Label(more, text="…还有 {} 组".format(len(self.dup_groups) - 10),
                         font=("Microsoft YaHei UI", 9), bg=BG, fg="#5b6577").pack(anchor="w")
                self.column.add(more)
            self.column._sync()
            self.hint.configure(text="查完 {} 个文件，{} 组重复".format(len(items), len(self.dup_groups)))

        def panel_card(self):
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            inner = tk.Frame(card, bg=SURFACE, padx=18, pady=16)
            inner.pack(fill="both", expand=True)
            return {"card": card, "inner": inner}

        def quarantine_now(self, groups):
            self.last_started = datetime.datetime.now()
            log_path, moves, failed = quarantine_duplicates(groups)
            self.last_result = (moves, failed)
            self.render_done(log_path or "（没有移动）", moves, failed)
            self.do_scan_quiet()
            self.hint.configure(text="重复清理完成：搬走 {} 个".format(len(moves)))

        def do_history(self):
            logs = list_logs()
            win = tk.Toplevel(self)
            win.title("撤销历史")
            win.configure(bg=BG)
            win.geometry("780x460")
            tk.Label(win, text="撤销历史", font=("Microsoft YaHei UI", 16, "bold"),
                     bg=BG, fg=TEXT).pack(anchor="w", padx=20, pady=(16, 2))
            tk.Label(win, text="选一份记录点撤销，那一次移动的文件会全部搬回原位。",
                     font=("Microsoft YaHei UI", 9), bg=BG, fg=MUTED).pack(anchor="w", padx=20)
            box = tk.Frame(win, bg=BG)
            box.pack(fill="both", expand=True, padx=20, pady=12)
            if not logs:
                tk.Label(box, text="还没有整理记录", font=("Microsoft YaHei UI", 11),
                         bg=BG, fg=MUTED).pack(anchor="w")
                return
            for row in logs[:12]:
                line = tk.Frame(box, bg=SURFACE)
                line.pack(fill="x", pady=3)
                tk.Label(line, text=row["time"].strftime("%m-%d %H:%M"), font=("Consolas", 10),
                         bg=SURFACE, fg=TEXT, width=12, anchor="w").pack(side="left", padx=(12, 6), pady=9)
                kind = "重复清理" if row["kind"] == "duplicates" else "整理"
                tk.Label(line, text="{}　{} 个文件".format(kind, row["count"]),
                         font=("Microsoft YaHei UI", 10), bg=SURFACE, fg=MUTED).pack(side="left")
                self.ghost(line, "撤销这份",
                           lambda p=row["path"]: self.undo_from_history(p, win)).pack(side="right", padx=10, pady=6)

        def undo_from_history(self, path, win):
            restored, failed = undo_log(path)
            win.destroy()
            self.hint.configure(text="已撤销：搬回 {} 个{}".format(
                len(restored), "，{} 个失败".format(len(failed)) if failed else ""))
            self.do_scan()

        def do_report(self):
            moves, failed = self.last_result or ([], [])
            if not moves:
                path = latest_log()
                if path:
                    try:
                        with open(path, encoding="utf-8") as f:
                            moves = json.load(f).get("moves", [])
                    except (OSError, ValueError):
                        moves = []
            started = self.last_started or datetime.datetime.now()
            out = write_report(moves, failed, started, groups=self.dup_groups or None)
            self.hint.configure(text="报告已保存：{}".format(out))

        def do_undo(self):
            path = latest_log()
            if not path:
                self.hint.configure(text="没有找到整理记录")
                return
            restored, failed = undo_log(path)
            self.column.clear()
            card = tk.Frame(self.column.inner, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            inner = tk.Frame(card, bg=SURFACE, padx=18, pady=16)
            inner.pack(fill="both", expand=True)
            tk.Label(inner, text="已撤销", font=("Microsoft YaHei UI", 16, "bold"),
                     bg=SURFACE, fg=GOOD).pack(anchor="w")
            tk.Label(inner, text="搬回 {} 个文件{}".format(
                len(restored), "，{} 个没搬回".format(len(failed)) if failed else "，全部归位"),
                font=("Microsoft YaHei UI", 11), bg=SURFACE, fg=TEXT).pack(anchor="w", pady=(4, 8))
            for back in restored[:8]:
                tk.Label(inner, text="← {}".format(back), font=("Consolas", 9), bg=SURFACE,
                         fg=MUTED).pack(anchor="w")
            if len(restored) > 8:
                tk.Label(inner, text="…还有 {} 个".format(len(restored) - 8),
                         font=("Microsoft YaHei UI", 9), bg=SURFACE, fg="#5b6577").pack(anchor="w")
            for path_, why in failed[:6]:
                tk.Label(inner, text="✗ {}（{}）".format(path_, why), font=("Microsoft YaHei UI", 9),
                         bg=SURFACE, fg=BAD).pack(anchor="w")
            self.column.add(card)
            self.hint.configure(text="已撤销上一次整理")
            self.do_scan_quiet()

        def do_scan_quiet(self):
            keep = bool(self.chip_keep and self.chip_keep.get())
            items = []
            for root in self.roots:
                got, _ = scan(root, keep_shortcuts=keep)
                items.extend(got)
            self.plan = make_plan(items, self.roots[0] if self.roots else "")
            self.set_stats(sum(len(v) for v in self.plan.values()),
                           sum(i["size"] for v in self.plan.values() for i in v))

    app = App()
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")
    if os.path.exists(icon_path):
        try:
            app.iconbitmap(icon_path)
        except Exception:
            pass

    if smoke:
        # 只在临时目录里跑一遍界面动作，验证按钮不会炸、不碰真桌面
        tmp = tempfile.mkdtemp(prefix="uitest_")
        global LOG_DIR
        LOG_DIR = os.path.join(tmp, "_logs")
        for name in ("a.png", "b.pdf", "c.zip", "d.lnk"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write("x")
        app.withdraw()
        app.desks = [tmp]
        app.do_scan()
        ok_scan = sum(len(v) for v in app.plan.values()) == 4
        print("SMOKE  扫描出 4 个 {}".format("PASS" if ok_scan else "FAIL"))
        app.do_apply()
        moved = len([n for n in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, n))])
        print("SMOKE  整理后生成分类文件夹 {}".format("PASS" if moved >= 3 else "FAIL"))
        app.do_undo()
        back = len([n for n in os.listdir(tmp) if os.path.isfile(os.path.join(tmp, n))])
        print("SMOKE  撤销后文件回到根部（{} 个）{}".format(back, "PASS" if back == 4 else "FAIL"))
        app.destroy()
        shutil.rmtree(tmp, ignore_errors=True)
        return 0

    app.mainloop()
    return 0


# ---------------- 入口 ----------------

def main_cli(mode):
    roots = default_desktops()
    keep_shortcuts = "--keep-shortcuts" in sys.argv
    if mode == "--scan":
        items, skipped = [], []
        for root in roots:
            got, sk = scan(root, keep_shortcuts=keep_shortcuts)
            items.extend(got)
            skipped.extend(sk)
        print(summary_text(make_plan(items, roots[0] if roots else ""), skipped, roots))
        return 0
    if mode == "--apply":
        items, skipped = [], []
        for root in roots:
            got, sk = scan(root, keep_shortcuts=keep_shortcuts)
            items.extend(got)
            skipped.extend(sk)
        if not items:
            print("桌面没有可整理的文件。")
            return 0
        log_path, moves, failed = apply_plan(make_plan(items, roots[0] if roots else ""))
        print("移动 {} 个，失败 {} 个".format(len(moves), len(failed)))
        print("记录：{}".format(log_path))
        for name, why in failed:
            print("  失败 {}（{}）".format(name, why))
        return 0
    if mode == "--dups":
        items = []
        for root in roots:
            got, _sk = scan(root, keep_shortcuts=keep_shortcuts)
            items.extend(got)
        groups = find_duplicates(items)
        if not groups:
            print("没有重复文件（比了 {} 个文件的内容）".format(len(items)))
            return 0
        print("找到 {} 组重复，多出 {} 份：".format(
            len(groups), sum(len(g["items"]) - 1 for g in groups)))
        for group in groups:
            print("  {} KB × {} 份".format(max(1, group["size"] // 1024), len(group["items"])))
            for item in group["items"]:
                print("    - {}（{}）".format(item["name"], datetime.datetime.fromtimestamp(
                    item["mtime"]).strftime("%m-%d %H:%M")))
        return 0
    if mode == "--undo":
        path = latest_log()
        if not path:
            print("没有整理记录。")
            return 1
        restored, failed = undo_log(path)
        print("搬回 {} 个，失败 {} 个".format(len(restored), len(failed)))
        return 0
    return 2


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        sys.exit(main_gui(smoke=True))
    for flag in ("--scan", "--apply", "--undo", "--dups"):
        if flag in sys.argv:
            sys.exit(main_cli(flag))
    sys.exit(main_gui())
