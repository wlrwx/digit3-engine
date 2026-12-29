"""排列3 / 福彩3D 数据抓取、双源交叉核验与只追加（Append-Only）真值入库模块。

设计原则（迁移自 Sporttery Engine）：
1. 抓取与计算分离：本模块只负责把经过核验的官方开奖真值写入 data/<lottery>/draws.csv；
   预测、实验与站点构建只消费仓库内已落盘的快照。
2. 双源交叉核验：主源与交叉核验源在期号、开奖日期、三位开奖号完全一致时才允许入库，
   发现不一致或异常直接拦截，防止脏数据污染历史序列。
3. 历史官方期号不可改写 + 严格升序落盘：已落盘的官方期号绝不覆盖；历史补采插入更早期号时
   自动按期号升序重排落盘，保证与自检口径一致。
"""

import csv
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from engine.sources.draw_loader import (
    DrawRecord,
    is_official_source,
    load_draws,
    load_lottery_configs,
    normalize_issue,
)

CSV_HEADER = [
    "issue",
    "draw_date",
    "d1",
    "d2",
    "d3",
    "trial_d1",
    "trial_d2",
    "trial_d3",
    "sales_rmb",
    "is_promo",
    "limit_note",
    "source_type",
]

BEIJING_TZ = timezone(timedelta(hours=8))

# 500.com 与 17500 都是第三方镜像：互核结果不冒充 official_verified；
# 保留 fallback/_single 标记使"无官方锚点"可告警可审计，且官方恢复复核后可升级为 official_verified
MIRROR_DUAL_TAG = "official_mirror_dual_fallback_single"


def _is_future_date(raw_date: str) -> bool:
    """开奖日期晚于今天（北京时间）说明该期尚未开奖，绝不能入库。"""
    try:
        d = date.fromisoformat(str(raw_date).strip()[:10])
    except (ValueError, TypeError):
        return False
    return d > datetime.now(BEIJING_TZ).date()


DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class RawDrawCandidate:
    lottery: str
    issue: str
    draw_date: str
    d1: int
    d2: int
    d3: int
    trial_d1: Optional[int] = None
    trial_d2: Optional[int] = None
    trial_d3: Optional[int] = None
    sales_rmb: int = 0
    is_promo: bool = False
    limit_note: str = ""
    source_name: str = "official_verified"


def _http_get_text(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 15,
    retries: int = 2,
    encodings: Tuple[str, ...] = ("utf-8", "gb18030", "gbk"),
) -> str:
    req_headers = {"User-Agent": DEFAULT_UA}
    if headers:
        req_headers.update(headers)

    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            for enc in encodings:
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"请求失败 ({url}): {last_err}")


def cross_verify_candidates(
    primary: RawDrawCandidate,
    secondary: Optional[RawDrawCandidate],
    require_secondary: bool = True,
) -> Tuple[bool, str]:
    """交叉核验主源与辅源开奖数据是否完全一致。"""
    for d in (primary.d1, primary.d2, primary.d3):
        if not (0 <= d <= 9):
            return False, f"主源号码越界: {d}"

    if not re.fullmatch(r"\d{7}", primary.issue):
        return False, f"期号格式非法（需7位YYYYNNN）: {primary.issue}"

    if primary.lottery == "pl3" and any(
        x is not None for x in (primary.trial_d1, primary.trial_d2, primary.trial_d3)
    ):
        return False, "排列3不应包含试机号"

    if secondary is None:
        if require_secondary:
            return False, "缺少交叉核验源数据，拒绝单源直接写入真值库"
        return True, "单源模式通过基础校验"

    if primary.issue != secondary.issue:
        return False, f"期号不一致: {primary.issue} vs {secondary.issue}"
    if primary.draw_date and secondary.draw_date and primary.draw_date != secondary.draw_date:
        return False, f"开奖日期不一致: {primary.draw_date} vs {secondary.draw_date}"
    if (primary.d1, primary.d2, primary.d3) != (secondary.d1, secondary.d2, secondary.d3):
        return False, (
            f"开奖号码不一致: {primary.d1}{primary.d2}{primary.d3} "
            f"vs {secondary.d1}{secondary.d2}{secondary.d3}"
        )
    if (
        primary.lottery == "fc3d"
        and primary.trial_d1 is not None
        and secondary.trial_d1 is not None
    ):
        if (primary.trial_d1, primary.trial_d2, primary.trial_d3) != (
            secondary.trial_d1,
            secondary.trial_d2,
            secondary.trial_d3,
        ):
            return False, "福彩3D试机号主辅源不一致"

    return True, "双源交叉核验一致"


