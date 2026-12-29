# batch-diff · 设备测试数据批次对比

## 中文

- 开发 Python 命令行工具与离线 JavaScript 页面，按设备编号和测试项对齐两批 CSV，统一单位后用十进制运算判定超差，并将缺失、重复及单位冲突追溯到原始行。在 Linux 合成基准中比对两份各 100 万行的 CSV，准确定位全部 1,000 个预设超差设备。

## English

- Built a Python CLI and offline JavaScript viewer to match CSV measurements by device and test, compare readings with exact decimal arithmetic after unit conversion, and trace missing rows, duplicates and unit conflicts to source lines. Identified all 1,000 injected shifts by device ID in a Linux benchmark on two synthetic CSVs with one million rows each.

## 面试时如何核实

[实测记录](../benchmarks/benchmark.md)的行数按每份文件计算。[基准脚本](../benchmarks/bench.py)的 `generate` 每隔 1,000 行给待比电压增加 1 V，`verify` 校验发现总数和具体设备编号集合。这个结果只描述合成输入上的核验，不代表现场故障检出率。
