"""Single-currency cash portfolios. Read one bounded snapshot from stdin, never trade."""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, localcontext

MAX_BYTES = 256 * 1024
ZERO = Decimal(0)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    require(len(obj) == len(pairs), "JSON 包含重复字段")
    return obj


def fields(obj: object, required: set[str], optional: set[str]) -> None:
    require(isinstance(obj, dict) and required <= obj.keys() <= required | optional,
            "字段缺失或存在未知字段")


def mapping(obj: object, limit: int) -> dict:
    require(isinstance(obj, dict) and len(obj) <= limit and
            all(re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name) for name in obj),
            "请使用限长的匿名标识和规定的条目数")
    return obj


def quantity(value: object, minimum: int = 0) -> int:
    require(type(value) is int and minimum <= value <= 10**12, "数量须为范围内的整数")
    return value


def amount(value: object, minimum: int = 0) -> Decimal:
    require(type(value) in (str, int) and
            bool(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,8})?", str(value))),
            "金额、权重和收益率须为规定精度的十进制字符串或整数")
    result = Decimal(value)
    require(result >= minimum, "金额、权重或收益率越界")
    return result


@dataclass
class Position:
    qty: int
    sellable: int
    mark: Decimal
    lot: int
    tick: Decimal
    weights: dict[str, Decimal]
    # Initial marked value plus net outlay, including execution costs.
    basis: Decimal

    @classmethod
    def read(cls, obj: dict) -> Position:
        fields(obj, {"qty", "mark", "lot", "tick"}, {"sellable", "weights"})
        qty = quantity(obj["qty"])
        sellable = quantity(obj.get("sellable", 0))
        mark, tick = amount(obj["mark"]), amount(obj["tick"])
        weights = {key: amount(weight) for key, weight in mapping(obj.get("weights", {}), 64).items()}
        require(sellable <= qty and mark > 0 and tick > 0 and sum(weights.values()) <= 1,
                "请核对可卖量、标记价、最小价差或互斥权重")
        return cls(qty, sellable, mark, quantity(obj["lot"], 1), tick, weights, qty * mark)


def snapshot(positions: dict[str, Position], cash: Decimal, available: Decimal) -> dict:
    values = {key: p.qty * p.mark for key, p in positions.items()}
    exposures: dict[str, Decimal] = {}
    for key, p in positions.items():
        for tag, weight in p.weights.items():
            exposures[tag] = exposures.get(tag, ZERO) + values[key] * weight
    invested = sum(values.values(), ZERO)
    return {"qty": {key: p.qty for key, p in positions.items()},
            "sellable": {key: p.sellable for key, p in positions.items()},
            "values": values, "cash": cash, "available": available, "wealth": invested + cash,
            "exposures": exposures, "unmapped": invested - sum(exposures.values(), ZERO)}


def apply_trade(order: dict, positions: dict[str, Position], cash: Decimal,
                available: Decimal, *, receipt: bool) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    key = order["asset"]
    require(isinstance(key, str) and key in positions, "未知交易标的")
    p = positions[key]
    qty = quantity(order["qty"], -(10**12))
    credit = order.get("credit", False)
    require(type(credit) is bool and (qty < 0 or "credit" not in order),
            "只有卖出可声明卖款是否可用")
    price, fee = amount(order["price"]), amount(order["fee"])
    require(qty != 0, "交易量不得为零")
    require(receipt or qty % p.lot == 0, "拟交易量须为整手")
    require(price > 0 and price % p.tick == 0, "交易价格须符合最小价差")
    require(-qty <= p.sellable, "可卖份额不足")
    outlay = qty * price + fee
    cash -= outlay
    # A sale with unconfirmed settlement cannot fund subsequent purchases.
    available -= outlay if credit else max(outlay, ZERO)
    require(available >= 0, "可用现金不足")
    p.qty += qty
    p.sellable += min(qty, 0)
    p.basis += outlay
    return cash, available, fee, qty * (price - p.mark)