def cross_verify_batch(
    primary_list: List[RawDrawCandidate],
    secondary_list: Optional[List[RawDrawCandidate]],
    require_secondary: bool = True,
    verified_tag: str = "official_verified",
) -> Tuple[List[RawDrawCandidate], List[str]]:
    """按期号批量配对主辅源并交叉核验；若辅源携带 3D 试机号且主源缺失，则自动补全。

    verified_tag：双源一致时写入的 source_type。默认 official_verified（其中一方为官方接口）；
    两个第三方镜像互核时由调用方传入含 fallback 标记的降级标签，保证可审计、不自称官方核验。
    """
    sec_map: Dict[str, RawDrawCandidate] = {}
    if secondary_list:
        for s in secondary_list:
            sec_map[s.issue] = s

    verified: List[RawDrawCandidate] = []
    rejects: List[str] = []
    seen_issues = set()

    for p in primary_list:
        if p.issue in seen_issues:
            continue
        seen_issues.add(p.issue)
        sec = sec_map.get(p.issue)
        ok, reason = cross_verify_candidates(p, sec, require_secondary=require_secondary)
        if not ok:
            rejects.append(f"{p.issue}: {reason}")
            continue

        # 若为福彩3D且主源未提供试机号，辅源提供且开奖号已交叉核验一致，则补全试机号
        t1, t2, t3 = p.trial_d1, p.trial_d2, p.trial_d3
        if p.lottery == "fc3d" and t1 is None and sec is not None and sec.trial_d1 is not None:
            t1, t2, t3 = sec.trial_d1, sec.trial_d2, sec.trial_d3

        source_tag = verified_tag if sec is not None else f"{p.source_name}_single"
        verified.append(
            RawDrawCandidate(
                lottery=p.lottery,
                issue=p.issue,
                draw_date=p.draw_date or (sec.draw_date if sec else ""),
                d1=p.d1,
                d2=p.d2,
                d3=p.d3,
                trial_d1=t1,
                trial_d2=t2,
                trial_d3=t3,
                sales_rmb=p.sales_rmb or (sec.sales_rmb if sec else 0),
                is_promo=p.is_promo,
                limit_note=p.limit_note,
                source_name=source_tag,
            )
        )

    return verified, rejects


def _record_to_row(r: DrawRecord) -> List[object]:
    return [
        r.issue,
        r.draw_date,
        r.d1,
        r.d2,
        r.d3,
        "" if r.trial_d1 is None else r.trial_d1,
        "" if r.trial_d2 is None else r.trial_d2,
        "" if r.trial_d3 is None else r.trial_d3,
        r.sales_rmb,
        1 if r.is_promo else 0,
        r.limit_note,
        r.source_type,
    ]


def _candidate_to_row(c: RawDrawCandidate) -> List[object]:
    return [
        c.issue,
        c.draw_date,
        c.d1,
        c.d2,
        c.d3,
        "" if c.trial_d1 is None else c.trial_d1,
        "" if c.trial_d2 is None else c.trial_d2,
        "" if c.trial_d3 is None else c.trial_d3,
        c.sales_rmb,
        1 if c.is_promo else 0,
        c.limit_note,
        c.source_name,
    ]


