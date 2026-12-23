# 参与 LatentLink CROWDS

[English](CONTRIBUTING.md) · 简体中文

提出想法、报告问题无需签署。提交代码、测试、文档或示例时，请向 `main` 发起 PR，描述预期结果和已运行的检查。请使用合成样例，不要公开真实消息、个人文件、访问令牌或私人数据库。

## 每个协议版本签署一次

1. 贡献前请先阅读[个人贡献者许可协议](CLA.zh-CN.md)。你保留所有权，允许项目所有者商用、再许可，并依照协议转让相关权利。其他用户仍遵循[公开的非商业许可证](LICENSE)。
2. 发起 PR 或作为提交作者参与。确认同意后，请用本人的 GitHub 账号在 **PR 下新发一条评论**，只包含以下英文原文。

```text
I have read and agree to the LatentLink CROWDS Individual CLA v1.0.
```

3. 查看当前提交的 **LatentLink / CLA** 状态。写在 PR 描述、编辑过的旧留言、代码审查、提交说明或回执帖中均不生效。新发一条 `/cla recheck` 评论可以刷新检查，不会代你签署。

自动检查覆盖 PR 发起人以及 GitHub 识别的提交作者和共同作者。每人只能为自己签署，项目所有者账号豁免。[公开回执](https://github.com/AmicBeam/latentlink-crowds/issues/1)记录账号 ID、用户名、签署时间、评论链接、PR、协议版本和文件指纹。协议升级后需重新签署。删除评论不会撤销已有授权。

## 合并前注意事项

- 如果 GitHub 无法关联提交作者，请在 Git 中使用已验证邮箱或 GitHub 隐私邮箱，修正分支上的作者信息后刷新 PR。不要在签署评论中公开私人邮箱。
- 如果你在另一个 PR 签署后，本 PR 仍显示未签，请在这里评论 `/cla recheck`。发生异常时，维护者可以在 Actions 中手动运行 **Contributor agreement**，输入 PR 编号。
- 请列明第三方材料及许可。若权利属于雇主或客户，而你没有相应授权，请先联系维护者另行安排书面许可。自动流程不处理组织签约，也不自动豁免机器人。
- 维护者仍需核实真实作者、授权资格和第三方许可。Git 署名和检查通过都无法证明上述事实。权利不明时请勿合并。
- 更新协议时请同步更新双语文本、版本、签署语句、文件指纹、检查脚本、测试及指南，保留历史版本，并重新检查所有开放 PR。

## 本地验证

在仓库根目录用 Python 3.12 运行以下命令。

```bash
python3 checks/replay.py
python3 checks/context.py
python3 checks/sequence.py
python3 checks/cla_test.py
```

CLA 测试在本地模拟 GitHub 事件，不会提交签名或访问 GitHub。
