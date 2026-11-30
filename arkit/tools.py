from __future__ import annotations

import ast
import operator as op
import re

KB = {
    "price": {"basic": 10, "pro": 25, "enterprise": 60},
    "refund_days": {"basic": 7, "pro": 14, "enterprise": 30},
    "seat_limit": {"basic": 5, "pro": 50, "enterprise": 500},
}
PLANS = list(KB["price"])

_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv}
_REF = re.compile(r"\{(\d+)\}")


def fmt(v) -> str:
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.2f}"


def calculator(expr: str):
    """Evaluate + - * / over numbers. No names, calls, attributes or powers."""
    if len(expr) > 200:
        raise ValueError("expression too long")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        raise ValueError("unsupported expression")

    return ev(ast.parse(expr.strip(), mode="eval"))


def _resolve_refs(expr: str, prior: list) -> str:
    # {0} -> result of step 0. Regex substitution, never str.format on model output.
    return _REF.sub(lambda m: str(prior[int(m.group(1))]), expr)


def _calc_tool(args: dict, prior: list):
    return calculator(_resolve_refs(args["expr"], prior))


def _kb_tool(args: dict, prior: list):
    return KB[args["field"]][args["plan"]]


TOOLS = {"calculator": _calc_tool, "kb_lookup": _kb_tool}
REQUIRED = {"calculator": ["expr"], "kb_lookup": ["field", "plan"]}
