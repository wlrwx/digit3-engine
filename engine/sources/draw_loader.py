import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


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
