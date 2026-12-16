# Ship-Reconstruction Skill V1.0｜海青君独立研究与验收收敛归档

- 归档日期：2026-12-16（北京时间）
- 仓库：mark2wen2023/MCIS
- 角色：海青君（Chat 独立研究、监督、验证与验收口径）；ZCode（产品实现、构建和研发回归）；Codex（本地实际安装、独立回归与宿主端到端验收）。
- 本归档代码参照：`0191fa8871e8235fa0beb0cdc70eb0ed273fbe22`（fix4，查询时远端 HEAD）。
- **结论：独立研究线应转入交付收敛，不再扩题。V1.0 尚未取得正式验收放行证据。**
- 本文是脱敏研究档案和交接索引，不是新候选、安装包、测试运行记录、验收签字或实船放样认证。既往事实按原回执及版本记录；本次只做远端查询、归档与 Git 提交，不重跑模型。

## 1. 目标与责任

让船舶图纸在真实智能体宿主中能够经由证据可追溯的读图、分流、配准、建模、定级及交付流程，产出与用途等级相符的三维船体；证据不足时诚实阻塞。服务 MCIS 三维事故还原等下游研究，不把展示模型当成经验证的整船科学几何。

海青君的工作不是替代 ZCode 重写生产算法，也不是在 Codex 已经完成实际独立复验后重复执行同一套试验。独立工作包括：冻结候选审阅、公开合成反例与恢复探针、评价协议与几何门禁拆分、证据完整性与真实宿主审阅、缺陷最小修订建议、源代码及发布身份增量对账。Codex 的实际本地试验以其交接回执为准；以下引用的本地实包数据不是本次云端重新执行的结果。

## 2. 独立研究成果（QA05—QA08）

