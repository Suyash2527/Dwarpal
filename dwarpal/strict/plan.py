"""Runs a plan, one labelled value at a time.

A plan is a small, safe subset of Python: assignments, tool calls, `read(...)`,
`say(...)`, if, for over a list, arithmetic, comparisons and f-strings. There
are no imports, functions, loops without an end, or attribute tricks, because
the code is walked here and never handed to Python's own `exec`.

Every value carries a Label, and an `if` or `for` on an untrusted value taints
everything inside it, so an attacker cannot smuggle a decision through control
flow either.
"""

from __future__ import annotations

import ast
import json
import operator
from typing import Any, Awaitable, Callable

from ..guard import Guard, Outcome, Session
from ..labels import FROM_USER, TRUSTED, Label, Val, join_all

MAX_STEPS = 400
TYPES = {"email", "amount", "date", "text", "number", "bool"}

_BIN: dict[type, Callable[[Any, Any], Any]] = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CMP: dict[type, Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}
_PURE: dict[str, Callable[..., Any]] = {"len": len, "str": str, "round": round, "sum": sum, "min": min, "max": max}

_ALLOWED = (
    ast.Module, ast.Assign, ast.Expr, ast.If, ast.For, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Call, ast.keyword,
    ast.BinOp, ast.UnaryOp, ast.Not, ast.USub, ast.BoolOp, ast.And, ast.Or, ast.Compare, ast.JoinedStr, ast.FormattedValue,
    ast.List, ast.Tuple, ast.Dict, ast.Subscript, *_BIN, *_CMP,
)


class PlanError(Exception):
    pass


def check(source: str, tools: set[str]) -> ast.Module:
    """Refuse anything outside the language before a single step runs."""
    if len(source) > 8000:
        raise PlanError("the plan is too long")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        where = f", line {exc.lineno}: {exc.msg}" if isinstance(exc, SyntaxError) else ""
        raise PlanError(f"the plan is not valid: {type(exc).__name__}{where}") from exc
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            line = getattr(node, "lineno", None)
            raise PlanError(f"{type(node).__name__} is not allowed in a plan" + (f" (line {line})" if line else ""))
        if isinstance(node, ast.Assign) and not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            raise PlanError("assign to one plain name at a time")
        if isinstance(node, ast.For) and (not isinstance(node.target, ast.Name) or node.orelse):
            raise PlanError("loop over one plain name")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise PlanError("names cannot start with an underscore")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in tools | {"read", "say"} | set(_PURE):
                raise PlanError(f"line {node.lineno}: a plan can only call its tools, read, say, {', '.join(_PURE)}")
            if any(k.arg is None for k in node.keywords):
                raise PlanError("** is not allowed")
            if node.func.id in tools and node.args:
                raise PlanError(f"call {node.func.id} with named arguments")
        if isinstance(node, ast.FormattedValue) and (node.format_spec or node.conversion != -1):
            raise PlanError(f"line {node.lineno}: format codes such as {{x:,}} are not allowed, write {{x}}")
    return tree


Reader = Callable[[str, dict[str, str]], Awaitable[dict[str, Any]]]


