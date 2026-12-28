"""
The functions a PDF carries inside itself, as something Python can call.

A spot colour names an ink no screen has, and brings a function along that says
which ordinary colour stands in for it. Whoever wants to know what grey a spot
colour becomes has to work that function out. All four kinds are here: a table
(0), a curve between two colours (2), several curves in a row (3) and a small
program (4).
"""
import math
import operator
import re
from itertools import product

from pikepdf import Array


def _numbers(values):
    return [float(value) for value in values]


def _clamped(values, limits):
    if limits is None:
        return tuple(values)
    return tuple(min(max(value, limits[2 * i]), limits[2 * i + 1])
                 for i, value in enumerate(values[:len(limits) // 2]))


def _between(x, low, high, to_low, to_high):
    return to_low if high == low else to_low + (x - low) * (to_high - to_low) / (high - low)


def callable_from(function):
    """`function` as a callable from a sequence of numbers to a tuple of them.

    Raises ValueError for one that is damaged or of a kind that does not exist.
    An array of functions gives one number each.
    """
    if isinstance(function, Array):
        parts = [callable_from(part) for part in function]
        return lambda xs: tuple(part(xs)[0] for part in parts)
    try:
        kind = int(function["/FunctionType"])
        domain = _numbers(function["/Domain"])
        limits = _numbers(function["/Range"]) if "/Range" in function else None
        work = {0: _table, 2: _curve, 3: _row_of_curves, 4: _program}[kind](
            function, domain, limits)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"unusable PDF function: {exc}") from exc

    def call(xs):
        if len(xs) * 2 != len(domain):
            raise ValueError("wrong number of inputs for a PDF function")
        try:
            return _clamped(work(_clamped(xs, domain)), limits)
        except (ArithmeticError, IndexError, TypeError) as exc:
            raise ValueError(f"a PDF function failed: {exc}") from exc
    return call


def _table(function, domain, limits):
    size = [int(n) for n in function["/Size"]]
    bits = int(function["/BitsPerSample"])
    outputs = len(limits) // 2
    encode = (_numbers(function["/Encode"]) if "/Encode" in function
              else [n for length in size for n in (0, length - 1)])
    decode = _numbers(function["/Decode"]) if "/Decode" in function else limits
    data = function.read_bytes()
    top = (1 << bits) - 1
    if len(data) * 8 < math.prod(size) * outputs * bits:
        raise ValueError("a PDF function's table is too short")

    def sample(number):
        first = number * bits
        last = first + bits
        word = int.from_bytes(data[first // 8:(last + 7) // 8], "big")
        return (word >> (-last % 8)) & top

    def work(xs):
        places = []
        for i, x in enumerate(xs):
            at = _between(x, domain[2 * i], domain[2 * i + 1], encode[2 * i], encode[2 * i + 1])
            at = min(max(at, 0), size[i] - 1)
            low = min(int(at), max(size[i] - 2, 0))
            places.append((low, at - low))
        total = [0.0] * outputs
        for corner in product((0, 1), repeat=len(places)):
            weight, index, step = 1.0, 0, 1
            for (low, part), up, length in zip(places, corner, size):
                weight *= part if up else 1 - part
                index += (low + up) * step
                step *= length
            if weight:
                for j in range(outputs):
                    total[j] += weight * sample(index * outputs + j)
        return tuple(_between(value, 0, top, decode[2 * j], decode[2 * j + 1])
                     for j, value in enumerate(total))
    return work


def _curve(function, _domain, _limits):
    start = _numbers(function["/C0"]) if "/C0" in function else [0.0]
    end = _numbers(function["/C1"]) if "/C1" in function else [1.0]
    power = float(function["/N"])
    return lambda xs: tuple(a + xs[0] ** power * (b - a) for a, b in zip(start, end))


def _row_of_curves(function, domain, _limits):
    parts = [callable_from(part) for part in function["/Functions"]]
    bounds = _numbers(function["/Bounds"])
    encode = _numbers(function["/Encode"])
    edges = [domain[0], *bounds, domain[1]]
    if len(parts) != len(bounds) + 1 or len(encode) < 2 * len(parts):
        raise ValueError("a PDF function's curves do not fit together")

    def work(xs):
        i = sum(xs[0] >= bound for bound in bounds)
        return parts[i]((_between(xs[0], edges[i], edges[i + 1],
                                  encode[2 * i], encode[2 * i + 1]),))
    return work


def _bitshift(value, by):
    return int(value) << int(by) if by >= 0 else int(value) >> -int(by)


_ONE = {
    "abs": abs, "neg": operator.neg, "ceiling": math.ceil, "floor": math.floor,
    "round": lambda a: math.floor(a + 0.5), "truncate": math.trunc, "cvi": math.trunc,
    "cvr": float, "sqrt": math.sqrt, "ln": math.log, "log": math.log10,
    "sin": lambda a: math.sin(math.radians(a)), "cos": lambda a: math.cos(math.radians(a)),
    "not": lambda a: (not a) if isinstance(a, bool) else ~int(a),
}
_TWO = {
    "add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv,
    "idiv": lambda a, b: math.trunc(a / b), "mod": math.fmod, "exp": operator.pow,
    "atan": lambda a, b: math.degrees(math.atan2(a, b)) % 360,
    "eq": operator.eq, "ne": operator.ne, "gt": operator.gt, "ge": operator.ge,
    "lt": operator.lt, "le": operator.le,
    "and": operator.and_, "or": operator.or_, "xor": operator.xor, "bitshift": _bitshift,
}


def _program(function, _domain, limits):
    text = re.sub(rb"%[^\r\n]*", b" ", function.read_bytes()).decode("latin-1")
    tokens = iter(re.findall(r"[{}]|[^\s{}]+", text))

    def block():
        out = []
        for token in tokens:
            if token == "}":
                return out
            if token == "{":
                out.append(block())
            elif re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)", token):
                out.append(float(token) if "." in token else int(token))
            else:
                out.append(token)
        raise ValueError("a PDF function's program does not end")

    if next(tokens, None) != "{":
        raise ValueError("a PDF function's program does not start")
    code = block()

    def run(code, stack):
        for i, step in enumerate(code):
            if isinstance(step, list):
                continue                    # belongs to the if after it
            if not isinstance(step, str):
                stack.append(step)
            elif step in _ONE:
                stack.append(_ONE[step](stack.pop()))
            elif step in _TWO:
                b, a = stack.pop(), stack.pop()
                stack.append(_TWO[step](a, b))
            elif step in ("true", "false"):
                stack.append(step == "true")
            elif step == "pop":
                stack.pop()
            elif step == "dup":
                stack.append(stack[-1])
            elif step == "exch":
                stack[-1], stack[-2] = stack[-2], stack[-1]
            elif step == "index":
                stack.append(stack[-1 - int(stack.pop())])
            elif step == "copy":
                count = int(stack.pop())
                if count:
                    stack.extend(stack[-count:])
            elif step == "roll":
                by, count = int(stack.pop()), int(stack.pop())
                if count:
                    by %= count
                    part = stack[-count:]
                    stack[-count:] = part[-by:] + part[:-by]
            elif step == "if":
                if stack.pop():
                    run(code[i - 1], stack)
            elif step == "ifelse":
                run(code[i - 2] if stack.pop() else code[i - 1], stack)
            else:
                raise ValueError(f"unknown word in a PDF function: {step}")

    def work(xs):
        stack = list(xs)
        run(code, stack)
        if len(stack) < len(limits) // 2:
            raise ValueError("a PDF function's program left too little behind")
        return tuple(float(value) for value in stack[-(len(limits) // 2):])
    return work
