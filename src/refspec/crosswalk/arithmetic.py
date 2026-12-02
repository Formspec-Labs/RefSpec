"""Safe deterministic arithmetic evaluator for crosswalk dispositions and triage checks.

Evaluates plain arithmetic expressions (finite numeric literals, ``+ - * /``,
unary ``+ -``, parentheses) via ``ast.parse(..., mode="eval")`` without
executing arbitrary code. Rejects calls, imports, attribute traversal, power
operators (preventing exponential resource exhaustion), booleans, NaN/Inf, and
unbounded ASTs.

Row-level arithmetic extends the evaluator strictly to ``left``, ``right``,
``difference``, and dictionary lookup ``facts.<name>`` (never ``getattr``).
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable, Mapping
from typing import Any

MAX_EXPRESSION_LENGTH = 1024
MAX_AST_NODES = 256

_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_ROW_SCALAR_NAMES = frozenset({"left", "right", "difference"})


class ArithmeticEvaluationError(ValueError):
    """Raised when an arithmetic expression is malformed, disallowed, or non-finite."""


def is_finite_number(value: object) -> bool:
    """Return True only for finite real int/float values (strictly excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _parse_bounded_ast(expression: object) -> ast.Expression:
    if not isinstance(expression, str) or not expression.strip():
        raise ArithmeticEvaluationError("arithmetic expression must be a non-empty string")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ArithmeticEvaluationError(
            f"arithmetic expression exceeds maximum length ({len(expression)} > {MAX_EXPRESSION_LENGTH})"
        )
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise ArithmeticEvaluationError(f"invalid arithmetic syntax: {exc.msg}") from exc
    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise ArithmeticEvaluationError(
            f"arithmetic expression exceeds maximum AST complexity ({node_count} > {MAX_AST_NODES})"
        )
    return tree


def _finite_float(value: float, context: str) -> float:
    if not math.isfinite(value):
        raise ArithmeticEvaluationError(f"{context} produced non-finite value {value!r}")
    return value


def evaluate_arithmetic(expression: str) -> float:
    """Evaluate a literal-only arithmetic expression (finite numbers and ``+ - * /``)."""
    tree = _parse_bounded_ast(expression)

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, int | float):
                raise ArithmeticEvaluationError(f"disallowed constant {node.value!r} in arithmetic expression")
            try:
                return _finite_float(float(node.value), "literal")
            except OverflowError as exc:
                raise ArithmeticEvaluationError("numeric literal overflows float") from exc
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _finite_float(_UNARY_OPS[type(node.op)](_eval(node.operand)), "unary operation")
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            try:
                result = _BINARY_OPS[type(node.op)](left, right)
            except ZeroDivisionError as exc:
                raise ArithmeticEvaluationError("division by zero in arithmetic expression") from exc
            except OverflowError as exc:
                raise ArithmeticEvaluationError("arithmetic operation overflowed float") from exc
            return _finite_float(result, "binary operation")
        raise ArithmeticEvaluationError(f"disallowed syntax element {type(node).__name__} in arithmetic expression")

    return _eval(tree.body)


def row_expression_variables(expression: str) -> frozenset[str]:
    """Validate a row-arithmetic expression and return all referenced variable names."""
    tree = _parse_bounded_ast(expression)
    found: set[str] = set()

    def _visit(node: ast.AST) -> None:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, int | float):
                raise ArithmeticEvaluationError(f"disallowed constant {node.value!r}")
            try:
                _finite_float(float(node.value), "literal")
            except OverflowError as exc:
                raise ArithmeticEvaluationError("numeric literal overflows float") from exc
            return
        if isinstance(node, ast.Name):
            if node.id not in _ROW_SCALAR_NAMES:
                raise ArithmeticEvaluationError(
                    f"disallowed variable {node.id!r}; expected one of {sorted(_ROW_SCALAR_NAMES)} or facts.<name>"
                )
            found.add(node.id)
            return
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "facts":
                if node.attr.startswith("_"):
                    raise ArithmeticEvaluationError(f"disallowed private fact name {node.attr!r}")
                found.add(f"facts.{node.attr}")
                return
            raise ArithmeticEvaluationError("attribute access is allowed only for facts.<name>")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            _visit(node.operand)
            return
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
            _visit(node.left)
            _visit(node.right)
            return
        raise ArithmeticEvaluationError(f"disallowed syntax element {type(node).__name__} in row arithmetic")

    _visit(tree.body)
    return frozenset(found)


def evaluate_row_arithmetic(expression: str, variables: Mapping[str, Any]) -> float:
    """Evaluate a row-level arithmetic expression against ``left``, ``right``, ``difference``, and ``facts``."""
    tree = _parse_bounded_ast(expression)
    facts = variables.get("facts")

    def _resolve_scalar(name: str, value: object) -> float:
        if not is_finite_number(value):
            raise ArithmeticEvaluationError(f"row variable {name!r} is missing or not a finite number ({value!r})")
        return float(value)  # type: ignore[arg-type]

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, int | float):
                raise ArithmeticEvaluationError(f"disallowed constant {node.value!r}")
            try:
                return _finite_float(float(node.value), "literal")
            except OverflowError as exc:
                raise ArithmeticEvaluationError("numeric literal overflows float") from exc
        if isinstance(node, ast.Name):
            if node.id not in _ROW_SCALAR_NAMES:
                raise ArithmeticEvaluationError(f"disallowed variable {node.id!r}")
            if node.id not in variables:
                raise ArithmeticEvaluationError(f"row variable {node.id!r} is absent from row")
            return _resolve_scalar(node.id, variables[node.id])
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "facts":
                if node.attr.startswith("_"):
                    raise ArithmeticEvaluationError(f"disallowed private fact name {node.attr!r}")
                if not isinstance(facts, Mapping) or node.attr not in facts:
                    raise ArithmeticEvaluationError(f"facts.{node.attr} is absent from row")
                return _resolve_scalar(f"facts.{node.attr}", facts[node.attr])
            raise ArithmeticEvaluationError("attribute access is allowed only for facts.<name>")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _finite_float(_UNARY_OPS[type(node.op)](_eval(node.operand)), "unary operation")
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            try:
                result = _BINARY_OPS[type(node.op)](left, right)
            except ZeroDivisionError as exc:
                raise ArithmeticEvaluationError("division by zero in row arithmetic") from exc
            except OverflowError as exc:
                raise ArithmeticEvaluationError("row arithmetic overflowed float") from exc
            return _finite_float(result, "binary operation")
        raise ArithmeticEvaluationError(f"disallowed syntax element {type(node).__name__} in row arithmetic")

    return _eval(tree.body)


def parse_numeric_literal(formula: object) -> float | None:
    """Parse a literal numeric/boolean/arithmetic value for dated comparisons, or None."""
    if isinstance(formula, bool):
        return float(formula)
    if is_finite_number(formula):
        return float(formula)  # type: ignore[arg-type]
    if not isinstance(formula, str):
        return None
    stripped = formula.strip()
    if not stripped:
        return None
    if stripped.lower() in ("true", "false"):
        return float(stripped.lower() == "true")
    try:
        return evaluate_arithmetic(stripped)
    except ArithmeticEvaluationError:
        return None
