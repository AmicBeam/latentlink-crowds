# Contributing to LatentLink CROWDS

English · [简体中文](CONTRIBUTING.zh-CN.md)

Ideas and bug reports are welcome without a signature. For code, tests, docs or samples, use a pull request against `main`. Include the expected outcome and the checks you ran. Use synthetic examples. Never post real messages, personal documents, access tokens or private databases.

## Sign once per agreement version

1. Read the [individual CLA](CLA.md) before contributing. You retain ownership and authorize the project owner to use contributions commercially, sublicense them, and transfer the agreement under its terms. Other users receive the [public noncommercial license](LICENSE).
2. Open your PR or participate as a commit author. If you agree, use your own GitHub account to post **a new comment on the PR** containing only the following sentence.

```text
I have read and agree to the LatentLink CROWDS Individual CLA v1.0.
```

3. Wait for **LatentLink / CLA** on the current commit. Signing in a PR description, an edit, a review, a commit or the receipt log does not work. Use a new comment containing `/cla recheck` to refresh the check without signing.

The workflow checks the PR opener and the authors and co-authors GitHub can identify on its commits. Each person signs for themselves. The project owner's GitHub account is exempt. Receipts are [public](https://github.com/AmicBeam/latentlink-crowds/issues/1) and include account ID, login, signing time, comment link, PR, version and document fingerprints. A new version requires a new signature. Deleting a comment does not revoke an existing license.

## Before merging

- If GitHub cannot link a commit to you, use a verified address or your GitHub noreply address for Git. Correct authorship on your branch and refresh the PR. Never publish your private email as a signature.
- If you signed on another PR while this one was open, run `/cla recheck` here. If the check fails unexpectedly, a maintainer can run **Contributor agreement** manually from Actions with this PR number.
- List third-party material and licenses. If an employer or client controls the rights and you lack authority, stop and arrange separate written permission with the maintainer before submitting. This workflow does not sign corporate agreements or waive checks for bots.
- Maintainers should verify actual authorship, permissions and third-party licenses. Git attribution and a passing check cannot prove these. Do not merge when rights remain unclear.
- To revise the agreement, publish both texts under a new version, update the acceptance sentence, file fingerprints, checker, tests and guides together, then recheck open PRs. Keep prior versions available in Git history.

## Local checks

Use Python 3.12 in the repository root.

```bash
python3 checks/replay.py
python3 checks/context.py
python3 checks/sequence.py
python3 checks/cla_test.py
```

The CLA tests simulate GitHub events locally. They never submit a signature or contact GitHub.
