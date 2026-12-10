# Source Trace Schematic / 有来源的科研示意图

为波尔「科研示意图生成与编辑」制作的可运行 Skill。核心是经证据核对的实体关系模型、稳定元素 ID、可追溯局部编辑、单一 SVG 源导出与可核验检查记录。无需 API Key。Python 3.10+；核心为标准库，渲染可选安装 `python -m pip install -r requirements.txt`。依赖不是对评测环境预装状态的承诺，应先读取环境清单。

```bash
python scripts/schematic.py build --model examples/demo.json --source-root examples --out /tmp/schematic-demo
python scripts/schematic.py build --model examples/demo-multi.json --source-root examples --out /tmp/schematic-demo-multi
python scripts/schematic.py patch --model examples/demo.json --patch examples/layout-patch.json --out /tmp/demo-v2.json
python scripts/schematic.py build --model /tmp/demo-v2.json --source-root examples --out /tmp/schematic-demo-v2
python scripts/schematic.py rendercheck
```

示例是人工合成接口示范，不是生物学结论或平台正式案例。输出始终包括 `figure.svg`、`model.json`、`provenance.json`、`qa.json`；当且仅当 PyMuPDF/Inkscape/CairoSVG 中至少一个可用时，才会真实生成 `figure.pdf` 与 `figure.png`（`qa.json` 记录实际使用的渲染引擎），无渲染器时如实返回 `partial` 而不伪造预览。失败会明确写入 QA；工具不生成虚假成功的 result.json。SVG 保留可选文字、分组、稳定 ID 和 evidence 属性；模型修改后图例与图稿一起更新。多面板图用节点 `panel` 字段 + 顶层 `panels` 列表表达，两个面板并排、四个面板 2×2 网格；子图字母由渲染器自动绘制。节点 `shape` 提供灰度可读性，`activation/flow/temporal/inhibition/association` 有各自线形与箭头端样式。

方法边界：引文核验只能证明原文存在，科学含义需 Agent 阅读上下文复核；自动布局适合普通关系图，密集网络、既有图稿需要坐标/路径或局部 XML 编辑；不自动选择统计方法、不猜材料、不保证任何期刊合规。引用证据有冲突时不自动解决。对照增益由平台真实评测决定，本项目不自报竞赛分数。

维护：模型接口在 `references/model.md`；编辑/导出在 `references/edit-export.md`；配色/形状/导出预设见 `references/presets.json`。修改脚本后运行自检 `python -m unittest tests.test_schematic -v`，并目视检查实例 PNG。新增科学语义应同时扩展验证、标记及图例，不应只改箭头颜色。`scaffold` 按 `output_contract` 生成带占位符的 result.json 骨架，`contract` 在遗留占位符时拒绝通过；`svg-inspect` / `svg-diff` 用于检查既有 SVG 的元素、文本与结构差异。

参考说明：设计时阅读了用户提供的同题参考作品 `editable-relationship-schematic`（其说明指向 https://github.com/hehekevin/boerproduct ，week4/grok 目录）。仅参考了公开描述的“来源→结构化模型→可编辑图→导出”流程；本项目代码和文档独立编写，未复制其脚本、案例或评测输出。未核实参考作品许可证，故不分发其内容。SVG 标准参考 https://www.w3.org/TR/SVG2/ ，PyMuPDF 参考 https://pymupdf.readthedocs.io/ 。
