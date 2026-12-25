import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, LockKeyhole, RefreshCw, X } from "lucide-react";
import { LedgerPanel, PrivateTurn, type Claim, type Habit } from "./ledger";
import { Discovery, type Resume } from "./discovery";
import { PersonalTools } from "./personal-tools";
import { TopicRail } from "./workbench";
import {
  MobileHeader,
  MobileNav,
  useMobileDesk,
  type MobilePage,
} from "./mobile";
import {
  Brain,
  FolderOpen,
  PanelRight,
  Settings2,
  PanelsTopLeft,
  LogOut,
} from "lucide-react";
import {
  Conversation,
  type ConversationHandle,
  type Pending,
} from "./conversation";
import { Files, type Media } from "./attachments";
import type { Entry } from "./model";
import "./live.css";
import { Introduction, type Intro, type Profile } from "./introduction";

type Fact = {
  id: string;
  source: string;
  text: string;
  revision: number;
  created: number;
};
type Removal = {
  messages: number;
  claims: number;
  review: number;
  files: number;
  token: string;
  journal?: boolean;
};
type Workspace = {
  resumable?: Resume[];
  claims?: Claim[];
  habits?: Habit[];
  entries: Entry[];
  facts: Fact[];
};
type Input = Partial<Media> & {
  personal?: { revision: number; style: boolean; background: boolean };
  question: string;
  new_topic: boolean;
  refs: string[];
  facts: string[];
};
type Edit = { source: Entry; text: string; revision: number };

async function api<T>(name: string, data?: unknown): Promise<T> {
  const response = await fetch(
    "/api/" + name,
    data === undefined
      ? { cache: "no-store" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        },
  );
  if (response.status === 401) location.reload();
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error("无法连接个人服务，请稍后再试。");
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || "请求失败，请重试");
  return result;
}
const time = (n: number) =>
  new Date(n * 1000).toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

