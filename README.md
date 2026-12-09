# Bohrium Scientific Skills

## Q1 — 科研示意图生成与编辑

[Skill 入口](Q1/submission/SKILL.md) · [使用说明](Q1/submission/README.md) · [行为测试](Q1/tests/test_schematic.py)

来源可追溯的实体关系模型、可编辑 SVG、PDF/PNG 真渲染、保留来源的局部编辑与导出核查。

正式提交目录是 `Q1/submission`；示例明确为合成接口演示，不是正式案例答案。

安装可选渲染依赖后执行：

```bash
python -m pip install -r Q1/submission/requirements.txt
python Q1/tests/test_schematic.py
python Q1/submission/scripts/schematic.py build --model Q1/submission/examples/demo.json --source-root Q1/submission/examples --out demo-output
```

项目不发布账号凭据、原生会话轨迹或平台隐藏材料。MIT 许可证见提交目录。实际竞赛分数以平台评测为准。
