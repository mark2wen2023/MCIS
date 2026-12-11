# 正式运行摘要（一次，exit 0）
- 候选 b1394d13332f5a393780148a245ec6b0996057f0，产品文件与 94d5e38 一致（worktree 只多 tests_acceptance/clean-env-colleague-94d5e38/ 4 个文件，git status 为空）
- service/.venv、web/node_modules 均为本次新装的真实目录（receipt: serviceVenvIsSymlink=false, webNodeModulesIsSymlink=false）
- 数据目录：工装新建空库（/tmp 下，未提交）；回环 127.0.0.1（api/web）；外部请求 0；页面错误 0
- S0 输入 SHA-256 fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6（27,590 字节，合成案 SYN-W102-UI-001）
- S1 空库（大厅「暂无案件。」）→ 界面导入恢复 1 案 1 报告 RPT-fed4483300944b529989 v1；审计 12 行逐行一致；报告审计快照 [6,7]
- S2 中文 DOCX：report-output.zip 59,995 字节 sha256 7fa1d98a7641354daf59bc7a7301e7aaf1747f2ba6dd930d37f3b1c10e232670（= X-Sha256 = 界面摘要）；report.docx 39,270 字节 sha256 5218c18d99ab3204b1bfb23ce346100564d0131e0f2ed982edf1b688c116ae67；新增恰好 1 条 report.export，seq 14 = audit.json seq，库内行与 audit.json 逐字节一致（lineSha256 94775882c02d82468e6475b5864d452e6b653a29eff3482d0197c31e5e31c9cf）
- S3 新浏览器上下文重开：「报告审计」= [6,7] + 本次 #14；#14 展开显示本次 DOCX sha256 5218c18d… 和报告文档摘要 00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f；审计 GET 200 序号 [6,7,14]；重开阶段 0 个写请求；停服后只读复核重开未新增记录
- 检查 36/36 通过，POST 只读复核 4/4
- 未提交：SQLite 数据库、network.json（浏览器请求记录，仅留本地；摘要见 receipt.networkSummary）、node_modules、venv、缓存