def append_verified_draws(
    root_dir: Path,
    lottery: str,
    verified_candidates: List[RawDrawCandidate],
    replace_demo: bool = False,
) -> Dict[str, int]:
    """将核验通过的新期号写入 draws.csv：严禁覆盖已有官方记录，且始终保持期号严格升序。"""
    configs = load_lottery_configs(root_dir)
    if lottery not in configs:
        raise ValueError(f"不支持的彩种: {lottery}")
    csv_path = root_dir / configs[lottery]["data_file"]
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    existing_records: List[DrawRecord] = []
    if csv_path.exists():
        existing_records = load_draws(root_dir, lottery)

    removed_demo = 0
    if replace_demo and verified_candidates:
        kept_records = [r for r in existing_records if is_official_source(r.source_type)]
        removed_demo = len(existing_records) - len(kept_records)
    else:
        kept_records = existing_records

    existing_by_issue: Dict[str, int] = {r.issue: idx for idx, r in enumerate(kept_records)}
    unique_new: Dict[str, RawDrawCandidate] = {}
    enriched_count = 0
    for c in verified_candidates:
        if c.issue in existing_by_issue:
            idx = existing_by_issue[c.issue]
            r = kept_records[idx]
            if (
                is_official_source(r.source_type)
                and (not r.draw_date or not c.draw_date or r.draw_date == c.draw_date)
                and r.digits == (c.d1, c.d2, c.d3)
            ):
                new_sales = c.sales_rmb if (r.sales_rmb == 0 and c.sales_rmb > 0) else r.sales_rmb
                new_t1 = c.trial_d1 if (r.trial_d1 is None and c.trial_d1 is not None) else r.trial_d1
                new_t2 = c.trial_d2 if (r.trial_d2 is None and c.trial_d2 is not None) else r.trial_d2
                new_t3 = c.trial_d3 if (r.trial_d3 is None and c.trial_d3 is not None) else r.trial_d3
                # 单源行（含旧的纯 500 降级行）在后续补采中若被官方复核或与第二镜像互证，则升级标签
                new_src = (
                    c.source_name
                    if ("_single" in r.source_type and c.source_name in ("official_verified", MIRROR_DUAL_TAG))
                    else r.source_type
                )
                if (new_sales, new_t1, new_t2, new_t3, new_src) != (
                    r.sales_rmb, r.trial_d1, r.trial_d2, r.trial_d3, r.source_type
                ):
                    kept_records[idx] = DrawRecord(
                        lottery=r.lottery, issue=r.issue, draw_date=r.draw_date or c.draw_date,
                        d1=r.d1, d2=r.d2, d3=r.d3,
                        trial_d1=new_t1, trial_d2=new_t2, trial_d3=new_t3,
                        sales_rmb=new_sales, is_promo=r.is_promo,
                        limit_note=r.limit_note, source_type=new_src,
                    )
                    enriched_count += 1
        elif c.issue not in unique_new:
            unique_new[c.issue] = c

    new_list = list(unique_new.values())
    skipped = len(verified_candidates) - len(new_list) - enriched_count

    if not new_list and removed_demo == 0 and enriched_count == 0:
        return {"appended": 0, "skipped_existing": skipped, "removed_demo": 0, "enriched": 0}

    # 合并并按期号严格升序原子落盘，避免历史补采破坏升序校验
    combined: List[Tuple[str, List[object]]] = [
        (r.issue, _record_to_row(r)) for r in kept_records
    ] + [
        (c.issue, _candidate_to_row(c)) for c in new_list
    ]
    combined.sort(key=lambda x: x[0])

    tmp_path = csv_path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        for _, row in combined:
            writer.writerow(row)
    tmp_path.replace(csv_path)

    return {
        "appended": len(new_list),
        "skipped_existing": skipped,
        "removed_demo": removed_demo,
        "enriched": enriched_count,
    }


