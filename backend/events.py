"""Allowlist public SDK messages and activity names. Never serialize raw notifications."""

TOOLS = {
    "webSearch": "网页搜索",
    "commandExecution": "执行命令",
    "mcpToolCall": "调用 MCP 工具",
    "dynamicToolCall": "调用扩展工具",
    "fileChange": "文件修改",
    "imageGeneration": "生成图片",
    "imageView": "查看图片",
}


def consume(notifications, emit):
    active = None
    final = fallback = None
    for event in notifications:
        data = event.payload
        if event.method == "turn/completed":
            if data.turn.status.value != "completed" or data.turn.error:
                raise RuntimeError("Incomplete turn")
            if not (final or fallback):
                raise RuntimeError("No final message")
            return final or fallback
        if event.method == "item/agentMessage/delta":
            if active and data.item_id == active:
                emit("delta", data.delta)
            continue
        if event.method not in ("item/started", "item/completed"):
            continue
        item = getattr(data.item, "root", data.item)
        started = event.method == "item/started"
        if item.type in TOOLS:
            status = getattr(item, "status", None)
            state = getattr(status, "value", status)
            suffix = "开始" if started else "结束"
            if state in ("failed", "declined", "cancelled"):
                suffix = "未成功"
            label = TOOLS[item.type]
            if item.type == "dynamicToolCall":
                label = {
                    "read_skill": "读取个人 Skill",
                    "run_script": "运行沙箱脚本",
                    "read_github": "查看 GitHub 仓库",
                    "read_material": "查阅话题附件",
                }.get(getattr(item, "tool", None), label)
            emit("tool", label + " · " + suffix)
        elif item.type == "agentMessage":
            phase = item.phase.value if item.phase else None
            if phase in ("commentary", "partial_answer"):
                if not started and item.text.strip():
                    emit("update", item.text[:800])
            elif phase in ("final_answer", None):
                if started:
                    active = item.id
                    emit("writing", "生成回答")
                else:
                    active = None
                    if phase == "final_answer":
                        final = item.text
                    else:
                        fallback = item.text
    raise RuntimeError("Missing turn completion")
