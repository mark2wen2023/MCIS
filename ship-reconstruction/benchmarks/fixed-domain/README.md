# 同域局部半宽曲面与跨图证据实验

从冻结的跨视图实验目录取得同一批留存 DXF、原 DWG 转换回执、plan/geometry.json、local/derived-profile.json、model/strict-surfaces 和具有独立句柄的 4 个原始控制点。对 Mouse 输入使用此前已封存的四份 DXF 和对应的规划目录。本实验只读取已知这两组输入。

在 Skill 源码根目录、CPython 3.13 锁定环境中执行。下面的 B 指向本目录，RUN 指向既有实船 replay 输入，CAD 指向转换回执所在目录，OUT 指向新的私有证据目录。SURFACE_CORE 是已有 GridSurface 实验模块，原版 SHA-256 为 3675d3d9b184f29f1b05ce11756c625ca9c354178bd310fa25286a2a55d43f88。加载前核对审定来源与摘要。相关工具使用从原件取得的图组，不尝试自动审批装配。

```sh
python scripts/evidence_axes.py --cad "$MOUSE_DXF" --geometry "$MOUSE_PLAN/geometry.json" --out "$OUT/mouse-scales.json"
python scripts/evidence_graph.py ruler "$OUT/mouse-scales.json" "$MOUSE_PLAN/view-evidence.json" "$OUT/mouse-graph.json"
python scripts/evidence_axes.py --cad "$CAD" --geometry "$RUN/plan/geometry.json" --receipts "$CAD/conversion.json" --out "$OUT/axes.json"
python scripts/evidence_graph.py frames "$OUT/axes.json" "$RUN/plan/geometry.json" "$OUT/graph.json" --external "$RUN/external.json" --anchors "$RUN/local/admissible-evidence.json"
python "$B/feature_trace.py" "$OUT/graph.json" "$CAD" "$OUT/features.json"
python "$B/scoped_deck.py" "$OUT/graph.json" "$OUT/features.json" "$CAD" "$RUN/plan/geometry.json" "$RUN/local/admissible-evidence.json" "$OUT/local-scope.json"
python "$B/compare_surfaces.py" --run "$RUN" --cad "$CAD" --core "$SURFACE_CORE" --lock "$LOCK" --out "$OUT/surfaces"
python "$B/diagnose.py" --run "$RUN" --cad "$CAD" --results "$OUT/surfaces" --out "$OUT/diagnosis.json"
```

LOCK 是封存在先的“绝对文件名 → SHA-256”映射。迁移时先逐项对照原清单，再将相同内容映射到新路径。运行前校验原件、注册配置、局部模型、留出旁件及历史方法源码。只有 SHA-256 对应的原件和源曲线可参与本次比较。模型全部生成后再读取留出测点。输出中的研究曲面没有工程批准，实船横向采用无符号半宽，图形坐标、设计状态及舷侧仍须追查。详见 PROTOCOL.md。

图解尺当前识别水平直线尺和同向标记。比例尺仅支持自身长度；把尺度转给其他视图仍需证据。跨图轴工具核实水平布置的变肋距坐标，仅能约束沿肋位的物理纵距。剖面、单位矛盾及跨版次推断须分开审核。比较研究限于四角有原水线交点、没有折返的开放局部域，沿高度使用的派生顶点均是插值。未知几何与域外测点继续保留。
