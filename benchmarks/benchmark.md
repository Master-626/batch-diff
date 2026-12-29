# batch-diff benchmark

`python3 benchmarks/bench.py --rows 100000 1000000 --seed 42`

2026-12-27 · Python 3.13.5 · 8 logical CPUs · Linux

Wall time runs from launch of a fresh CLI process through exit, including both reads,
comparison with default rules and all three report writes. Generation, verification and
cleanup are excluded. Peak RSS comes from wait4 for each child. Throughput counts both files.

| Rows per file | Wall (s) | Peak RSS (KiB) | Peak RSS (MiB) | Input rows/s | OK | Shift | Blocked | Findings | Exit |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100000 | 1.827364403 | 145328 | 141.922 | 109447.25 | 99900 | 100 | 0 | 100 | 1 |
| 1000000 | 28.243728497 | 1271032 | 1241.242 | 70812.18 | 999000 | 1000 | 0 | 1000 | 1 |
