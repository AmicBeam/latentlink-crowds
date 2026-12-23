import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, LockKeyhole, RefreshCw, X } from "lucide-react";
import { TopicRail } from "./workbench";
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
import { Files, formats, type Media } from "./attachments";
import type { Entry, Attachment } from "./model";
import "./live.css";
import { Introduction, type Intro, type Profile } from "./introduction";

type Fact = {
  id: string;
  source: string;
  text: string;
  revision: number;
  created: number;
};
type Workspace = { entries: Entry[]; facts: Fact[] };
type Input = Partial<Media> & {
  personal?: { revision: number; style: boolean; background: boolean };
  question: string;
  refs: string[];
  facts: string[];
};
type Plan = {
  payload: {
    近期对话: { role: string; text: string }[];
    明确引用: { role: string; text: string }[];
    已确认的当前记忆: string[];
    当前问题: string;
    附件?: Attachment[];
    本轮个人资料?: Record<string, string>;
  };
  version: string;
  input: Input;
  key: string;
  clear: () => (() => void) | void;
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
  const [style, useStylePref] = useState(true);
  const [background, includeBackground] = useState(false);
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
  const [plan, setPlan] = useState<Plan>();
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
    if (
      !space ||
      online === undefined ||
      bot === "setup" ||
      (panel !== "settings" && window.innerWidth >= 980)
    )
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
  }, [panel, bot, online, space]);
  useEffect(() => {
    if (panel !== "settings" || collapsed || setup) {
      if (secretField.current) secretField.current.value = "";
    }
  }, [panel, collapsed, setup]);
  function replace(next: Workspace) {
    setSpace(next);
    choose((ids) => ids.filter((id) => next.facts.some((f) => f.id === id)));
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
    if (plan || edit) dlg.current?.showModal();
    else dlg.current?.close();
  }, [plan, !!edit]);
  function close() {
    if (!busy) {
      setPlan(undefined);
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
    withGoal = false,
  ) {
    const useBackground = withGoal || background;
    const personal =
      intro?.profile && (style || useBackground)
        ? { revision: intro.revision, style, background: useBackground }
        : undefined;
    const input = {
      question,
      refs,
      facts: withGoal ? [] : selected,
      personal,
      ...media,
    };
    void perform(async () => {
      const preview = await api<Pick<Plan, "payload" | "version">>(
        "preview",
        input,
      );
      setPlan({ ...preview, input, key: crypto.randomUUID(), clear });
    });
  }
  async function sendTurn(plan: Plan) {
    setPlan(undefined);
    setRestore(undefined);
    const recover = plan.clear();
    const current: Pending = {
      question: plan.input.question,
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
          ...plan.input,
          key: plan.key,
          version: plan.version,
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
            <div hidden={setup} className={collapsed ? "desk folded" : "desk"}>
              <TopicRail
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
                {!plan && !edit && warning}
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
                  <section
                    className={
                      "sidePart memoryPane" +
                      (panel === "memory" ? " chosen" : "")
                    }
                  >
                    <div className="scope">
                      <h3>本轮上下文</h3>
                      <p>只带入你选中的记忆和资料，发送前可逐项核对。</p>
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
                                    true,
                                  )
                                }
                              >
                                用个人背景预览第一问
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
                    {!current.size && (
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
                    <p>下载或点 ＋ 再次附加。过期文件无法重新发送。</p>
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
                      again={(f) => chat.current?.attach(f)}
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
                        已绑定本人飞书。可私聊提问，确认后发送给
                        Codex，也可以授权新设备。
                      </p>
                    )}
                    {bot === "available" && (
                      <details className="bot-pair" open={online === true}>
                        <summary>绑定独立飞书机器人</summary>
                        <p>
                          私聊 X 发送“申请绑定”，在这里填写它回复的 12 位编号。
                          绑定后，该账号可以批准新设备访问你的全部个人记录。请勿使用他人转发的编号。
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
                              "清空此个人空间全部对话、附件、记忆与个人资料？所有绑定设备均受影响。已发往模型的内容无法收回。",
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
                  aria-label="关闭预览"
                  onClick={close}
                >
                  <X size={18} />
                </button>
                {plan && (
                  <>
                    <h2 id="liveTitle">确认本次发送内容</h2>
                    <p>
                      以下内容将交给远程 Codex 处理。成功后问答会保存在 X
                      服务器，直到你清空。请勿输入密钥或敏感资料。
                    </p>
                    <div className="payload">
                      {plan.payload.本轮个人资料 && (
                        <>
                          <h4>本轮个人资料</h4>
                          {Object.entries(plan.payload.本轮个人资料).map(
                            ([k, v]) => (
                              <p key={k}>
                                {k}　{v}
                              </p>
                            ),
                          )}
                        </>
                      )}
                      {plan.payload.附件 && (
                        <>
                          <h4>本轮附件</h4>
                          <p>
                            图片发送最长边 2048
                            像素的预览图。文档只发送提取的正文。
                            {plan.input.temporary
                              ? "本轮结束后删除上传的原件。"
                              : "上传的原件保留 7 天。"}
                            问答中引用的内容仍会保留。
                          </p>
                          <Files items={plan.payload.附件} preview />
                        </>
                      )}
                      {plan.input.output && (
                        <p className="delivery">
                          随回复生成{formats[plan.input.output]}，保留 7 天。
                        </p>
                      )}
                      <h4>当前问题</h4>
                      <p>{plan.input.question}</p>
                      {(
                        ["明确引用", "近期对话", "已确认的当前记忆"] as const
                      ).map((key) => (
                        <details key={key} open={!!plan.payload[key].length}>
                          <summary>
                            {key} · {plan.payload[key].length}
                          </summary>
                          {plan.payload[key].map((m, i) => (
                            <p key={i}>
                              {typeof m === "string"
                                ? m
                                : (m.role === "user" ? "我　" : "X　") + m.text}
                            </p>
                          ))}
                        </details>
                      ))}
                    </div>
                    {warning}
                    <button
                      className="solid"
                      disabled={busy || !!error}
                      onClick={() => perform(() => sendTurn(plan))}
                    >
                      {busy ? "X 正在思考…" : "允许本次推理并保存"}
                    </button>
                  </>
                )}
                {edit && (
                  <>
                    <h2 id="liveTitle">
                      {edit.revision ? "更正记忆" : "确认记忆"}
                    </h2>
                    <p>
                      原消息和修订历史保留在服务器。新版本取代旧版本，只有勾选后才会作为记忆发给模型。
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
