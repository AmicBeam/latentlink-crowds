# LatentLink CROWDS

[English](README.md) · 简体中文

**源码公开，按[非商业许可证](LICENSE)授权。**

*发现那些早已存在，却尚未被看见的联系。*

LatentLink CROWDS 探索如何让自主智能体发现人与人、知识、需求和资源之间的潜在联系。第一版从一个人的生活出发，关注那些聊完以后仍然没有答案的问题。

> 「半年前我搁置了一个项目。现在有什么变化，值得我再试一次吗？」

我们希望智能体 **X** 记得当初卡在哪个技术条件上。等新证据出现，它能判断这个条件是否真的变了，给出原始出处，并说清哪些问题仍未解决。仅仅看到一条相似的新闻，X 可以保持安静。

**项目进度** · [个人试用服务](backend/README.md)已接入真实 Codex，支持设备绑定、主会话引用、手动记忆和更正。[本地示例](web/README.md)仍可独立运行。请使用合成材料。已支持独立飞书机器人与[可选的本地记忆和发现](docs/personal-discovery.md)。支持单独授权的 Codex 定期探索、公开检索和本人飞书提醒。详见[个人版规格](specs/personal.md)。

## 一个持续了几天的问题

假设你想等旧款设备 A 在系统 3.2 上的独立实测，再决定是否购买。

| 发生了什么 | X 应该怎么做 |
| --- | --- |
| 周一，你提到这个购买计划 | 在许可范围内记下缺少的证据，开始定期搜索前先征求同意。 |
| 周二，一篇新评测测了 A Pro | 记下型号不符的原因，不打扰你。 |
| 周四，出现同型号、同版本的实测 | 展示出处和测试局限。你允许主动提醒时，只发一次。 |
| 周五，你取消了跟踪 | 停止处理迟到的结果。原来的决定仍可回查，也可以删除。 |

[完整场景](docs/loop.md)还讨论了主动发现。X 可以用你许可的两份材料找出新的联系。是否长期跟踪，由你决定。

## 运行离线验证

使用 Python 3.12 和标准库即可。克隆后，以下三项检查都使用合成数据，无需账号、API 密钥或联网。

```bash
git clone https://github.com/AmicBeam/latentlink-crowds.git
cd latentlink-crowds
python3 checks/replay.py
python3 checks/context.py
python3 checks/sequence.py
```

- **交付判断**覆盖 [16 个样例](examples/autonomy.json)，枚举 8,192 种通知条件组合，同时检查文档中的本地链接。
- **上下文接续**检查跨端引用、含义不清的追问和权限变化。
- **连续事件**检查证据冲突、切换信息来源以及用户停止跟踪后如何处理。

[可选组件验证](checks/integration/README.md)涵盖 Codex SDK 握手、LangGraph 检查点恢复和使用合成向量的 SQLite 检索。这些实验不评估真实模型的回答质量，也不发送消息。

## X 如何工作

| 组件 | 职责 |
| --- | --- |
| [Runtime · 会话](specs/runtime.md) | 跨端接续话题，模型线程丢失或权限改变时重新构建上下文。 |
| [Memory · 记忆](specs/memory.md) | 每条判断都能追溯到来源，区分事实何时成立、X 何时得知。 |
| [Observer · 观察](docs/architecture.md) | 发现获准来源的变化，区分内容更新、撤稿与暂时无法访问。 |
| [Agenda · 议程](specs/agenda.md) | 决定下一步查什么、投入多少资源、何时停止。 |

本地读取、远程推理、外部检索和主动提醒分别授权。X 提出的建议不会自动获得执行权限。详见[自主性场景](docs/autonomy.md)、[通知规则](specs/autonomy.md)和[跨模块契约](specs/contracts.md)。

## 研究与贡献

[开源选型记录](docs/reuse.md)区分了已验证的组件和借鉴的设计。[评估方案](specs/evaluation.md)说明如何比较记忆召回、跨轮接续、错过的机会和不必要的打扰。

欢迎从一个小例子开始，描述 X 在什么情况下应该改变判断或保持沉默。请写明输入、期望行为和禁止行为。只提交合成样例，个人消息、凭据、日志和数据库请留在仓库之外。

提交 PR 前请阅读[贡献指南](CONTRIBUTING.zh-CN.md)和[个人贡献者许可协议](CLA.zh-CN.md)。贡献者保留所有权，并允许项目所有者将贡献用于商业用途和再许可。每个版本只需在 PR 下新发评论签署一次，[签署回执](https://github.com/AmicBeam/latentlink-crowds/issues/1)会公开保存。参与讨论、报告问题无需签署。

## 许可证

本仓库的原创代码、文档和示例采用 [PolyForm Noncommercial License 1.0.0](LICENSE)。你可以按照许可条款将它们用于非商业目的，也可以为此修改它们。分发副本时，请附上许可证全文或其网址，并保留下方的版权声明。

许可证的 *Noncommercial Organizations* 条款还允许列明的特定机构使用。超出许可范围的商业用途须另行取得权利人授权。第三方组件沿用各自的许可证。

Required Notice: Copyright 2026 AmicBeam (https://github.com/AmicBeam/latentlink-crowds)
