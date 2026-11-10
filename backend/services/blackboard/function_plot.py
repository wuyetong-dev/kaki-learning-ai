"""Sample bounded mathematical expressions into ordinary blackboard strokes."""
from __future__ import annotations

import ast
import math
import operator
from collections.abc import Mapping

from services.blackboard.model import Board, CHALK

FUNCTIONS = {name: getattr(math, name) for name in ("sin", "cos", "tan", "sqrt", "log", "log10", "exp", "asin", "acos", "atan")}
FUNCTIONS["abs"] = abs
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def expression_tree(expression):
    if not isinstance(expression, str) or not 0 < len(expression) <= 160:
        raise ValueError("expression must contain 1 to 160 characters")
    tree = ast.parse(expression.replace("^", "**"), mode="eval")
    if len(list(ast.walk(tree))) > 64:
        raise ValueError("expression is too complex")
    def validate(node):
        if isinstance(node, ast.Expression):
            validate(node.body)
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float) and math.isfinite(node.value) and abs(node.value) <= 1e6:
            pass
        elif isinstance(node, ast.Name) and node.id in {"x", "pi", "e"}:
            pass
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            validate(node.operand)
        elif isinstance(node, ast.BinOp) and type(node.op) in {*OPERATORS, ast.Pow}:
            validate(node.left)
            validate(node.right)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and len(node.args) == 1 and not node.keywords:
            validate(node.args[0])
        else:
            raise ValueError("only x, pi, e, arithmetic and supported single-argument math functions are allowed")
    validate(tree)
    return tree.body


def value_at(node, x):
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return {"x": x, "pi": math.pi, "e": math.e}[node.id]
    if isinstance(node, ast.UnaryOp):
        value = value_at(node.operand, x)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.Call):
        return FUNCTIONS[node.func.id](value_at(node.args[0], x))
    left, right = value_at(node.left, x), value_at(node.right, x)
    if isinstance(node.op, ast.Pow):
        if abs(right) > 12 or abs(left) > 1e6:
            raise ValueError("power outside plotting budget")
        return math.pow(left, right)
    return OPERATORS[type(node.op)](left, right)


def plot_spec(spec):
    curves = spec.get("curves")
    if not isinstance(curves, list) or not 1 <= len(curves) <= 4:
        raise ValueError("function_plot needs 1 to 4 curves")
    parsed = []
    for curve in curves:
        if not isinstance(curve, Mapping):
            raise ValueError("each curve needs an expression")
        expression = curve.get("expression")
        parsed.append((expression, expression_tree(expression)))
    ranges = []
    for key, default in (("x_range", [-2 * math.pi, 2 * math.pi]), ("y_range", [-3, 3])):
        bounds = spec.get(key, default)
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise ValueError(f"{key} needs two numeric bounds")
        lo, hi = map(float, bounds)
        if not all(math.isfinite(v) and abs(v) <= 1e6 for v in (lo, hi)) or not 1e-6 < hi - lo <= 1e6:
            raise ValueError(f"{key} must be finite and increasing")
        ranges.append((lo, hi))
    return parsed, ranges


def sample_segments(tree, x_range, y_range, samples=601):
    """Never bridge a pole/domain gap or an out-of-view excursion."""
    xmin, xmax = x_range
    ymin, ymax = y_range
    segments, segment = [], []
    for index in range(samples):
        x = xmin + (xmax - xmin) * index / (samples - 1)
        try:
            y = value_at(tree, x)
            valid = math.isfinite(y) and ymin <= y <= ymax
            # A large jump within one pixel-sized x interval is not a line.
            if valid and segment and abs(y - segment[-1][1]) > (ymax - ymin) * .35:
                valid = False
        except (ValueError, ArithmeticError, TypeError):
            valid = False
        if valid:
            segment.append([x, y])
        else:
            if len(segment) > 1:
                segments.append(segment)
            segment = []
    if len(segment) > 1:
        segments.append(segment)
    return segments


def draw_function_plot(board: Board, spec, *, origin=None, size=None, color=None, label=None, id_prefix="plot"):
    parsed, (xr, yr) = plot_spec(spec)
    width = float(size or 520)
    height = width * .68
    left, top = origin or (70, 150)
    pad = max(22, width * .06)
    x0, x1 = left + pad, left + width - pad
    y0, y1 = top + pad, top + height - pad
    def point(x, y):
        return [x0 + (x - xr[0]) / (xr[1] - xr[0]) * (x1 - x0), y1 - (y - yr[0]) / (yr[1] - yr[0]) * (y1 - y0)]
    ids = {"shape": [], "labels": [], "sides": [], "marks": []}
    def add(kind, group, suffix, **fields):
        element = board.add({"id": f"{id_prefix}-{suffix}", "type": kind, "color": CHALK["white"], **fields})
        ids[group].append(element["id"])
        return element["id"]
    horizontal = min(yr[1], max(yr[0], 0))
    vertical = min(xr[1], max(xr[0], 0))
    add("arrow", "shape", "x-axis", points=[point(xr[0], horizontal), point(xr[1], horizontal)], width=2, label="x轴")
    add("arrow", "shape", "y-axis", points=[point(vertical, yr[0]), point(vertical, yr[1])], width=2, label="y轴")
    font = max(16, width / 28)
    add("text", "labels", "x-label", text="x", x=x1, y=point(0, horizontal)[1]+5, size=font)
    add("text", "labels", "y-label", text="y", x=point(vertical, 0)[0]+5, y=y0, size=font)
    for axis, limits in (("x", xr), ("y", yr)):
        for i in range(5):
            value = limits[0] + (limits[1] - limits[0]) * i / 4
            if axis == "x":
                px, py = point(value, horizontal)
                tick = [[px, py-4], [px, py+4]]
                tx, ty = px-12, py+7
            else:
                px, py = point(vertical, value)
                tick = [[px-4, py], [px+4, py]]
                tx, ty = px+7, py-8
            add("line", "marks", f"tick-{axis}-{i}", points=tick, width=1.5)
            add("text", "labels", f"tick-label-{axis}-{i}", text=f"{value:.2g}", x=tx, y=ty, size=font*.85)
    palette = [CHALK[name] for name in ("amber", "blue", "pink", "green")]
    for index, (expression, tree) in enumerate(parsed):
        stroke = palette[index]
        for part, segment in enumerate(sample_segments(tree, xr, yr)):
            add("polyline", "shape", f"curve-{index}-{part}", points=[point(x, y) for x, y in segment], color=stroke, width=2.8, label=f"y={expression}")
        add("text", "labels", f"legend-{index}", text=f"y={expression}", x=left+pad, y=top+height+index*(font+5), size=font, color=stroke)
    return {"shape_id": ids["shape"][0], "ids": ids, "box": {"x": left, "y": top, "w": width, "h": height+len(parsed)*(font+5)}, "mode": "exact"}
