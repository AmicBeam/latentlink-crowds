import { useEffect, useState, useRef } from "react";
import { Compass, RefreshCw } from "lucide-react";
import {
  Findings,
  Research,
  type Report,
  type Watch,
  type Command,
} from "./exploration";
import type { Entry } from "./model";
import "./discovery.css";

import type { Habit } from "./ledger";
const services = ["codex", "light", "embedding"] as const;
type Service = (typeof services)[number];
type Grant = {
  local: boolean;
  discover: boolean;
  codex: boolean;
  future: boolean;
  recall: boolean;
  options: boolean;
  habits: boolean;
  patterns: boolean;
  light: boolean;
  embedding: boolean;
  paused: boolean;
  rev: number;
  level: string;
  levels?: Partial<Record<Service, string>>;
};
type Note = {
  id: string;
  text: string;
  kind: string;
  tags: { kind: string; quote: string }[];
  created: number;
  state: string;
  until_ts: number | null;
  last_check: number | null;
  failed: number;
  vec_version: string | null;
};
export type Resume = {
  topic: string;
  sources: string[];
  interruption?: { 状态: string; 工具事件: string[] };
};
type Snapshot = {
  resumable: Resume[];
  habits: Habit[];
  patterns: {
    topic: string;
    pattern: string;
    label: string;
    days: number;
    format: boolean;
    decision: string;
    sources: string[];
  }[];
  activity: {
    stage: string;
    created: number;
    status: string;
    tokens: number | null;
    source: string;
    question: string | null;
  }[];
  grant: Grant;
  daily_limits: Record<string, number>;
  web_limit: number;
  services: Record<string, string>;
  mismatch: string[];
  notes: Note[];
  watches: Watch[];
  reports: Report[];
  web_actions: number;
  links: {
    id: number;
    goal: string;
    origin: string;
    question: string;
    material: string;
    reason: string;
    asked: number;
    seen: number;
  }[];
  pending: number;
  usage: { service: string; calls: number; tokens: number; unknown: number }[];
};
const date = (ts: number) => new Date(ts * 1000).toLocaleDateString("zh-CN");
const serviceNames: Record<Service, string> = {
  codex: "Codex",
  light: "轻量模型",
  embedding: "向量索引",
};
const phases: Record<string, string> = {
  draft: "待核实",
  active: "关注中",
  paused: "暂停",
  done: "已解决",
  expired: "已到期",
  stopped: "已停止",
};
type Request = <T>(name: string, data?: unknown) => Promise<T>;

