# .mcase 六类工作记录往返（只用合成数据）

独立候选。源库和目标库均为临时 SQLite；目标服务带空库启动。
在 `service/` 目录运行 `PYTHONPATH=. .venv/bin/python ../tests_acceptance/MCISArchiveRoundtrip/loopback.py`。
脚本用正常登记接口录入合成笔录原件、绑定其 SHA-256 并添加问答；随后用两个真实回环 Uvicorn 进程验证：
中文 DOCX 与当次审计快照、案件包导出、覆盖保护前的空库检查、预览与确认、
报告与审计读回、原始航迹和笔录字节、笔录来源证明未变化、历史回执不重新激活，以及六类 JSON 文档逐项一致。
此项为 HTTP 服务联验，不是真浏览器或历史演示案例验收。
另有缺笔录摘要的对照，确认仍拒绝导出、无下载且审计不增加。相关测试：`tests/test_working_archive_business_sections.py`。

受控范围：
- 沿用现有 .mcase 1.2/1.3 工作记录成员与入库入口，不绕过 SHA-256 或权限。
- 不复制或伪造证据绑定；无法核对笔录来源或原始引文的旧数据依旧拒绝。
- 同案只是必要条件。引用的船舶、证据、笔录及相关审计还须通过各自检查。
- 目前仅支持无单独版本历史的 COLREG 当前文档；存在版本行、无法分类的审计或报告引用未收入的模块时，整体拒绝。
- 不认可旧签署为本次签署；保留草稿、推定和未审核状态。
- 不覆盖原案，不触及主分支、生产、真实案件或现有演示库。

## 独立真实浏览器复核

先构建 `web/`（`npm ci && npm run build`）；在隔离测试机为服务测试环境安装
Playwright，配置已安装、支持沙箱的 `MCIS_BROWSER_BIN`。以非 root 用户在
`service/` 下运行：

```sh
PYTHONPATH=. MCIS_BROWSER_BIN=/path/to/chrome .venv/bin/python ../tests_acceptance/MCISArchiveRoundtrip/browser.py
```

两套独立端口的生产前端与 SQLite 服务仅监听环回。浏览器实际操作大厅下载、
发送文件、预览、确认、重开；随后核对六类文档、原始笔录、报告和审计。脚本
不会用 `--no-sandbox`、模拟响应或在失败后重试写入。加 `--proxy-only` 只核
两套生产前端的反向代理和空库隔离，不能当作浏览器验收。