def apply_batch(trades: list, positions: dict[str, Position], cash: Decimal,
                available: Decimal, *, receipts: bool) -> tuple[dict, dict]:
    require(isinstance(trades, list) and len(trades) <= 512, "交易列表无效")
    required = {"asset", "qty", "price", "fee"}
    if receipts:
        required.add("ref")
    seen: set[str] = set()
    fees = spread = ZERO
    for trade in trades:
        fields(trade, required, {"credit"})
        if receipts:
            ref = trade["ref"]
            require(isinstance(ref, str) and bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", ref))
                    and ref not in seen, "请核对匿名成交回报标识是否有效且唯一")
            seen.add(ref)
        cash, available, fee, cost = apply_trade(trade, positions, cash, available, receipt=receipts)
        fees += fee
        spread += cost
    return snapshot(positions, cash, available), {"fees": fees, "spread": spread}


def reconcile(position: Position, target: dict) -> dict:
    """Count same-direction outstanding quantities once, without booking them."""
    fields(target, {"qty", "open_buy", "open_sell"}, set())
    gap = quantity(target["qty"]) - position.qty
    buy, sell = quantity(target["open_buy"]), quantity(target["open_sell"])
    require(sell <= position.qty, "未成卖量超过持仓")
    covered_buy = min(buy, max(gap, 0))
    covered_sell = min(sell, max(-gap, 0))
    remaining = gap - covered_buy + covered_sell
    return {"gap": gap, "remaining": remaining, "excess_buy": buy - covered_buy,
            "excess_sell": sell - covered_sell, "whole_lots": remaining % position.lot == 0}


def shocked_pnl(state: dict, initial: Decimal, returns: dict[str, Decimal]) -> Decimal:
    # Shock each instrument only once. Look-through weights are for disclosure.
    return state["wealth"] - initial + sum(
        state["values"][key] * change for key, change in returns.items())


def calculate(data: dict) -> dict:
    fields(data, {"cash", "assets"}, {"available", "fills", "orders", "scenarios", "end_prices", "targets"})
    cash = amount(data["cash"])
    available = amount(data.get("available", data["cash"]))
    require(available <= cash, "可用现金不能超过账面现金")
    positions = {key: Position.read(value) for key, value in mapping(data["assets"], 128).items()}
    require(bool(positions), "至少提供一个标的")
    before = snapshot(positions, cash, available)
    current, actual_costs = apply_batch(data.get("fills", []), positions, cash, available, receipts=True)
    result = {"before": before, "current": current}
    if "targets" in data:
        targets = mapping(data["targets"], 128)
        require(targets.keys() <= positions.keys(), "目标含未知标的")
        result["gaps"] = {key: reconcile(positions[key], target) for key, target in targets.items()}
    if "end_prices" in data:
        end = data["end_prices"]
        require(isinstance(end, dict) and end.keys() == positions.keys(), "期末价须恰好覆盖所有标的")
        contribution = {key: p.qty * amount(end[key]) - p.basis for key, p in positions.items()}
        total = sum(contribution.values(), ZERO)
        result["period"] = {"contribution": contribution, "pnl": total,
                            "wealth": before["wealth"] + total}

    # All factual results are complete before any hypothetical trade is applied.
    projected, proposed_costs = apply_batch(data.get("orders", []), positions,
                                           current["cash"], current["available"], receipts=False)
    result["projected"] = projected
    result["costs"] = {"fills": actual_costs, "orders": proposed_costs}
    scenarios = {}
    for name, changes in mapping(data.get("scenarios", {}), 32).items():
        require(isinstance(changes, dict) and changes.keys() == positions.keys(),
                "每个情形须恰好覆盖所有标的")
        returns = {key: amount(value, -1) for key, value in changes.items()}
        stay = shocked_pnl(current, current["wealth"], returns)
        act = shocked_pnl(projected, current["wealth"], returns)
        scenarios[name] = {"stay": stay, "act": act, "difference": act - stay}
    result["scenarios"] = scenarios
    return result


def decimal_string(value: Decimal) -> str:
    return format(value, "f") if value else "0"


def main() -> int:
    try:
        require(len(sys.argv) == 1, "仅接受标准输入")
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, "输入过大")
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        except (ValueError, RecursionError):
            raise ValueError("JSON 编码、键或结构无效") from None
        with localcontext() as context:
            # Enough for bounded quantity × price × shock plus all orders.
            context.prec = 80
            result = calculate(data)
    except ValueError as error:
        print(f"rebalance: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, default=decimal_string, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
