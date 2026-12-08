import ast
from datetime import timedelta
import math
import operator

from sources.common import attempt
from llm_check import check

BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv}
COMPARE = {ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt,
           ast.LtE: operator.le, ast.Eq: operator.eq, ast.NotEq: operator.ne}


def numeric(expression, series):
    if len(expression) > 500:
        raise ValueError("Expression too long")
    evidence = []

    def history(name):
        points = series.get(name, ())
        if not points:
            raise LookupError(name)
        return points

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            point = history(node.id)[-1]
            evidence.append((node.id, point))
            return point.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = evaluate(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            return BINARY[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.Compare):
            values = [evaluate(operand) for operand in [node.left, *node.comparators]]
            return all(COMPARE[type(op)](left, right)
                       for op, left, right in zip(node.ops, values, values[1:]))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("delta", "falling") and len(node.args) == 2
                and not node.keywords and all(isinstance(arg, ast.Constant) for arg in node.args)):
            name, count = (arg.value for arg in node.args)
            if not isinstance(name, str) or type(count) is not int or not 1 <= count <= 3650:
                raise ValueError("Invalid rule arguments")
            points = history(name)
            if node.func.id == "falling":
                sample = points[-count-1:]
                if len(sample) != count + 1:
                    raise LookupError(name)
                evidence.extend((name, point) for point in sample)
                return all(left.value > right.value for left, right in zip(sample, sample[1:]))
            end = points[-1]
            start = next((p for p in reversed(points) if p.day <= end.day - timedelta(days=count)), None)
            if start is None:
                raise LookupError(name)
            evidence.extend(((name, start), (name, end)))
            return end.value - start.value
        raise ValueError("Unsupported syntax")

    result = evaluate(ast.parse(expression, mode="eval").body)
    if type(result) is not bool or not evidence:
        raise ValueError("Rule must return a boolean and use data")
    if not all(math.isfinite(point.value) for _, point in evidence):
        raise ValueError("Non-finite evidence")
    return ("YES" if result else "NO"), evidence


def evaluate_theses(theses, series, docs, cache):
    out = []
    for thesis in theses:
        groups = {"supports": [], "breaks": []}
        for group, checks in groups.items():
            for rule in thesis.get(group, []):
                if isinstance(rule, str):
                    status, evidence = attempt("Numeric thesis rule", lambda: numeric(rule, series),
                                               ("UNCLEAR", []))
                    checks.append((rule, status, evidence))
                    continue
                question = rule["text"]
                selectors = rule.get("documents", [])
                selected = [doc for name, doc in docs.items()
                            if name in selectors or name.split("/")[0] in selectors]
                results = [(doc, *attempt("OpenAI document check", lambda: check(cache, question, doc),
                                          ("UNCLEAR", ""))) for doc in selected]
                yes = [item for item in results if item[1] == "YES"]
                no = [item for item in results if item[1] == "NO"]
                if yes:
                    status, evidence = "YES", yes
                elif no and len(no) == len(results) and all(
                    any(name == selector or name.split("/")[0] == selector for name in docs)
                    for selector in selectors
                ):
                    status, evidence = "NO", no
                else:
                    status, evidence = "UNCLEAR", []
                checks.append((question, status, evidence))
        if any(status == "YES" for _, status, _ in groups["breaks"]):
            verdict = "BREAKING"
        elif any(status == "YES" for _, status, _ in groups["supports"]) and not any(
            status == "UNCLEAR" for _, status, _ in groups["breaks"]
        ):
            verdict = "HOLDING"
        else:
            verdict = "WEAKENING"
        out.append((thesis, verdict, groups))
    return out
