# 环境版本（均沿用宿主机，除依赖外）
- OS：Linux-6.12.115+-x86_64-with-glibc2.41（宿主机，非容器）
- Python 3.13.5（宿主机 python3，创建两个全新 venv）
- Node v24.22.3 / npm 11.21.1（宿主机）
- Google Chrome 157.0.8103.78（宿主机 /opt/google/chrome/google-chrome，正常沙箱）
- 新装：service/.venv → fastapi 0.167.0、uvicorn 0.56.0 等（见 pip-freeze-service.txt）；web/node_modules → npm ci 38 包，Vite 8.3.8（锁文件）；harness-venv → playwright 1.66.0、greenlet 3.5.6
- 缓存：PIP_CACHE_DIR、npm_config_cache 指向本次运行目录下新建空目录
- 依赖安装退出码：pip install 0；npm ci 0；pip install playwright（补充）0
