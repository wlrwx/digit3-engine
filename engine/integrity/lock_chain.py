import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict


def compute_sha256(payload: dict) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def lock_decision_snapshot(
    root_dir: Path,
    lottery: str,
    target_issue: str,
    strategies: list,
) -> Dict[str, object]:
    """在开奖前生成带 SHA-256 指纹的不可变锁盘快照。"""
    core_payload = {
        "lottery": lottery,
        "target_issue": target_issue,
        "strategies": strategies,
    }
    digest = compute_sha256(core_payload)
    snapshot = {
        **core_payload,
        "locked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sha256": digest,
    }
    snap_dir = root_dir / "data" / lottery / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_path = snap_dir / f"{target_issue}.json"
    if not snap_path.exists():
        with snap_path.open("w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
    else:
        with snap_path.open("r", encoding="utf-8") as f:
            snapshot = json.load(f)
    return snapshot


def verify_snapshot_integrity(snapshot: dict) -> bool:
    core_payload = {
        "lottery": snapshot["lottery"],
        "target_issue": snapshot["target_issue"],
        "strategies": snapshot["strategies"],
    }
    return compute_sha256(core_payload) == snapshot.get("sha256")
