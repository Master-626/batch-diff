# batch-diff 面试问答

建议先跑 [README 的合成样例](../README.md)，准备好两份 CSV 和 `report.md`。回答时可以直接指出哪一行触发了哪条规则。下方每题都附有实现或测试入口。

## 1. 如果两份文件的行顺序不同，怎样知道该比较哪两行？

我用 `(device_id, test_item)` 分组，再遍历两批键的并集。比如 `007` 同时测电压和电流，只靠设备号会混在一起。单位可以换算，所以不放进键里。只取交集又会漏掉仅出现在一边的记录。设备号保留为字符串，`007` 和 `7` 是两个键。这个假设要求调用者先确认测试条件一致。

可查 [`inputs.py` 的 `_reading` 和 `_read_csv`](../batch_diff/inputs.py)、[`core.py` 的 `_compare`](../batch_diff/core.py) 及 [`test_ac04_keys`](../tests/test_inputs.py)。

## 2. 两行连读数都一样，为什么还要报重复？

完全相同的记录可能来自重复导出，也可能来自两次复测，CSV 里没有足够的信息区分。样例 `010/time` 的 A 侧两行都是 1 ms，B 侧分别为 1 ms 和 2 ms。选第一条和选最后一条会得到不同差值。当前做法是保留两侧列表，分别报告两侧重复，差值和阈值都为空。要支持复测配对，首先需要稳定的复测标识。

可查 [`core.py` 的 `_blockers`、`_source`](../batch_diff/core.py) 和 [`test_ac05_blockers_both_repeated`](../tests/test_decisions.py)。[界面截图](screenshots/source-rows.png)展示了四条来源。

## 3. 同一个键有多个错误，程序会漏报吗？有坏行还会生成报告吗？

要区分两层校验。若 A 的同一电压键有 `1 V`、`1 V`、`2 A`，B 只有表头，读数都合法。该键会按顺序报告 B 缺失、A 重复、单位冲突。每种代码只报一次，每条都带三条 A 侧来源。若把其中一个读数改成 `NaN`，输入校验先失败，整次运行退出 2，不生成新报告。即使这条记录本来就无法配对，也不能跳过数值校验。

可查 [`inputs.py` 的 `_decimal`、`_reading`](../batch_diff/inputs.py)、[`core.py` 的 `_blockers`](../batch_diff/core.py) 及 [`test_ac05_blockers_independent` 和 `test_ac07_values_rejected_even_on_blocked_keys`](../tests/test_decisions.py)。

## 4. 两边单位相同就能比较吗？如何区分未知单位和量纲冲突？

要对每一行单独检查测试项与单位是否匹配。电压的 `mV` 用指数 −3 换算到 V，`MV` 在表中找不到，属于 `unknown`。`A` 是已知电流单位，用在电压上属于 `incompatible`。空单元格是 `empty`。两边都写了同一个错误单位也会阻断。反过来，样例的 `655 kHz` 和 `655000 Hz` 换算后完全相等。标准单位由指数零确定。

可查 [`inputs.py` 的 `UNITS`、`KNOWN_UNITS`、`_reading`](../batch_diff/inputs.py) 和 [`test_ac06_units_table`、`test_ac06_units_errors`](../tests/test_decisions.py)。

## 5. 容差为什么取最大值？交换基准和待比批，答案会变吗？

阈值是 `max(abs_tol[item], rel_tol × abs(A))`。绝对项为接近零的基准提供下限，相对项随基准幅度变化。只有 `abs(B − A)` 严格大于阈值才算超差。负基准用绝对值，差值保留方向。默认规则下 `2 → 2.10 V` 刚好通过，`2 → 2.101 V` 超差。交换后相对项变成 `0.10505 V`，同样大小的 `0.101 V` 变化会通过。这个规则有方向。

可查 [`core.py` 的 `_compare`](../batch_diff/core.py)、[默认容差](../samples/rules.json) 和 [`test_ac08_threshold`](../tests/test_decisions.py)。

