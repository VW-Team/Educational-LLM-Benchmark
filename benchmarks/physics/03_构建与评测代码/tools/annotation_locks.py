"""Fail closed before automated taggers can erase human decisions or their audit."""


def reject_locked_rows(rows, fields):
    for row in rows:
        locks = row.get("annotation_locks", {})
        if not isinstance(locks, dict):
            raise ValueError(f"无效人工锁结构: {row.get('id')}")
        if any(locks.get(field) or row.get(field + "_locked") for field in fields):
            raise ValueError(f"{row.get('id')} 存在人工标签锁；禁止全量自动重标，请只对未锁定子集另行处理")
