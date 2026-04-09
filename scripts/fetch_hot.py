# -*- coding: utf-8 -*-
"""
热点聚合脚本 v2.0
支持数据源：微博热搜、36氪RSS、IT之家、机器之心、HackerNews、TechCrunch AI
支持关键词过滤、分类、时间跨度、双语、输出HTML
配置文件：config.json（与本脚本同目录）
CLI参数可覆盖配置文件值
"""
import json
import re
import sys
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

# ── 配置加载 ───────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent          # .../scripts/
SKILL_DIR  = SCRIPT_DIR.parent               # .../hot-trends/
DEFAULT_CFG = SKILL_DIR / "config.json"


def load_config(path=None):
    cfg_path = Path(path) if path else DEFAULT_CFG
    if cfg_path.exists():
        with open(cfg_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def merge_args(cfg, args):
    if "--keywords" in args:
        idx = args.index("--keywords")
        cfg["keywords_cli"] = [k.strip() for k in args[idx + 1].split(",") if k.strip()]
    if "--prefix" in args:
        idx = args.index("--prefix")
        cfg["output"] = dict(cfg.get("output", {}), title_prefix=args[idx + 1])
    if "--max" in args:
        idx = args.index("--max")
        cfg["output"] = dict(cfg.get("output", {}), max_per_section=int(args[idx + 1]))
    cfg["_json"] = "--json" in args
    return cfg


# ── 数据源抓取 ─────────────────────────────────────────────

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}

def _is_within_timespan(pubdate_str, cutoff):
    """检查发布时间是否在时间跨度内"""
    if not cutoff or not pubdate_str:
        return True
    try:
        pub_dt = parsedate_to_datetime(pubdate_str)
        if pub_dt.tzinfo:
            pub_dt = pub_dt.astimezone().replace(tzinfo=None)
        return pub_dt >= cutoff
    except Exception:
        return True  # 解析失败不过滤


def fetch_weibo(cfg):
    """微博热搜 - 实时热榜，无时间过滤"""
    url = cfg["sources"]["weibo"]["url"]
    max_n = cfg["sources"]["weibo"].get("max", 50)
    headers = {**HEADERS, "Referer": "https://weibo.com", "Accept": "application/json"}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = []
    for i, entry in enumerate(data.get("data", {}).get("realtime", [])[:max_n], 1):
        word = entry.get("word", "")
        title = word.strip().lstrip("#").rstrip("#")
        items.append({
            "rank": i, "title": title, "source": "微博",
            "label": entry.get("label_name", ""),
            "label_color": entry.get("icon_desc_color", ""),
            "url": f"https://s.weibo.com/weibo?q={urllib.parse.quote(word)}",
            "hot_value": entry.get("num", 0),
        })
    return items


def _fetch_rss(url, source_name, max_n, cutoff):
    """通用RSS抓取，支持时间过滤"""
    headers = {**HEADERS, "Accept": "application/rss+xml, application/xml, text/xml, */*"}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
    root = ET.fromstring(raw)
    channel = root.find("channel")
    items = []
    for item_el in (channel.findall("item") if channel is not None else root.findall(".//item")):
        if len(items) >= max_n:
            break
        title = (item_el.findtext("title") or "").strip()
        link  = (item_el.findtext("link")  or "").strip()
        desc  = re.sub(r"<[^>]+>", "", item_el.findtext("description") or "").strip()
        desc  = re.sub(r"\s+", " ", desc)[:300]
        pubdate_str = item_el.findtext("pubDate") or ""
        if not _is_within_timespan(pubdate_str, cutoff):
            continue
        items.append({
            "rank": len(items) + 1, "title": title, "source": source_name,
            "label": "", "label_color": "",
            "url": link, "summary": desc[:120], "pubdate": pubdate_str,
        })
    return items


def fetch_36kr(cfg):
    """36氪RSS"""
    url = cfg["sources"]["36kr"]["url"]
    max_n = cfg["sources"]["36kr"].get("max", 20)
    time_span = cfg.get("time_span_hours", 0)
    cutoff = datetime.now() - timedelta(hours=time_span) if time_span > 0 else None
    return _fetch_rss(url, "36氪", max_n, cutoff)


