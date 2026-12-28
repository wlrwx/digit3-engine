import csv
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

BEIJING_TZ = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class DrawRecord:
    lottery: str
    issue: str
    draw_date: str
    d1: int
    d2: int
    d3: int
    trial_d1: Optional[int]
    trial_d2: Optional[int]
    trial_d3: Optional[int]
    sales_rmb: int
    is_promo: bool
    limit_note: str
    source_type: str

    @property
    def digits(self) -> tuple:
        return (self.d1, self.d2, self.d3)

    @property
    def trial_digits(self) -> Optional[tuple]:
        if self.trial_d1 is None or self.trial_d2 is None or self.trial_d3 is None:
            return None
        return (self.trial_d1, self.trial_d2, self.trial_d3)

    @property
    def code_str(self) -> str:
        return f"{self.d1}{self.d2}{self.d3}"


def is_official_source(source_type: str) -> bool:
    """判断数据来源是否为官方真值（兼容 official / official_sporttery / official_verified 等）。"""
    return (source_type or "").strip().lower().startswith("official")


def normalize_issue(raw_issue: str, draw_date: str = "") -> str:
    """将期号统一规范为 7 位 YYYYNNN 格式（兼容体彩 5 位 YYNNN 与 7 位 YYYYNNN）。"""
    cleaned = "".join(ch for ch in str(raw_issue or "").strip() if ch.isdigit())
    if len(cleaned) == 7:
        return cleaned
    if len(cleaned) == 5:
        yy = cleaned[:2]
        seq = cleaned[2:]
        if draw_date and len(draw_date) >= 4 and draw_date[:4].isdigit():
            century = draw_date[:2]
        else:
            century = "20"
        return f"{century}{yy}{seq}"
    return cleaned


def predict_next_issue(
    draws: List[DrawRecord],
    today_bj: Optional[date] = None,
) -> str:
    """根据最新一期与当前北京时间推算下一期号，正确处理跨年（如 2026351 -> 2027001）。"""
    ref_today = today_bj or datetime.now(BEIJING_TZ).date()
    if not draws:
        return f"{ref_today.year}001"

    last = draws[-1]
    last_issue = normalize_issue(last.issue, last.draw_date)
    if len(last_issue) == 7 and last_issue.isdigit():
        last_year = int(last_issue[:4])
        last_seq = int(last_issue[4:])
        # 12 月 31 日开奖后，下一期在次年：当晚锁盘时北京时间仍是旧年份，只看今天会编出不存在的期号
        if last.draw_date[:10] == f"{last_year}-12-31":
            return f"{max(ref_today.year, last_year + 1)}001"
        # 若最新开奖为上一年年底（12月）且当前北京时间已进入新一年，则跨年归 001
        if (
            ref_today.year > last_year
            and last.draw_date.startswith(f"{last_year}-12")
        ):
            return f"{ref_today.year}001"
        return f"{last_year}{last_seq + 1:03d}"

    return str(int(last.issue) + 1)


def load_lottery_configs(root_dir: Path) -> Dict[str, dict]:
    cfg_path = root_dir / "config" / "lotteries.json"
    with cfg_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _parse_optional_int(val: str) -> Optional[int]:
    val = (val or "").strip()
    if val == "":
        return None
    num = int(val)
    if not (0 <= num <= 9):
        raise ValueError(f"数字超出 0-9 范围: {num}")
    return num


def load_draws(root_dir: Path, lottery: str) -> List[DrawRecord]:
    """严格按彩种隔离加载开奖真值快照，不允许跨彩种混读。"""
    configs = load_lottery_configs(root_dir)
    if lottery not in configs:
        raise ValueError(f"不支持的彩种标识: {lottery}")
    cfg = configs[lottery]
    csv_path = root_dir / cfg["data_file"]
    if not csv_path.exists():
        raise FileNotFoundError(f"找不到开奖快照文件: {csv_path}")

    records: List[DrawRecord] = []
    seen_issues = set()
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            issue = row["issue"].strip()
            if issue in seen_issues:
                raise ValueError(f"[{lottery}] 期号重复: {issue}")
            seen_issues.add(issue)

            d1, d2, d3 = int(row["d1"]), int(row["d2"]), int(row["d3"])
            for d in (d1, d2, d3):
                if not (0 <= d <= 9):
                    raise ValueError(f"[{lottery}] 期号 {issue} 号码越界: {d}")

            t1 = _parse_optional_int(row.get("trial_d1", ""))
            t2 = _parse_optional_int(row.get("trial_d2", ""))
            t3 = _parse_optional_int(row.get("trial_d3", ""))
            if not cfg["has_trial_code"] and any(x is not None for x in (t1, t2, t3)):
                raise ValueError(f"[{lottery}] 不应包含试机号字段，检测到期号 {issue} 存在试机号")

            records.append(
                DrawRecord(
                    lottery=lottery,
                    issue=issue,
                    draw_date=row["draw_date"].strip(),
                    d1=d1,
                    d2=d2,
                    d3=d3,
                    trial_d1=t1,
                    trial_d2=t2,
                    trial_d3=t3,
                    sales_rmb=int(row.get("sales_rmb", 0) or 0),
                    is_promo=bool(int(row.get("is_promo", 0) or 0)),
                    limit_note=(row.get("limit_note") or "").strip(),
                    source_type=(row.get("source_type") or "demo_snapshot").strip(),
                )
            )
    return records
