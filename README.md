# LatentLink CROWDS

English · [简体中文](README.zh-CN.md)

**Source available for [noncommercial use](LICENSE).**

*Discover the connections that already exist.*

LatentLink CROWDS is a research project for an autonomous AI agent that discovers hidden connections between people, knowledge, needs and resources. The first design focuses on one person and a question that can outlive a chat.

> “I put that project on hold six months ago. Has anything changed that would make it worth trying again?”

The agent, **X**, would remember which technical constraint blocked the project, notice when new evidence challenges that constraint, and show the user exactly what changed. A similar headline alone would not justify an interruption.

**Project status** · The [single-owner trial](backend/README.md) supports real Codex replies, explicit topic references and revisable memories. The [local Web prototype](web/README.md) remains independent. The dedicated Feishu bot shares the main conversation. [Optional local recall and discovery](docs/personal-discovery.md) run privately. Opt-in Codex reviews support scoped Web research and owner-only Feishu notifications. Use synthetic data.

## One question across several days

Imagine waiting for an independent test of device A on system version 3.2.

| Event | What X should do |
| --- | --- |
| Monday · You mention the decision. | Record the missing evidence if permitted. Ask before starting a recurring search. |
| Tuesday · A review covers A Pro. | Note the model mismatch and stay quiet. |
| Thursday · A test matches the exact model and version. | Show the source and the test's limits. Notify you once if authorized. |
| Friday · You cancel the watch. | Ignore late results and keep the original decision available until you delete it. |

The [worked example](docs/loop.md) also covers unsolicited discoveries. X can suggest a link between two permitted sources without enrolling you in a new subscription.

## Try the offline checks

Use Python 3.12 and the standard library. These checks use synthetic data and require no account, API key or network connection.

```bash
git clone https://github.com/AmicBeam/latentlink-crowds.git
cd latentlink-crowds
python3 checks/replay.py
python3 checks/context.py
python3 checks/sequence.py
```

- **Delivery** checks [16 examples](examples/autonomy.json), enumerates 8,192 combinations of notification conditions and verifies local documentation links.
- **Context** checks references across channels, ambiguous follow-ups and changes in access.
- **Sequence** checks what happens when evidence conflicts, a source fails to answer the question or a user stops tracking.

The [optional component checks](checks/integration/README.md) exercise the Codex SDK handshake, LangGraph checkpoint recovery and SQLite retrieval with synthetic vectors. They do not measure model quality or send real messages.

## How X would work

| Component | Responsibility |
| --- | --- |
| [Runtime](specs/runtime.md) | Continue a topic across devices and rebuild context when a model thread is lost or access changes. |
| [Memory](specs/memory.md) | Keep claims tied to their sources. Distinguish when a fact was true from when X learned it. |
| [Observer](docs/architecture.md) | Detect changes in approved sources, including outages and withdrawals. |
| [Agenda](specs/agenda.md) | Decide what to check next, how much effort to spend and when to stop. |

X treats permission to read, use a remote model, search externally and send a notification as separate choices. A recommendation does not grant permission to act. See [autonomy scenarios](docs/autonomy.md), [delivery rules](specs/autonomy.md) and [cross-component contracts](specs/contracts.md).

## Research and contributions

The [implementation notes](docs/reuse.md) explain which open-source components have been tested and which are design references. The [evaluation plan](specs/evaluation.md) defines comparisons for recall, continuity, missed opportunities and unnecessary interruptions.

A useful first contribution is a small, reproducible case where X should change its mind or stay silent. Include the inputs, expected action and forbidden action. Use synthetic examples only. Keep personal messages, credentials, logs and databases out of the repository.

Before submitting a pull request, read the [contribution guide](CONTRIBUTING.md) and [Individual CLA](CLA.md). Contributors keep ownership and allow the project owner to use and relicense their contributions commercially. Sign once per version in a new PR comment. [Receipts](https://github.com/AmicBeam/latentlink-crowds/issues/1) are public. Discussions and bug reports do not require a signature.

## License

[PolyForm Noncommercial License 1.0.0](LICENSE) applies to the original code, documentation and examples in this repository. You may use and adapt them for noncommercial purposes under its terms. If you share a copy, include the license or its URL and the required notice below.

The license also permits use by certain organizations listed in its *Noncommercial Organizations* section. For commercial use outside the permissions in the license, obtain separate permission from the rights holder. Third-party components retain their own licenses.

Required Notice: Copyright 2026 AmicBeam (https://github.com/AmicBeam/latentlink-crowds)
