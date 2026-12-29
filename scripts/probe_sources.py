"""在 CI 上探测哪些开奖来源可以访问、号码能否与仓库已有开奖对上。只读，不写任何数据。"""

from __future__ import annotations

import html
import re
from pathlib import Path

from engine.sources.draw_loader import load_draws, normalize_issue
from engine.sources.fetcher import (
    _http_get_text,
    fetch_official_fc3d_page,
    fetch_official_pl3_page,
    fetch_secondary_500,
)

ROOT = Path(__file__).resolve().parents[1]
CHECK_ISSUES = 5

# 现有接口直接复用引擎里的解析器
PARSED = {
    "pl3": [
        ("体彩官网接口 sporttery.cn（现主源）", lambda: fetch_official_pl3_page(page_size=10)),
        ("500.com（现辅源，对照）", lambda: fetch_secondary_500("pl3", limit=10)),
    ],
    "fc3d": [
        ("福彩官网接口 cwl.gov.cn（现主源）", lambda: fetch_official_fc3d_page(page_size=10)),
        ("500.com（现辅源，对照）", lambda: fetch_secondary_500("fc3d", limit=10)),
    ],
}

# 候选网页：还没有解析器，只检查能否打开、页面里能否找到已知开奖
PAGES = {
    "pl3": [
        ("江苏体彩网", "https://www.js-lottery.com/wfzq/p3p5/p3data"),
        ("福建体彩网", "https://www.fjtc.com.cn/node_309522.htm?gameType=pls"),
        ("上海体彩网", "https://www.shsportslottery.com/pl3/kjgg.html"),
        ("陕西体彩网", "http://www.sxtc.com.cn/pl35/list/page.html"),
        ("网易彩票", "https://sports.163.com/caipiao/lottery/pl3/{issue}"),
        ("乐彩网文本数据", "http://data.17500.cn/pl3_asc.txt"),
        ("唯彩看球", "https://www.vipc.cn/results/pl3"),
    ],
    "fc3d": [
        ("福建福彩网", "https://m.fjcp.cn/kjgg.php?tab=2&type=fc3d"),
        ("网易彩票", "https://sports.163.com/caipiao/lottery/fc3d/{issue}"),
        ("乐彩网文本数据", "http://data.17500.cn/3d_asc.txt"),
        ("东方财富", "https://caipiao.eastmoney.com/Result/Category/fc3d"),
        ("天吉网", "https://www.16788.cn/kaijiang/sd.html"),
        ("唯彩看球", "https://www.vipc.cn/results/fc3d"),
    ],
}

SEPARATOR = r"[\s,，、|+\-]{0,6}"


def plain_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    return re.sub(r"\s+", " ", page)


def find_draw(text: str, issue: str, digits: tuple[int, int, int], window: int = 120):
    """在期号后面的一小段文字里找这三个号码；返回匹配处的片段，找不到返回 None。"""
    pattern = SEPARATOR.join(str(d) for d in digits)
    for short in (issue, issue[2:]):
        for m in re.finditer(rf"(?<!\d){short}(?!\d)", text):
            tail = text[m.end() : m.end() + window]
            if re.search(rf"(?<![\d\-/:.]){pattern}(?![\d\-/:.])", tail):
                return text[max(0, m.start() - 10) : m.end() + window].strip()
    return None


def cell(value: str) -> str:
    return value.replace("|", "/").replace("\n", " ")[:200]


def probe_parsed(fetch, known) -> tuple[str, str]:
    rows = {normalize_issue(r.issue, r.draw_date): (r.d1, r.d2, r.d3) for r in fetch()}
    seen = [i for i in known if i in rows]
    good = sum(rows[i] == known[i] for i in seen)
    return f"{good}/{len(known)} 一致，{len(seen) - good} 不一致", f"返回 {len(rows)} 期，最新 {max(rows, default='-')}"


def probe_page(url: str, known) -> tuple[str, str]:
    latest = max(known)
    if "{issue}" in url:  # 单期页面只能核对这一期
        known = {latest: known[latest]}
        url = url.format(issue=latest)
    text = plain_text(_http_get_text(url, retries=1))
    found = {i: find_draw(text, i, digits) for i, digits in known.items()}
    hits = [s for s in found.values() if s]
    sample = hits[-1] if hits else text[:160]
    return f"{len(hits)}/{len(known)} 找到", f"{len(text)} 字；{sample}"


def main() -> None:
    print("# 开奖来源探测结果\n")
    for lottery in ("pl3", "fc3d"):
        draws = load_draws(ROOT, lottery)[-CHECK_ISSUES:]
        known = {normalize_issue(d.issue, d.draw_date): (d.d1, d.d2, d.d3) for d in draws}
        print(f"## {lottery}（对照 {min(known)}–{max(known)}）\n")
        print("| 来源 | 结果 | 说明 |\n|---|---|---|")
        probes = [(n, lambda f=f, k=known: probe_parsed(f, k)) for n, f in PARSED[lottery]]
        probes += [(n, lambda u=u, k=known: probe_page(u, k)) for n, u in PAGES[lottery]]
        for name, probe in probes:
            try:
                result, note = probe()
            except Exception as exc:  # 探测脚本：任何失败都记下来继续
                result, note = "访问失败", f"{type(exc).__name__}: {exc}"
            print(f"| {name} | {result} | {cell(note)} |", flush=True)
        print()


if __name__ == "__main__":
    main()
