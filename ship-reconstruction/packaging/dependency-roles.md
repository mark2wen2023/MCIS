# 依赖、发行来源与使用范围

| 类别 | 软件 | 实际用途 |
|---|---|---|
| 原始 CAD | ezdxf、fonttools、pyparsing、typing_extensions | 读取 DXF 实体、文本与依赖的字体/语法数据 |
| 数值几何 | NumPy、SciPy | 坐标矩阵、搜索、插值及数值计算 |
| 空间索引与平面拓扑 | Shapely、rtree | STRtree、平面多边形和空间包围盒查询 |
| 资产交换 | trimesh | 三角网格操作、GLB 导出及读回 |
| 几何算子 | libigl（import igl），igl.copyleft.cgal | 顶点流形检查、距离及真实自相交对照；CGAL 绑定来自 libigl 二进制轮包 |
| 契约校验 | jsonschema、jsonschema-specifications、referencing、rpds-py、attrs | 请求、响应与证据 Schema 及其引用检查 |
| 仅构建 | setuptools、wheel | 将已审核源码快照制作成可安装 wheel |
| 外部可选工具 | LibreDWG 的 dwg2dxf，或已获许可的 ODA File Converter | DWG 转 DXF；用户维护本机安装及适用授权。DXF 合成验收无需外部转换器 |

运行锁按平台核对版本和每个发行 wheel 的 SHA-256。Windows、其他 Python 次版本、Linux arm64、无 CGAL 的 libigl 等环境未纳入本矩阵。运行预检直接调用 CGAL 自相交对、libigl 顶点流形与距离、rtree 空间查询；仅能 import 依赖不足以通过。缺少必须依赖时不可给出几何验收通过状态。

历史离线仓中的 15 个运行依赖均有对应 PyPI 发行文件 URL 和 SHA-256。保留 wheel 的原始 dist-info/METADATA 及 LICENSE/COPYING 等随附文件。可在独立复验材料 wheel-license-inventory.json 中查阅许可证元数据、二进制附带通知及其摘要。该清单是软件来源和随包声明的记录，非商业分发授权意见。ODA、Unity、CAD 内核商业授权文件和真实船舶数据均未纳入轮包。Docker 基础层来自单独指纹固定的官方 Python 镜像，内网复制时应连同原许可证/声明保留。
