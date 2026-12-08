# 三投影单图局部研究复验

此目录读取 S2 的实测平面、原图文字、曲线、型值和 ODA 转换回执。它为已知图纸的局部正半宽研究片生成可审查的 S6 曲线配置。适用对象具备同名甲板边线半宽及高度、足够的截面型值、XY/XZ/YZ 度量刻度和原始模型空间曲线。本工具无法签署图纸版次关系、真实舷侧、跨原件基准或工程精度。

已有 S2、S4 的引线索引、S6 和既有曲面审核工具提供基础能力。这里没有新增曲面拟合器。默认的图纸规划命令仍有独立的准入判定。下列复验程序通过已核对的局部原图证据显式调用 S6 的开放半宽片体入口。

在 Skill 根目录使用已锁定的 Python。原 DWG 存于 `$ORIGINALS`；`$CAD` 保存每份 `<DWG SHA-256>.dxf` 和 `conversion.json`。回执列表每项含原文件名 `file`、`source_sha256`、`dxf_sha256`，请同时留存转换器指纹。每个输出目录使用新的名字。保留的转换件是后续各阶段的同一字节输入。

```sh
B=benchmarks/cross-view-survey
"$PY" scripts/plan_drawings.py "$CAD" --out "$RUN/plan"
"$PY" "$B/survey.py" --plan "$RUN/plan" --cad "$CAD" --originals "$ORIGINALS" --out "$RUN/survey"
"$PY" "$B/local_profile.py" --geometry "$RUN/plan/geometry.json" --survey "$RUN/survey/actual-survey.json" --cad "$CAD" --out "$RUN/local"
"$PY" "$B/withheld.py" "$RUN/plan" "$RUN/survey/actual-survey.json" "$CAD" "$RUN/local/admissible-evidence.json" "$RUN/withheld.json"
"$PY" "$B/external_sources.py" "$RUN/plan" "$CAD" "$RUN/survey/actual-survey.json" "$RUN/cross-file.json"
"$PY" scripts/s6.py "$CAD" --mode strict --curve-profile "$RUN/local/derived-profile.json" --out "$RUN/model"
"$PY" scripts/s6.py --verify --out "$RUN/model"
"$PY" "$B/compare.py" "$RUN/model/strict-surfaces" "$FROZEN_LOCAL_REFERENCES" "$RUN/comparison.json" "$CAD"
"$PY" -m unittest discover -s "$B" -p 'test_*.py' -v
```

探索参数包括 1 mm 的物点匹配窗、至少三条非恒定的其他站位型值，以及原图单位下 0.025 的曲线离散步长。后者在已测的毫米图纸上适用，其他单位需要另行评价。S2 型值半宽与高度可有不同的单位证据。局部模型上的截面和水线留出只针对网格拟合，识别区域时已接触该图。

单图两组度量网格的数值等价性只在图幅四角比较。候选范围和交叉拟合仍须逐组检查。每张其他图纸的同名构件、站名及舷侧注记保存在跨文件报告，单凭文字共现不能确认相同的三维物点。外部审核脚本目前识别中文水线、纵剖字段及部分中英图名；未知格式保持未测。历史片体在新模型封存后才读入进行投影面积对照。引用历史片体时必须使用相同局部坐标契约且参考片在 XZ 内部互不重叠。GLB 的有符号体积在开放片体上没有排水意义。
