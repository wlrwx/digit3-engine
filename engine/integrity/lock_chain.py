import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

# 快照格式版本：
#   v1（legacy，无 schema_version 字段）：哈希只覆盖 lottery / target_issue / strategies，
#       locked_at_utc 不受哈希保护，快照之间也没有关联。仍可校验，但无法证明"开奖前"。
#   v2：哈希额外覆盖 schema_version / locked_at_utc / prev_sha256，形成真正的哈希链：
#       改写或删除任一中间快照都会使后一期的 prev_sha256 对不上。
SCHEMA_VERSION = 2
GENESIS_PREV = "GENESIS"

BEIJING_TZ = timezone(timedelta(hours=8))
# 锁盘必须早于开奖当日该时刻（北京时间）。刻意取得比销售截止更早的保守值：
# 每日流水线在上一期开奖后即锁定下一期，正常情况下提前约一整天，不会误伤。
LOCK_DEADLINE_BEIJING = time(20, 0)


def compute_sha256(payload: dict) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _hash_input(snapshot: dict) -> dict:
    """按快照自身声明的版本，返回参与哈希的字段。"""
    if snapshot.get("schema_version") == SCHEMA_VERSION:
        return {
            "schema_version": SCHEMA_VERSION,
            "lottery": snapshot["lottery"],
            "target_issue": snapshot["target_issue"],
            "strategies": snapshot["strategies"],
            "locked_at_utc": snapshot.get("locked_at_utc"),
            "prev_sha256": snapshot.get("prev_sha256"),
        }
    return {
        "lottery": snapshot["lottery"],
        "target_issue": snapshot["target_issue"],
        "strategies": snapshot["strategies"],
    }


def _issue_key(issue: object) -> tuple:
    s = str(issue)
    return (0, int(s), s) if s.isdigit() else (1, 0, s)


def lock_decision_snapshot(
    root_dir: Path,
    lottery: str,
    target_issue: str,
    strategies: object,
    locked_at: Optional[datetime] = None,
) -> Dict[str, object]:
    """在开奖前生成带 SHA-256 指纹的不可变锁盘快照；已存在时绝不覆盖并校验完整性。

    新快照为 v2：哈希覆盖锁盘时间与前一期快照哈希。locked_at 仅供测试注入固定时间。
    """
    snap_dir = root_dir / "data" / lottery / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_path = snap_dir / f"{target_issue}.json"
    if snap_path.exists():
        with snap_path.open("r", encoding="utf-8") as f:
            return json.load(f)

    earlier = [
        s for s in list_snapshots(root_dir, lottery)
        if _issue_key(s.get("target_issue")) < _issue_key(target_issue)
    ]
    prev_sha = str(earlier[-1].get("sha256")) if earlier else GENESIS_PREV
    stamp = (locked_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "lottery": lottery,
        "target_issue": target_issue,
        "strategies": strategies,
        "locked_at_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prev_sha256": prev_sha,
    }
    snapshot["sha256"] = compute_sha256(_hash_input(snapshot))
    with snap_path.open("w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
    return snapshot


def load_snapshot(root_dir: Path, lottery: str, issue: str) -> Optional[dict]:
    snap_path = root_dir / "data" / lottery / "snapshots" / f"{issue}.json"
    if not snap_path.exists():
        return None
    with snap_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def list_snapshots(root_dir: Path, lottery: str) -> List[dict]:
    snap_dir = root_dir / "data" / lottery / "snapshots"
    if not snap_dir.exists():
        return []
    out: List[dict] = []
    for p in sorted(snap_dir.glob("*.json")):
        with p.open("r", encoding="utf-8") as f:
            out.append(json.load(f))
    out.sort(key=lambda s: _issue_key(s.get("target_issue")))
    return out


def verify_snapshot_integrity(snapshot: dict) -> bool:
    try:
        return compute_sha256(_hash_input(snapshot)) == snapshot.get("sha256")
    except KeyError:
        return False


def verify_chain(snapshots: List[dict]) -> List[str]:
    """校验快照哈希链，返回问题描述列表（空列表表示链完整）。

    能发现：改写/删除非末尾的 v2 快照、v2 之后出现 legacy 快照（降级）。
    不能发现：仅改写"最新一期"并重算其哈希——这需要仓库之外的锚点（分支保护、
    标签/Release、第三方时间戳），见 docs/INTEGRITY.md。
    """
    problems: List[str] = []
    ordered = sorted(snapshots, key=lambda s: _issue_key(s.get("target_issue")))
    prev: Optional[dict] = None
    seen_v2 = False
    for snap in ordered:
        issue = snap.get("target_issue")
        if snap.get("schema_version") == SCHEMA_VERSION:
            seen_v2 = True
            expected = str(prev.get("sha256")) if prev is not None else GENESIS_PREV
            if snap.get("prev_sha256") != expected:
                problems.append(
                    f"{issue}: prev_sha256 与前一期快照不一致（链断裂：前序快照被改写或删除）"
                )
        elif seen_v2:
            problems.append(f"{issue}: v2 快照之后出现 legacy 快照（疑似降级以绕过时间戳与链校验）")
        prev = snap
    return problems


def count_legacy_snapshots(snapshots: List[dict]) -> int:
    return sum(1 for s in snapshots if s.get("schema_version") != SCHEMA_VERSION)


def lock_before_draw(snapshot: dict, draw_date: str) -> bool:
    """快照声明的锁盘时间是否早于开奖当日 LOCK_DEADLINE_BEIJING。无法解析一律视为否。"""
    try:
        locked = datetime.strptime(str(snapshot["locked_at_utc"]), "%Y-%m-%dT%H:%M:%SZ")
        locked = locked.replace(tzinfo=timezone.utc)
        day = date.fromisoformat(str(draw_date).strip()[:10])
    except (KeyError, ValueError, TypeError):
        return False
    deadline = datetime.combine(day, LOCK_DEADLINE_BEIJING, tzinfo=BEIJING_TZ)
    return locked < deadline
