"""Trusted base-branch CLA check. Only the GitHub API supplies contributor IDs."""
import hashlib
import json
import os
from pathlib import Path
import urllib.request

REPO = "AmicBeam/latentlink-crowds"
ROOT = Path(__file__).resolve().parents[1]
OWNER = 43090179
BOT = 41898282
LEDGER = 1
VERSION = "1.0"
SIGN = f"I have read and agree to the LatentLink CROWDS Individual CLA v{VERSION}."
FILES = {
    "CLA.md": "ffbf18d8192c4e6f92b38eaafb43f7ecc84b4383d60483e1530e9d927a6b14e7",
    "CLA.zh-CN.md": "33a716946a46117346ef95fc98147a48472d1527acfce0f2e0e7b16b4d962766",
}
MARK = "<!-- latentlink-cla-receipt -->"
HELP = "<!-- latentlink-cla-guide -->"
QUERY = """
query($number:Int!, $after:String) {
  repository(owner:"AmicBeam", name:"latentlink-crowds") {
    pullRequest(number:$number) {
      headRefOid
      commits(first:50, after:$after) {
        totalCount
        pageInfo { hasNextPage endCursor }
        nodes { commit { authors(first:50) { totalCount nodes { user { databaseId login } } } } }
      }
    }
  }
}
"""


def api(path, data=None):
    url = "https://api.github.com/" + ("graphql" if path == "graphql" else f"repos/{REPO}/{path}")
    req = urllib.request.Request(
        url, None if data is None else json.dumps(data).encode(),
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                 "Content-Type": "application/json", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def comments(number):
    page = 1
    while True:
        batch = api(f"issues/{number}/comments?per_page=100&page={page}")
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def verify_documents():
    for filename, digest in FILES.items():
        data = (ROOT / filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest or SIGN.encode() not in data:
            raise ValueError("CLA edition mismatch. Review both documents and bump version.")


def contributors(pr):
    users = {}
    unresolved = False

    def add(uid, login):
        nonlocal unresolved
        if not uid or not login:
            unresolved = True
        elif uid != OWNER:
            users[uid] = login

    add(pr["user"]["id"], pr["user"]["login"])
    cursor = None
    count = 0
    while True:
        reply = api("graphql", {"query": QUERY, "variables": {"number": pr["number"], "after": cursor}})
        if reply.get("errors"):
            raise ValueError("Unable to verify all authors")
        detail = reply["data"]["repository"]["pullRequest"]
        entries = detail["commits"]
        if detail["headRefOid"] != pr["head"]["sha"] or entries["totalCount"] != pr["commits"]:
            raise ValueError("Pull request changed during check")
        for row in entries["nodes"]:
            count += 1
            authors = row["commit"]["authors"]
            if not authors["nodes"] or len(authors["nodes"]) != authors["totalCount"]:
                unresolved = True
            for author in authors["nodes"]:
                user = author.get("user") or {}
                add(user.get("databaseId"), user.get("login"))
        if not entries["pageInfo"]["hasNextPage"]:
            break
        cursor = entries["pageInfo"]["endCursor"]
    if not count or count != pr["commits"]:
        raise ValueError("Incomplete commit list")
    return users, unresolved


def signed_ids():
    ids = set()
    for comment in comments(LEDGER):
        if comment["user"]["id"] != BOT or not comment["body"].startswith(MARK + "\n"):
            continue
        record = json.loads(comment["body"].splitlines()[1])
        if record["version"] == VERSION and record["documents"] == FILES and record["statement"] == SIGN:
            ids.add(record["id"])
    return ids


def record_signature(event, number, missing):
    c = event.get("comment", {})
    author = c.get("user", {})
    uid = author.get("id")
    if (uid not in missing or author.get("type") != "User" or c.get("body", "").strip() != SIGN
            or event.get("action") != "created" or event["sender"]["id"] != uid
            or event["issue"]["number"] != number or not event["issue"].get("pull_request")):
        return
    record = dict(version=VERSION, documents=FILES, statement=SIGN, id=uid, login=author["login"],
                  pr=number, comment=c["html_url"], signed_at=c["created_at"])
    api(f"issues/{LEDGER}/comments", {"body": MARK + "\n" + json.dumps(record, sort_keys=True)})


def run(event, number):
    pr = api(f"pulls/{number}")
    if pr["state"] != "open" or pr["base"]["ref"] != "main":
        return
    sha = pr["head"]["sha"]

    def status(state, description):
        api(f"statuses/{sha}", dict(context="LatentLink / CLA", state=state, description=description,
                                   target_url=f"https://github.com/{REPO}/blob/main/CONTRIBUTING.md"))
        print(state, description)

    status("pending", "Checking the contributor agreement")
    try:
        verify_documents()
        users, unresolved = contributors(pr)
        signed = signed_ids() if users else set()
        if event.get("comment") and event["comment"]["body"].strip() == SIGN:
            record_signature(event, number, users.keys() - signed)
            signed = signed_ids()
        missing = users.keys() - signed
        if missing or unresolved:
            if not any(c["user"]["id"] == BOT and c["body"].startswith(HELP + VERSION)
                       for c in comments(number)):
                docs = f"https://github.com/{REPO}/blob/main"
                body = (
                    f"{HELP}{VERSION}\n**Individual CLA v{VERSION} · 个人贡献者协议**\n\n"
                    f"Each unsigned author should read [English]({docs}/CLA.md) or "
                    f"[简体中文]({docs}/CLA.zh-CN.md). You keep ownership and allow commercial use "
                    "and relicensing by the project owner. Your signature receipt is public.\n\n"
                    "请各位尚未签署的作者阅读协议。你保留著作权，并允许项目方商用和再许可。"
                    "签署记录公开。确认同意后请另发一条评论，完整复制下方英文。\n\n"
                    f"To accept, post this exact sentence in a new comment:\n\n```text\n{SIGN}\n```\n\n"
                    f"See [troubleshooting]({docs}/CONTRIBUTING.md) for unlinked authors. "
                    "Use `/cla recheck` to refresh. 重新检查不会代你签署。"
                )
                api(f"issues/{number}/comments", {"body": body})
            label = f"{len(missing)} unsigned. " + ("Unlinked or incomplete author list. " if unresolved else "")
            status("failure", label + "See contribution guide.")
            return
        if api(f"pulls/{number}")["head"]["sha"] != sha:
            raise ValueError("Stale PR head")
        status("success", "All identified contributors covered by CLA or project owner exemption")
    except Exception:
        status("error", "CLA check incomplete. Please recheck.")
        raise


def run_request(request):
    # Trust only GitHub metadata, never PR files, artifacts or caches.
    if request["event"] != "pull_request":
        return
    sha = request["head_sha"]
    repo_id = request["head_repository"]["id"]
    page = 1
    while True:
        pulls = api(f"commits/{sha}/pulls?per_page=100&page={page}")
        for pr in pulls:
            head = pr["head"]
            if (pr["state"] == "open" and pr["base"]["ref"] == "main" and head["sha"] == sha
                    and (head["repo"] or {}).get("id") == repo_id):
                run({}, pr["number"])
        if len(pulls) < 100:
            return
        page += 1


if __name__ == "__main__":
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if payload["repository"]["full_name"] != REPO:
        raise ValueError("Wrong repository")
    if "workflow_run" in payload:
        run_request(payload["workflow_run"])
    elif "comment" in payload:
        run(payload, int(payload["issue"]["number"]))
    else:
        run(payload, int(payload["inputs"]["pr"]))