export function Live() {
  const chat = useRef<ConversationHandle>(null);
  const [panel, setPanel] = useState<"memory" | "files" | "settings">("memory");
  const [collapsed, hideSide] = useState(false);
  const [memoryFilter, filterMemory] = useState("");
  const [fileFilter, filterFiles] = useState("");
  const [space, setSpace] = useState<Workspace>();
  const [intro, setIntro] = useState<Intro>();
  const [setup, showSetup] = useState(false);
  const { mobile, desk } = useMobileDesk(!!space && !setup);
  const [inChat, setInChat] = useState(true);
  const page = inChat ? "chat" : panel;
  const showSettings = panel === "settings" && (mobile ? !inChat : !collapsed);
  function navigate(next: MobilePage) {
    setInChat(next === "chat");
    if (next !== "chat") setPanel(next);
  }
  function returnToChat(action: () => void) {
    if (!mobile) return action();
    navigate("chat");
    requestAnimationFrame(action);
  }
  const [style, useStylePref] = useState(true);
  const [background, includeBackground] = useState(false);
  const [generation, bump] = useState(0);
  const [selected, choose] = useState<string[]>([]);
  type BotState = "linked" | "available" | "setup";
  type Status = { authorized: boolean; feishu?: BotState; online?: boolean };
  const [online, setOnline] = useState<boolean>();
  const [connecting, connect] = useState(false);
  const [connectionError, failConnection] = useState("");
  const secretField = useRef<HTMLInputElement>(null);
  const [bot, setBot] = useState<BotState>();
  const [binding, setBinding] = useState("");
  const [code, pair] = useState("");
  const [busy, wait] = useState(false);
  const [error, report] = useState("");
  const [restore, setRestore] = useState<() => void>();
  const [pending, setPending] = useState<Pending>();
  const [edit, setEdit] = useState<Edit>();
  const dlg = useRef<HTMLDialogElement>(null);
  const current = new Map(space?.facts.map((m) => [m.id, m]));
  const entries =
    space?.entries.map((m) => ({ ...m, label: time(m.created!) })) || [];
  const locked = useRef(false);
  async function perform(work: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    wait(true);
    report("");
    try {
      await work();
    } catch (e) {
      report(e instanceof Error ? e.message : "连接中断，请刷新查看。");
    } finally {
      wait(false);
      locked.current = false;
    }
  }
  useEffect(() => {
    if (!space || online === undefined || bot === "setup" || !showSettings)
      return;
    let disposed = false;
    const timer = setInterval(
      () => {
        if (document.hidden) return;
        void api<Status>("status")
          .then((s) => {
            if (disposed) return;
            if (!s.authorized) return location.reload();
            setOnline(s.online);
          })
          .catch(() => {
            if (!disposed) setOnline(false);
          });
      },
      online ? 30000 : 5000,
    );
    return () => {
      disposed = true;
      clearInterval(timer);
    };
  }, [showSettings, bot, online, space]);
  useEffect(() => {
    if (!showSettings || setup) {
      if (secretField.current) secretField.current.value = "";
    }
  }, [showSettings, setup]);
  function replace(next: Workspace) {
    setSpace(next);
    choose((ids) =>
      ids.filter(
        (id) =>
          next.facts.some((f) => f.id === id) ||
          next.claims?.some(
            (c) => c.version === id && !c.disputed && !c.review,
          ),
      ),
    );
  }
  async function reload() {
    const status = await api<Status>("status");
    if (status.authorized) {
      setBot(status.feishu);
      setOnline(status.online);
      const info = await api<Intro>("profile");
      replace(await api<Workspace>("workspace"));
      setIntro(info);
      showSetup(info.state === "new");
      includeBackground(false);
      pair("");
    } else setSpace(undefined);
  }
  useEffect(() => {
    void perform(reload);
  }, []);
  useEffect(() => {
    if (!code || space) return;
    const poll = setInterval(() => void perform(reload), 5000);
    return () => clearInterval(poll);
  }, [code, space]);
  useEffect(() => {
    if (edit) dlg.current?.showModal();
    else dlg.current?.close();
  }, [!!edit]);
  function close() {
    if (!busy) {
      setEdit(undefined);
      report("");
    }
  }
  function remember(source: Entry) {
    const m = current.get(source.id);
    setEdit({
      source,
      text: m?.text ?? source.text,
      revision: m?.revision ?? 0,
    });
  }
  function erase(entry: Entry) {
    void perform(async () => {
      const source = entry.id;
      const p = await api<Removal>("erase", { source });
      if (
        !confirm(
          "删除这条原话和直接或间接用过它的回答？共 " +
            p.messages +
            " 条消息、" +
            p.claims +
            " 项事实（含全部版本）、" +
            p.files +
            " 份附件。另有 " +
            p.review +
            " 项关联事实会暂停使用。其他本人发言保留。操作无法撤销，已发送到飞书、模型和导出的副本无法收回。",
        )
      )
        return;
      const result = await api<Removal>("erase", { source, confirm: p.token });
      bump((v) => v + 1);
      setEdit(undefined);
      setRestore(undefined);
      replace(await api<Workspace>("workspace"));
      alert(
        "已从 X 删除 " +
          result.messages +
          " 条消息、" +
          result.claims +
          " 项事实、" +
          result.files +
          " 份附件。" +
          (result.journal
            ? "已登记备份恢复排除项，现存备份文件仍含原始密文。"
            : "没有已登记的有效备份。") +
          " 外部副本需另行处理。",
      );
    });
  }
  function saveProfile(profile: Profile | null) {
    if (!intro) return;
    void perform(async () => {
      const updated = await api<Intro>("profile", {
        revision: intro.revision,
        profile,
      });
      setIntro(updated);
      showSetup(false);
      includeBackground(false);
      useStylePref(true);
      window.scrollTo(0, 0);
    });
  }
  function prepare(
    question: string,
    refs: string[],
    clear: () => (() => void) | void,
    media?: Media,
    {
      withGoal = false,
      newTopic = false,
    }: { withGoal?: boolean; newTopic?: boolean } = {},
  ) {
    if (mobile) navigate("chat");
    const useBackground = withGoal || background;
    const personal =
      intro?.profile && (style || useBackground)
        ? { revision: intro.revision, style, background: useBackground }
        : undefined;
    const input = {
      question,
      refs,
      new_topic: newTopic || withGoal,
      facts: withGoal ? [] : selected,
      personal,
      ...media,
    };
    void perform(() => sendTurn(input, clear));
  }
  async function sendTurn(input: Input, clear: () => (() => void) | void) {
    setRestore(undefined);
    const recover = clear();
    const current: Pending = {
      question: input.question,
      steps: [],
      text: "",
    };
    setPending({ ...current });
    let frame = 0;
    try {
      const response = await fetch("/api/turn", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/x-ndjson",
        },
        body: JSON.stringify({
          ...input,
          key: crypto.randomUUID(),
          consent: true,
        }),
      });
      if (response.status === 401) location.reload();
      if (!response.ok || !response.body) {
        const error = await response.json().catch(() => ({}));
        throw Error(error.detail || "请求失败，请刷新查看。");
      }
      const reader = response.body
        .pipeThrough(new TextDecoderStream())
        .getReader();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) throw Error("连接中断，请刷新确认是否已保存。");
        const lines = (buffer + value).split("\n");
        buffer = lines.pop()!;
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.error) throw Error(event.error);
          if (event.workspace) {
            replace(event.workspace);

            choose([]);
            includeBackground(false);
            return;
          }
          if (event.step) {
            current.steps = [...current.steps, event.step];
            if (event.step.kind === "writing") current.text = "";
          }
          if (event.delta) current.text += event.delta;
          if (!frame)
            frame = requestAnimationFrame(() => {
              frame = 0;
              setPending({ ...current });
            });
        }
      }
    } catch (e) {
      if (recover) setRestore(() => recover);
      throw e;
    } finally {
      cancelAnimationFrame(frame);
      setPending(undefined);
    }
  }
  const warning = error && <p role="alert">{error}</p>;
  return (
    <div className={space && !setup ? "live working" : "live"}>
      <header>
        <div className="bar">
          <div className="brand">
            <img src="./mark.svg" alt="" />
            LatentLink <small>CROWDS</small>
          </div>
          <a href="./#example">
            <ArrowLeft size={16} />
            本地示例
          </a>
        </div>
      </header>
      <main>
        {!space ? (
          <section className="box gate">
            <LockKeyhole size={32} />
            <h1>连接个人空间</h1>
            <p>
              只有获准设备能读取对话和使用
              Codex。此处的示例与本地记录不会自动导入。
            </p>
            {code ? (
              <>
                <h3>本次设备编号</h3>
                <strong className="pair">{code}</strong>
                <p>
                  已绑定独立 X 机器人时，在其私聊中发送“授权我的设备 {code}
                  ”。首次使用请由服务所有者在服务器批准。编号有效期 10
                  分钟，批准后此页面自动连接。请只确认自己正在使用的设备。
                </p>
              </>
            ) : (
              <p>
                生成编号后，请通过已绑定的 X 机器人或服务器终端批准。授权持续 7
                天。
              </p>
            )}
            <button
              className="solid"
              disabled={busy}
              onClick={() =>
                perform(async () =>
                  pair((await api<{ code: string }>("pair", {})).code),
                )
              }
            >
              {code ? "重新生成编号" : "生成设备编号"}
            </button>
            {warning}
          </section>
        ) : (
          <>
            {setup && intro && (
              <Introduction
                intro={intro}
                busy={busy}
                error={error}
                save={saveProfile}
                cancel={() => {
                  report("");
                  showSetup(false);
                }}
                ask={(goal, receive) =>
                  void perform(async () => {
                    const response = await api<{ question: string }>(
                      "profile/followup",
                      { goal, consent: true },
                    );
                    receive(response.question);
                  })
                }
              />
            )}
            <div
              ref={desk}
              hidden={setup}
              data-view={page}
              className={collapsed ? "desk folded" : "desk"}
            >
              {mobile && (
                <MobileHeader
                  page={page}
                  busy={busy}
                  pending={!!pending}
                  refresh={() => void perform(reload)}
                />
              )}
              <TopicRail
                habits={space.habits}
                entries={entries}
                latest={() => chat.current?.latest()}
                open={(id) => chat.current?.openTopic(id)}
                settings={() => {
                  setPanel("settings");
                  hideSide(false);
                }}
                linked={bot === "linked"}
                name={intro?.profile?.name}
              />
              <section className="centerPane">
                <div className="deskHead">
                  <h1>
                    <PanelsTopLeft size={19} />
                    主会话
                  </h1>
                  <span className="engine">
                    <i />
                    {pending ? "正在回复" : "Codex"}
                  </span>
                  <button onClick={() => perform(reload)} disabled={busy}>
                    <RefreshCw size={15} />
                    刷新
                  </button>
                  <button
                    className="rightToggle"
                    onClick={() => hideSide((v) => !v)}
                    aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
                    title={collapsed ? "展开侧栏" : "收起侧栏"}
                  >
                    <PanelRight size={18} />
                  </button>
                </div>
                {!edit && (!mobile || inChat) && warning}
                {restore && !busy && (
                  <button
                    className="restore"
                    onClick={() => {
                      if (
                        confirm(
                          "恢复上一次的问题和引用？会替换当前输入框中的草稿。",
                        )
                      ) {
                        restore();
                        setRestore(undefined);
                        report("");
                      }
                    }}
                  >
                    恢复上一次提问
                  </button>
                )}
                <Conversation
                  ref={chat}
                  visible={!setup}
                  entries={entries}
                  save={() => {}}
                  remote={{
                    habits: space.habits,
                    erase,
                    remember,
                    prepare,
                    busy,
                    pending,
                    refresh: () => void perform(reload),
                  }}
                />
              </section>
              <aside className="sidePane" aria-label="个人工作区">
                <div className="sideTabs">
                  <button
                    aria-pressed={panel === "memory"}
                    onClick={() => setPanel("memory")}
                  >
                    <Brain size={16} />
                    记忆{selected.length ? " · " + selected.length : ""}
                  </button>
                  <button
                    aria-pressed={panel === "files"}
                    onClick={() => setPanel("files")}
                  >
                    <FolderOpen size={16} />
                    附件
                  </button>
                  <button
                    aria-pressed={panel === "settings"}
                    onClick={() => setPanel("settings")}
                  >
                    <Settings2 size={16} />
                    设置
                  </button>
                </div>
                <div className="sideScroll">
                  {mobile && !inChat && !edit && warning}
                  <section
                    className={
                      "sidePart memoryPane" +
                      (panel === "memory" ? " chosen" : "")
                    }
                  >
                    <PrivateTurn api={api} />
                    {space.resumable?.some(
                      (r) => r.sources.length || r.interruption,
                    ) && (
                      <details className="ledger">
                        <summary>接续话题</summary>
                        <p>
                          从本地已整理的原话中定位目标、约束和未完成事项。选择话题后可插入引用。
                        </p>
                        {space.resumable
                          .filter((r) => r.sources.length || r.interruption)
                          .map((r) => (
                            <article key={r.topic}>
                              <button
                                disabled={
                                  !entries.some((e) => e.topic === r.topic)
                                }
                                onClick={() =>
                                  returnToChat(() =>
                                    chat.current?.openTopic(r.topic),
                                  )
                                }
                              >
                                {entries
                                  .find((e) => e.topic === r.topic)
                                  ?.text.slice(0, 48) ?? "中断的未保存话题"}
                              </button>
                              {r.interruption && (
                                <p>
                                  {r.interruption.状态}
                                  <br />
                                  {r.interruption.工具事件.join("、")}
                                </p>
                              )}
                              <details>
                                <summary>
                                  最近 {r.sources.length} 条依据
                                </summary>
                                {r.sources.map((id) => (
                                  <p key={id}>
                                    {current.get(id)?.text ??
                                      entries.find((e) => e.id === id)?.text}
                                  </p>
                                ))}
                              </details>
                            </article>
                          ))}
                      </details>
                    )}
                    <LedgerPanel
                      key={"ledger" + generation}
                      api={api}
                      entries={entries}
                      reload={async () =>
                        replace(await api<Workspace>("workspace"))
                      }
                      habits={space.habits || []}
                    />
                    <Discovery
                      key={"discovery" + generation}
                      setHabits={(habits, resumable) =>
                        setSpace((s) => (s ? { ...s, habits, resumable } : s))
                      }
                      api={api}
                      entries={entries}
                      disabled={busy}
                      edit={(source, text) =>
                        setEdit({
                          source,
                          text,
                          revision: current.get(source.id)?.revision ?? 0,
                        })
                      }
                    />
                    <div className="scope">
                      <h3>本轮上下文</h3>
                      <p>勾选记忆或个人背景，随本轮问题一起发送。</p>
                      <div className="profileBar">
                        <button
                          disabled={busy}
                          onClick={() => {
                            report("");
                            showSetup(true);
                            window.scrollTo(0, 0);
                          }}
                        >
                          {intro?.profile ? "我的资料与偏好" : "让 X 了解我"}
                        </button>
                        {intro?.profile && (
                          <>
                            <label className="inline">
                              <input
                                type="checkbox"
                                checked={style}
                                onChange={(e) => useStylePref(e.target.checked)}
                              />
                              使用回答偏好
                            </label>
                            <label className="inline">
                              <input
                                type="checkbox"
                                checked={background}
                                onChange={(e) =>
                                  includeBackground(e.target.checked)
                                }
                              />
                              本轮带入个人背景
                            </label>
                            {intro.profile.goal && (
                              <button
                                disabled={busy}
                                onClick={() =>
                                  prepare(
                                    "针对我的近期目标，请指出最值得先解决的问题，并给出一个现在能做的具体步骤。",
                                    [],
                                    () => {},
                                    undefined,
                                    { withGoal: true },
                                  )
                                }
                              >
                                带上个人背景，发送第一问
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </div>
                    <div className="sub">
                      <h3>已确认的记忆</h3>
                      <small>本次选中 {selected.length} 条</small>
                    </div>
                    {current.size > 2 && (
                      <input
                        className="deskSearch"
                        aria-label="筛选记忆"
                        placeholder="筛选记忆"
                        value={memoryFilter}
                        onChange={(e) => filterMemory(e.target.value)}
                      />
                    )}
                    {memoryFilter &&
                      ![...current.values()].some((m) =>
                        m.text
                          .toLowerCase()
                          .includes(memoryFilter.trim().toLowerCase()),
                      ) && <p>没有匹配的记忆</p>}
                    {space.claims
                      ?.filter((c) =>
                        [c.subject, c.property, c.value, c.scope]
                          .join(" ")
                          .includes(memoryFilter.trim()),
                      )
                      .map((c) => (
                        <section className="box" key={c.id}>
                          <label className="inline">
                            <input
                              type="checkbox"
                              checked={selected.includes(c.version)}
                              disabled={
                                busy ||
                                c.disputed ||
                                c.review ||
                                (!selected.includes(c.version) &&
                                  selected.length >= 6)
                              }
                              onChange={(e) =>
                                choose(
                                  e.target.checked
                                    ? [...selected, c.version]
                                    : selected.filter((i) => i !== c.version),
                                )
                              }
                            />
                            <span>
                              {c.subject} · {c.property} · {c.value} {c.scope}{" "}
                              {c.disputed && "（存在争议）"}
                              {c.review && "（待复核）"}
                            </span>
                          </label>
                        </section>
                      ))}
                    {!current.size && !space.claims?.length && (
                      <p>
                        点击自己消息旁的「记忆」确认一条记录。下次提问前可勾选带入，也可以随时更正。
                      </p>
                    )}
                    {[...current.values()]
                      .reverse()
                      .filter((m) =>
                        m.text
                          .toLowerCase()
                          .includes(memoryFilter.trim().toLowerCase()),
                      )
                      .map((m) => (
                        <section key={m.id} className="box">
                          <label className="inline">
                            <input
                              type="checkbox"
                              checked={selected.includes(m.id)}
                              disabled={
                                busy ||
                                (!selected.includes(m.id) &&
                                  selected.length >= 6)
                              }
                              onChange={(e) =>
                                choose(
                                  e.target.checked
                                    ? [...selected, m.id]
                                    : selected.filter((i) => i !== m.id),
                                )
                              }
                            />
                            <span>{m.text}</span>
                          </label>
                          <details>
                            <summary>查看原文与修订记录</summary>
                            <p>
                              {entries.find((e) => e.id === m.source)?.text}
                            </p>
                            {space.facts
                              .filter((f) => f.id === m.id)
                              .map((f) => (
                                <p key={f.revision}>
                                  第 {f.revision} 版 · {time(f.created)}　
                                  {f.text}
                                </p>
                              ))}
                          </details>
                          <button
                            disabled={busy}
                            onClick={() =>
                              remember(entries.find((e) => e.id === m.source)!)
                            }
                          >
                            更正记忆
                          </button>
                        </section>
                      ))}
                  </section>
                  <section
                    className={
                      "sidePart filesPane" +
                      (panel === "files" ? " chosen" : "")
                    }
                  >
                    <h3>会话附件</h3>
                    <p>
                      同话题可回查有效附件和脚本。切换话题时可点 ＋
                      再次附加。结果文件默认保留 7 天。
                    </p>
                    <input
                      className="deskSearch"
                      aria-label="查找附件"
                      placeholder="搜索文件名"
                      value={fileFilter}
                      onChange={(e) => filterFiles(e.target.value)}
                    />
                    <Files
                      items={entries
                        .flatMap((m) => m.files || [])
                        .reverse()
                        .filter((f) =>
                          f.name
                            .toLowerCase()
                            .includes(fileFilter.toLowerCase()),
                        )}
                      refresh={() => void perform(reload)}
                      again={(f) => returnToChat(() => chat.current?.attach(f))}
                      busy={busy}
                    />
                    {!entries.some((m) =>
                      m.files?.some((f) =>
                        f.name.toLowerCase().includes(fileFilter.toLowerCase()),
                      ),
                    ) && (
                      <p>
                        {fileFilter
                          ? "没有匹配的文件"
                          : "发送后，图片和文档会出现在这里。"}
                      </p>
                    )}
                  </section>
                  <section
                    className={
                      "sidePart settingsPane" +
                      (panel === "settings" ? " chosen" : "")
                    }
                  >
                    {showSettings && (
                      <PersonalTools api={api} disabled={busy} />
                    )}
                    <h3>飞书与设备</h3>
                    {!bot && <p>独立飞书机器人尚未配置。</p>}
                    {bot === "setup" && (
                      <form
                        className="connection"
                        autoComplete="off"
                        onSubmit={async (e) => {
                          e.preventDefault();
                          const form = e.currentTarget;
                          const field = secretField.current;
                          if (!field || connecting) return;
                          const secret = field.value.trim();
                          field.value = "";
                          connect(true);
                          failConnection("");
                          try {
                            await api("feishu/setup", {
                              app_id: (
                                form.elements.namedItem(
                                  "app_id",
                                ) as HTMLInputElement
                              ).value.trim(),
                              app_secret: secret,
                            });
                            await reload();
                          } catch (err) {
                            failConnection(
                              err instanceof Error
                                ? err.message
                                : "请刷新查看连接状态。",
                            );
                          } finally {
                            connect(false);
                          }
                        }}
                      >
                        <strong>连接独立机器人</strong>
                        <p>
                          填写 X
                          专用自建应用的凭据。校验通过后仅保存在本机服务器的受限文件中。请勿使用
                          Codex 机器人的凭据。
                        </p>
                        <label>
                          App ID
                          <input
                            required
                            name="app_id"
                            placeholder="cli_…"
                            spellCheck={false}
                            autoCapitalize="none"
                            maxLength={80}
                          />
                        </label>
                        <label>
                          App Secret
                          <input
                            required
                            ref={secretField}
                            type="password"
                            autoComplete="off"
                            maxLength={256}
                          />
                        </label>
                        <button
                          className="solid"
                          type="submit"
                          disabled={busy || connecting}
                        >
                          {connecting ? "正在校验…" : "校验并连接"}
                        </button>
                        {connectionError && (
                          <small role="alert">{connectionError}</small>
                        )}
                      </form>
                    )}
                    {bot && bot !== "setup" && online !== undefined && (
                      <div className="connection" role="status">
                        <strong>
                          {online
                            ? "飞书长连接已建立"
                            : "凭据已保存 · 等待长连接"}
                        </strong>
                        {bot !== "linked" && (
                          <p>
                            连接后，在飞书后台订阅接收消息事件
                            im.message.receive_v1，确认已发布给本人。
                          </p>
                        )}
                        {!online && (
                          <small>
                            状态会自动更新。如果长时间未连接，请检查服务与应用配置。
                          </small>
                        )}
                      </div>
                    )}
                    {bot === "linked" && (
                      <p>
                        已绑定本人飞书。两端默认接续最近完成的话题。私聊发送「/新话题
                        问题内容」可另起话题。私聊问题直接发送给
                        Codex，回答保存在个人空间。也可以授权新设备。
                      </p>
                    )}
                    {bot === "available" && (
                      <details className="bot-pair" open={online === true}>
                        <summary>绑定独立飞书机器人</summary>
                        <p>
                          私聊 X 发送“申请绑定”，在这里填写它回复的 12 位编号。
                          绑定后，私聊会接续主会话，问题会直接发送给远程
                          Codex，问答保存在个人空间。该账号可以批准新设备访问你的全部个人记录。请勿使用他人转发的编号。
                        </p>
                        <input
                          aria-label="飞书绑定编号"
                          placeholder="12 位编号"
                          autoComplete="off"
                          maxLength={12}
                          value={binding}
                          onChange={(e) =>
                            setBinding(e.target.value.toUpperCase().trim())
                          }
                        />
                        <button
                          className="solid"
                          disabled={busy || !/^[A-F0-9]{12}$/.test(binding)}
                          onClick={() =>
                            perform(async () => {
                              await api("feishu", { code: binding });
                              setBinding("");
                              await reload();
                            })
                          }
                        >
                          确认绑定本人飞书
                        </button>
                      </details>
                    )}

                    <div className="deviceControls">
                      <button
                        disabled={busy}
                        onClick={() =>
                          perform(async () => {
                            await api("logout", {});
                            location.reload();
                          })
                        }
                      >
                        <LogOut size={16} />
                        此设备退出
                      </button>
                      <button
                        className="clear"
                        disabled={busy}
                        onClick={() => {
                          if (
                            confirm(
                              "清空此个人空间全部对话、附件、记忆、个人资料、工具和已存凭据？所有绑定设备均受影响。已发往模型的内容无法收回。",
                            )
                          )
                            void perform(async () => {
                              await api("clear", {});
                              location.reload();
                            });
                        }}
                      >
                        清空个人空间记录
                      </button>
                    </div>
                  </section>
                </div>
              </aside>
              {mobile && (
                <MobileNav
                  page={page}
                  select={navigate}
                  selected={selected.length}
                />
              )}
              <dialog
                ref={dlg}
                aria-labelledby="liveTitle"
                onCancel={(e) => {
                  e.preventDefault();
                  close();
                }}
              >
                <button
                  className="close"
                  disabled={busy}
                  aria-label="关闭记忆编辑"
                  onClick={close}
                >
                  <X size={18} />
                </button>
                {edit && (
                  <>
                    <h2 id="liveTitle">
                      {edit.revision ? "更正记忆" : "确认记忆"}
                    </h2>
                    <p>
                      原消息和修订历史保留在服务器。新版本取代旧版本。勾选后可带入本轮。若开启同话题恢复，已整理的记录也可能自动带入。
                    </p>
                    <textarea
                      aria-label="记忆内容"
                      rows={5}
                      value={edit.text}
                      disabled={busy}
                      maxLength={2000}
                      onChange={(e) =>
                        setEdit({ ...edit, text: e.target.value })
                      }
                    />
                    {warning}
                    <button
                      className="solid"
                      disabled={busy || !edit.text.trim()}
                      onClick={() =>
                        perform(async () => {
                          replace(
                            await api<Workspace>("memory", {
                              source: edit.source.id,
                              revision: edit.revision,
                              text: edit.text.trim(),
                            }),
                          );
                          setEdit(undefined);
                        })
                      }
                    >
                      <Check size={16} />
                      保存记忆
                    </button>
                  </>
                )}
              </dialog>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
