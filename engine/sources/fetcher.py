"""排列3 / 福彩3D 数据抓取、双源交叉核验与只追加（Append-Only）真值入库模块。

设计原则（迁移自 Sporttery Engine）：
1. 抓取与计算分离：本模块只负责把经过核验的官方开奖真值追加写入 data/<lottery>/draws.csv；
   预测、实验与站点构建只消费仓库内已落盘的快照。
2. 双源交叉核验：主源与交叉核验源在期号、日期、三位开奖号完全一致时才允许入库，
   发现不一致或异常直接拦截，防止脏数据污染历史序列。
3. 只追加不改写：已落盘的历史期号不可被覆盖，确保长期时间累积的审计真实性。
"""

import csv
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from engine.sources.draw_loader import DrawRecord, load_draws, load_lottery_configs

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
    source_name: str = "official"


def cross_verify_candidates(
    primary: RawDrawCandidate,
    secondary: Optional[RawDrawCandidate],
    require_secondary: bool = True,
) -> Tuple[bool, str]:
    """交叉核验主源与辅源开奖数据是否完全一致。"""
    for d in (primary.d1, primary.d2, primary.d3):
        if not (0 <= d <= 9):
            return False, f"主源号码越界: {d}"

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
    if primary.draw_date != secondary.draw_date:
        return False, f"开奖日期不一致: {primary.draw_date} vs {secondary.draw_date}"
    if (primary.d1, primary.d2, primary.d3) != (secondary.d1, secondary.d2, secondary.d3):
        return False, (
            f"开奖号码不一致: {primary.d1}{primary.d2}{primary.d3} "
            f"vs {secondary.d1}{secondary.d2}{secondary.d3}"
        )
    if primary.lottery == "fc3d" and secondary.trial_d1 is not None:
        if (primary.trial_d1, primary.trial_d2, primary.trial_d3) != (
            secondary.trial_d1,
            secondary.trial_d2,
            secondary.trial_d3,
        ):
            return False, "福彩3D试机号主辅源不一致"

    return True, "双源交叉核验一致"


def append_verified_draws(
    root_dir: Path,
    lottery: str,
    verified_candidates: List[RawDrawCandidate],
) -> Dict[str, int]:
    """以 Append-Only 方式将核验通过的新期号追加写入 draws.csv。"""
    configs = load_lottery_configs(root_dir)
    if lottery not in configs:
        raise ValueError(f"不支持的彩种: {lottery}")
    csv_path = root_dir / configs[lottery]["data_file"]
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    existing_issues = set()
    if csv_path.exists():
        existing_records: List[DrawRecord] = load_draws(root_dir, lottery)
        existing_issues = {r.issue for r in existing_records}

    # 按期号升序排序，仅追加未入库的新期号
    new_rows = [
        c for c in sorted(verified_candidates, key=lambda x: x.issue)
        if c.issue not in existing_issues
    ]
    skipped = len(verified_candidates) - len(new_rows)

    write_header = not csv_path.exists()
    with csv_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(CSV_HEADER)
        for c in new_rows:
            writer.writerow([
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
            ])

    return {"appended": len(new_rows), "skipped_existing": skipped}


def fetch_official_pl3_page(page_size: int = 30, page_no: int = 1) -> List[RawDrawCandidate]:
    """体彩排列3官方公开历史开奖接口适配器（按需在联网环境调用）。"""
    url = (
        "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
        f"?gameNo=35&provinceId=0&pageSize={page_size}&isVerify=1&pageNo={page_no}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "digit3-engine/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    items = payload.get("value", {}).get("list", [])
    results: List[RawDrawCandidate] = []
    for item in items:
        raw_num = (item.get("lotteryDrawResult") or "").strip().split()
        if len(raw_num) != 3:
            continue
        results.append(
            RawDrawCandidate(
                lottery="pl3",
                issue=str(item.get("lotteryDrawNum", "")).strip(),
                draw_date=str(item.get("lotteryDrawTime", "")).strip()[:10],
                d1=int(raw_num[0]),
                d2=int(raw_num[1]),
                d3=int(raw_num[2]),
                sales_rmb=int(float(str(item.get("totalSaleAmount", "0") or "0").replace(",", ""))),
                source_name="official_sporttery",
            )
        )
    return results