## 6. 用 Decimal 就能保证精度吗？浏览器怎么复现？

从文本构造 `Decimal` 保住了输入，但运算仍受上下文精度限制。Python 根据 64 位尾数、最大三位指数和单位换算范围推导出 2139 位局部精度，覆盖大数和极小数相减时的数位跨度。JS 用 `BigInt` 系数和十进制指数，对齐指数后再减。两端最终都输出十进制字符串。关键回归例是 `2 V` 到 `2.10 V` 恰好通过，再多 `10⁻³⁰ V` 必须超差。先转浮点或提前舍入都可能丢掉边界信息。

可查 [`core.py` 的 `PRECISION`、`compare`、`_plain`](../batch_diff/core.py)、[`engine.js` 的 `decimal`、`subtract`、`plain`](../demo/engine.js) 和 [`test_ac08_threshold_exact_extremes`](../tests/test_decisions.py)。

## 7. 备注里有换行，报告的行号还找得到原记录吗？

能。以 `newline=""` 打开文件，让 CSV 解析器识别逻辑记录。我在读取下一条记录之前保存 `reader.line_num + 1`。如果上一条记录从第 2 行延续到第 3 行，这一条就从第 4 行开始。报告还保留文件角色、文件名及未修剪的四个原字段。即使两份文件同名，也能区分 A 和 B。原始文件仍需保留，报告没有存整行的所有额外列。

可查 [`inputs.py` 的 `read_batch`、`_read_csv`](../batch_diff/inputs.py)、[`core.py` 的 `_source`](../batch_diff/core.py) 和 [`test_ac02_csv`](../tests/test_inputs.py)。

## 8. 如何向使用方解释八个键、七条发现和六个待复核键？

按键统计时 `8 = 2 OK + 2 SHIFT + 4 BLOCKED`，所以有 6 个键需要人工查看。按问题代码统计，`010/time` 的两侧重复各占一条，合计 7 条。`ok_changed=1` 表示有一个键虽然数值改变却仍在容差内，已计入 OK。验收时我会同时核对状态总数、发现数组长度和各代码计数之和。

可查 [`core.py` 的 `_compare`](../batch_diff/core.py)、[`test_reports.py` 的 `check_schema` 和 `test_ac12_sample`](../tests/test_reports.py) 及 [手写预期](../samples/expected.json)。

## 9. Python 和 JS 即使算出了同样的数字，报告还可能在哪里不同？

可能差在排序、证据的先后或数字的写法。比如 JS 默认按 UTF-16 码元排序，补充平面字符与部分基本平面字符的相对顺序可能和 Python 不同。`compareText` 显式比较 Unicode 码点。两端都按设备号、测试项做稳定排序，同键内保留阻断代码的先后，来源维持输入顺序。JSON 对象键排序，数组顺序保留，末尾有换行。测试既深比较解析结果，也逐字节比较序列化结果。

可查 [`engine.js` 的 `compareText`、`serialize`](../demo/engine.js)、[`reports.py` 的 `_json` 和 `_render`](../batch_diff/reports.py) 以及 [`scalar-order-raw-fields`](../tests/parity/cases.json)。

## 10. 如果两套实现犯了同一个错误，一致性测试能发现吗？

仅让两端互相比对无法排除这种情况。所以还保留独立编写的样例预期，造数脚本只生成 CSV。Python 用例直接断言阈值、行号和错误原因，Node 用例再用相同文件调用真实 CLI。无效输入要验证两端都拒绝，且 CLI 不留下新报告。浏览器交互另用 Playwright 覆盖。手写样例也只能覆盖有限情况，进一步可以用独立有理数计算对随机边界做交叉检查。

可查 [`samples/generate.py` 的 `generate`](../samples/generate.py)、[`test_ac12_sample`](../tests/test_reports.py)、[`tests/parity/cli.mjs` 的 `cli`](../tests/parity/cli.mjs) 和 [`tests/parity/check.mjs`](../tests/parity/check.mjs)。

## 11. 表格只剩两条时，下载会不会丢掉其他发现？换了文件会不会下载到旧报告？