export function Discovery({
  setHabits,
  api,
  entries,
  edit,
  disabled,
}: {
  api: Request;
  setHabits: (h: Habit[], r: Resume[]) => void;
  entries: Entry[];
  edit: (entry: Entry, text: string) => void;
  disabled: boolean;
}) {
  const [open, toggle] = useState(false);
  const [page, show] = useState("线索");
  const [snapshot, display] = useState<Snapshot>();
  const [error, report] = useState("");
  const [busy, wait] = useState(false);
  const [q, query] = useState("");
  const [filter, search] = useState("");
  const serial = useRef(0);
  const g = snapshot?.grant;
  async function load(path = "mind", data?: unknown, background = false) {
    const id = ++serial.current;
    if (!background) wait(true);
    try {
      const res = await api<Snapshot>(path, data);
      if (id === serial.current) {
        display(res);
        setHabits(res.habits || [], res.resumable || []);
        report("");
        if (!res.grant.local) show("权限");
      }
    } catch (e) {
      if (id === serial.current) {
        report(e instanceof Error ? e.message : "连接失败");
        if (background) display(undefined);
      }
    } finally {
      if (id === serial.current) wait(false);
    }
  }
  useEffect(() => {
    if (!open) return;
    void load();
    search("");
    query("");
    return () => {
      serial.current++;
    };
  }, [open]);
  useEffect(() => {
    if (!open || busy || filter || !g?.local) return;
    const timer = setInterval(() => {
      if (!document.hidden) void load("mind", undefined, true);
    }, 10000);
    return () => clearInterval(timer);
  }, [open, busy, filter, g?.local]);
  function save(patch: Partial<Grant>) {
    if (patch.local === false) {
      if (
        !confirm(
          "关闭并删除自动整理的索引、候选、关注和发现？原始问答与手动记忆保留。",
        )
      )
        return;
      patch = { local: false };
    }
    if (
      patch.recall === true &&
      !confirm(
        "允许 X 在网页和飞书按关键词恢复话题，并把命中的同话题早期文字记录发送给 Codex？",
      )
    )
      return;
    if (patch.light === true || patch.embedding === true) {
      const service = patch.light ? "light" : "embedding";
      if (
        !confirm(
          "允许将今后网页和飞书中成功保存的新提问正文发送到火山方舟 " +
            snapshot?.services[service] +
            "？仅用于此项处理，不含附件或助手回答。已发送的内容无法收回。",
        )
      )
        return;
    }
    if (
      patch.discover === false &&
      !confirm("关闭发现会清空线索并取消所有定期关注，保留本地整理记录。")
    )
      return;
    if (patch.discover === false)
      patch = { ...patch, codex: false, future: false };
    if (patch.codex === false) {
      if (
        g?.codex &&
        !confirm("关闭后台探索将清除全部 Codex 探索授权和发现，保留原始记录。")
      )
        return;
      patch.future = false;
    }
    if (
      patch.future === true &&
      !confirm(
        "允许后台 Codex 分析未来自动整理的本人提问正文，每条最多 30 天？不自动开启搜索或推送。关闭此开关只停止新增授权。",
      )
    )
      return;
    const body = patch.local === false ? { rev: g?.rev } : { ...g, ...patch };
    search("");
    query("");
    void load("mind/grant", body);
  }
  function act(op: string, target: string) {
    if (
      op === "forget" &&
      !confirm("移除此项索引、候选和关联线索？问答原文和手动记忆仍保留。")
    )
      return;
    search("");
    query("");
    void load("mind/action", { rev: g?.rev, op, target });
  }
  const explore: Command = (op, target, options) => {
    search("");
    query("");
    void load("mind/explore", { op, target, rev: g?.rev, ...options });
  };
  const count = (snapshot?.reports.length || 0) + (snapshot?.links.length || 0);
  const indexed = new Set(snapshot?.notes.map((n) => n.id));
  return (
    <details
      className="discover"
      open={open}
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>
        <Compass size={17} />
        记忆与发现
        <span>{count ? count + " 条线索" : "查看"}</span>
      </summary>
      {open && (
        <>
          {error && <p role="alert">{error}</p>}
          {snapshot && g ? (
            <fieldset disabled={busy || disabled}>
              <nav>
                {["线索", "整理", "权限"].map((tab) => (
                  <button
                    key={tab}
                    aria-pressed={tab === page}
                    disabled={!g.local && tab !== "权限"}
                    onClick={() => show(tab)}
                  >
                    {tab}
                  </button>
                ))}
                <button
                  aria-label="刷新发现"
                  onClick={() => {
                    search("");
                    query("");
                    void load();
                  }}
                >
                  <RefreshCw size={14} />
                </button>
              </nav>
              {g.local && (
                <div className="discoveryStatus">
                  {g.paused
                    ? "后台已暂停"
                    : g.discover
                      ? g.codex
                        ? "探索已启用"
                        : "本地匹配中"
                      : "仅整理"}{" "}
                  · 待处理 {snapshot.pending}
                  <button onClick={() => save({ paused: !g.paused })}>
                    {g.paused ? "恢复后台" : "暂停后台"}
                  </button>
                </div>
              )}
              {snapshot.mismatch.length > 0 && (
                <p role="alert">
                  模型变更或缺失，已暂停对应服务。请在权限中关闭并重新授权。
                </p>
              )}
              {page === "权限" && (
                <>
                  <p>
                    只处理开启后来自网页和飞书的本人提问正文。排除助手回答和附件。后台暂停期间跳过新消息。
                  </p>
                  <label>
                    <input
                      type="checkbox"
                      checked={g.local}
                      onChange={() => save({ local: !g.local })}
                    />
                    本地整理新消息
                  </label>
                  {g.local && (
                    <>
                      <label>
                        <input
                          type="checkbox"
                          checked={g.discover}
                          onChange={() => save({ discover: !g.discover })}
                        />
                        跨话题发现
                      </label>
                      <small>
                        用新消息比对已整理的问题和资料。默认只做本地匹配。
                      </small>
                      <label>
                        <input
                          type="checkbox"
                          checked={g.recall}
                          onChange={() =>
                            save(
                              g.recall
                                ? { recall: false, options: false }
                                : { recall: true },
                            )
                          }
                        />
                        恢复同话题早期记录
                      </label>
                      <small>
                        允许按关键词接续话题，把相关旧记录和中断时的工具名称、状态随本轮问题交给
                        Codex。显式引用优先。
                      </small>
                      {g.recall && (
                        <label>
                          <input
                            type="checkbox"
                            checked={!!g.options}
                            onChange={() => save({ options: !g.options })}
                          />
                          按编号接续旧方案
                        </label>
                      )}
                      {g.recall && (
                        <small>
                          问到“报价第二案”时，可将已整理的原问题和对应的历史回答选项交给
                          Codex。多组匹配时先澄清。
                        </small>
                      )}
                      <label>
                        <input
                          type="checkbox"
                          checked={!!g.habits}
                          onChange={() => save({ habits: !g.habits })}
                        />
                        常引用的话题排前面
                      </label>
                      <small>
                        仅本地统计近 30
                        天已发送的引用，至少两天才计入。可随时关闭。
                      </small>
                      <label>
                        <input
                          type="checkbox"
                          checked={!!g.patterns}
                          onChange={() => save({ patterns: !g.patterns })}
                        />
                        从会话了解时段和常用格式
                      </label>
                      <small>
                        仅本地分析近 30 天已整理的本人发言，按北京时间统计，至少
                        3 天才建议。关闭会取消已确认的使用方式。
                      </small>
                      {g.patterns &&
                        snapshot.patterns?.map((p) => {
                          const target = p.topic + ":" + p.pattern;
                          return (
                            <details key={target}>
                              <summary>
                                {p.label} · {p.days} 天 ·{" "}
                                {p.decision === "accept"
                                  ? "已采用"
                                  : p.decision === "deny"
                                    ? "已否认"
                                    : "待确认"}
                              </summary>
                              <p>
                                {p.format
                                  ? "这个话题回复“按老格式”时，将确认的格式名称随本轮发给 Codex。"
                                  : "只在该时段提高此话题的列表顺序，不自动切换话题。"}
                              </p>
                              {p.sources.map((id) => (
                                <p key={id}>
                                  {entries.find((e) => e.id === id)?.text}
                                </p>
                              ))}
                              {p.decision !== "accept" && (
                                <button onClick={() => act("accept", target)}>
                                  采用此习惯
                                </button>
                              )}
                              {p.decision !== "deny" && (
                                <button onClick={() => act("deny", target)}>
                                  判断有误
                                </button>
                              )}
                              {p.decision && (
                                <button onClick={() => act("reset", target)}>
                                  撤回选择
                                </button>
                              )}
                            </details>
                          );
                        })}
                      {g.discover && (
                        <>
                          <label>
                            <input
                              type="checkbox"
                              checked={g.codex}
                              onChange={() => save({ codex: !g.codex })}
                            />
                            Codex 后台自主探索
                          </label>
                          <small>
                            在「整理」逐条授权。即使没有新消息也可按计划复查。每轮最多读
                            12 条获准记录，消耗 Codex 额度。
                          </small>
                          {g.codex && (
                            <>
                              <label>
                                <input
                                  type="checkbox"
                                  checked={g.future}
                                  onChange={() => save({ future: !g.future })}
                                />
                                自动加入今后新提问
                              </label>
                              <small>
                                关闭只停止新增授权。已授权{" "}
                                {snapshot.watches.length} 条。今日网页操作{" "}
                                {snapshot.web_actions} 次。
                              </small>
                            </>
                          )}
                        </>
                      )}
                      {(["light", "embedding"] as const).map((service) => (
                        <div key={service}>
                          <label>
                            <input
                              type="checkbox"
                              checked={g[service]}
                              disabled={
                                !g[service] && !snapshot.services[service]
                              }
                              onChange={() => save({ [service]: !g[service] })}
                            />
                            {service === "light"
                              ? "方舟 · 提取候选"
                              : "方舟 · 向量索引"}
                          </label>
                          <small>
                            {snapshot.services[service] ?? "服务未配置"} ·
                            单独授权
                          </small>
                        </div>
                      ))}
                      <p>
                        远程处理可能产生费用。关闭单项会删除对应索引或候选并停止排队，无法撤回已发出的请求。
                      </p>
                      <section className="dailyQuotas" aria-label="每日后台额度">
                        <strong>每日后台额度</strong>
                        {services.map((service) => {
                          const name = serviceNames[service];
                          const level = g.levels?.[service] ?? g.level;
                          const usage = snapshot.usage.find(
                            (item) => item.service === service,
                          );
                          return (
                            <div key={service}>
                              <label>
                                {name}
                                <select
                                  aria-label={name + "每日额度"}
                                  value={level}
                                  onChange={(e) =>
                                    save({
                                      levels: {
                                        ...g.levels,
                                        [service]: e.target.value,
                                      },
                                    })
                                  }
                                >
                                  {Object.entries(snapshot.daily_limits).map(
                                    ([tier, limit]) => (
                                      <option key={tier} value={tier}>
                                        {tier} · {limit} 次
                                      </option>
                                    ),
                                  )}
                                </select>
                              </label>
                              <small>
                                {!g[service] && "未开启 · "}
                                今日已用 {usage?.calls ?? 0} /{" "}
                                {snapshot.daily_limits[level]} 次
                                {usage && ` · ${usage.tokens} tokens`}
                                {usage?.unknown ? "（部分未知）" : ""}
                              </small>
                            </div>
                          );
                        })}
                        <small>
                          三项独立计次，北京时间零点重置。外查跟随 Codex 档位，
                          每个目标每天最多外查 {snapshot.web_limit} 次。
                        </small>
                      </section>
                    </>
                  )}
                </>
              )}
              {page === "线索" && (
                <>
                  {!g.discover ? (
                    <p>在权限中开启跨话题发现，让新材料与旧问题相互匹配。</p>
                  ) : (
                    <>
                      <details>
                        <summary>
                          探索活动 · 最近 {snapshot.activity?.length || 0} 次
                        </summary>
                        {snapshot.activity?.map((a, i) => (
                          <p key={i}>
                            {new Date(a.created * 1000).toLocaleString("zh-CN")}{" "}
                            ·{" "}
                            {
                              (
                                {
                                  plan: "分析",
                                  review: "已授权研究",
                                  web: "外查",
                                  evaluate: "核对",
                                } as Record<string, string>
                              )[a.stage]
                            }{" "}
                            · {a.status} · {a.tokens ?? "未知"} tokens
                            <br />
                            {a.question ||
                              entries
                                .find((e) => e.id === a.source)
                                ?.text.slice(0, 100)}
                          </p>
                        ))}
                      </details>
                      <Findings
                        reports={snapshot.reports}
                        command={explore}
                        edit={(id, text) => {
                          const e = entries.find((x) => x.id === id);
                          if (e) edit(e, text);
                          else report("请刷新主会话后再审核。");
                        }}
                      />
                      {!count && (
                        <p>
                          暂无新线索。在「整理」中选一条记录持续关注，或直接在主会话提问。
                        </p>
                      )}
                      {snapshot.links.map((l) => (
                        <article key={l.id}>
                          <small>
                            {date(l.asked)} ·{" "}
                            {l.origin === "material"
                              ? "值得回顾"
                              : "关注的问题"}
                          </small>
                          <p>{l.question}</p>
                          <small>{date(l.seen)} · 相关材料</small>
                          <p>{l.material}</p>
                          <p className="basis">{l.reason}</p>
                          <div>
                            {Object.entries({
                              useful: "有用",
                              dismiss: "已知",
                              wrong: "条件不符",
                              less: "减少此类",
                            }).map(([op, label]) => (
                              <button
                                key={op}
                                onClick={() => act(op, String(l.id))}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        </article>
                      ))}
                    </>
                  )}
                </>
              )}
              {page === "整理" && (
                <>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      search(q.trim());
                      void (q.trim()
                        ? load("mind/search", { q: q.trim() })
                        : load());
                    }}
                  >
                    <input
                      aria-label="检索整理记录"
                      placeholder="查关键词、别名"
                      value={q}
                      maxLength={100}
                      onChange={(e) => query(e.target.value)}
                    />
                    <button>查找</button>
                  </form>
                  {!filter && (
                    <details>
                      <summary>选入一条旧消息</summary>
                      <small>
                        不发给方舟。启用话题恢复后，相关内容可用于 Codex 对话。
                      </small>
                      {entries
                        .filter((e) => e.role === "user" && !indexed.has(e.id))
                        .reverse()
                        .map((e) => (
                          <button
                            className="sourcePick"
                            key={e.id}
                            disabled={g.paused}
                            onClick={() => act("import", e.id)}
                          >
                            {e.text.slice(0, 60)}
                          </button>
                        ))}
                    </details>
                  )}
                  {!snapshot.notes.length && <p>没有符合条件的记录。</p>}
                  {snapshot.notes.map((n) => {
                    const source = entries.find((e) => e.id === n.id);
                    return (
                      <article key={n.id}>
                        <small>
                          {date(n.created)} · {n.kind} {phases[n.state]}{" "}
                          {n.vec_version ? " · 已向量化" : ""}
                        </small>
                        <p>{n.text}</p>
                        {g.codex &&
                          n.kind !== "引用或假设" &&
                          ["active", "draft", "material"].includes(n.state) && (
                            <Research
                              key={g.rev + "-" + n.state}
                              id={n.id}
                              active={n.state === "active"}
                              watch={snapshot.watches.find(
                                (w) => w.source === n.id,
                              )}
                              command={explore}
                              paused={g.paused}
                            />
                          )}
                        {n.tags.map((t, i) => (
                          <div key={i}>
                            <small>{t.kind}候选</small>
                            <p>{t.quote}</p>
                            {source && (
                              <button onClick={() => edit(source, t.quote)}>
                                审核记忆
                              </button>
                            )}
                          </div>
                        ))}
                        {n.last_check && (
                          <small>上次匹配 {date(n.last_check)} </small>
                        )}
                        {n.until_ts && n.state === "active" && (
                          <small>至 {date(n.until_ts)}</small>
                        )}
                        {n.failed > 0 && (
                          <button onClick={() => act("retry", n.id)}>
                            处理失败 · 重试
                          </button>
                        )}
                        <div>
                          {g.discover &&
                            (n.state === "draft" || n.state === "material") && (
                              <button
                                disabled={g.paused}
                                onClick={() => act("track", n.id)}
                              >
                                关注 30 天
                              </button>
                            )}
                          {n.state === "active" && (
                            <button onClick={() => act("pause", n.id)}>
                              暂停关注
                            </button>
                          )}
                          {n.state === "paused" && (
                            <button onClick={() => act("resume", n.id)}>
                              继续关注
                            </button>
                          )}
                          {g.discover &&
                            ["draft", "active", "paused"].includes(n.state) && (
                              <>
                                <button onClick={() => act("done", n.id)}>
                                  已解决
                                </button>
                                <button onClick={() => act("stop", n.id)}>
                                  停止
                                </button>
                              </>
                            )}
                          <button onClick={() => act("forget", n.id)}>
                            移除索引
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </>
              )}
            </fieldset>
          ) : (
            <button onClick={() => void load()}>读取发现</button>
          )}
        </>
      )}
    </details>
  );
}
