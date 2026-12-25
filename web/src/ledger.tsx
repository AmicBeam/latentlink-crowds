import { useRef, useState } from "react";
import type { Entry } from "./model";
import "./ledger.css";
type Request = <T>(name: string, data?: unknown) => Promise<T>;
export type Claim = {
  id: string;
  version: string;
  source: string;
  subject: string;
  property: string;
  scope: string;
  value: string;
  since: number | null;
  until_time: number | null;
  known: number;
  operation: string;
  disputed: boolean;
  review: boolean;
  related: string;
};
type Ledger = { items: Claim[]; history: Claim[] };
const date = (n: number | null) =>
  n == null ? "未限定" : new Date(n).toLocaleString("zh-CN");
const stamp = (s: string) => (s ? new Date(s).getTime() : null);
const local = (n: number | null) =>
  n == null
    ? ""
    : new Date(n - new Date(n).getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 19);
const label = (c: Claim) => [c.subject, c.property, c.value].join(" · ");
const blank = {
  op: "add",
  version: "",
  subject: "",
  property: "",
  scope: "",
  value: "",
  source: "",
  since: "",
  until_time: "",
  related: "",
};
const ops: Record<string, string> = {
  add: "新增",
  change: "实际变化",
  close: "旧值结束",
  correct: "订正",
};
export type Habit = {
  boost?: number;
  topic: string;
  days: number;
  sources: string[];
};
export function LedgerPanel({
  api,
  entries,
  reload,
  habits,
}: {
  api: Request;
  entries: Entry[];
  reload: () => Promise<void>;
  habits: Habit[];
}) {
  const [view, setView] = useState<Ledger>();
  const [form, edit] = useState(blank);
  const [at, asOf] = useState("");
  const [known, learned] = useState("");
  const [error, report] = useState("");
  const [busy, wait] = useState(false);
  const [root, focus] = useState("");
  const records = new Map(entries.map((e) => [e.id, e]));
  const items = view?.items ?? [];
  const connected = new Set([root]);
  if (root)
    for (let depth = 0; depth < 2; depth++) {
      const prior = new Set(connected);
      for (const c of items)
        if (prior.has(c.id) || prior.has(c.related)) {
          connected.add(c.id);
          if (c.related && items.some((x) => x.id === c.related))
            connected.add(c.related);
        }
    }
  async function run(body?: object) {
    wait(true);
    report("");
    try {
      if (body) {
        await api("claims", body);
        edit(blank);
        await reload();
      }
      const q = new URLSearchParams();
      if (at) q.set("at", String(stamp(at)));
      if (known) q.set("known", String(stamp(known)));
      setView(await api<Ledger>("claims?" + q));
      focus("");
    } catch (e) {
      report((e as Error).message);
    } finally {
      wait(false);
    }
  }
  function modify(c: Claim, op: string) {
    edit({
      op,
      version: c.version,
      subject: c.subject,
      property: c.property,
      value: c.value,
      scope: c.scope,
      source: c.source,
      related: items.some((item) => item.id === c.related) ? c.related : "",
      since: op === "change" ? "" : local(c.since),
      until_time: local(c.until_time),
    });
  }
  return (
    <details
      className="ledger"
      onToggle={(e) => {
        if (e.currentTarget.open) void run();
      }}
    >
      <summary>X 眼中的我</summary>
      <p>
        每条事实由你确认。默认留在本地，勾选后才随本轮发送。旧版手动记忆单独保留。
      </p>
      <a
        href="/api/memory/export"
        download
        onClick={(e) => {
          if (
            !confirm(
              "导出手动记忆、事实的所有版本、来源原话、附件信息和已启用的会话习惯？文件含私人内容，请妥善保存。",
            )
          )
            e.preventDefault();
        }}
      >
        导出个人记忆 JSON
      </a>
      {habits
        .filter((h) => h.days > 0)
        .map((h) => (
          <details key={h.topic}>
            <summary>近 30 天有 {h.days} 天引用了同一话题</summary>
            {h.sources.map((id) => (
              <p key={id}>{records.get(id)?.text}</p>
            ))}
            <small>仅影响话题排序。在发现权限里可关闭。</small>
          </details>
        ))}
      <fieldset disabled={busy}>
        <label>
          事情发生时
          <input
            type="datetime-local"
            step="1"
            value={at}
            onChange={(e) => asOf(e.target.value)}
          />
        </label>
        <label>
          X 得知时
          <input
            type="datetime-local"
            step="1"
            value={known}
            onChange={(e) => learned(e.target.value)}
          />
        </label>
        <button onClick={() => void run()}>查看该时点</button>
        {root && <button onClick={() => focus("")}>显示全部</button>}
        {view && !items.length && <p>该时点暂无已确认的事实。</p>}
        {items
          .filter((c) => !root || connected.has(c.id))
          .map((c) => (
            <article key={c.id}>
              <strong>{label(c)}</strong>
              {c.review && (
                <p role="alert">
                  关联依据变了。请点「订正」确认当前值，或解除失效的关联。
                </p>
              )}
              {c.disputed && (
                <p role="alert">相同条件下存在不同说法，请核对来源。</p>
              )}
              <p>
                {c.scope || "未指定条件"} · {date(c.since)} 至{" "}
                {date(c.until_time)}
              </p>
              <details>
                <summary>来源与历史版本</summary>
                {view?.history
                  .filter((v) => v.id === c.id)
                  .map((v) => (
                    <p key={v.version}>
                      {ops[v.operation]} · {date(v.known)}
                      <br />
                      {label(v)} · {v.scope}
                      <br />
                      {date(v.since)} 至 {date(v.until_time)}
                      <br />
                      原话　{records.get(v.source)?.text}
                    </p>
                  ))}
              </details>
              <button onClick={() => focus(c.id)}>查看两层关联</button>
              {view?.history.find((v) => v.id === c.id)?.version ===
                c.version && (
                <>
                  <button onClick={() => modify(c, "correct")}>订正</button>
                  <button onClick={() => modify(c, "change")}>实际变化</button>
                  <button
                    onClick={() =>
                      confirm("删除这项事实及全部修订？原始问答保留。") &&
                      void run({ op: "delete", version: c.version })
                    }
                  >
                    删除
                  </button>
                </>
              )}
            </article>
          ))}
        <details>
          <summary>全部修订 · {view?.history.length || 0}</summary>
          {view?.history.map((v) => (
            <p key={v.version}>
              {date(v.known)} · {ops[v.operation]} · {label(v)}
              {view?.history.find((x) => x.id === v.id)?.version ===
                v.version && (
                <>
                  <button onClick={() => modify(v, "correct")}>订正</button>
                  <button
                    onClick={() =>
                      confirm("删除这项事实的全部版本？") &&
                      void run({ op: "delete", version: v.version })
                    }
                  >
                    删除
                  </button>
                </>
              )}
            </p>
          ))}
        </details>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run({
              ...form,
              since: stamp(form.since),
              until_time: stamp(form.until_time),
            });
          }}
        >
          <h4>{ops[form.op]}事实</h4>
          <label>
            依据
            <select
              required
              value={form.source}
              onChange={(e) => edit({ ...form, source: e.target.value })}
            >
              <option value="">选择我的原话</option>
              {entries
                .filter((e) => e.role === "user")
                .reverse()
                .map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.label} {e.text.slice(0, 60)}
                  </option>
                ))}
            </select>
          </label>
          {Object.entries({
            subject: "主体",
            property: "属性",
            value: "内容",
            scope: "适用条件（选填）",
            since: "生效时间",
            until_time: "结束时间（不含）",
          }).map(([k, name]) => (
            <label key={k}>
              {name}
              <input
                type={
                  ["since", "until_time"].includes(k)
                    ? "datetime-local"
                    : "text"
                }
                step="1"
                required={
                  ["subject", "property", "value"].includes(k) ||
                  (form.op === "change" && k === "since")
                }
                readOnly={
                  form.op === "change" &&
                  ["subject", "property", "scope"].includes(k)
                }
                value={form[k as keyof typeof form]}
                onChange={(e) => edit({ ...form, [k]: e.target.value })}
              />
            </label>
          ))}
          <label>
            关联其他事实
            <select
              value={form.related}
              onChange={(e) => edit({ ...form, related: e.target.value })}
            >
              <option value="">无</option>
              {items
                .filter((c) => c.version !== form.version)
                .map((c) => (
                  <option key={c.id} value={c.id}>
                    {label(c)}
                  </option>
                ))}
            </select>
          </label>
          <button type="submit">确认{ops[form.op]}</button>
          {form.op !== "add" && (
            <button type="button" onClick={() => edit(blank)}>
              取消
            </button>
          )}
        </form>
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
export function PrivateTurn({ api }: { api: Request }) {
  const [history, set] = useState<[string, string][]>([]);
  const [q, type] = useState("");
  const [error, report] = useState("");
  const [busy, wait] = useState(false);
  const generation = useRef(0);
  function reset() {
    generation.current++;
    set([]);
    type("");
    report("");
    wait(false);
  }
  async function send() {
    const id = ++generation.current;
    wait(true);
    report("");
    try {
      const body = {
        question: q,
        consent: true,
        history: history
          .slice(-4)
          .map(([query, text]) => [query, text.slice(0, 8000)]),
      };
      while (
        body.history.length &&
        new TextEncoder().encode(JSON.stringify(body)).length > 32000
      )
        body.history.shift();
      const { answer } = await api<{ answer: string }>("private-turn", body);
      if (generation.current === id) {
        set([...history, [q, answer]]);
        type("");
      }
    } catch (e) {
      if (generation.current === id) report((e as Error).message);
    } finally {
      if (generation.current === id) wait(false);
    }
  }
  return (
    <details
      className="ledger"
      onToggle={(e) => {
        if (!e.currentTarget.open) reset();
      }}
    >
      <summary>临时问答</summary>
      <p>
        仅发送文本和最近至多四轮临时问答给 Codex。X
        不保存正文、不读取主会话、不开工具。折叠即清空，无法撤回已发送的内容。
      </p>
      {history.map(([question, answer], i) => (
        <article key={i}>
          <strong>{question}</strong>
          <p>{answer}</p>
        </article>
      ))}
      <textarea
        aria-label="临时问题"
        maxLength={2000}
        autoComplete="off"
        value={q}
        onChange={(e) => type(e.target.value)}
        disabled={busy}
      />
      <button disabled={busy || !q.trim()} onClick={() => void send()}>
        {busy ? "回答中…" : "仅发送至 Codex"}
      </button>
      <button onClick={reset}>清空临时问答</button>
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
