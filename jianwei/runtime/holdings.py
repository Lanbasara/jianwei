"""Maintain dated Markdown snapshots under ./holdings. No account or network access."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

LIMIT = 512 * 1024
FILE = "portfolio.md"
HEADER = "| 账户 | 项目 | 字段 | 数值 | 单位 | 资料时点 | 来源 |\n| --- | --- | --- | ---: | --- | --- | --- |\n"
REVISIONS = "\n## 当日已更正的旧值（不计入当前）\n\n"
FIELDS = {"数量", "可卖", "市值", "成本价", "现价", "占比", "盈亏", "现金", "可用", "冻结", "在途", "总额", "余额"}
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
Key = tuple[str, str, str]
Row = tuple[str, str, str, str, str, str, str]


class Invalid(ValueError):
    """Only fixed, private-data-free messages may reach the caller."""


def require(ok: object, message: str) -> None:
    if not ok:
        raise Invalid(message)


def checked_date(value: str) -> str:
    require(isinstance(value, str) and DAY.fullmatch(value), "请使用 YYYY-MM-DD 资料日期。")
    return date.fromisoformat(value).isoformat()


def validate(row: Row, day: str) -> None:
    require(len(row) == 7 and all(isinstance(x, str) for x in row), "请核对快照列。")
    account, item, field, value, unit, stamp, source = row
    for label in (account, item, source):
        require(label == label.strip() and ".." not in label and re.fullmatch(r"[\w .()（）·+%-]{1,80}", label),
                "请用短的账户代称、项目名和来源标记。")
    require(field in FIELDS and re.fullmatch(r"[\w%/]{1,12}", unit), "请核对字段和单位。")
    require(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,10})?", value), "数值须为十进制字符串。")
    require(field not in {"数量", "可卖", "占比", "在途"} or not value.startswith("-"), "请核对负数。")
    require(checked_date(stamp[:10]) <= day and re.fullmatch(r"(?: (?:[01][0-9]|2[0-3]):[0-5][0-9])?", stamp[10:]),
            "请核对资料时点。")


def unique(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    require(len(result) == len(pairs), "输入有重复字段。")
    return result


def read_batch() -> tuple[str, str, dict[Key, Row]]:
    raw = sys.stdin.buffer.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "本批数据过大。")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(type(data) is dict and set(data) == {"date", "base", "rows"}, "需要日期、基准版本和已核实的变更。")
    day, base, rows = checked_date(data["date"]), data["base"], data["rows"]
    require(isinstance(base, str) and re.fullmatch(r"none|[a-f0-9]{64}", base), "请先定位最近快照。")
    require(type(rows) is list and 1 <= len(rows) <= 2000, "本批需要 1 至 2000 项已确认事实。")
    changes = {}
    for item in rows:
        require(type(item) is list and len(item) == 7 and all(type(x) is str for x in item), "请核对输入列。")
        row = (*item[:5], day + (" " + item[5] if item[5] else ""), item[6])
        validate(row, day)
        key = row[:3]
        require(key not in changes or changes[key] == row, "同一批有冲突，请核实重复截图和时点。")
        changes[key] = row
    return day, base, changes


def render(day: str, current: dict[Key, Row], prior: list[Row]) -> bytes:
    def table(rows) -> str:
        return HEADER + "".join("| " + " | ".join(row) + " |\n" for row in rows)

    text = (f"# 持仓快照 · {day}\n\n仅列已知项，按行标明资料时点。旧日期为沿用，未列项未知，汇总与明细不相加。\n\n"
            + table(current[key] for key in sorted(current)))
    if prior:
        text += REVISIONS + table(prior)
    body = text.encode("utf-8")
    require(len(body) <= LIMIT, "快照过大，未写入。")
    return body


def parse(day: str, body: bytes) -> tuple[dict[Key, Row], list[Row]]:
    # A free-form or manually edited document must never be silently rewritten.
    sections = body.decode("utf-8").split(REVISIONS)
    tables = []
    for section in sections:
        rows = []
        for line in section.partition(HEADER)[2].splitlines():
            row = tuple(line[2:-2].split(" | "))
            validate(row, day)
            rows.append(row)
        tables.append(rows)
    current = {row[:3]: row for row in tables[0]}
    prior = tables[1] if len(tables) == 2 else []
    require(current and render(day, current, prior) == body, "快照格式不同，保留原文，需先核实。")
    return current, prior


def merge(day: str, current: dict[Key, Row], prior: list[Row], changes: dict[Key, Row]) -> None:
    def replace(key: Key, stamp: str) -> None:
        old = current.pop(key, None)
        if old and old[5][:10] == day:
            require(stamp >= old[5], "不能用较早时点覆盖较晚的记录。")
            prior.append(old)

    for key, row in changes.items():
        old = current.get(key)
        if old == row:
            continue
        require(not old or old[4] == row[4], "同一项目单位有变化，请先核实口径。")
        replace(key, row[5])
        current[key] = row
    # An explicit zero closes only this position. Cash and pending proceeds
    # always require independent observations, even after a confirmed sale.
    for (account, item, field), row in changes.items():
        if field != "数量" or Decimal(row[3]) != 0:
            continue
        for related in ("市值", "可卖", "占比", "成本价", "现价"):
            key = (account, item, related)
            require(key not in changes or Decimal(changes[key][3]) == 0, "清仓数量与同批明细冲突。")
            if key not in changes:
                replace(key, row[5])


@contextmanager
def directory(parent: int | None, name: str, create: bool = False):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def read_file(folder: int) -> bytes:
    fd = os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "持仓文件须为独立普通文件。")
        body = stream.read(LIMIT + 1)
        require(0 < len(body) <= LIMIT, "持仓文件为空或过大，需先核实。")
        return body


def latest(root: int, through: str | None = None, *, skip_missing: bool = True) -> tuple[str, bytes]:
    dates = sorted((name for name in os.listdir(root) if DAY.fullmatch(name)
                    and (through is None or name <= through)), reverse=True)
    for day in dates:
        try:
            with directory(root, checked_date(day)) as folder:
                return day, read_file(folder)
        except FileNotFoundError:
            if not skip_missing:
                raise Invalid("missing_file 所选日期目录缺少持仓原件，需先核实。") from None
    return "", b""


def metadata(day: str, body: bytes) -> dict:
    if not day:
        return {"file": None, "base": "none"}
    return {"file": f"holdings/{day}/{FILE}", "base": hashlib.sha256(body).hexdigest()}


def projection(day: str, body: bytes, through: str | None) -> dict:
    require(day, "not_found 指定范围没有持仓快照。")
    try:
        current, _ = parse(day, body)
    except ValueError:
        raise Invalid("invalid_snapshot 快照格式不支持或内容无效，请核实原件。") from None
    # parse verifies the canonical, one-line-per-row table in source order.
    first = body.partition(HEADER.encode("utf-8"))[0].count(b"\n") + HEADER.count("\n") + 1
    rows = []
    for line, row in enumerate(current.values(), first):
        account, item, field, value, unit, stamp, source = row
        position = None
        if field == "数量":
            position = "held_as_of" if through else "held"
            if Decimal(value) == 0:
                position = "zero"
        rows.append({
            "account": account, "item": item, "field": field, "value": value, "unit": unit,
            "as_of": stamp, "source": source, "line": line, "carried": stamp[:10] < day,
            "position": position,
        })
    return {
        "schema": "jianwei.holdings.v1", **metadata(day, body), "date": day, "through": through,
        "coverage": {"scope": "listed_only", "unlisted": "unknown", "identity": "text_only"},
        "rows": rows,
    }


def publish(folder: int, body: bytes) -> None:
    name = ".snapshot-" + secrets.token_hex(16)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, FILE, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        try:
            os.unlink(name, dir_fd=folder)
        except FileNotFoundError:
            pass


def update(day: str, base: str, changes: dict[Key, Row]) -> dict:
    import fcntl

    with directory(None, "holdings", create=True) as root:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous, body = latest(root)
        require(metadata(previous, body)["base"] == base, "快照已变化，请重新核实后再更新。")
        require(day >= previous, "资料早于最近快照，不能回写覆盖。")
        current, prior = parse(previous, body) if previous else ({}, [])
        if day != previous:
            prior = []
        merge(day, current, prior, changes)
        result = render(day, current, prior)
        if result != body:
            with directory(root, day, create=True) as folder:
                publish(folder, result)
        return {**metadata(day, result), "changed": result != body}


def run(args: list[str]) -> dict:
    require(os.name == "posix" and hasattr(os, "O_NOFOLLOW"), "当前平台不支持受限持仓目录操作。")
    if args == ["update"]:
        return update(*read_batch())
    require(len(args) in (1, 2) and args[0] in {"latest", "read"},
            "用 latest 或 read [YYYY-MM-DD] 查询，update 从标准输入更新。")
    read = args[0] == "read"
    through = checked_date(args[1]) if len(args) == 2 else None
    try:
        with directory(None, "holdings") as root:
            day, body = latest(root, through, skip_missing=not read)
    except FileNotFoundError:
        day, body = "", b""
    return projection(day, body, through) if read else metadata(day, body)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:])))
    except Invalid as error:
        raise SystemExit(str(error)) from None
    except (ValueError, RecursionError):
        raise SystemExit("持仓输入、日期或快照格式无效。") from None
    except (OSError, ImportError, NotImplementedError):
        raise SystemExit("持仓读写未完成，请核实目录权限、链接和并发更新。") from None
