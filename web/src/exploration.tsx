import { useState } from "react";

export type Watch = {
  source: string;
  topic: string;
  domain: string;
  channel: string;
  stage: string;
  due: number;
  last: number | null;
  status: string;
  deadline: number;
  running: number;
};
export type Report = {
  id: number;
  source: string;
  action: string;
  deadline: number;
  research?: { due: number; approved: number; status: string } | null;
  summary: string;
  basis: string;
  next_step: string;
  created: number;
  delivery: string;
  url: string | null;
  references: { id: string; text: string; created: number }[];
};
export type Command = (
  op: string,
  target: string,
  options?:
    { topic: string; domain: string; channel: string } | { question: string },
) => void;
const when = (t: number) =>
  new Date(t * 1000).toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const delivery: Record<string, string> = {
  inbox: "仅本人可见",
  instant: "待提醒",
  digest: "待汇总",
  sent: "飞书已送达",
  unknown: "送达未确认，不重发",
  cancelled: "投递已取消",
};
const title: Record<string, string> = {
  publish: "新发现",
  agenda: "建议关注",
  memory: "建议记住",
};
export function Findings({
  reports,
  command,
  edit,
}: {
  reports: Report[];
  command: Command;
  edit: (id: string, text: string) => void;
}) {
  return (
    <>
      {reports.map((r) => (
        <article className="researchResult" key={r.id}>
          <small>
            Codex · {title[r.action]} · {when(r.created)}
          </small>
          <p>
            <strong>{r.summary}</strong>
          </p>
          <p className="basis">{r.basis}</p>
          {r.next_step && <p>{r.next_step}</p>}
          <details>
            <summary>核对依据 · {r.references.length} 条记录</summary>
            {r.references.map((item) => (
              <div key={item.id}>
                <small>{when(item.created)}</small>
                <p>{item.text}</p>
              </div>
            ))}
            {r.url && (
              <a href={r.url} target="_blank" rel="noreferrer">
                查看公开来源 ↗
              </a>
            )}
          </details>
          <small>{delivery[r.delivery]}</small>
          <div>
            {r.action === "memory" && (
              <button onClick={() => edit(r.source, r.summary)}>
                审核记忆
              </button>
            )}
            {r.action === "agenda" ? (
              r.research ? (
                <>
                  <p>
                    已授权 · {r.research.status} · 截至 {when(r.deadline)}
                  </p>
                  <button
                    onClick={() =>
                      confirm("停止研究并移除该问题的衍生发现？") &&
                      command("stop", String(r.id))
                    }
                  >
                    停止研究
                  </button>
                </>
              ) : (
                <>
                  <p>
                    待你授权。仅用上述引用记录交给 Codex
                    定期研究，消耗后台额度，最晚到 {when(r.deadline)}
                    。不联网、不推送。
                  </p>
                  <button
                    onClick={() =>
                      confirm("确认授权研究这个问题？\n" + r.summary) &&
                      command("approve", String(r.id), { question: r.summary })
                    }
                  >
                    授权研究这一题
                  </button>
                  <button onClick={() => command("decline", String(r.id))}>
                    不研究
                  </button>
                </>
              )
            ) : (
              Object.entries({
                useful: "有用",
                dismiss: "已知",
                wrong: "条件不符",
                less: "减少此类",
              }).map(([op, name]) => (
                <button key={op} onClick={() => command(op, String(r.id))}>
                  {name}
                </button>
              ))
            )}
          </div>
        </article>
      ))}
    </>
  );
}
export function Research({
  watch,
  id,
  active,
  command,
  paused,
}: {
  watch?: Watch;
  id: string;
  active: boolean;
  command: Command;
  paused: boolean;
}) {
  const [topic, setTopic] = useState(watch?.topic || "");
  const [domain, setDomain] = useState(watch?.domain || "");
  const [channel, setChannel] = useState(watch?.channel || "inbox");
  function allow() {
    if (
      confirm(
        "允许后台 Codex 读取这条记录，与其他获准记录一起分析，最长 30 天。" +
          (watch ? "替换设置会移除旧发现。" : "") +
          (topic
            ? "允许独立搜索任务改写公开主题并访问限定域名。一次任务可能包含多次网页操作。"
            : "") +
          (channel !== "inbox"
            ? "允许 X 向已绑定的本人飞书私聊发送此目标的更新。"
            : ""),
      )
    ) {
      command("allow", id, { topic, domain, channel });
    }
  }
  return (
    <details className="researchControls">
      <summary>
        {watch ? "自主探索 · " + watch.status : "交给 Codex 探索"}
      </summary>
      {watch && (
        <>
          <p>
            {watch.last ? "上次 " + when(watch.last) + " · " : ""}
            {watch.running
              ? "运行中"
              : watch.due >= watch.deadline
                ? "到期前无计划"
                : "下次最早 " + when(watch.due)}
            <br />
            授权截至 {when(watch.deadline)}
          </p>
          <button
            disabled={paused || !!watch.running}
            onClick={() => command("now", id)}
          >
            现在复查
          </button>
          <button
            onClick={() =>
              confirm("撤销该记录的后台授权并移除相关发现？") &&
              command("remove", id)
            }
          >
            撤销探索
          </button>
        </>
      )}
      {active ? (
        <>
          <label>
            可公开搜索的主题
            <input
              aria-label="公开主题"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              maxLength={180}
              placeholder="留空只做私人分析"
            />
          </label>
          <label>
            允许的域名
            <input
              aria-label="来源域名"
              placeholder="例如 docs.python.org"
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              maxLength={180}
            />
          </label>
          <small>
            主题中请勿填写隐私。Codex
            可改写关键词，限定该站及子域。额度按检索任务计算。
          </small>
          <label>
            重要变化
            <select
              value={channel}
              onChange={(e) => setChannel(e.target.value)}
            >
              <option value="inbox">仅收进线索</option>
              <option value="instant">飞书即时提醒</option>
              <option value="digest">飞书每日简报</option>
            </select>
          </label>
          <small>
            北京时间 22:00 至 08:00 静默。仅发送本人私聊，跨记录发现只提示查看。
          </small>
        </>
      ) : (
        <p>可参与关联与定期回顾。先关注此记录，再单独设置公开外查和提醒。</p>
      )}
      <button
        disabled={paused || !!topic.trim() !== !!domain.trim()}
        onClick={allow}
      >
        {watch ? "更新探索授权" : "允许探索这条记录"}
      </button>
    </details>
  );
}
