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
            desc = (s.get("description") or "（无描述）")[:60].replace("|", "｜")
            lines.append(
                f"| {s.get('name', s['folder'])} | {s.get('category', '其他')} "
                f"| {icon.get(s['health'], '⚪')} | {s.get('skill_md_bytes', 0)} B "
                f"| {desc} |")
        Path(args.md).write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
