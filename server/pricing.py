"""XAI pricing for Vitual XRing billing (all values in VTX, 1 VTX = 100 cents)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING

from datetime import datetime
SHANGHAI = timezone(timedelta(hours=8))

INPUT_CHAR_RATE = Decimal("0.01") / Decimal(100)       # per char
OUTPUT_CHAR_RATE = Decimal("0.01") / Decimal(100)      # per char
TOKEN_RATE = Decimal("0.01") / Decimal(10000)           # input/output tokens
COMPUTE_RATE = Decimal("0.05") / Decimal(10000)         # per token
CACHE_RATE = Decimal("0.01") / Decimal(10000)           # per cached token


def is_peak(moment: datetime | None = None) -> bool:
    moment = (moment or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    if moment.weekday() >= 5:
        return False
    minutes = moment.hour * 60 + moment.minute
    return (9 * 60 <= minutes < 13 * 60) or (16 * 60 <= minutes < 18 * 60)


def period_name(moment: datetime | None = None) -> str:
    return "峰" if is_peak(moment) else "谷"


def calculate(input_chars: int, output_chars: int, input_tokens: int, output_tokens: int, cached_tokens: int = 0, moment: datetime | None = None) -> dict:
    peak = is_peak(moment)
    factor = Decimal(2) if peak else Decimal(1)
    input_cost = (Decimal(max(0, input_chars)) * INPUT_CHAR_RATE
                  + Decimal(max(0, input_tokens)) * TOKEN_RATE
                  + Decimal(max(0, cached_tokens)) * CACHE_RATE
                  + Decimal(max(0, input_tokens) + max(0, output_tokens)) * COMPUTE_RATE)
    output_cost = Decimal(max(0, output_chars)) * OUTPUT_CHAR_RATE + Decimal(max(0, output_tokens)) * TOKEN_RATE
    total = (input_cost + output_cost) * factor
    input_cost *= factor
    output_cost *= factor
    cents = int((total * 100).to_integral_value(rounding=ROUND_CEILING)) if total > 0 else 0
    cents = max(1, cents) if total > 0 else 0
    return {
        "peak": peak,
        "period": "峰" if peak else "谷",
        "factor": float(factor),
        "input_cost": float(input_cost.quantize(Decimal("0.000001"))),
        "output_cost": float(output_cost.quantize(Decimal("0.000001"))),
        "total": float(total.quantize(Decimal("0.000001"))),
        "charge_cents": cents,
        "charge": f"{Decimal(cents) / Decimal(100):.2f}",
        "title": f"XAI信息{'峰' if peak else '谷'}",
        "description": f"输入{input_cost:.4f} VTX 输出 {output_cost:.4f} VTX",
        "input_chars": input_chars, "output_chars": output_chars,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
    }


def next_boundary(moment: datetime | None = None) -> str:
    moment = (moment or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    return moment.isoformat()
