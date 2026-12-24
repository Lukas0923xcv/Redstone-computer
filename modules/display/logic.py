"""Truth tables of the binary-to-seven-segment conversion and their minimisation.

Bit 0 of the value is bit 0 of the units digit, so only n = value >> 1 has to be divided by
5, two bits of n at a time. The quotient digits are at most 3, 3 and 1, so they line up as the
binary number tens10 = value // 10 without any carry:

    n >> 3           = 5 * q1 + r1
    4 * r1 + n[2:1]  = 5 * q2 + r2
    2 * r2 + n[0]    = 5 * q3 + r3
    tens10 = 8 * q1 + 2 * q2 + q3        units = 2 * r3 + value[0]
"""
import itertools
import random

SEGMENTS = {0: "abcdef", 1: "bc", 2: "abdeg", 3: "abcdg", 4: "bcfg", 5: "acdfg",
            6: "acdefg", 7: "abc", 8: "abcdefg", 9: "abcdfg"}


def bits(name, value, n):
    return {f"{name}{i}": value >> i & 1 for i in range(n)}


def tables():
    """{stage: (input names, {input tuple: {output: bit}})}; missing inputs cannot occur."""
    def table(rows):
        rows = list(rows)
        names = list(rows[0][0])
        return names, {tuple(i[n] for n in names): o for i, o in rows}

    def digit(prefix, d):
        # Order in which the segments' drivers come along the panel, so that few wires cross.
        return {prefix + s: int(d is not None and s in SEGMENTS[d]) for s in "bcagdfe"}

    def upper(q1, q2, q3):
        t = 8 * q1 + 2 * q2 + q3
        out = digit("t", None if t == 0 else t % 10)
        h = t // 10
        # Only 1 and 2 occur: a, d, e and g always light together, f never does.
        return out | {"hb": int(h > 0), "hc": int(h == 1), "h2": int(h == 2)}

    return {
        "div1": table(({f"v{4 + i}": n >> i & 1 for i in range(4)},
                       bits("q1_", n // 5, 2) | bits("r1_", n % 5, 3)) for n in range(16)),
        "div2": table((bits("r1_", r, 3) | {"v3": m >> 1, "v2": m & 1},
                       bits("q2_", (4 * r + m) // 5, 2) | bits("r2_", (4 * r + m) % 5, 3))
                      for r in range(5) for m in range(4)),
        "div3": table((bits("r2_", r, 3) | {"v1": m},
                       {"q3": (2 * r + m) // 5} | bits("r3_", (2 * r + m) % 5, 3))
                      for r in range(5) for m in range(2)),
        "units": table((bits("r3_", r, 3) | {"v0": m}, digit("u", 2 * r + m))
                       for r in range(5) for m in range(2)),
        "upper": table((bits("q1_", t >> 3, 2) | bits("q2_", t >> 1 & 3, 2) | {"q3": t & 1},
                        upper(t >> 3, t >> 1 & 3, t & 1))
                       # q1, q2, q3 that some value really produces
                       for t in sorted({encode(v) for v in range(256)})),
    }


def encode(v):
    n = v >> 1
    q1, r1 = divmod(n >> 3, 5)
    q2, r2 = divmod(4 * r1 + (n >> 1 & 3), 5)
    return 8 * q1 + 2 * q2 + (2 * r2 + (n & 1)) // 5


def minimise(names, rows, tries=300):
    """Multi-output sum of products with few products (randomised greedy, fixed seed)."""
    outputs = list(next(iter(rows.values())))
    need = {(v, o) for v, out in rows.items() for o in outputs if out[o]}
    options = []
    for cube in itertools.product((0, 1, None), repeat=len(names)):
        inside = [v for v in rows if all(c in (None, b) for c, b in zip(cube, v))]
        if inside and any(c is not None for c in cube):
            legal = [o for o in outputs if all(rows[v][o] for v in inside)]
            if legal:
                options.append((cube, frozenset((v, o) for v in inside for o in legal)))
    options = [(c, s) for c, s in options if not any(s < t for _, t in options)]
    rng, best = random.Random(1), None
    for _ in range(tries):
        left, chosen = set(need), []
        while left:
            top = max(len(s & left) for _, s in options)
            c = rng.choice([o for o in options if len(o[1] & left) >= top - rng.randrange(2)
                            and o[1] & left])
            chosen.append(c)
            left -= c[1]
        for c in list(chosen):
            if need <= set().union(*(s for d, s in chosen if d != c[0])):
                chosen.remove(c)
        if best is None or len(chosen) < len(best):
            best = chosen
    # Drop connections that another product already makes.
    links = {(c, o) for c, s in best for _, o in s}
    for link in sorted(links, key=str):
        rest = links - {link}
        if all(any(o == p and (v, o) in dict(best)[c] for c, p in rest)
               for v, o in need if o == link[1]):
            links = rest
    term = {c: {n: b for n, b in zip(names, c) if b is not None} for c, _ in best}
    return {o: [term[c] for c, _ in best if (c, o) in links] for o in outputs}
