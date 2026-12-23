# 可选依赖验证

在仓库根目录运行。参考环境为 Linux x86_64、Python 3.12、Codex CLI 0.177.4。首次获取依赖需要联网，验证使用合成数据。下面的目录只用于本轮实验。requirements.in 是直接依赖，requirements.txt 固定了本次试验解析的版本，不代表已经确定应用全部依赖。

```bash
trial=$(mktemp -d)
uv venv --python 3.12 "$trial/venv"
uv pip install --python "$trial/venv/bin/python" --only-binary=:all: -r checks/integration/requirements.txt
"$trial/venv/bin/python" checks/integration/handshake.py
env -i PATH=/usr/bin:/bin HOME="$trial" "$trial/venv/bin/python" checks/integration/resume.py
"$trial/venv/bin/python" checks/integration/recall.py
```

- handshake 需要 PATH 中有本机 codex。独立进程清理环境、临时设置 HOME 与 CODEX_HOME，使用官方 SDK 完成握手后关闭。没有调用真实模型，不验证身份认证、工具隔离或连续对话质量。
- resume 使用真实 LangGraph 和文件 SQLite 检查点。业务状态用合成账本模拟，在暂停期间更改。关闭再打开检查点、重建图，不模拟断电或网络发送。中断所在节点会重新执行，因此写入必须可去重。
- recall 使用内存 SQLite、FTS5 和 sqlite-vec 原生扩展。手工向量仅用于构造距离顺序。为隔离候选集合，样例重建临时全文表。正式实现可复用同一权限版本的索引，禁止跨版本复用。

## 本地图片与会话记录

从仓库根目录运行 `python3 checks/integration/media.py`。使用 Python 标准库、本机 Codex CLI 0.177.4 和仓库的应用图标。在两个空的临时 HOME 和 CODEX_HOME 中分别启动 App Server，通过回环地址模拟模型响应接口，不使用个人账号和真实模型。检查 localImage 是否作为图片数据出现在模拟请求和本机 sessions 目录下的 rollout 文件中。

当前两次请求都携带图像。普通线程的 rollout 包含图片数据和本地路径，临时线程未生成 rollout。测试结束删除临时目录。只验证此版本、输入类型和文件布局，不证明设备上没有其他缓存或日志，也没有测试飞书和远程服务的留存。升级时重新验证。
