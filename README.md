# batch-diff

Compare two CSV exports of device measurements locally. Rows can move and units can change between runs. **batch-diff** matches each device and test item, flags changes beyond tolerance and shows the original lines whenever a pair needs review.

在本地对比两批设备测试 CSV。即使两次导出的顺序、单位不同，也能按设备和测试项对齐读数，区分**数值超差**与**数据无法直接比较**，并从每条发现回到两份文件的原始行。

[Browser demo · 离线演示](demo/index.html) · [Live demo · 在线演示](https://master-626.github.io/batch-diff/demo/) · [Sample data · 合成样例](samples/) · [Benchmark · 实测记录](benchmarks/benchmark.md) · [设计取舍](docs/design-notes.zh.md) · [面试问答](docs/interview-qa.zh.md) · [简历表述](docs/resume-bullet.zh.md)

## Quick start · 快速开始

Open the local [demo/index.html](demo/index.html) in Chrome to explore the built-in sample. For the CLI, use Python 3.10+ from the repository root and choose a new output directory. The CLI uses only the standard library and needs no installation.

用 Chrome 直接打开本地 [demo/index.html](demo/index.html) 即可查看样例。命令行只依赖 Python 3.10+ 标准库，在仓库根目录运行即可。首次运行请使用尚不存在的输出目录。

```sh
python3 -m batch_diff samples/baseline.csv samples/candidate.csv --rules samples/rules.json --out review
```

```text
keys=8 ok=2 shift=2 blocked=4 findings=7
```

**Exit 1 is expected.** Open `review/report.md`. Six keys need review. Device `010` has duplicate time readings on **both** sides, so one blocked key contributes two findings.

**样例正常返回 1。** 打开 `review/report.md` 查看详情。需要复核的键共有 6 个，其中 `010/time` 在两边都重复，一个键产生两条发现，所以报告共有 7 条。

![Filter to two shifts, inspect a voltage change and trace both duplicate lists · 筛选超差，查看电压变化及两侧重复行](docs/demo.gif)

## Read the sample · 读懂样例

A is the [baseline](samples/baseline.csv) and B is the [candidate](samples/candidate.csv). Line numbers include the header. The [handwritten reference](samples/expected.json) contains the summary and all findings in report order.

A 是基准批，B 是待比批。行号从表头第 1 行算起。[独立编写的预期结果](samples/expected.json)保留汇总及按报告顺序排列的全部发现。

| Device / item · 设备与测试项 | A → B lines · 行号 | Decision · 判断依据 |
| --- | --- | --- |
| `007/voltage` | 2 → 3 | **OK** · 2.00 V → 2100 mV. At the 0.1 V limit / 恰好等于阈值 |
| `012/frequency` | 9 → 2 | **OK** · 655 kHz = 655000 Hz / 换算后相等 |
| `007/current` | 3 → 4 | **SHIFT** · 10 mA → 8 mA. Δ = −0.002 A, limit / 阈值 0.001 A |
| `008/voltage` | 4 → 5 | **SHIFT** · 0 V → 50.1 mV. Δ = 0.0501 V, limit / 阈值 0.05 V |
| `009/resistance` | 5 → — | **BLOCKED** · `missing_in_candidate` / B 缺失 |
| `010/time` | 6, 7 → 6, 7 | **BLOCKED** · `duplicate_in_baseline` + `duplicate_in_candidate` / 两侧重复 |
| `011/current` | 8 → 8 | **BLOCKED** · `unit_conflict` · B uses V for current / B 用 V 表示电流 |
| `013/resistance` | — → 9 | **BLOCKED** · `missing_in_baseline` / A 缺失 |

Only findings have source lists in the report. `ok_changed` counts OK keys with a nonzero change. Here it is `1` for `007/voltage`.

报告只为有发现的键列出来源。`ok_changed` 是 OK 中差值非零的键数。样例中只有 `007/voltage` 符合。

## Browser walkthrough · 浏览器操作

Keep the files in [demo/](demo/) together. Direct opening works offline. For a local server, run the command below, visit `http://127.0.0.1:8000/` and stop with Ctrl+C.

保持 [demo/](demo/) 下的文件在一起即可离线打开。也可运行下方命令，在本机访问 `http://127.0.0.1:8000/`，结束后按 Ctrl+C。

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory demo
```

1. **Load sample** restores both CSVs and defaults. Select **Value shift**, then **Device ID** to reverse the order. Open `008` to see the conversion from mV to V.<br>
   点击 **Load sample** 恢复样例和默认规则。选 **Value shift**，点击 **Device ID** 倒序排列，再点 `008` 查看单位换算。
2. Close the dialog, choose **Clear filters** and select either duplicate for `010`. Both files show lines 6 and 7. **Download JSON** always exports the complete report in its original order.<br>
   点击 **Clear filters** 并选择 `010` 的任一重复项，核对两侧第 6、7 行。筛选、分页和排序都不会改变 **Download JSON** 导出的完整报告。
3. Under **Tolerances**, change **Relative** to `0` and choose **Run comparison**. `007/voltage` now exceeds the remaining 0.05 V limit. For other inputs, choose both CSVs and optionally **Load rules JSON** before running.<br>
   展开 **Tolerances**，把 **Relative** 改为 `0`，点击 **Run comparison**。此时 `007/voltage` 超出 0.05 V 的绝对阈值。也可以选择两份本地 CSV，按需通过 **Load rules JSON** 载入规则后再运行。

| Sample · 样例总览 | Shifts · 超差筛选 | Sources · 重复行追溯 |
| --- | --- | --- |
| [![Eight sample keys · 八个样例键](docs/screenshots/overview.png)](docs/screenshots/overview.png) | [![Two shifts sorted by ID · 两条超差倒序](docs/screenshots/filtered.png)](docs/screenshots/filtered.png) | [![Device 010 with two rows per side · 两侧各两行](docs/screenshots/source-rows.png)](docs/screenshots/source-rows.png) |

## CLI and reports · 命令行与报告

```text
batch-diff BASELINE.csv CANDIDATE.csv --out DIR [--rules FILE.json] [--force]
batch-diff --help
```

`python3 -m batch_diff` accepts the same options. To install the console command on Linux or macOS, run the following in a fresh checkout. To test before installation, use the full test sequence below.

`python3 -m batch_diff` 支持相同参数。Linux 或 macOS 下可按以下步骤安装命令行入口。若要同时验证安装前后的行为，请直接使用下文的完整测试命令。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/batch-diff --help
```

| Exit · 退出码 | Result | 含义 |
| --- | --- | --- |
| `0` | All keys OK. `--help` also exits 0 without writing files. | 所有键均为 OK。帮助命令也返回 0，仅显示用法。 |
| `1` | At least one shift or blocker. All reports written. | 至少一个键超差或无法比较，报告已生成。 |
| `2` | Usage, input, rules or output error. No new report set. Check stderr. | 参数、输入、规则或写出失败。查看标准错误，不能把旧报告当成本次结果。 |

Completed comparisons write three UTF-8 files. Use `report.md` for reading, `report.json` for automation including the effective rules, and `findings.csv` for one row per finding. Its last two fields are JSON arrays. With no findings the CSV has only its header.

比较完成后生成三份 UTF-8 文件。`report.md` 方便阅读，`report.json` 包含生效规则，适合程序处理。`findings.csv` 每条发现一行，最后两列是两侧来源的 JSON 数组。无发现时仅保留表头。

Use a new directory under an existing parent. To rerun, add `--force` only for an empty directory or one containing solely these report files. The CLI rejects destination or report symlinks and files aliasing an input. If replacement and rollback both fail, stderr gives the backup location.

父目录须已存在。重跑时可用 `--force` 覆盖空目录或只含上述报告文件的目录。输出目录和报告文件不能是符号链接，目标文件也不能与输入指向同一文件。若替换与回滚都失败，标准错误会给出备份位置。

### Python API · 库调用

```python
from batch_diff import compare

report = compare("samples/baseline.csv", "samples/candidate.csv", rules="samples/rules.json")
print(report["summary"])
```

`compare` returns a dictionary without writing files. Invalid data raises `batch_diff.BatchDiffError`.<br>
`compare` 返回字典，不写文件。无效数据会引发 `batch_diff.BatchDiffError`。

## Input and rules · 输入与规则

Provide comma-separated UTF-8 with an optional initial BOM. The four required columns may appear in any order. Named extras are ignored after row-width validation. Trim only outer ASCII space, tab, CR and LF. IDs are case-sensitive strings, so `007` and `7` are distinct.

使用 UTF-8 逗号分隔文件，可带起始 BOM。四个必填列可任意排列，额外的具名列会参与列数校验，其内容不参与比较。只去掉首尾 ASCII 空格、制表符、回车和换行。设备编号按字符串区分大小写，保留前导零。

```csv
device_id,test_item,value,unit,note
007,voltage,2,V,"first line
second line"
008,voltage,50,mV,control
```

The records above start at physical lines 2 and 4. Every reading must be a finite ASCII decimal with at most 64 mantissa digits including zeros and up to three exponent digits. A malformed CSV, empty ID, unknown item, missing column or invalid reading aborts the run, even on duplicate rows.

上例两条数据分别从物理行 2、4 开始。读数须为有限的 ASCII 十进制数，尾数最多 64 位（含零），指数最多 3 位。CSV 格式错误、设备编号为空、测试项未知、缺列或读数非法都会终止整次比较，重复行也必须通过校验。

| `test_item` | Base unit · 标准单位 | Also accepted · 其他单位 | Default `abs_tol` · 默认绝对容差 |
| --- | --- | --- | ---: |
| `voltage` | `V` | `mV`, `uV` | 0.05 V |
| `current` | `A` | `mA`, `uA` | 0.001 A |
| `resistance` | `ohm` | `kohm`, `Mohm` | 1 ohm |
| `time` | `s` | `ms`, `us` | 0.001 s |
| `frequency` | `Hz` | `kHz`, `MHz` | 1 Hz |

The tool groups both files by `(device_id, test_item)`. Missing sides, repeats and unit errors independently block that key. Each finding retains all its rows with `delta` and `threshold` set to null. Units are case-sensitive. For voltage, `mV` is valid, `MV` is unknown and `A` is incompatible. An empty unit cell also blocks the key.

取两份文件中 `(device_id, test_item)` 的并集。缺失、重复和单位错误分别检查，任一成立就阻断该键，保留全部来源，差值与阈值均为 `null`。单位区分大小写。对电压而言，`mV` 有效，`MV` 未知，`A` 量纲不符。单位单元格为空也只阻断该键。

With exactly one valid reading per side, convert to the base unit before comparing. The baseline sets the relative limit. Equality is OK.

两侧各有一条有效记录时，先换算为标准单位再比较。相对容差以基准值的绝对值为准，恰好达到阈值仍为 OK。

```text
delta     = B - A
threshold = max(abs_tol[test_item], rel_tol * abs(A))
SHIFT     ⇔ abs(delta) > threshold
```

The [default rules](samples/rules.json) use `rel_tol = "0.05"` (5%). `--rules` replaces the complete version `"1"` object. Use unpadded, nonnegative decimal **strings** for the relative fraction and all five absolute limits.

[默认规则](samples/rules.json)中 `rel_tol = "0.05"` 表示 5%。`--rules` 整体替换版本为 `"1"` 的配置。相对容差和五个绝对容差都要写成非负十进制**字符串**，两端不能有空白。可复制样例配置再修改。

## Benchmark · 性能实测

[Recorded run](benchmarks/benchmark.md) · 2026-12-27 · Linux · Python 3.13.5 · 8 logical CPUs · seed 42

| Rows/file · 每文件行数 | Wall · 秒 | Peak RSS · MiB | Input rows/s · 两文件合计行/秒 | SHIFT | BLOCKED | Exit |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100000 | 1.827364403 | 141.922 | 109447.25 | 100 | 0 | 1 |
| 1000000 | 28.243728497 | 1241.242 | 70812.18 | 1000 | 0 | 1 |

```sh
python3 benchmarks/bench.py --rows 100000 1000000 --seed 42
```

One fresh CLI process per size reads both files, compares them and writes all three reports. Generation, verification and cleanup are excluded. Each file has unique voltage keys. Every thousandth candidate is 1 V higher. Throughput counts both files. These are single Linux measurements for this synthetic workload.

每种规模各测一次独立 CLI 进程，包含读取两份文件、比较和写出三份报告，排除造数、校验和清理。合成电压数据的键唯一，待比批每隔 1000 行增加 1 V。吞吐量按两份文件的总行数计算，峰值内存由 Linux `wait4` 分进程记录。结果仅代表这次负载。

## Tests and CI · 测试与持续集成

From a clean checkout on Linux or macOS, run from the root **without activating** the venv. The first suite uses the module. After installation the tests also locate the console script in that interpreter’s scripts directory, even when it is absent from `PATH`.

在 Linux 或 macOS 的全新检出目录中执行以下命令，**无需激活虚拟环境**。安装前测试通过模块入口运行。安装后测试还会直接从该解释器的脚本目录查找命令行入口，无需把它加入 `PATH`。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest -q
.venv/bin/python -m pip install -e .
.venv/bin/python -m pytest -q
.venv/bin/python -m pip install ruff==0.17.6
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

For the JavaScript checks, use Node.js 24 with `python3` on `PATH`. The browser tests also need Google Chrome and `playwright-core`. Skip the npm step if Node can already resolve the package locally or via `NODE_PATH`. The last command regenerates just the CSVs in a fresh directory.

JavaScript 测试使用 Node.js 24，并通过 `PATH` 调用 `python3`。浏览器测试另需 Google Chrome 和 `playwright-core`。如果 Node 已能在本地或通过 `NODE_PATH` 找到该包，可跳过 npm 步骤。最后一条命令仅重新生成两份 CSV，请使用新目录。

```sh
node tests/parity/check.mjs
npm install --prefix . --no-save --no-package-lock --ignore-scripts --no-audit playwright-core@1.63.0
node tests/demo.mjs
python3 samples/generate.py --seed 42 --out regenerated
```

[CI](.github/workflows/ci.yml) runs pytest before and after installation on Linux and macOS with Python 3.10–3.13. Linux jobs run Ruff, [Python/JavaScript parity](tests/parity/check.mjs) and [Chrome interactions](tests/demo.mjs). Parity checks complete reports and serialized JSON bytes. The browser tests cover file selection, filters, evidence, downloads and stale results after errors.

[工作流](.github/workflows/ci.yml)配置了 Linux 和 macOS 的 Python 3.10–3.13 安装前后测试。Linux 还运行 Ruff、两端一致性测试和 Chrome 交互测试，检查完整报告与 JSON 字节，并覆盖选文件、筛选、行号追溯、下载和出错后清空旧结果。

| Local Linux run · Linux 本地验证 | Passed · 通过 |
| --- | ---: |
| pytest · Python 3.13.5 | 171 |
| Python / JavaScript parity · 报告一致性 | 32 |
| Playwright · Chrome 交互 | 7 |

## Limits · 使用边界

Both engines hold the batches in memory. The browser runs on the main thread, keeps selected files in the tab and makes no uploads. The CLI handles two CSVs and the listed units. It does not infer conditions, merge repeats or diagnose device failure. Check test conditions and select suitable tolerances before interpreting a shift.

两端都在内存中分组。浏览器在主线程计算，选中的文件留在当前标签页，不会上传。工具只处理两份 CSV 和表内单位，不自动合并重复记录。请自行核对测试条件并设置合适的容差。超差表示需要复核，不能据此判定设备故障。

## Related projects · 相关项目

[lab-test-report-demo](https://github.com/Master-626/lab-test-report-demo) cleans CSV and Excel exports from test instruments, checks readings against specification limits and generates English and Chinese lab reports in Word, Excel and PDF formats.

CSV / Excel 测试报告自动化：清洗仪器导出数据、按规格限判定并生成中英文 Word / Excel / PDF 实验报告。

[MIT License · MIT 许可证](LICENSE)
