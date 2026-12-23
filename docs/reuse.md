# 开源选型与验证记录

2026-12-23 · 单人版 · 对照源码固定到提交，结论以当前接入范围为限。X 只维护一份可改正、可撤回的用户记录。框架保存自己的执行位置或可重建索引，不另建第二份用户画像。

## 直接接入的三个接口

| 责任 | 第一选择 | 已验证到哪一步 | 必须由 X 掌握 |
| --- | --- | --- | --- |
| 交互线程与流式协议 | [OpenAI Python SDK](https://developers.openai.com/codex/sdk/) 接本机 [App Server](https://developers.openai.com/codex/app-server/) | 0.177.4 对 0.177.4 在临时空目录完成初始化，未发模型请求 | 身份绑定、材料清单、实际授予的工具、换线程与删除 |
| 可暂停的后台工作流 | [LangGraph 中断和恢复](https://docs.langchain.com/oss/python/langgraph/interrupts) + [SQLite 检查点](https://github.com/langchain-ai/langgraph/blob/2d0dc8c66c5b11e74e58dbe7fa01a09b28158d26/libs/checkpoint-sqlite/langgraph/checkpoint/sqlite/__init__.py) | 实际编译图、中断、关闭数据库、重建图、继续。合成账本覆盖接受、拒绝、过期、撤权与去重 | 谁能恢复、什么操作已完成、权限校验、到期唤醒、资源预算 |
| 关键词与向量检索 | [SQLite FTS5](https://www.sqlite.org/fts5.html) + [sqlite-vec](https://alexgarcia.xyz/sqlite-vec/python.html) | 真实 SQL 验证中文三元组、短别名、先过滤再计算余弦距离和双时间查询。使用人工向量 | 证据、冲突、双向匹配、排序、索引失效与可追溯删除 |

三项都可从[检查说明](../checks/integration/README.md)重跑。LangGraph 只用于可能挂起、跨进程或有分支的 Agenda 运行。普通聊天直接用 Codex 线程。时钟扫描、撤权和投递校验直接用事务。两种 thread_id 不互通。接入范围有意小于整套框架的能力。

## 逐项取舍

### 上下文

[MemGPT](https://arxiv.org/abs/2310.08560) 的层次化上下文给出一个有用的切分方式。固定规则与重要限制常驻，目录先进入上下文，具体证据按用时取回。模型可建议换入哪些证据，但不能选择访问范围。通过 [browse / get 接口](../specs/contracts.md)分页查目录、按需读原文。重建要能读到原始消息区间，避免摘要继续压摘要。

[ReMe 的 Codex 进程适配](https://github.com/agentscope-ai/ReMe/blob/02256ff185ab60c0c04fa9a37a33b758ff2ce606/reme/components/codex_app_server/sdk_codex_app_server.py) 给出了并发控制与会话修订号的参照。检查[包装层选项](https://github.com/agentscope-ai/ReMe/blob/02256ff185ab60c0c04fa9a37a33b758ff2ce606/reme/components/agent_wrapper/codex/wrapper.py#L106-L156)可见，新线程没有传 sandbox 参数时，该分支回落到 full_access。具体部署可以覆盖它。X 显式配置执行环境，禁止直接沿用开发机配置。只读模式仍可能读到不该读取的文件，必须通过独立账户或进程隔离限制可见目录。SDK 会把传入的 env 合并进父进程环境，启动它的服务本身就要使用最小环境。

### 记忆

- [Mem0 论文](https://arxiv.org/abs/2504.19413)与[当前提取源码](https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/memory/main.py#L920-L1055)分开看。借鉴相关旧事实参与提取、批量向量和重复过滤。保留[混合检索](https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/memory/main.py#L1642-L1701)作为对照。其[删除路径](https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/memory/main.py#L2116-L2144)会将前值写入历史，不能直接满足 X 的彻底删除回执。首版不双写一份 Mem0 私人档案。
- [Zep 的时序图研究](https://arxiv.org/abs/2501.13956)和 Graphiti 的[时间字段](https://github.com/getzep/graphiti/blob/2019b9229f3a7a32ffe1d760da53235dc66ad4f4/graphiti_core/edges.py#L79-L108)与[冲突处理](https://github.com/getzep/graphiti/blob/2019b9229f3a7a32ffe1d760da53235dc66ad4f4/graphiti_core/utils/maintenance/edge_operations.py#L472-L511)支持把现实变化和获知时间拆开。首版沿用这一思想，关系表建在同一 SQLite 内。若两跳以上关联成为主要漏召回原因，再用相同测试集评估 Graphiti 作为只读投影。先验证引用完整、访问范围和删除一致性。
- [Generative Agents](https://arxiv.org/abs/2304.03442) 将经历、提取与反思接起来。X 的反思只生成可否认的假设，必须指向原证据。多份模型总结不能增加一份原始材料的独立权重。

### 自主性

[ReMe 的持续任务](https://github.com/agentscope-ai/ReMe/blob/02256ff185ab60c0c04fa9a37a33b758ff2ce606/docs/zh/proactive_runtime.md)最接近工程目标。对照[提交与恢复](https://github.com/agentscope-ai/ReMe/blob/02256ff185ab60c0c04fa9a37a33b758ff2ce606/reme/components/proactive/runtime/proactive.py#L386-L523)，借鉴事件合批、按结果改期、先确认结果再交付和崩溃后接续。保留它作为整套后台的备选。当前不启用其采集配置，不需要屏幕、其他 Codex 会话或第三方聊天记录。若改用 ReMe，应完整替换同一职责的调度与交付，不能让两套服务同时领任务。

| 研究 | 迁移到 X 的部分 | 不沿用的目标或训练假设 |
| --- | --- | --- |
| [Voyager](https://arxiv.org/abs/2305.16291) 和[下一任务生成](https://github.com/MineDojo/Voyager/blob/55e45a880755d0c8c66ca7fb5fe7962ac8974f89/voyager/agents/curriculum.py#L240-L346) | 进展、失败原因和剩余缺口共同决定下一个候选 | 不以探索数量为目标，零候选也是有效结果 |
| [ProactiveAgent](https://arxiv.org/abs/2410.12361) 和[评估代码](https://github.com/thunlp/ProactiveAgent/blob/3fcf9beebe256b86871659fbb12541c41c9381b9/eval/README.md) | 用历史和新事件预测是否有任务，单独评估帮助是否合时宜 | 不引入持续屏幕监控，不把论文成绩当作 X 效果 |
| [Thoughtful Agents 的选择机制](https://github.com/xybruceliu/thoughtful-agents/blob/4c8d5beb249f852465463ed236fbbff95e0b6b0d/thoughtful_agents/models/participant.py#L175-L280) | 分开生成建议、判断价值和选择开口时机 | 兴趣分数不能突破免打扰、预算或权限 |

## 何时改变选型

优先比较单个接口，使用同一数据、同一允许列表、同一模型预算和固定时钟。比较基线、当前方案、候选替换件三者。先跑越权、泄漏、旧版本复活、重复投递等否决项，再看[评估计划](../specs/evaluation.md)。候选件必须能从来源重建并可彻底移除。通过后先影子读取，再切换唯一写入者。没有运行过的开源项目仅作源码与方法对照，不能据此宣称性能优于其他项目。
