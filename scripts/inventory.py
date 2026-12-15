#!/usr/bin/env python3
"""Muse 技能盘点脚本（只读，零第三方依赖）。

扫描技能目录，解析每个 SKILL.md 的 frontmatter，输出结构化 JSON 与
Markdown 报告。不修改任何文件；使用频率等查不到的数据一律标 unknown，
绝不根据文件大小或修改时间编造。
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DIRS = ["/opt/muse/skills", "~/workspace/custom-skills"]

CATEGORIES = [
    ("技能管理", ["技能管理", "盘点", "skill-manager", "技能中心"]),
    ("视频制作", ["视频", "video", "剪辑", "动画", "film", "podcast", "播客"]),
    ("图片设计", ["图片", "图像", "生图", "写真", "设计", "image", "photo", "poster", "avatar", "头像"]),
    ("AI 创作", ["写作", "文案", "提示词", "prompt", "创作", "小说", "剧本", "writing"]),
    ("信息搜索", ["搜索", "调研", "research", "search", "抓取", "爬虫", "新闻", "reader", "阅读"]),
    ("社交媒体", ["推特", "twitter", "小红书", "抖音", "微博", "发帖", "social", "xkit", "x-post"]),
    ("办公效率", ["邮件", "email", "日历", "calendar", "文档", "document", "表格", "会议", "meeting", "笔记", "办公", "scheduling", "日程"]),
    ("编程开发", ["代码", "编程", "开发", "github", "code", "debug", "部署", "connector", "连接器"]),
    ("自动化", ["定时", "自动", "cron", "监控", "提醒", "桥接", "bridge", "patrol", "巡查", "proactive", "主动"]),
    ("生活服务", ["购物", "shopping", "外卖", "food", "groceries", "机票", "flight", "酒店", "hotel", "餐厅", "restaurant", "健康", "health", "健身", "fitness", "旅行", "trip", "travel", "ticket", "票"]),
]

def _load_intro_zh():
    path = Path(__file__).resolve().parent.parent / "references" / "intro-zh.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


INTRO_ZH = _load_intro_zh()


def _load_source_urls():
    path = Path(__file__).resolve().parent.parent / "references" / "source-urls.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


SOURCE_URLS = _load_source_urls()

KEY_HINTS = ["api key", "api_key", "token", "密钥", "付费", "订阅", "收费"]


def parse_frontmatter(text):
    """解析 SKILL.md 头部 --- 包裹的简单 YAML（只取 name/description）。"""
    meta = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    block = text[3:end]
    current = None
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if m:
            current = m.group(1).strip()
            meta[current] = m.group(2).strip().strip("'\"")
        elif current and line.startswith((" ", "\t")):
            meta[current] = (meta[current] + " " + line.strip()).strip()
    return meta


def guess_category(name, description):
    haystack = f"{name} {description}".lower()
    for category, keywords in CATEGORIES:
        if any(k.lower() in haystack for k in keywords):
            return category
    return "其他"


def scan_dir(root):
    root = Path(root).expanduser()
    skills = []
    if not root.is_dir():
        return skills, f"目录不存在：{root}"
    for skill_md in sorted(root.glob("*/SKILL.md")):
        folder = skill_md.parent
        try:
            text = skill_md.read_text(encoding="utf-8", errors="replace")
            stat = skill_md.stat()
        except OSError as exc:
            skills.append({
                "folder": folder.name, "path": str(folder),
                "error": str(exc), "health": "unknown",
            })
            continue
        meta = parse_frontmatter(text)
        name = meta.get("name") or folder.name
        description = meta.get("description", "")
        if not description:
            # 系统技能常无 frontmatter：用首个标题后的第一段正文兜底
            body = re.sub(r"^---.*?\n---", "", text, flags=re.S)
            for para in body.split("\n\n"):
                para = para.strip()
                if para and not para.startswith("#"):
                    description = re.sub(r"\s+", " ", para)[:200]
                    break
        skills.append({
            "name": name,
            "folder": folder.name,
            "path": str(folder),
            "source_dir": str(root),
            "description": description,
            "category": guess_category(name, description),
            "skill_md_bytes": stat.st_size,
            "skill_md_modified": datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc).isoformat(),
            "has_scripts": (folder / "scripts").is_dir(),
            "has_references": (folder / "references").is_dir(),
            "has_templates": (folder / "templates").is_dir(),
            "mentions_key_or_payment": any(
                k in description.lower() for k in KEY_HINTS),
            "source_type": "custom" if "custom-skills" in str(root) else "system",
            "intro": re.split(r"[。！？.!?]", description)[0][:80] if description else "",
            "intro_zh": INTRO_ZH.get(name, ""),
            "source_url": SOURCE_URLS.get(name, ""),
            "call_example": f"用 ${name} 帮我处理一下",
            # 仅为说明文件字节数的粗略量级，不是实际 Token 消耗
            "context_size_hint_bytes": stat.st_size,
            "frontmatter_ok": bool(meta.get("name") and description),
            # 查不到就标 unknown，不编造
            "last_used": "unknown",
            "use_count": "unknown",
        })
    return skills, None


def mark_health(skills):
    """四色体检：只用可核实信号，每条标记带原因。"""
    by_name = {}
    for s in skills:
        by_name.setdefault(s.get("name", s["folder"]).lower(), []).append(s)

    for s in skills:
        reasons = []
        level = "green"
        dupes = by_name.get(s.get("name", s["folder"]).lower(), [])
        if len(dupes) > 1:
            level = "orange"
            others = [d["path"] for d in dupes if d is not s]
            reasons.append(f"同名技能重复，另见：{', '.join(others)}")
        if not s.get("description"):
            if level == "green":
                level = "yellow"
            reasons.append("SKILL.md 无描述信息，用途不明，建议补描述")
        if s.get("skill_md_bytes", 0) > 20000:
            if level == "green":
                level = "yellow"
            reasons.append(
                f"说明文件较大（{s['skill_md_bytes']} 字节），"
                "注意上下文开销（文件大小不等于实际 Token 消耗）")
        s["health"] = level
        s["health_reasons"] = reasons
    return skills


OVERLAP_GROUPS = [
    ("视频生成/提示词", ["视频", "video", "seedance", "动画"]),
    ("X 内容读取", ["x-post", "xkit", "twitter", "推特"]),
    ("X 稿件写作", ["drafting", "仿写", "项目介绍", "清单改写"]),
    ("图片提示词", ["写真", "反推", "生图", "image"]),
]


def overlap_candidates(skills):
    """同主题多技能只列为重叠候选供人工确认，不自动判重复。"""
    groups = []
    for label, keywords in OVERLAP_GROUPS:
        members = [s["name"] for s in skills
                   if s.get("source_type") == "custom"
                   and any(k in f"{s['name']} {s.get('description','')}".lower()
                           for k in keywords)]
        if len(members) > 1:
            groups.append({"topic": label, "skills": members})
    return groups


def scan_extras():
    """原帖要求一并盘点：开源项目、脚本、定时任务、全局规则（只报名称/数量）。"""
    ws = Path("~/workspace").expanduser()
    projects = sorted(d.name for d in ws.iterdir()
                      if d.is_dir() and (d / ".git").exists()) if ws.is_dir() else []
    cron_dir = ws / "cron.d"
    crons = []
    if cron_dir.is_dir():
        for sub in sorted(cron_dir.iterdir()):
            if sub.is_dir() and not sub.name.startswith("_"):
                crons.extend(f"{sub.name}/{f.name}" for f in sorted(sub.iterdir())
                             if f.is_file())
    rules = [name for name in ("AGENTS.md", "SOUL.md", "USER.md", "MEMORY.md")
             if (Path("~").expanduser() / name).exists()]
    return {"git_projects": projects, "cron_jobs": crons,
            "global_rule_files": rules}


def main():
    parser = argparse.ArgumentParser(description="Muse 技能只读盘点")
    parser.add_argument("--dir", action="append", default=[],
                        help="额外扫描的技能目录，可多次传入")
    parser.add_argument("--json", default="", help="JSON 输出路径")
    parser.add_argument("--md", default="", help="Markdown 报告输出路径")
    args = parser.parse_args()

    dirs = DEFAULT_DIRS + args.dir
    all_skills, warnings = [], []
    for d in dirs:
        skills, warn = scan_dir(d)
        all_skills.extend(skills)
        if warn:
            warnings.append(warn)

    all_skills = mark_health(all_skills)
    summary = {
        "total": len(all_skills),
        "by_category": {},
        "by_health": {},
        "scanned_dirs": [str(Path(d).expanduser()) for d in dirs],
        "warnings": warnings,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "last_used/use_count 无调用记录来源时为 unknown，未做任何估算",
    }
    for s in all_skills:
        summary["by_category"][s.get("category", "其他")] = \
            summary["by_category"].get(s.get("category", "其他"), 0) + 1
        summary["by_health"][s["health"]] = \
            summary["by_health"].get(s["health"], 0) + 1

    summary["overlap_candidates"] = overlap_candidates(all_skills)
    summary["extras"] = scan_extras()
    summary["custom_total"] = sum(1 for s in all_skills
                                  if s.get("source_type") == "custom")
    summary["system_total"] = summary["total"] - summary["custom_total"]
    payload = {"summary": summary, "skills": all_skills}
    if args.json:
        Path(args.json).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8")
    if args.md:
        lines = [
            "# Muse 技能盘点报告", "",
            f"- 技能总数：{summary['total']}",
            f"- 健康分布：{summary['by_health']}",
            f"- 分类分布：{summary['by_category']}",
            "- 使用频率：无调用记录来源，标未知，未编造", "",
            "| 技能 | 分类 | 健康 | 说明文件 | 一句话介绍 |",
            "|---|---|---|---|---|",
        ]
        icon = {"green": "🟢", "yellow": "🟡", "orange": "🟠",
                "red": "🔴", "unknown": "⚪"}
        for s in all_skills:
            desc = (s.get("intro_zh") or s.get("description") or "（无描述）")[:60].replace("|", "｜")
            lines.append(
                f"| {s.get('name', s['folder'])} | {s.get('category', '其他')} "
                f"| {icon.get(s['health'], '⚪')} | {s.get('skill_md_bytes', 0)} B "
                f"| {desc} |")
        lines += ["", "## 功能重叠候选（人工确认，不自动判重复）", ""]
        for g in summary["overlap_candidates"]:
            lines.append(f"- {g['topic']}：{', '.join(g['skills'])}")
        lines += ["", "## 自定义技能调用示例（一键复制）", ""]
        for s in all_skills:
            if s.get("source_type") == "custom":
                lines.append(f"- {s['name']}：`{s['call_example']}`")
        lines += ["", "## 附带盘点", "",
                  f"- Git 项目：{', '.join(summary['extras']['git_projects']) or '无'}",
                  f"- 定时任务文件：{len(summary['extras']['cron_jobs'])} 个",
                  f"- 全局规则文件：{', '.join(summary['extras']['global_rule_files'])}"]
        Path(args.md).write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
