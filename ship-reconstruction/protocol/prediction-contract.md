# 评分器 JSON 输入合同

真值由保管方封存，以下仅定义字段，不含真实样本。

- `classifications`: `[{id,label,status?}]`；默认状态 measurable。
- `views`: `[{label,bbox:[xmin,ymin,xmax,ymax],status?}]`；按 IoU 匹配，不使用算法生成的 view ID 作为配对真值。
- `dimensions`: `[{source_key,measurement,status?}]`；source_key = `layout|handle|instance_path`；measurement 是 CAD 原生数值。
- `units`: `[{id,unit,status?}]`；unit 可为 null 表示未知。预测使用 `{id: "mm|m|in|ft|unknown"}`。
- `registrations`: `[{view_id,diagonal,angle_deg,scale,mirror,controls:[{id,xyz}],status?}]`；至少 3 个独立控制点才计入可测注册覆盖率。预测每个 view_id 可提交候选列表，列表第一项是首选候选。
- `geometry_groups`: `[{group_id,family,characteristic_length,holdout_points:[[x,y,z]],status?}]`；保管方留出点统一米制。预测网格为 `{geometry_meshes:[{group_id,vertices:[[x,y,z]],faces:[[i,j,k]]}]}`，评分计算点到三角面的无符号最近距离。
- `valid_evidence_ids`: 由保管方使用的有效证据引用 ID 集合。
- `release_controls`: `[{id,strict_allowed,status?}]`；预测 `released_items` 中 strict 项目须已明确允许。
- 预测须包含 `emitted_entities:[{id,evidence_ids:[...]}]`、`released_items`、`abstentions:[{scope,reason}]`。
- `run-meta.json` 必填 `exit_code`、`timed_out`、`wall_seconds`、`peak_rss_bytes`、`output_bytes`。这些字段应由独立运行器采集，不能由模型自行声称。

状态 `not_measurable`、`evidence_insufficient` 仅能由真值保管方登记。对可测对象主动拒绝须列入预测 `abstentions`；评分时仍按漏检计入覆盖率或召回率分母。