def fetch_ithome(cfg):
    """IT之家RSS - 中文科技综合源，AI相关内容较多"""
    url = cfg["sources"]["ithome"]["url"]
    max_n = cfg["sources"]["ithome"].get("max", 30)
    time_span = cfg.get("time_span_hours", 0)
    cutoff = datetime.now() - timedelta(hours=time_span) if time_span > 0 else None
    return _fetch_rss(url, "IT之家", max_n, cutoff)


def fetch_jiqizhixin(cfg):
    """机器之心RSS - AI垂直媒体，更新频率低，不做时间过滤"""
    url = cfg["sources"]["jiqizhixin"]["url"]
    max_n = cfg["sources"]["jiqizhixin"].get("max", 20)
    items = _fetch_rss(url, "机器之心", max_n, None)  # 不过滤时间
    for item in items:
        item["_skip_kw_filter"] = True
    return items


def fetch_hackernews(cfg):
    """HackerNews - 通过Algolia API搜索关键词相关文章"""
    keywords = cfg.get("keywords_cli") or cfg.get("keywords", [])
    max_n = cfg["sources"]["hackernews"].get("max", 15)
    time_span = cfg.get("time_span_hours", 0)
    # HN至少搜30天，避免内容太少
    hn_hours = max(time_span, 720) if time_span > 0 else 0
    # 用关键词搜索
    all_items = []
    query_kws = [k for k in keywords if len(k) > 1][:5]
    if not query_kws:
        query_kws = ["AI", "Agent"]
    for kw in query_kws:
        try:
            api_url = f"https://hn.algolia.com/api/v1/search?query={urllib.parse.quote(kw)}&tags=story&hitsPerPage={max_n}"
            req = urllib.request.Request(api_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for hit in data.get("hits", []):
                title = hit.get("title", "")
                url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID','')}"
                points = hit.get("points", 0)
                created = hit.get("created_at", "")
                # 去重
                if any(it["url"] == url for it in all_items):
                    continue
                all_items.append({
                    "rank": 0, "title": title, "source": "HackerNews",
                    "label": "", "label_color": "",
                    "url": url, "summary": f"▲ {points} points",
                    "pubdate": created,
                    "_skip_kw_filter": True,
                })
        except Exception:
            continue
    # 时间过滤
    if hn_hours > 0:
        cutoff = datetime.now().astimezone() - timedelta(hours=hn_hours)
        filtered = []
        for item in all_items:
            created = item.get("pubdate", "")
            if created:
                try:
                    pub_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    if pub_dt.astimezone() < cutoff:
                        continue
                except Exception:
                    pass
            filtered.append(item)
        all_items = filtered
    all_items = all_items[:max_n]
    for i, item in enumerate(all_items):
        item["rank"] = i + 1
    return all_items


def fetch_techcrunch(cfg):
    """TechCrunch AI RSS - 英文AI垂直源，不做关键词过滤（全量AI内容）"""
    url = cfg["sources"]["techcrunch"]["url"]
    max_n = cfg["sources"]["techcrunch"].get("max", 10)
    time_span = cfg.get("time_span_hours", 0)
    cutoff = datetime.now() - timedelta(hours=time_span) if time_span > 0 else None
    items = _fetch_rss(url, "TechCrunch", max_n, cutoff)
    for item in items:
        item["_skip_kw_filter"] = True
    return items


# ── 数据源注册表 ──────────────────────────────────────────
SOURCE_FETCHERS = {
    "weibo":        ("微博热搜",   fetch_weibo),
    "36kr":         ("36氪",       fetch_36kr),
    "ithome":       ("IT之家",     fetch_ithome),
    "jiqizhixin":   ("机器之心",   fetch_jiqizhixin),
    "hackernews":   ("HackerNews", fetch_hackernews),
    "techcrunch":   ("TechCrunch", fetch_techcrunch),
}


# ── 过滤与分类 ─────────────────────────────────────────────

def filter_by_keywords(items, keywords):
    if not keywords:
        return items
    return [
        item for item in items
        if item.get("_skip_kw_filter")
        or any(kw.lower() in (item.get("title", "") + " " + item.get("summary", "")).lower()
           for kw in keywords)
    ]


def classify_by_label(item, cfg):
    source = item.get("source", "")
    title  = item.get("title", "")
    summary = item.get("summary", "")
    clf    = cfg.get("classification", {})
    ai_kw     = clf.get("ai_kw", [])
    finance_kw = clf.get("finance_kw", [])
    tech_kw   = clf.get("tech_kw", [])

    # AI垂直源直接归AI板块
    ai_sources = {"机器之心", "HackerNews", "TechCrunch"}
    if source in ai_sources:
        # 但如果有明显融资关键词，归投融资
        text = title + summary
        if any(k in text for k in finance_kw):
            return "投融资"
        return "AI最前沿"

    title_lower = title.lower()
    text = title + summary

    # 36氪 / IT之家 分类逻辑
    if source in ("36氪", "IT之家"):
        if any(k in title_lower for k in ai_kw):
            return "AI最前沿"
        if any(k in text for k in finance_kw):
            return "投融资"
        if any(k in text for k in tech_kw):
            return "科技产品"
        return "大公司/事件"

    # 微博按标签分类
    if source == "微博":
        label = item.get("label", "")
        flag_map = {
            "电影": "影视娱乐", "剧集": "影视娱乐", "综艺": "综艺娱乐", "演出": "综艺娱乐",
            "汽车": "科技产品", "体育": "体育", "游戏": "游戏",
        }
        if label in flag_map:
            return flag_map[label]
        return "综合热点"

    return "AI最前沿"


# ── 双语翻译映射 ──────────────────────────────────────────

SECTION_EN = {
    "AI最前沿": "AI Frontier",
    "投融资": "Investment & Finance",
    "科技产品": "Tech & Products",
    "大公司/事件": "Companies & Events",
    "影视娱乐": "Film & Entertainment",
    "综艺娱乐": "Variety & Shows",
    "体育": "Sports",
    "游戏": "Gaming",
    "综合热点": "Trending",
}

SOURCE_EN = {
    "微博": "Weibo", "36氪": "36Kr", "IT之家": "ITHome",
    "机器之心": "JiQiZhiXin", "HackerNews": "HackerNews", "TechCrunch": "TechCrunch",
}


# ── 标题自动生成 ──────────────────────────────────────────

def auto_title_prefix(keywords):
    """从关键词列表自动生成标题前缀，如 ['Agent','AI Agent','MCP','A2A','智能体']
    → 'AI·Agent·MCP'
    规则：
    1. 去重：短词是长词子串时只保留长词（'Agent' ⊂ 'AI Agent' → 保留后者）
    2. 最多3个词，用·连接
    3. 优先保留含 AI/智能 的词
    """
    if not keywords:
        return "热点"
    # 优先级：含AI/智能/大模型的词排前面
    priority_kw = ["ai", "智能", "大模型", "agent", "gpt", "mcp"]
    ranked = sorted(keywords,
                    key=lambda k: -max(1 if p in k.lower() else 0 for p in priority_kw))
    # 去重：短词是长词子串 → 只保留长词
    kept = []
    for kw in ranked:
        kw_lower = kw.lower()
        # 跳过品牌/产品名（龙虾、OpenClaw 等）
        if kw_lower in ("龙虾", "openclaw"):
            continue
        # 检查是否被已保留的词包含
        is_substring = any(kw_lower in k.lower() for k in kept)
        # 检查已保留的词是否是当前词的子串（需要替换）
        replace_idx = None
        for i, k in enumerate(kept):
            if k.lower() in kw_lower and len(k) < len(kw):
                replace_idx = i
                break
        if replace_idx is not None:
            kept[replace_idx] = kw
        elif not is_substring:
            kept.append(kw)
        if len(kept) >= 3:
            break
    return "·".join(kept) if kept else "热点"


# ── HTML生成 ──────────────────────────────────────────────

def build_html(all_items, cfg):
    raw_prefix     = cfg.get("output", {}).get("title_prefix", "auto")
    keywords       = cfg.get("keywords_cli") or cfg.get("keywords", [])
    title_prefix   = auto_title_prefix(keywords) if raw_prefix == "auto" else raw_prefix
    max_per_sec    = cfg.get("output", {}).get("max_per_section", 10)
    keywords       = cfg.get("keywords_cli") or cfg.get("keywords", [])
    bilingual      = cfg.get("bilingual", False)
    date_str       = datetime.now().strftime("%Y年%m月%d日")
    date_en        = datetime.now().strftime("%B %d, %Y")
    output_dir_cfg = cfg.get("output", {}).get("dir", str(SKILL_DIR.parent / "output"))

    # 分类
    sections = {}
    for item in all_items:
        sec = classify_by_label(item, cfg)
        sections.setdefault(sec, []).append(item)

    # 排除不需要的板块
    exclude = cfg.get("exclude_sections", [])
    sections = {k: v for k, v in sections.items() if k not in exclude}

    # 数据说明
    kw_display = " · ".join(f"「{k}」" for k in keywords) if keywords else "全量热点"
    # 数据来源描述（动态读取启用的源）
    src_descs = []
    src_cfg = cfg.get("sources", {})
    for key, (label, _) in SOURCE_FETCHERS.items():
        if src_cfg.get(key, {}).get("enabled", False):
            src_descs.append(f"{label} / {SOURCE_EN.get(label, label)}" if bilingual else label)
    src_str = " · ".join(src_descs)

    # 时间跨度描述
    time_span = cfg.get("time_span_hours", 0)
    time_desc = f"{'近 ' if not bilingual else 'Last '}{time_span}{' 小时' if not bilingual else ' hours'}" if time_span > 0 else ("全部时间 / All time" if bilingual else "全部时间")

    data_note = f"""<div style="background:#fff;border-radius:12px;padding:18px 20px;margin-bottom:16px;box-shadow:0 1px 4px rgba(0,0,0,0.06);">
  <div style="font-size:13px;font-weight:600;color:#1a1a2e;margin-bottom:10px;">{'数据说明 / Data Notes' if bilingual else '数据说明'}</div>
  <div style="font-size:12px;color:#666;line-height:1.8;">
    <p style="margin:0 0 6px;"><strong>{'搜索来源 / Sources' if bilingual else '搜索来源'}：</strong>{src_str}</p>
    <p style="margin:0 0 6px;"><strong>{'时间跨度 / Time Span' if bilingual else '时间跨度'}：</strong>{time_desc}</p>
    <p style="margin:0 0 6px;"><strong>{'关键词筛选 / Keywords' if bilingual else '关键词筛选'}：</strong>{kw_display}</p>
    <p style="margin:0 0 6px;"><strong>{'免责声明 / Disclaimer' if bilingual else '免责声明'}：</strong>{'本文内容均来自公开网络，仅供信息参考，不代表本平台观点' if not bilingual else 'Content sourced from public networks for informational purposes only. Views expressed do not represent this platform.'}</p>
    <p style="margin:0;color:#999;">{'生成时间' if not bilingual else 'Generated'}：{date_str}{' / ' + date_en if bilingual else ''} | {'技术驱动' if not bilingual else 'Powered by'}：OpenClaw + 龙虾AI</p>
  </div>
</div>"""

    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title_prefix}每日热点速览 {date_str}</title>
