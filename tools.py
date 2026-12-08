# -*- coding: utf-8 -*-
"""Twins 的工具层：安全的四则运算 + 当前时间。

不依赖 Gradio / OpenAI，方便单测。
"""

from __future__ import annotations

import ast
import datetime
import operator

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_ALLOWED_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_node(node: ast.AST) -> float | int:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        return _ALLOWED_BINOPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY:
        return _ALLOWED_UNARY[type(node.op)](_eval_node(node.operand))
    raise ValueError("只支持数字、括号和加减乘除")


def calculator(expression: str) -> str:
    """安全计算：只允许数字、括号、+ - * / // %。"""
    if not isinstance(expression, str):
        return "表达式必须是字符串"
    expr = expression.strip()
    if not expr:
        return "表达式为空"
    if len(expr) > 200:
        return "表达式太长"
    try:
        value = _eval_node(ast.parse(expr, mode="eval"))
        if isinstance(value, complex) or abs(value) > 1_000_000_000_000:
            return "结果超出范围"
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value)
    except Exception as exc:
        return f"计算失败：{exc}"


def get_time() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "数学计算，只支持数字、括号和 + - * / // %",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "要计算的表达式"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "获取当前本地日期和时间",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

TOOL_FUNCS = {"calculator": calculator, "get_time": get_time}
