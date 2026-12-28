"""Which countries of a line still need their map: left.py SINCE CODE... < names of the releases that are out.
A country is left out when it has a map with the build number SINCE or a higher one."""
import re
import sys


def left(since, codes, tags):
    out = {m[1].upper() for m in (re.fullmatch(r"([a-z]{2}(?:-[a-z]{2})?)-[0-9.]+-([0-9]+)", t.strip()) for t in tags) if m and int(m[2]) >= since}
    return [c for c in dict.fromkeys(codes) if c not in out]


if __name__ == "__main__":
    print(*left(int(sys.argv[1]), sys.argv[2:], sys.stdin))