</head>
<body style="font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:680px;margin:0 auto;padding:20px 16px 40px;background:#f7f8fa;color:#1a1a1a;line-height:1.7;font-size:15px;">

<!-- 顶部标题区 -->
<div style="text-align:center;margin-bottom:16px;padding:24px 16px;background:#fff;border-radius:12px;box-shadow:0 1px 4px rgba(0,0,0,0.06);">
  <div style="font-size:22px;font-weight:700;color:#1a1a2e;margin:0 0 6px;">{title_prefix}{'每日热点速览 / Daily Hot Trends' if bilingual else '每日热点速览'}</div>
  <div style="color:#888;font-size:13px;">{date_str}{' / ' + date_en if bilingual else ''}</div>
</div>

{data_note}
"""

    section_orders = ["AI最前沿","投融资","科技产品","大公司/事件",
                      "影视娱乐","综艺娱乐","体育","游戏","综合热点"]
    ordered = sorted(sections.items(),
                     key=lambda x: section_orders.index(x[0]) if x[0] in section_orders else 99)

    for sec_name, sec_items in ordered:
        if not sec_items:
            continue
        html += f'\n<!-- {sec_name} -->\n<div style="background:#fff;border-radius:12px;margin-bottom:16px;overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,0.06);">\n'
        sec_display = f"{sec_name} / {SECTION_EN.get(sec_name, sec_name)}" if bilingual else sec_name
        html += f'  <div style="padding:14px 18px 12px;font-size:15px;font-weight:700;color:#1a1a1a;border-left:4px solid #4a4ae6;border-bottom:1px solid #f0f0f0;margin-left:0;">{sec_display}</div>\n'
        for i, item in enumerate(sec_items[:max_per_sec]):
            is_last = (i == len(sec_items) - 1)
            border_bottom = "border-bottom:none;" if is_last else "border-bottom:1px solid #f5f5f5;"
            seq = i + 1
            rank_style = "background:#fff0f0;color:#e64a4a;" if seq <= 3 else "background:#f0f0f8;color:#4a4ae6;"
            rank_html = f'<span style="width:22px;height:22px;border-radius:50%;font-size:12px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;{rank_style}">{seq}</span>'
            label_html = f'<span style="padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600;background:#f0f0f8;color:#4a4ae6;">{item["label"]}</span>' if item["label"] else ""
            summary_html = f'<div style="font-size:12px;color:#888;margin-top:4px;line-height:1.4;">{item["summary"]}</div>' if item.get("summary") else ""
            # 来源标签：双语时显示中英
            src_name = item["source"]
            src_display = f"{src_name} / {SOURCE_EN.get(src_name, src_name)}" if bilingual else src_name
            # 标题 + 链接
            title_text = item["title"]
            url_text = item["url"]
            if "weibo.com" in url_text:
                title_html = f'<div style="font-size:14px;color:#576b95;line-height:1.5;">{title_text}</div>'
                link_html = ""
            else:
                title_html = f'<a href="{url_text}" style="font-size:14px;color:#576b95;line-height:1.5;text-decoration:none;">{title_text}</a>'
                link_html = f'<div style="font-size:11px;margin-top:3px;word-break:break-all;"><a href="{url_text}" style="color:#4a9eff;text-decoration:underline;">{url_text}</a></div>'
            html += f"""  <div style="padding:13px 18px;display:flex;align-items:flex-start;gap:12px;{border_bottom}">
    {rank_html}
    <div style="flex:1;min-width:0;">
      {title_html}
      {link_html}
      {summary_html}
      <div style="font-size:12px;color:#999;margin-top:4px;">
        <span>{src_display}</span>
        {label_html}
      </div>
    </div>
  </div>\n"""
        html += '</div>\n'

    html += "</body>\n</html>"
    return html, output_dir_cfg


# ── 主流程 ────────────────────────────────────────────────

def main():
    cfg = load_config()
    cfg = merge_args(cfg, sys.argv[1:])

    keywords = cfg.get("keywords_cli") or cfg.get("keywords", [])
    print(f"[hot-trends] 开始抓取热点... 关键词: {keywords or '全部'}", file=sys.stderr)

    all_items = []
    errors    = []
    src_cfg = cfg.get("sources", {})

    # 按注册表顺序抓取
    for key, (label, fetcher) in SOURCE_FETCHERS.items():
        if not src_cfg.get(key, {}).get("enabled", False):
            continue
        try:
            items = fetcher(cfg)
            all_items.extend(items)
            print(f"[hot-trends] {label}获取成功: {len(items)} 条", file=sys.stderr)
        except Exception as e:
            errors.append(f"{label}: {e}")
            print(f"[hot-trends] {label}失败: {e}", file=sys.stderr)

    # 关键词过滤
    if keywords:
        before = len(all_items)
        all_items = filter_by_keywords(all_items, keywords)
        print(f"[hot-trends] 关键词过滤后: {before} → {len(all_items)} 条", file=sys.stderr)

    # 输出
    if cfg.get("_json"):
        result = {"timestamp": datetime.now().isoformat(), "total": len(all_items), "errors": errors, "items": all_items}
        print(json.dumps(result, ensure_ascii=False))
    else:
        html, output_dir = build_html(all_items, cfg)
        date_str   = datetime.now().strftime("%Y%m%d")
        output_path = Path(output_dir) / f"hot_{date_str}.html"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"[OK] HTML已保存: {output_path}", file=sys.stderr)
        print(f"[INFO] 共 {len(all_items)} 条热点，请用 wechat-oa 推送到公众号草稿", file=sys.stderr)


if __name__ == "__main__":
    main()