| 研究事项 | 已获成果及边界 | 状态 / 证据 |
|---|---|---|
| QA05 定级与报告绑定 | 在旧 5358714 发现 8 项不利反例；更新后的 523beab 采用证据摘要绑定，19/19 预期、19/19 严格 JSON，181 条归档清单重核零差异。覆盖数值、报告、模型及证据绑定等，不代表普遍几何正确。 | 旧版本专项通过，复用原脚本；[#108 / 7644448296](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7644448296) |
| QA06 表格语义与恢复 | 5358714 不改程序，公开 boxy 对照：标准图退出10、七个复合表头扰动后退出4、仅修正有依据的七个表头后退出10；原标准与恢复 GLB 逐字节一致。独立读取 9,793 顶点、19,582 面、边界及非流形边为0、1连通分量；同族自交库报告0对，仍有接触检测局限。 | 证明可复用既有几何链，不是宿主自治、默认参数普遍正确；[#109 / 7615277945](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7615277945) |
| QA07 / QA08A 配准与几何评价 | 既有几何 API、坐标/配准与独立评分可分离，用于验证评价方法和筛查输入证据；局部、对称简化控制不能替代真实生产链，也不能据此推断非对称船体支持。 | 历史研究证据，保留评价边界；[#109 / 7640803846](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7640803846) |
| QA08B 同图路径覆盖 | 用已安装的几何 API 对既有公开合成夹具核对直接与解释恢复路径，以及局部展示路径的覆盖差别。局部表域不能冒充同一完整评价范围。 | 部分路径控制可复用，完整统一范围门禁尚未获最终证据；[#109 / 7643170676](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7643170676) |
| QA08C 配准风险 | 对评价方自身配准探针作14个合成扰动，5种证据冲突未拒绝；这是评价探针的局限，不能直接算作生产候选5个错误。必须保留冲突、坐标和非对称保护。 | 风险识别已归档，不新增探针开发；[#109 / 7641518617](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7641518617) |
| QA08D–E 匿名评价与拓扑控制 | 既有独立协议、控制与评价档案、输入与真值分离、拓扑核验准备；私有部分只在独立验收区留存，本仓不存样本、真实参数、答案或派生几何。历史控制不等于最终候选实际通过，完整自交和保留样本实跑仍是硬门禁。 | 研究准备完成不等于验收；[#108 / 7673782878](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7673782878)、[#109 / 7665595935](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7665595935) |
| 首次使用 / 宿主证据 | 523beab 的公开无视图布置图虽有文字，直接全图构件查找阻塞；后来按既有 preview 路径读取原始文字，独立匹配实体，不能自动证明三维构件定位。独立比对早期宿主原生记录，区分列出技能、读取手册、原生加载、调用入口、交付完成。 | 恢复方案经 3ed3e30 实包核验；[#109 / 7645329150](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7645329150)、[#109 / 7646081367](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7646081367)、[#109 / 7651648450](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7651648450)；[#107 / 7643265090](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7643265090) |

这些研究的产出是可重复的评价思想、反例证据、最小修复方向和验收边界，而不是新的船体算法或最终产品。不得将私有评价档案移给建模宿主。

## 3. 海青君对研发收敛的实质贡献

以下按既有任务归档，不设额外 QA 编号。源码审查、公开探针、最小复现属于独立研究与监督；正式专项结果引用相应实包回执，归属各原执行者。

| 工作 | 具体问题、解决方向及阶段结果 | 证据索引 |
|---|---|---|
| T26–T30 语义及质量 | 将解释映射与几何生成解耦，原始图与实体级证据保留；19项旧定级反例进入回归；文档只能承诺实际支持能力。 | [#109 / 7615277945](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7615277945)；[#108 / 7644448296](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7644448296) |
| T31–T33 配准、备用路径及非对称 | 发现失败配准候选/站线格记录过早丢失、单位种子控制流遗漏和上下文错配风险，推动可解释诊断而非凭空指定比例；明确非对称未解决时不得以 assume-symmetric 绕过。保留明确证据、冲突与拒绝边界。五历史图诊断交付后均未出模，不计成功。 | [#109 / 7647871956](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7647871956)、[#109 / 7648892662](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7648892662)、[#109 / 7649642302](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7649642302)、[#109 / 7646413705](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7646413705)、[#109 / 7652373822](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7652373822) |
| T34 / T37 自主语义恢复 | 定位表号≠数组下标、转置候选、原表头、数字格与模板索引；提出紧凑证据导航而非让宿主读取大矩阵。旧公开 D5 在 a449db7 由 Codex CLI、Claude Code 实际自主提交解释并 verified，恢复专项收口；第三宿主曾未完成。 | [#109 / 7650406801](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7650406801)、[#109 / 7652067383](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7652067383)、[#109 / 7652447774](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7652447774)、[#109 / 7654244959](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7654244959)；[#107 / 7654201012](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7654201012) |
| T35 / T38 / T38b 交付真实性 | 识别分级清单逻辑角色与物理路径不同、首次失败和成功重试目录并存、shell 后一命令掩盖前一失败、重复清单行掩盖漏列文件、Linux 摘要命令差异和失败后空清单。最小修订：按真实角色定位、保留原清单、失败传播、完整路径/摘要集合比较、兼容摘要命令和生成失败保护。T38b 实包 01df7c2 的完整清单、生成保护、Linux 等价命令专项通过；复用，不因研究归档重跑。 | [#107 / 7651250149](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7651250149)、[#107 / 7651758840](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7651758840)、[#107 / 7653925739](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7653925739)、[#107 / 7654435798](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7654435798)、[#107 / 7655219411](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7655219411)、[#107 / 7656098376](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7656098376)、[#107 / 7659463222](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7659463222) |
| 第三宿主身份 | 对照隔离的用户旧入口和项目新入口；OpenCode 不在通用 HOSTS 列表，提出原生加载路径/正文指纹、实际启动命令 identity 对账，而非新增登记器。真实冲突及身份专项有证据，不能代替无协助完整交付。 | [#107 / 7652529156](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7652529156)、[#107 / 7653085645](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7653085645)、[#107 / 7654201012](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7654201012)、[#107 / 7655759885](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7655759885) |
| T38c 无模型/末次失败 | 诊断无模型说明却要求必然失败的 grade；本应报告最后一次失败而不是猜目录，已有成功仍用成功目录，首次失败仍存档。c5d684f 无模型说明、末次失败引用及手册核对已通过；登记提示到位不等于真实宿主完成。 | [#107 / 7660818833](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7660818833)、[#107 / 7661683810](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7661683810)、[#107 / 7662470344](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7662470344) |
| T40 同源证据 | 发现不同原图可能被串成同次恢复；要求以转换前原图 SHA-256 关联，复用原夹具，未关联不声称时间顺序。同名异图、异名异图及多图集合均纳入既有复验。0e9203c 实包11份说明及引用/清单复验通过。 | [#109 / 7658463801](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7658463801)、[#109 / 7659016250](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7659016250)、[#109 / 7663272984](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7663272984)、[#109 / 7665959057](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7665959057) |
| T41 失败语义与选路 | 诊断应限定所比视图/列而非全表；两码并存时按证据尝试 B，不能直接走 C 或把阻塞算成功。c7d2cc9 首类提示通过，3619547 两码选路通过：公开可恢复对照 verified，证据不足对照仍阻塞。另已有 stations 仍索取 stations 的问题，60e5854 生产代码全文比对确认仅修改提示，原约束不变；最后一次提示修订须用最终实包快速复核。 | [#109 / 7656086385](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7656086385)、[#109 / 7657017716](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7657017716)、[#109 / 7660377847](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7660377847)、[#109 / 7661452498](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7661452498)、[#109 / 7661674470](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7661674470)、[#109 / 7667925590](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7667925590) |
| T42 定级假设披露 | 要求仅在实际比较时披露水密度 1.000 t/m³；无比较项不得断言图未标吨数；回归覆盖口径统一。0e9203c 实包四类公开对照、19/19 历史定级通过；47现有公开变体重定级（39 scientific、8 display），47份 grading.json 逐字节相同，等级零变更。限定该专项与版本，不声称跨船型精度。 | [#108 / 7658046001](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7658046001)、[#108 / 7663677140](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7663677140)、[#108 / 7665625337](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7665625337)、[#108 / 7665693470](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7665693470)、[#108 / 7665961723](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7665961723) |
| T43 安装完整性 / P0 | 发现清单外文件错误放行及严格覆盖和自身日志写入的兼容问题；9a47c7d 已作最小修订。其后发现日志可改写受保护包成员、异常出口仍可开未经授权的日志、硬链接与安装身份记录碰撞。两轮增量审查到 0191fa8 已覆盖上述四类源码缺陷。尚无该版新 ZIP、实际安装及负控回执，不计 P0 已关闭。 | [#107 / 7666514778](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7666514778)、[#107 / 7667200378](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7667200378)、[#107 / 7668717859](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7668717859)、[#107 / 7679481210](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7679481210)、[#107 / 7680322691](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7680322691)、[#107 / 7681332111](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7681332111)、[#107 / 7684148037](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7684148037)、[#107 / 7687155638](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7687155638) |
| T45 发布身份与证据缓存 | 弄清正式冻结、已验实包、最新源码三段谱系；按 Git blob 验证关键成员而非单信 source_commit 声明；只重验变更影响与最终同包门禁。保留第三宿主、五图及完整自交开放状态。 | [#109 / 7669440579](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7669440579)、[#109 / 7671007730](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7671007730)、[#109 / 7671470639](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7671470639)、[#109 / 7671896268](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7671896268)、[#107 / 7672777270](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7672777270)、[#108 / 7673782878](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7673782878) |

## 4. 版本身份与不可混用的证据

| 身份 | 绑定与意义 |
|---|---|
| 523beab | 旧安装、定级及使用反馈基线，仅历史证据。 |
| 969753c7b33c4ef41a16d2d223fc376fc27cb462 | 第六阶段正式冻结（fix3）；三交付件外层清单通过；早期公开宿主 A 路有实际记录，不能覆盖后续修订。 |
| 3ed3e30311734fdd056fe1f197665517b0a3543c | T36 第二阶段真实安装；五份历史合成型线图证据不足；19项定级复验；预览及交付等阶段结果。 |
| a449db7b956d5f11e8ef59108d7f0c8bb0b05e65 | T37 两种真实宿主自主 B 路专项；第三端非完整。 |
| 864e99d26376b75e31bbfc6eb0f1431b19a5b35e / 01df7c2 / c5d684f | T38 及后续便携交付、完整清单、阻塞说明等已通过的特定专项，非总验收。 |
| 0e9203c3a221b928e67cfc0ad2c9a28d9233c8c0 | T40/T42 实包专项通过；公开回归与两平台安装资料可按原身份缓存。 |
| 9a47c7d00092a3d553f9add9f5e02e2205352d42 | T45 最近有已公开实包收件回执的候选。回执称新鲜解包85项、wheel 摘要、根核验器及外部指纹核对成功；不是最终放行。 |
| 0191fa8871e8235fa0beb0cdc70eb0ed273fbe22 | 本次远端查到的 fix4 HEAD，P0 源码修订版。尚未获得此 SHA 对应的实际 ZIP、外部包指纹、CI/独立安装负控结果。 |

历史开发交接、真实实包身份与源码证据索引：[#109 / 7647806739](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7647806739)、[#109 / 7671470639](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7671470639)、[#107 / 7687155638](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7687155638)。

公开 T45 上一次实包收件标识（不适用于 0191fa8）：
- ZIP SHA-256: `3ae0137828e47f3913033b629f431deb8133b3819367cb509fac9897969d750c`
- 外部包指纹: `e0708be610dc7773e634e9d475896b5e26dc780c02280b544211117021c2edb0`
- 以上来自原公开实包收件回执，本次没有 ZIP 本体可重新计算。

变更谱系（已在既有远端 compare 核对）
- 969753c → 0e9203c：16 提交、24 文件；
- 0e9203c → 9a47c7d：2 提交、12 文件；
- 9a47c7d → 0191fa8：2 提交、4 文件；
- 969753c → 0191fa8：累计20提交、28文件，均为向前推进。累积文件数是集合而不是简单求和。

对最终实包，实际 install.py / verify_package.py、wheel 内 lines_plan.py / linesplan/table.py 等改动成员需与冻结 SHA 对账；核包成功和源码 commit 声明不自动证明成员与该源码逐字相同。旧实包及旧宿主结果只有在身份、适用范围、依赖和门槛均明确时才能作为专项历史证据，不得冒充最终同包验收。

## 5. 最终验收门禁（仅剩既有工作）

| 顺序 | 门禁 / 当前状态 | 唯一退出条件及执行责任 |
|---|---|---|
| 1 | 唯一最终候选、T43 数据保护：未完成；0191fa8 源码已覆盖 | ZCode 发放同一提交实际 ZIP、完整提交 SHA、ZIP 摘要、外部指纹、原研发测试回执。Codex 用实际解包件核成员身份，离线安装正常件与现有负控（额外/缺失/篡改文件、日志路径直接/间接碰撞、硬链接、身份冲突、畸形元数据及异常出口），负例拒绝且原件不变，正常安装/合法日志可用。现有 T41 最后文案及 T43 相关回归并入这次，不新建任务。 |
| 2 | 历史五份型线图支持范围：待判定，旧实测 5/5 阻塞、无模型 | 按原冻结验收约定保持判定。若原要求五图建模，仍未通过；只有项目负责人批准修改支持范围，才能将其中适用场景定义为预期安全拒绝，仍不能记为建模成功。不要用局部备用路径、跳过配准或假设对称掩盖失败。 |
| 3 | 独立保留样本盲评与完整自交：未通过/未取得最终结果 | Codex 先证实实际宿主隔离；由独立验收侧保留冻结真值、原评价协议和实际受检几何摘要。按原门槛评价尺寸、覆盖和科学几何，实际运行独立的完整网格自交检查并保存结果；环境缺依赖或未执行均为未验/阻塞。自检的两相交三角形正控、19项历史回放、候选自报自交数均不足以替代。 |
| 4 | 同一最终包三真实宿主：未取得完整无协助交付证据 | Codex 按既有验收协议完成 Claude Code、Codex CLI、OpenCode；每次绑定包身份、实际加载/使用入口、隔离与普通请求、真实分流/建模/定级/说明及可移动交付。区分首次自主完成、人工提示后完成、退出0但无成果；保留失败证据并校验清单及篡改拒绝。早期 OpenCode 原生加载通过，并非最终无协助完成。 |
| 5 | 总签核与下游交付：待上述门禁 | 海青君归拢现有签核回执并核对每项的版本和结论；马克按原承诺决定放行或范围变更。仅向 MCIS 下游交付明确用途级别的结果，不发布未经验证的科学几何或正式放样资格。 |

门禁依据：[#107 / 7687155638](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7687155638)、[#109 / 7670295450](https://github.com/mark2wen2023/MCIS/issues/109#issuecomment-7670295450)、[#108 / 7673782878](https://github.com/mark2wen2023/MCIS/issues/108#issuecomment-7673782878)、[#107 / 7655621265](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7655621265)、[#107 / 7662882151](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7662882151)、[#107 / 7672777270](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7672777270)。

### 宿主证据为何仍未闭环

- 969753c 的公开 A 路三宿主各取得阶段证据（第三端移包原清单有问题）。
- a449db7 的公开 D5 自主 B 路取得 Linux Codex CLI 与 macOS Claude Code 两端阶段证据，OpenCode 当时未生成 verified 或 GLB。
- 864e99d 的三个公开交付可核验，前两宿主自主恢复，第三宿主公开直接建模需要验收方摘要命令提示。
- 后续第三宿主的入口身份、上下文与分时运行记录已有专项证据，但不是一次完整无协助最终交付。资源/上下文超限不能自动判为几何算法缺陷，亦不能记为通过。

对应回执：[#107 / 7650246928](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7650246928)、[#107 / 7650518076](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7650518076)、[#107 / 7650806792](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7650806792)、[#107 / 7654201012](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7654201012)、[#107 / 7655621265](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7655621265)、[#107 / 7657749268](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7657749268)、[#107 / 7662882151](https://github.com/mark2wen2023/MCIS/issues/107#issuecomment-7662882151)。

## 6. 收敛原则（停止重复消耗）

1. **冻结功能范围。** A 是满足原证据与几何门槛的完整船壳，B 是有证据的解释恢复（通过既有 verified 门禁），C 是在既有配准与备用准入成立时的局部展示；拒绝属于诚实失败，不是第四条成功路径。
2. **一包一身份。** 不再把旧包专项、研发单测、真实宿主日志和新源码混算。仅为已证实的发布阻断做定向最小修订，尽量形成一次最终包。
3. **历史证据复用。** 无相关更改的专项只引用原版本证据；必要重验按实际变更范围和早已确定的最终同包验收执行。47项公开套件、19项定级、旧宿主、已关闭的 T38b/T38c/T40/T42 证据不另起一轮科学研究。
4. **验收和开发角色隔离。** 真实建模宿主不可读取独立保留真值；不把私有样本、真实船舶资料、图纸、模型、敏感派生数据、个人绝对路径、私有评价文件或原始日志放入 Git。只可发布脱敏指标与既有公开证据索引。
5. **用成果而非 token、测试数量、进程退出0判断完成。** 独立样本可评价、最终版本可安装、模型与用途定级真实且可复核、宿主交付才是终止目标。每轮状态只更新完成/阻断/待决定以及唯一下一步。

## 7. 日常监督交接

既有三个 Issue 是同一项目工作台，而非三个新研发任务：
- [#107 宿主与安装回执](https://github.com/mark2wen2023/MCIS/issues/107)：最终 T43 安装数据保护及真实三宿主。
- [#108 定级与独立科学几何](https://github.com/mark2wen2023/MCIS/issues/108)：已关闭的历史定级专项和待执行的完整自交。
- [#109 读图、恢复、候选交接](https://github.com/mark2wen2023/MCIS/issues/109)：五图范围、保留样本、候选身份证据。

后续监督只记录新候选 SHA/包指纹、门禁证据与可审计的状态变化；ZCode 与 Codex 有结论即引用原回执，不再要求马克手工搬运已公开同一记录。没有新证据时保持原状态，不将等待伪装为研发进展。独立档案在本地验收区或授权私有存储保留；本 Git 文档供项目参与方追踪，并不替代原始证据。

**本次归档结语：海青君的前期独立研究和针对已知问题的监督工作已整理；接下来只围绕第5节既有门禁收口，不扩研究题目，不擅自调整 V1.0 验收标准。**