def fetch_official_pl3_page(page_size: int = 30, page_no: int = 1) -> List[RawDrawCandidate]:
    """体彩排列3官方公开历史开奖接口适配器。"""
    url = (
        "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
        f"?gameNo=35&provinceId=0&pageSize={page_size}&isVerify=1&pageNo={page_no}"
    )
    text = _http_get_text(
        url,
        headers={"Referer": "https://static.sporttery.cn/", "Origin": "https://static.sporttery.cn"},
    )
    payload = json.loads(text)
    items = payload.get("value", {}).get("list", [])
    results: List[RawDrawCandidate] = []
    for item in items:
        raw_num = (item.get("lotteryDrawResult") or "").strip().split()
        if len(raw_num) != 3:
            continue
        draw_date = str(item.get("lotteryDrawTime", "")).strip()[:10]
        if _is_future_date(draw_date):
            # 未开奖期号（接口预排期）不得入库，否则会污染历史序列与锁盘推算
            continue
        issue = normalize_issue(str(item.get("lotteryDrawNum", "")).strip(), draw_date)
        sales_str = str(item.get("totalSaleAmount", "0") or "0").replace(",", "").strip()
        results.append(
            RawDrawCandidate(
                lottery="pl3",
                issue=issue,
                draw_date=draw_date,
                d1=int(raw_num[0]),
                d2=int(raw_num[1]),
                d3=int(raw_num[2]),
                sales_rmb=int(float(sales_str)) if sales_str else 0,
                source_name="official_sporttery",
            )
        )
    return results


def fetch_official_fc3d_page(page_size: int = 30, page_no: int = 1) -> List[RawDrawCandidate]:
    """福彩3D官方公开历史开奖接口适配器（中国福利彩票官网 cwl.gov.cn）。"""
    url = (
        "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice"
        f"?name=3d&pageNo={page_no}&pageSize={page_size}&systemType=PC"
    )
    text = _http_get_text(
        url,
        headers={
            "Referer": "https://www.cwl.gov.cn/ygkj/wqkjgg/fc3d/",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        },
    )
    payload = json.loads(text)
    items = payload.get("result", []) or []
    results: List[RawDrawCandidate] = []
    for item in items:
        raw_red = (item.get("red") or "").strip()
        parts = [p.strip() for p in re.split(r"[,\s]+", raw_red) if p.strip()]
        if len(parts) != 3:
            continue
        draw_date = str(item.get("date", "")).strip()[:10]
        if _is_future_date(draw_date):
            continue
        issue = normalize_issue(str(item.get("code", "")).strip(), draw_date)
        sales_raw = item.get("sales") or item.get("totalSales") or "0"
        sales_str = str(sales_raw).replace(",", "").strip()
        results.append(
            RawDrawCandidate(
                lottery="fc3d",
                issue=issue,
                draw_date=draw_date,
                d1=int(parts[0]),
                d2=int(parts[1]),
                d3=int(parts[2]),
                sales_rmb=int(float(sales_str)) if sales_str else 0,
                source_name="official_cwl",
            )
        )
    return results


def parse_500_history_html(lottery: str, html_text: str) -> List[RawDrawCandidate]:
    """解析 500 彩票网历史开奖表格（零第三方依赖），作为双源交叉核验辅源。"""
    results: List[RawDrawCandidate] = []
    # 先移除页面里的 HTML 注释（500 表格行首存在 <!--<td>2</td>--> 注释列）
    stripped_html = re.sub(r"<!--.*?-->", "", html_text, flags=re.DOTALL)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", stripped_html, flags=re.IGNORECASE | re.DOTALL)
    for row_html in rows:
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, flags=re.IGNORECASE | re.DOTALL)
        cleaned = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").replace("&nbsp", " ").strip() for c in cells]
        if len(cleaned) < 3:
            continue

        # 期号在第 0 列（5位或7位数字）
        raw_issue = cleaned[0]
        if not re.fullmatch(r"\d{5,7}", raw_issue):
            continue

        # 寻找开奖号码列（3 个空格/逗号分隔的 0-9 数字，或连续3位数字）
        digits: Optional[Tuple[int, int, int]] = None
        for cell in cleaned[1:4]:
            m_sep = re.fullmatch(r"(\d)\s*[,\s]\s*(\d)\s*[,\s]\s*(\d)", cell)
            if m_sep:
                digits = (int(m_sep.group(1)), int(m_sep.group(2)), int(m_sep.group(3)))
                break
            m_compact = re.fullmatch(r"(\d)(\d)(\d)", cell)
            if m_compact:
                digits = (int(m_compact.group(1)), int(m_compact.group(2)), int(m_compact.group(3)))
                break
        if digits is None:
            continue

        # 日期列（YYYY-MM-DD）
        draw_date = ""
        for cell in reversed(cleaned):
            m_date = re.search(r"(\d{4}-\d{2}-\d{2})", cell)
            if m_date:
                draw_date = m_date.group(1)
                break

        # 销售额列（通常在第 3 列，如 40,440,390）
        sales_rmb = 0
        if len(cleaned) > 3:
            s_clean = cleaned[3].replace(",", "").strip()
            if s_clean.isdigit():
                sales_rmb = int(s_clean)

        issue = normalize_issue(raw_issue, draw_date)
        results.append(
            RawDrawCandidate(
                lottery=lottery,
                issue=issue,
                draw_date=draw_date,
                d1=digits[0],
                d2=digits[1],
                d3=digits[2],
                sales_rmb=sales_rmb,
                source_name="secondary_500",
            )
        )
    return results


