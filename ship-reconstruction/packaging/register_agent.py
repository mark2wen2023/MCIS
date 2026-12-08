"""在指定的新项目中登记实际安装的离线 Skill 命令，避免依赖登录 shell 的 PATH。"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys


def register(project, launcher, client):
    binary=launcher.absolute()
    test=subprocess.run([binary,"preflight"],check=True,capture_output=True,text=True)
    if json.loads(test.stdout)["status"]!="ready":
        raise RuntimeError("所选安装环境未通过预检")
    subdir={"codex":".agents","claude":".claude"}[client]
    skill=project/subdir/"skills/ship-reconstruction"
    skill.mkdir(parents=True,exist_ok=True)
    spec=skill/"SKILL.md"
    command=shlex.quote(str(binary))
    content=f"""---
name: ship-reconstruction
description: 从船舶 DWG/DXF 离线生成带证据的研究级局部船体或经独立审核的研究装配，向用户交付模型和缺证清单。
---

使用本项目已安装并通过预检的绝对路径。用户给出 drawings 和输出 run 时，直接执行下面一个命令；其他路径按用户输入替换。程序自行调查和选择算法。

```sh
{command} reconstruct drawings --out run
```

原件为 DWG 时可以使用用户已提供的本地转换器或 --retained-cad 已封存转换包。若操作者已配置 SHIP_REVIEW_REQUEST，程序会自动验证该独立审核；不可自填审批。不要读取其他项目或查找参考模型答案。

读最后一行 JSON 并报告业务状态和模型路径。0 为完成，10 为局部交付，4 为缺证或待确认，1 为运行失败。拿到回执即结束。局部资产不得用于整船计算。
"""
    if spec.exists():
        if spec.read_text()!=content:
            raise FileExistsError(f"现有登记不同，保留原文件：{spec}")
    else:
        with spec.open("x") as stream:
            stream.write(content)
    return spec


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project",required=True,type=Path)
    p.add_argument("--launcher",required=True,type=Path)
    p.add_argument("--client",required=True,choices=["codex","claude"])
    a=p.parse_args()
    print(register(a.project.resolve(),a.launcher,a.client))
