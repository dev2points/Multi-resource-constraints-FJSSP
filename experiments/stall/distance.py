"""Các lịch tốt của cùng instance cách nhau bao xa?"""
import statistics as st
from itertools import combinations
from pool import pool, BEST
def dist(a, b):
    d = [abs(x[1] - y[1]) for x, y in zip(a, b)]
    mach = st.mean(x[0] != y[0] for x, y in zip(a, b))
    inv = tot = 0
    for i, j in combinations(range(len(a)), 2):
        if a[i][0] == a[j][0] and b[i][0] == b[j][0]:
            tot += 1; inv += (a[i][1] < a[j][1]) != (b[i][1] < b[j][1])
    return max(d), st.mean(d), st.mean(x > 14 for x in d), mach, inv / max(1, tot)
def main():
  for i in (0, 3, 5, 8):
      P, seen = [], set()
      for c, n, s in pool(i):
          if tuple(s) in seen: continue
          seen.add(tuple(s)); P.append((c, n, s))
      print(f"\nlcbrtu_{i}: {len(P)} lịch khác nhau, Cmax {[c for c, _, _ in P]}")
      top = P[0]
      for c, n, s in P[1:9]:
          m = dist(top[2], s)
          print(f"  {top[0]} vs {c} {n[-52:]:52s} dời max {m[0]:3d} TB {m[1]:5.1f} | op dời >14: {m[2]:.0%} | khác máy {m[3]:.0%} | đảo thứ tự {m[4]:.0%}")
      near = [p for p in P if p[0] <= BEST[i] * 1.03]
      v = [dist(a[2], b[2]) for a, b in combinations(near, 2)]
      if v: print(f"  mọi cặp trong 3% ({len(near)} lịch): dời TB {st.mean(x[1] for x in v):.1f}, op dời >14 {st.mean(x[2] for x in v):.0%}, khác máy {st.mean(x[3] for x in v):.0%}, đảo thứ tự {st.mean(x[4] for x in v):.0%}")
if __name__ == "__main__": main()