def fetch_secondary_500(lottery: str, limit: int = 30) -> List[RawDrawCandidate]:
    """抓取 500 彩票网历史开奖表格作为排列3 / 福彩3D 的交叉核验源。"""
    if lottery == "pl3":
        url = f"https://datachart.500.com/pls/history/inc/history.php?limit={limit}"
        referer = "https://datachart.500.com/pls/"
    elif lottery == "fc3d":
        url = f"https://datachart.500.com/sd/history/inc/history.php?limit={limit}"
        referer = "https://datachart.500.com/sd/"
    else:
        raise ValueError(f"不支持的彩种: {lottery}")

    html_text = _http_get_text(url, headers={"Referer": referer})
    results = parse_500_history_html(lottery, html_text)
    if not results:
        # 页面结构变更时正则解析会静默返回空列表；若不拦截，会被误判为"辅源无数据"而悄悄降级单源
        raise RuntimeError(f"500.com 辅源解析结果为空（页面结构可能已变更）: {url}")
    return results


MIRROR_17500_URLS = {
    "pl3": "http://data.17500.cn/pl3_asc.txt",
    "fc3d": "http://data.17500.cn/3d_asc.txt",
}


def parse_17500_mirror(lottery: str, text: str) -> List[RawDrawCandidate]:
    """解析 17500（乐彩网）全量历史文本行，作为交叉核验镜像源。

    行格式（空格分隔，期号升序）：排列3 `期号 日期 d1 d2 d3 销量 ...`；
    福彩3D `期号 日期 d1 d2 d3 试机号3位 奖池2项 销量 ...`。
    各镜像站 3D 试机号口径互相矛盾（探测：东财/17500/天吉三家给出三组不同试机号），
    故一律不采信镜像试机号；销量取号码之后第一个 ≥6 位纯数字 token。
    """
    results: List[RawDrawCandidate] = []
    for line in text.splitlines():
        tokens = line.split()
        if len(tokens) < 6:
            continue
        issue, draw_date = tokens[0], tokens[1]
        if not re.fullmatch(r"\d{7}", issue):
            continue
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", draw_date):
            continue
        if not all(re.fullmatch(r"\d", t) for t in tokens[2:5]):
            continue
        if _is_future_date(draw_date):
            continue
        sales_rmb = 0
        for tok in tokens[5:12]:
            if tok.isdigit() and len(tok) >= 6:
                sales_rmb = int(tok)
                break
        results.append(
            RawDrawCandidate(
                lottery=lottery,
                issue=normalize_issue(issue, draw_date),
                draw_date=draw_date,
                d1=int(tokens[2]),
                d2=int(tokens[3]),
                d3=int(tokens[4]),
                sales_rmb=sales_rmb,
                source_name="mirror_17500",
            )
        )
    return results


def fetch_17500_mirror(lottery: str, limit: int = 40) -> List[RawDrawCandidate]:
    """抓取 17500 全量历史文本（约 0.5MB，纯文本零依赖），返回最近 limit 期。"""
    if lottery not in MIRROR_17500_URLS:
        raise ValueError(f"不支持的彩种: {lottery}")
    url = MIRROR_17500_URLS[lottery]
    text = _http_get_text(url, headers={"Referer": "http://data.17500.cn/"})
    results = parse_17500_mirror(lottery, text)
    if not results:
        raise RuntimeError(f"17500 镜像源解析结果为空（文件格式可能已变更）: {url}")
    return results[-max(1, limit):]
