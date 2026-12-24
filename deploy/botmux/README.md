# X 的 BotMux 入口

此目录给出单人 Linux 部署样例，依赖 systemd、Python 3.12 和已安装的 BotMux 3.59.38。服务路径、用户、网页来源和凭据位置对应本机。协议见 [Remote Runner v1](https://github.com/deepcoldy/botmux/blob/v3.59.38/docs/remote-runner.md)。先在隔离环境检验宿主升级，尤其要复查消息包装、身份字段和连接状态日志。

## 运行边界

- 独立的 `ll-botmux` 账号运行原版 BotMux 的单机器人 daemon。配置文件由 systemd 凭据在运行时生成，控制端口绑定回环。开发机器人的配置、会话和权限独立。只有该 X 应用下已核对的用户列入名单。BotMux 自身也会在专用账号的私有目录中保留会话状态、消息及附件缓存，清空 X 数据库不会清理这部分数据。
- `backend/botmux_provider.py` 只转发标准输入输出和宿主会话标识。X 通过本机 Unix 套接字核验进程 UID，再核对应用、私聊类型及会话 ID。每轮要求 `trustedCaller` 是同一应用中的本人。缺失身份、群聊、定时任务、机器人及解绑后的请求拒绝进入 X。提示词里的 sender 不参与授权。
- `latentlink-runner.service` 由原 X 用户运行，持有数据库、Codex 与工作区凭据。直接入口和 Runner 共用授权、去重、选题和一次流式推理。仅将公开事件转成 progress，保存后回传 final。取消、断线、重放、恢复不得重复推理。BotMux 管理自己的会话，X 的历史独立保存。
- 当前对接文本问答、帮助、设备批准、跨端续聊与新话题。Web 负责文件上传和下载。Remote Runner 的工具调用以文字显示，`/close` 关闭远端会话并取消未完成任务，下一次私聊接续 X 记录。卡片的关闭按钮还需要飞书订阅 `card.action.trigger`。原独立连接器保留为回退方案。

## 从直接连接器交接

1. 先完成独立应用与 Web 所有者绑定。准备系统账号 ll-botmux（同名主组、不可登录、主目录 /var/lib/ll-botmux），将受信任的 botmux 可执行文件安装到 /opt/latentlink/botmux/botmux。当前 release 中 provider 必须有执行权限。配置目录与服务文件由 root 管理。
2. 把本目录的 .service 和 .path 文件安装到 /etc/systemd/system，enroll.conf 放入 latentlink-feishu.service.d。运行 systemctl daemon-reload，启用并启动 latentlink-handoff.path。确认无人正在生成回答后重启旧的 latentlink-feishu.service。
3. 本人私聊 X 发送「切换入口」。入口比对已有绑定摘要后，写入 0600 权限的 botmux-owner.json。它只保存应用、租户、用户和私聊 ID。每次切换前确认本地隐私边界。不要传输该文件或把它提交到仓库。
4. 交接服务先等待空闲并启动 Runner，停止原长连接后才启动 BotMux。65 秒内没有新连接心跳即恢复直接入口。若启用监听前已完成验证，可运行 systemctl start latentlink-handoff.service。失败后先核对服务状态，不要双开同一应用。
5. 使用 systemctl is-active latentlink-runner latentlink-botmux 和 X 的连接状态核对。本人私聊发送「帮助」应返回「BotMux 已接入 X」，再测普通问答和网页追问。会话主体与应用均未改变，无需重新绑定。

## 回退与撤销

先停用 latentlink-handoff.path 和 latentlink-botmux.service，再停止 latentlink-runner.service，随后恢复 latentlink-feishu.path 和 latentlink-feishu.service。解绑时同时停用两种入口，用 backend.owner --unlink-feishu 撤销绑定，清理旧的交接文件和新入口缓存后再进行新绑定。切换不会改变 Web 的匿名访问策略。

验证命令为 `.venv/bin/python -m unittest checks.remote_runner_test checks.feishu_test checks.feishu_cards_test checks.stream_test`。测试只使用临时数据库与模拟身份。
