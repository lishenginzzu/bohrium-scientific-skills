# Source Trace Schematic / 有来源的科研示意图

为波尔「科研示意图生成与编辑」制作的可运行 Skill。核心是经证据核对的实体关系模型、稳定元素 ID、可追溯局部编辑、单一 SVG 源导出与可核验检查记录。无需 API Key。Python 3.10+；SVG 核心为标准库。**PDF/PNG 导出依赖可用渲染器及检查依赖**，推荐 `python -m pip install -r requirements.txt`。依赖文件不代表评测环境已预装，应先读环境清单，再执行真实试渲染。

```bash
python scripts/schematic.py doctor --out /tmp/render-check-v1
python scripts/schematic.py build --model examples/demo.json --source-root examples --out /tmp/schematic-demo
python scripts/schematic.py patch --model examples/demo.json --patch examples/layout-patch.json --out /tmp/demo-v2.json
python scripts/schematic.py build --model /tmp/demo-v2.json --source-root examples --out /tmp/schematic-demo-v2
```

示例是人工合成接口示范，不是生物学结论或平台正式案例。输出包括 `figure.svg`、实际生成成功的 `figure.pdf` / `figure.png`、`model.json`、`provenance.json`、`qa.json`。失败会明确写入 QA；工具不生成虚假成功的 result.json。SVG 保留可选文字、分组、稳定 ID 和 evidence 属性；模型修改后图例与图稿一起更新。

方法边界：引文核验只能证明原文存在，科学含义需 Agent 阅读上下文复核；自动布局适合普通关系图，密集网络、既有图稿需要坐标/路径或局部 XML 编辑；不自动选择统计方法、不猜材料、不保证任何期刊合规。引用证据有冲突时不自动解决。对照增益由平台真实评测决定，本项目不自报竞赛分数。

渲染器按 PyMuPDF → Inkscape → CairoSVG 自动切换，每个后端默认限时 30 秒。检查生成文件实际可解码、尺寸、DPI、空白图、PDF 字符丢失和字体替换；失败原因保存在 `qa.json` 的 `export.attempts`。三者均失败时保留 SVG 并返回部分完成，不声称已有预览。CairoSVG 还需系统 Cairo 库，仅 pip 安装成功不能证明可用。字体/CJK 检查、严格字体模式和安装方式见 [references/rendering-fonts.md](references/rendering-fonts.md)。重试请使用新的输出目录，防止混入旧文件。

维护：模型接口在 `references/model.md`；编辑/导出在 `references/edit-export.md`。完整 GitHub 仓库包含 `Q1/tests/test_schematic.py`，从仓库根目录运行 `python Q1/tests/test_schematic.py`；独立 Skill 提交包不含测试目录，可运行上述 doctor 和示例命令。新增科学语义应同时扩展验证、标记及图例，不应只改箭头颜色。

本轮渲染增强参考了 K-Dense 的 scientific-visualization 和 neuromechanist 的 svg-figure 文档中关于真实文件核验、保留 SVG 活文字和显式字体属性的实践，来源与采纳范围见 [references/rendering-fonts.md](references/rendering-fonts.md)。代码独立实现，不包含外部 Skill 脚本。

参考说明：设计时阅读了用户提供的同题参考作品 `editable-relationship-schematic`（其说明指向 https://github.com/hehekevin/boerproduct ，week4/grok 目录）。仅参考了公开描述的“来源→结构化模型→可编辑图→导出”流程；本项目代码和文档独立编写，未复制其脚本、案例或评测输出。未核实参考作品许可证，故不分发其内容。SVG 标准参考 https://www.w3.org/TR/SVG2/ ，PyMuPDF 参考 https://pymupdf.readthedocs.io/ 。
