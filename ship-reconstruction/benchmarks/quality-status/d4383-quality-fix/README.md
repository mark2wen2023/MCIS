# d4383 质量状态修复复验

- 候选分支：`fix/quality-status-d4383`
- 基线：`d4383ccca882a3f09cc0ec2763c08ea986bcd739`（冻结工作区未修改）
- 补丁包 SHA-256：`9dac1704dddcbbcbba7dadcbf0b1ca82641f641ec09b20236e83afef70c37440`
- 补丁 SHA-256：`b43a8afd2f53693a317f771248b91383bc59408ada1d21bea8f572a37a84df4b`
- 输入合成 DXF SHA-256：`54a2a40206f5362e166b1293d41cc683fb81c8965be9d78b9408069920e923b6`

## 实测结果

- 专项测试：3/3 通过。
- 完整 unittest：115/115 通过。
- S6 对原始合成 DXF 执行成功，进程退出码 0；封存清单复核：`verified=true`，8 个文件。
- 质量报告：`verification_status=executed`；`vertex_manifold=True`，`vertex_manifold_checked=True`；`self_intersection_pairs=0`，`self_intersection_checked=True`；`closed_verified=True`。
- 几何 JSON 和船体 GLB 与修复前一致，表明本次只修复状态字段，没有更改几何或算法。
- 结构分项仍为 `blocked`：`insufficient verified geometry or installation evidence`；整体状态仍为 `partial`。

修复前报告虽含顶点流形与交叉检查结果，却将两个 `*_checked` 标志记为 false；修复后这两个标志反映检查确已执行。环境阻塞测试和“只完成流形检查、未完成自交检查”的部分执行测试也均通过。

运行命令及完整测试日志见本目录的 `commands.txt`、`quality-status-tests.log`、`full-unittest.log`、`s6-rerun.log` 和 `s6-verify.log`。