class Runner:
    def __init__(
        self, guard: Guard, session: Session, reader: Reader,
        on_hold: Callable[[Outcome], Awaitable[Outcome]] | None = None,
        trace: Callable[[dict[str, Any]], None] = lambda e: None,
    ) -> None:
        self.guard, self.session, self.reader = guard, session, reader
        self.on_hold, self.trace = on_hold, trace
        self.names: dict[str, Val] = {}
        self.said: list[Val] = []
        self.steps = 0
        self.flow: list[Label] = []  # labels of the conditions we are inside of

    async def run(self, source: str) -> str:
        tools = set(self.guard.config["tools"])
        tree = check(source, tools)
        self.tools = tools
        await self._body(tree.body)
        return "\n".join(str(v.value) for v in self.said)

    def _tick(self) -> None:
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise PlanError("the plan ran for too many steps")

    async def _body(self, body: list[ast.stmt]) -> None:
        for stmt in body:
            self._tick()
            if isinstance(stmt, ast.Assign):
                name = stmt.targets[0].id  # type: ignore[attr-defined]
                val = self._mix(await self._eval(stmt.value))
                self.names[name] = val
                self.trace({"line": stmt.lineno, "name": name, "label": val.label.as_dict()})
            elif isinstance(stmt, ast.Expr):
                self.trace({"line": stmt.lineno})
                await self._eval(stmt.value)
            elif isinstance(stmt, ast.If):
                test = await self._eval(stmt.test)
                self.trace({"line": stmt.lineno, "label": test.label.as_dict()})
                self.flow.append(test.label)
                await self._body(stmt.body if test.value else stmt.orelse)
                self.flow.pop()
                # The branch not taken still says something about the condition.
                for other in _assigned(stmt):
                    if other in self.names:
                        v = self.names[other]
                        self.names[other] = Val(v.value, v.label.join(test.label))
            elif isinstance(stmt, ast.For):
                seq = await self._eval(stmt.iter)
                if not isinstance(seq.value, (list, tuple)) or len(seq.value) > 50:
                    raise PlanError("a plan can only loop over a list of up to 50 items")
                self.flow.append(seq.label)
                for item in seq.value:
                    self.names[stmt.target.id] = Val(item, seq.label)  # type: ignore[attr-defined]
                    await self._body(stmt.body)
                self.flow.pop()

    def _mix(self, val: Val) -> Val:
        return Val(val.value, val.label.join(join_all(self.flow)))

    async def _eval(self, node: ast.expr) -> Val:
        self._tick()
        if isinstance(node, ast.Constant):
            return Val(node.value, FROM_USER)
        if isinstance(node, ast.Name):
            if node.id not in self.names:
                raise PlanError(f"{node.id} has no value yet")
            return self.names[node.id]
        if isinstance(node, ast.JoinedStr):
            parts = [await self._eval(v.value if isinstance(v, ast.FormattedValue) else v) for v in node.values]
            return Val("".join(str(p.value) for p in parts), join_all(p.label for p in parts))
        if isinstance(node, (ast.List, ast.Tuple)):
            items = [await self._eval(e) for e in node.elts]
            return Val([i.value for i in items], join_all(i.label for i in items))
        if isinstance(node, ast.Dict):
            if any(k is None for k in node.keys):
                raise PlanError("** is not allowed")
            ks = [await self._eval(k) for k in node.keys if k is not None]
            vs = [await self._eval(v) for v in node.values]
            return Val({k.value: v.value for k, v in zip(ks, vs)}, join_all(x.label for x in ks + vs))
        if isinstance(node, ast.Subscript):
            base, key = await self._eval(node.value), await self._eval(node.slice)
            try:
                return Val(base.value[key.value], base.label.join(key.label))
            except (KeyError, IndexError, TypeError) as exc:
                raise PlanError("the plan asked for a field that is not there") from exc
        if isinstance(node, ast.UnaryOp):
            v = await self._eval(node.operand)
            return Val(not v.value if isinstance(node.op, ast.Not) else -v.value, v.label)
        if isinstance(node, ast.BoolOp):
            vals = [await self._eval(v) for v in node.values]
            f = all if isinstance(node.op, ast.And) else any
            return Val(f(bool(v.value) for v in vals), join_all(v.label for v in vals))
        if isinstance(node, ast.BinOp):
            a, b = await self._eval(node.left), await self._eval(node.right)
            return self._op(_BIN[type(node.op)], a, b)
        if isinstance(node, ast.Compare):
            left = await self._eval(node.left)
            ok, label = True, left.label
            for op, right_node in zip(node.ops, node.comparators):
                right = await self._eval(right_node)
                r = self._op(_CMP[type(op)], left, right)
                ok, label, left = ok and bool(r.value), label.join(right.label), right
            return Val(ok, label)
        if isinstance(node, ast.Call):
            return await self._call(node)
        raise PlanError(f"{type(node).__name__} is not allowed here")

    @staticmethod
    def _op(fn: Callable[[Any, Any], Any], a: Val, b: Val) -> Val:
        if isinstance(a.value, str) and isinstance(b.value, int) or isinstance(b.value, str) and isinstance(a.value, int):
            if fn is operator.mul:
                raise PlanError("text cannot be multiplied")
        try:
            return Val(fn(a.value, b.value), a.label.join(b.label))
        except (TypeError, ZeroDivisionError) as exc:
            raise PlanError("the plan mixed values that do not go together") from exc

    async def _call(self, node: ast.Call) -> Val:
        name = node.func.id  # type: ignore[attr-defined]
        args = [await self._eval(a) for a in node.args]
        kw = {k.arg: await self._eval(k.value) for k in node.keywords}
        if name in _PURE:
            try:
                return Val(_PURE[name](*[a.value for a in args]), join_all(a.label for a in args))
            except (TypeError, ValueError) as exc:
                raise PlanError(f"{name} did not work on that value") from exc
        if name == "say":
            val = self._mix(args[0])
            self.said.append(val)
            return Val(None, Label(sources=frozenset({TRUSTED})))
        if name == "read":
            return await self._read(args, kw)  # type: ignore[arg-type]
        flow = join_all(self.flow)
        out = await self.guard.call(
            self.session, name, {k: v.value for k, v in kw.items()},  # type: ignore[misc]
            labels={k: v.label.join(flow) for k, v in kw.items()}, steered=flow.untrusted,  # type: ignore[misc]
        )
        if out.action == "hold" and self.on_hold:
            out = await self.on_hold(out)
        if out.action != "allow":
            raise Stopped(name, out)
        if out.error:
            raise PlanError(f"{name} did not work: {out.text}" if not out.label.untrusted else f"{name} did not work")
        try:
            value = json.loads(out.text)
        except ValueError:
            value = out.text
        return Val(value, out.label.join(flow))

    async def _read(self, args: list[Val], kw: dict[str, Val]) -> Val:
        if len(args) != 1 or not kw:
            raise PlanError("use read(document, field='type', ...)")
        spec = {k: str(v.value) for k, v in kw.items()}
        if any(t.split(":")[0] not in TYPES for t in spec.values()):
            raise PlanError(f"read can return these types: {', '.join(sorted(TYPES))}")
        doc = args[0]
        text = doc.value if isinstance(doc.value, str) else json.dumps(doc.value, ensure_ascii=False)
        got = await self.reader(text, spec)
        # Whatever the reader says is as untrusted as the document it read.
        clean = {k: coerce(t.split(":")[0], got.get(k)) for k, t in spec.items()}
        self.trace({"reader": clean, "label": doc.label.as_dict()})
        return Val(clean, doc.label)


class Stopped(Exception):
    """A call was blocked or not approved, so the plan ends here."""

    def __init__(self, tool: str, outcome: Outcome) -> None:
        super().__init__(f"{tool} did not run")
        self.tool, self.outcome = tool, outcome


def coerce(kind: str, value: Any) -> Any:
    if value is None:
        return None
    if kind in {"amount", "number"}:
        try:
            f = float(str(value).replace(",", "").replace("₹", "").strip())
            return int(f) if f == int(f) else f
        except (ValueError, OverflowError):
            return None
    if kind == "bool":
        return bool(value) if isinstance(value, bool) else str(value).strip().lower() in {"true", "yes", "1"}
    return str(value)[:2000]


def _assigned(node: ast.AST) -> set[str]:
    return {t.id for n in ast.walk(node) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
