# X 个人试用

这是一个单人文字试用服务。浏览器的本地示例和服务器个人空间独立，旧示例不会自动上传。服务端使用 FastAPI、SQLite 和本机的 Codex App Server。模型调用会消耗已登录账号的额度。请用合成材料试用。

## 启动与绑定

从仓库根目录运行。验证环境为 Ubuntu 24.04、Python 3.12、Node 22、Codex CLI 0.177.4 和可用的 /usr/bin/bwrap。使用本机已登录的静态 Codex 可执行文件和文件式登录。不要把凭据放在仓库或发到对话中。

```sh
uv venv --python 3.12
uv pip install --python .venv/bin/python -r backend/requirements.txt
(cd web && npm ci && npm run build)
.venv/bin/python -m uvicorn backend.server:create_app --factory --host 127.0.0.1 --port 8765 --no-access-log
```

在服务所在设备访问 `http://127.0.0.1:8765/#try`。若使用 SSH 本地端口转发，请保持浏览器地址和端口一致。页面生成仅用于识别请求的设备编号。请求有效期为 10 分钟，浏览器会定期查询批准状态。只有服务所有者核对本人浏览器显示的编号后才能从本机另一个终端运行以下命令。

```sh
.venv/bin/python -m backend.owner --approve DEVICE_ID
```

设备会话有效期最长 7 天。页面可以退出当前设备，所有者可用 `.venv/bin/python -m backend.owner --revoke-all` 立即撤销全部设备。多台获准设备共享这一个人的记录。不要批准陌生人发来的编号。没有公开注册。可选的独立飞书机器人绑定后也能批准设备。

默认数据库位于 private/personal.sqlite。若指定 X_DB，管理命令与服务进程应使用相同绝对路径。仅在已配置独立 HTTPS 反向代理后设置 X_ORIGIN 为完整 HTTPS 来源，保留 Host，禁止缓存 API，代理读取超时需大于 110 秒。请勿直接公网监听后台端口。

## 一轮试用

1. 在主会话中写“青柠项目预算 260 元”。检查预览，选择允许本次推理和保存。用自己消息旁的“记忆”确认，再把预算更正为 380 元。
2. 不引用消息，另问一次娱乐问题。刷新后选择报价消息的原文和最新记忆，追问项目预算。预览应只有该话题内容和手动选中的新版记忆。
3. 选择不同话题的消息作比较，预览应仅包含显式引用、勾选记忆和本轮正文。可以在提交前取消，回到原草稿。
4. 可以从记忆记录检查原话和修订历史。清空会删除这个服务器个人空间的消息、请求记录与记忆，并拒绝仍在生成的旧结果。清空不能撤回已提交到模型的请求或删除外部副本。

单条消息最多 2000 字，最多各选 6 条引用和记忆。未引用时新建话题，同一话题补入最近 8 条内未重复引用的消息。每次调用都启动临时模型线程，禁用命令、搜索等工具。运行目录和进程环境隔离，登录文件以只读方式提供给 Codex。需要续登时在宿主本机处理。预览显示本轮用户材料，不含固定的系统指令。

本轮限手动记忆、显式引用和文本推理。存储为文件权限隔离的明文 SQLite。没有真实用户多租户隔离、自动语义切题、向量召回、跨日主动追踪、附件或飞书问答。无引用的消息不会自动携带其他会话。清空后其他设备已加载的页面须刷新。当前只供本人使用。

## 验证

```sh
.venv/bin/python -m unittest checks.personal_test -v
(cd web && npm test && npm run test:browser)
```

安装 Playwright Chromium 或设置 CHROMIUM_BIN 后，在已构建前端的情况下可以用 `node web/test/live.mjs` 执行真实模型测试。它以临时数据库启动回环服务，绑定临时浏览器，消耗两次真实推理，最后移除测试目录。普通单元测试不会调用模型。

## 可选的独立飞书机器人

这个独立进程只负责绑定本人飞书和批准新浏览器。它不经过 BotMux，不读取聊天历史，也不把消息发给模型。问答和记忆仍走网页。默认不开启。

1. 在[飞书开发者后台](https://open.feishu.cn/app)创建企业自建应用，建议取名 LatentLink X。添加机器人能力，可用范围限制为本人。按[飞书消息说明](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/im-v1/guide/faq)申请单聊接收 `im:message.p2p_msg:readonly` 和机器人发送 `im:message:send_as_bot`。无需群聊、通讯录或历史消息权限。
2. 在服务器安装可选依赖 `uv pip install --python .venv/bin/python -r backend/requirements-feishu.txt`。Web 和机器人进程配置相同的绝对路径 X_DB 和独立应用的 X_FEISHU_APP_ID。仅为机器人进程注入 X_FEISHU_APP_SECRET，使用受限的服务配置文件。不要把凭据放进网页、命令行参数、聊天、代码或日志。
3. 构建并重启 Web，另起单个常驻进程 `.venv/bin/python -m backend.feishu`。进程通过飞书官方 SDK 主动建立长连接，无需在 Nginx 设置公网回调。在飞书后台保存长连接订阅，添加接收消息事件 `im.message.receive_v1` 并发布到本人。不要复用开发机器人的应用身份。
4. 首台设备由服务器本地批准。私聊新机器人发送“申请绑定”，将机器人返回的 12 位编号填入本人已经登录的 X 网页，确认授权。编号有效 5 分钟，再次申请会替换旧编号。只用本人刚申请的编号。首次绑定前任何飞书账号都不能批准设备。
5. 本人私聊机器人发送“授权我的设备 设备编号”，其中编号为本人新浏览器显示的 10 位编号。单独发编号无效。已绑定账号由应用、租户和用户 Open ID 共同识别。群消息、过期事件和重复投递均忽略。回执失败时先在原浏览器检查状态，未批准才重新发起。
6. 终端运行 `.venv/bin/python -m backend.owner --unlink-feishu` 可解除飞书绑定和待绑定请求。既有浏览器会话继续有效。紧急停用时先停止机器人进程，再解除绑定并运行 `.venv/bin/python -m backend.owner --revoke-all`。清空对话不会清除设备或飞书授权。

使用 `.venv/bin/python -m unittest checks.feishu_test checks.personal_test -v` 离线验证。真实应用仍需验证连接、发布范围、私聊收发及新浏览器批准。
