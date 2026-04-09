---
name: hot-trends
description: 热点聚合工具。从微博热搜、36氪RSS抓取实时热点，支持关键词过滤、自动分类板块（AI最前沿/投融资/科技产品/大公司事件/综合热点），生成可直接推送公众号的结构化HTML。触发词：搜集热点/生成热点文章/今日热点/热搜/热点聚合/定时推送热点/日报/资讯汇总。
---

# 热点聚合 Skill

抓取微博热搜 + 36氪资讯，自动分类，输出公众号 HTML。

## 使用方式

```bash
python skills/hot-trends/scripts/fetch_hot.py [参数]
```

### 参数说明

| 参数 | 说明 | 示例 |
|------|------|------|
| `--keywords 关键词1,关键词2` | 按关键词过滤（OR 逻辑） | `--keywords AI,大模型,DeepSeek` |
| `--prefix 标题前缀` | 文章标题前缀 | `--prefix "AI·大模型"` |
| `--max 每板块最大条数` | 每板块最多显示几条，默认 10 | `--max 5` |
| `--json` | 输出 JSON 而非 HTML（调试用） | |

### 典型用法

```bash
# 全量热点日报
python skills/hot-trends/scripts/fetch_hot.py --prefix "今日热点"

# 只保留 AI 相关内容（适合公众号定位）
python skills/hot-trends/scripts/fetch_hot.py \
  --keywords "AI,大模型,ChatGPT,OpenAI,DeepSeek,通义,智谱,Agent" \
  --prefix "AI·大模型"

# 紧凑版，每板块 5 条
python skills/hot-trends/scripts/fetch_hot.py --prefix "科技早报" --max 5
```

## 输出说明

脚本自动：
1. 抓取 **微博热搜**（50条，含热/新/商标签）
2. 抓取 **36氪 RSS**（20条，含文章摘要）
3. 按标签/关键词**自动分类**到对应板块
4. 生成**独立 HTML 文件**（`output/hot_YYYYMMDD.html`）
5. **推送 wechat-oa 草稿**（脚本末尾提示 media_id）

### 文章结构

| 区域 | 内容 |
|------|------|
| **顶部** | 标题 + 日期 + **热点关键词标签**（自动提取当天高频词） |
| **正文** | 分板块热点列表（带排名圆点、来源标签、可点击链接） |
| **底部** | **数据说明卡片**（搜索来源、更新频率、筛选方式、免责声明） |

## 板块分类规则

| 板块 | 触发关键词（36氪） |
|------|------|
| AI最前沿 | AI/大模型/OpenAI/DeepSeek/通义/智谱/Agent/算力/Token... |
| 投融资 | 融资/上市/IPO/投资/收购/并购/估值/亿美元 |
| 科技产品 | 手机/汽车/新能源/电池/芯片/折叠屏/机器人/3D打印 |
| 大公司/事件 | 政经/社会/行业事件 |
| 影视娱乐 | 电影/剧集/综艺/演出 |
| 综合热点 | 微博热搜中未被分类的条目 |

## 技术说明

- **无外部依赖**：只用 Python 内置库（`urllib`, `xml.etree.ElementTree`, `re`, `collections.Counter`）
- **编码安全**：HTML 直接写文件（`open(..., 'w', encoding='utf-8')`），避免 PowerShell `>` 重定向导致的 UTF-16-LE 问题
- **长度控制**：正文 36kr 摘要截断至 80 字，全量输出约 12000~18000 字符（安全范围内）
- **微信公众号正文限制**：约 17000~20000 字符，超出会报 413 错误
- **热点关键词提取**：基于双字词频统计，去停用词后取 TOP6，用于文章顶部标签展示

## 数据源

| 数据源 | 地址 | 状态 |
|--------|------|------|
| 微博热搜 | `weibo.com/ajax/side/hotSearch` | ✅ 可用 |
| 36氪 RSS | `36kr.com/feed` | ✅ 可用 |
| 知乎热榜 | API 已失效 | ❌ 不可用 |
| 百度热搜 | 重定向至登录页 | ❌ 不可用 |
| 虎嗅/腾讯新闻 | 无公开 API | ❌ 不可用 |

> 如需扩展数据源，可在 `fetch_weibo()` / `fetch_36kr()` 后仿写新的 fetch 函数，添加到 `main()` 中。