`drawTable` 先用 `filter` 得到新数组，再排序、分页。下载按钮一直对完整的 `report` 调用 `BatchDiff.serialize`。当文件或容差变动、校验出错时，`invalidate` 清掉报告对象和可见结果，禁用下载。`run` 给异步读取记录版本号，发现期间输入变了就放弃旧结果。这能避免慢读取覆盖后一次选择。

可查 [`app.js` 的 `drawTable`、`invalidate`、`run` 和下载处理函数](../demo/app.js) 及 [`tests/demo.mjs` 的 `checkDownload`、`checkError`](../tests/demo.mjs)。

## 12. 如何避免强制覆盖时丢掉旧报告？可以保证原子性吗？

`--force` 只适用于专用报告目录。先查无关文件、符号链接和输入别名，再在同一文件系统上准备三份新报告，重新验证目标后才替换。已有目录先移到备份位置，替换失败就尝试恢复。恢复也失败时保留备份并提示位置。当前目录需要逐文件替换。普通目录的移动也有先后顺序，所以不能保证并发读者一直看到完整的一组文件，更不能把它当成断电恢复机制。

可查 [`reports.py` 的 `_check_destination`、`_publish` 和 `write_reports`](../batch_diff/reports.py) 及 [`test_ac11_output_rollback`、`test_ac11_output_restore_failure_keeps_backup`](../tests/test_reports.py)。

## 13. 为什么在本机能过的入口测试，到干净环境就可能失败？

直接运行 `.venv/bin/python` 会选中解释器，却不会自动把脚本目录加入 `PATH`。安装包之前连控制台脚本都还没有。测试夹具 `console_command` 只在当前解释器的脚本目录找 `batch-diff`，有就用完整路径，没有就用 `sys.executable -m batch_diff`。CI 在安装前确认脚本不存在，安装后检查它可执行，两次都直接调用同一个虚拟环境的 Python。这样也避免误用系统里的另一个版本。

可查 [`tests/conftest.py` 的 `console_command`](../tests/conftest.py)、[`test_ac01_cli`](../tests/test_inputs.py)、[`pyproject.toml` 的脚本入口](../pyproject.toml) 和 [CI 的两个 pytest 步骤](../.github/workflows/ci.yml)。

## 14. 百万行测试究竟测了什么？怎么证明超差设备找对了？

每份文件各 100 万行，合计 200 万条输入。数据是唯一设备的合成电压读数，B 侧换成毫伏，每隔 1,000 行额外增加 1 V。记录中的 Linux CLI 单次耗时 28.243728497 秒，峰值 RSS 为 1241.242 MiB。计时包括新进程启动、两份输入读取、比较和三份报告写出，排除造数、结果核验和清理。校验检查退出码、两侧行数、计数和预期的 1,000 个超差设备编号集合。只对告警总数会漏掉报错设备的情况。

可查 [实测表](../benchmarks/benchmark.md)、[`bench.py` 的 `generate`、`measure` 和 `verify`](../benchmarks/bench.py) 以及 [`test_integration.py` 的 `verify_measurements`](../tests/test_integration.py)。这个结果不能用来预测浏览器耗时或真实故障检出率。

## 15. 如果数据量继续增长，最先改哪里？

两文件总行数为 N，发现数为 F。在键长和单行开销有界、哈希表操作平均为常数的前提下，分组和判定约为 `O(N)`，排序为 `O(F log F)`。内存中同时保留两批分组，发现再少也需要保存来源行。我会先测不同重复率、发现率下的内存和写出成本。若分组是瓶颈，可尝试按复合键外部排序再归并，同时保留原始行号。还要处理单个超大重复组和报告序列化的内存开销。这个改造目前没有实现。

可查 [`inputs.py` 的 `Batch` 和 `_read_csv`](../batch_diff/inputs.py)、[`core.py` 的 `_compare`](../batch_diff/core.py) 和 [`reports.py` 的 `_render`](../batch_diff/reports.py)。
