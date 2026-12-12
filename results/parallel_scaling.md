# Parallel scaling: end-to-end pricing (compile -> resolve -> batch price)

Environment: Python 3.12.3, NumPy 2.5.5, Linux-6.18.44-fc-v1607-x86_64-with-glibc2.39, 4 logical CPUs; seed 20261210; median of 2 runs; generation of the typed specs excluded; process start-up included.
Every parallel result was checked byte-identical (JSON) to the 1-worker result before its time was recorded.

| bonds | workers | median wall time | speedup vs 1 worker |
|---:|---:|---:|---:|
| 10,000 | 1 | 8.15 s | 1.00x |
| 10,000 | 2 | 5.48 s | 1.49x |
| 10,000 | 4 | 2.40 s | 3.40x |
| 50,000 | 1 | 47.74 s | 1.00x |
| 50,000 | 2 | 25.67 s | 1.86x |
| 50,000 | 4 | 13.66 s | 3.49x |

Why the split is end to end: shipping compiled contracts between processes is slower than computing them (exact Fractions pickle and unpickle slowly), so each worker compiles, resolves and prices its own contiguous slice and returns only JSON-ready rows. Below 2,000 rows the engine stays serial (process start-up dominates).
