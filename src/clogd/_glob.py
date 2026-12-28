"""The spec's glob: "*" any run, "?" one character; anchored, case-sensitive, Unicode code points,
no special meaning for "/", "." or "["."""


def is_glob(s: str) -> bool:
    return "*" in s or "?" in s


def glob_matches(glob: str, value: str) -> bool:
    p, v = glob, value
    pi = vi = 0
    star, mark = -1, 0
    while vi < len(v):
        if pi < len(p) and p[pi] == "*":
            star, mark = pi, vi
            pi += 1
        elif pi < len(p) and (p[pi] == "?" or p[pi] == v[vi]):
            pi += 1
            vi += 1
        elif star >= 0:
            pi = star + 1
            mark += 1
            vi = mark
        else:
            return False
    while pi < len(p) and p[pi] == "*":
        pi += 1
    return pi == len(p)
