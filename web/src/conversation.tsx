import {
  useEffect,
  useRef,
  useState,
  useImperativeHandle,
  type Ref,
} from "react";
import { ArrowUp, Check, History, Quote, Search, X } from "lucide-react";
import {
  AttachmentPanel,
  DraftAttachments,
  Files,
  useFiles,
  type Media,
} from "./attachments";
import { Reply, CopyReply, Progress } from "./reply";
import {
  appendEntry,
  type Entry,
  type Activity,
  type Attachment,
} from "./model";

function titleOf(text: string) {
  const first = Array.from(text.split(/[，。！？\n]/)[0].trim() || text);
  return first.slice(0, 16).join("") + (first.length > 16 ? "…" : "");
}

export type Pending = { question: string; steps: Activity[]; text: string };
function Body({ item }: { item: Entry }) {
  return item.role === "assistant" ? (
    <Reply text={item.text} />
  ) : (
    <p>{item.text}</p>
  );
}
export type Remote = {
  erase: (entry: Entry) => void;
  habits?: { topic: string; days: number; boost?: number }[];
  pending?: Pending;
  refresh: () => void;
  prepare: (
    question: string,
    refs: string[],
    clear: () => (() => void) | void,
    media: Media,
    options: { newTopic: boolean },
  ) => void;
  remember: (entry: Entry) => void;
  busy: boolean;
};
export type ConversationHandle = {
  openTopic: (topic?: string) => void;
  latest: () => void;
  attach: (file: Attachment) => void;
};
type Props = {
  ref?: Ref<ConversationHandle>;
  remote?: Remote;
  visible: boolean;
  entries: Entry[];
  save: (entries: Entry[]) => void;
};

export function Conversation({ visible, entries, save, remote, ref }: Props) {
  const files = useFiles();
  const [draft, write] = useState("");
  const canSend = !!draft.trim() || files.items.length > 0;
  const [newTopic, setNewTopic] = useState(false);
  const [refs, link] = useState<string[]>([]);
  const [query, search] = useState("");
  const [topic, focusTopic] = useState<string>();
  const [preview, show] = useState<Entry>();
  const dialog = useRef<HTMLDialogElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const stream = useRef<HTMLDivElement>(null);
  const messages = new Map(entries.map((m) => [m.id, m]));
  const groups = new Map<string, Entry[]>();
  for (const entry of entries) {
    if (!groups.has(entry.topic)) groups.set(entry.topic, []);
    groups.get(entry.topic)!.push(entry);
  }
  const results = [...groups.values()].filter(
    (items) =>
      (!topic || items[0].topic === topic) &&
      items.some((m) =>
        m.text.toLowerCase().includes(query.trim().toLowerCase()),
      ),
  );
  if (remote?.habits?.length) {
    const days = new Map(
      remote.habits.map((h) => [h.topic, h.days + (h.boost ?? 0)]),
    );
    results.sort(
      (a, b) => (days.get(b[0].topic) || 0) - (days.get(a[0].topic) || 0),
    );
  }
  const pending = remote?.pending;
  const follow = useRef(true);
  const previous = useRef(false);
  useEffect(() => {
    const node = stream.current;
    if (!node || !visible) return;
    if (pending && !previous.current) follow.current = true;
    if (follow.current || (!previous.current && !pending))
      node.scrollTop = node.scrollHeight;
    previous.current = !!pending;
  }, [visible, entries.length, pending]);

  useEffect(() => {
    const node = stream.current;
    if (!node || !visible || !remote) return;
    const resize = new ResizeObserver(() => {
      if (follow.current && node.clientHeight)
        node.scrollTop = node.scrollHeight;
    });
    resize.observe(node);
    return () => resize.disconnect();
  }, [visible, !!remote]);

  useImperativeHandle(ref, () => ({
    openTopic: (id) => {
      open();
      focusTopic(id);
    },
    latest: () => {
      if (stream.current)
        stream.current.scrollTop = stream.current.scrollHeight;
      field.current?.focus();
    },
    attach: (f) => {
      void files.again(f);
      field.current?.focus();
    },
  }));
  function open(item?: Entry) {
    focusTopic(undefined);
    search("");
    show(item);
    dialog.current?.showModal();
  }
  function insert(id: string) {
    setNewTopic(false);
    if (!refs.includes(id)) link([...refs, id]);
    dialog.current?.close();
    field.current?.focus();
  }
  function chip(id: string, editable = false) {
    const source = messages.get(id);
    return (
      <span className="ref" key={id}>
        <button
          type="button"
          onClick={() => source && open(source)}
          disabled={!source}
        >
          <Quote size={14} />
          <span>{source?.text ?? "引用已失效"}</span>
        </button>
        {editable && (
          <button
            type="button"
            aria-label="移除引用"
            onClick={() => link(refs.filter((r) => r !== id))}
          >
            <X size={15} />
          </button>
        )}
      </span>
    );
  }
  function choose(item: Entry) {
    return (
      <button
        className="insert"
        type="button"
        disabled={
          refs.includes(item.id) || (item.retired && item.role === "assistant")
        }
        onClick={() => insert(item.id)}
      >
        {refs.includes(item.id) ? (
          <>
            <Check size={14} />
            已引用
          </>
        ) : (
          <>
            <Quote size={14} />
            插入引用
          </>
        )}
      </button>
    );
  }
  const missing = refs.some((id) => !messages.has(id));
  return (
    <div hidden={!visible} className="conversation">
      <div
        className="timeline"
        onScroll={(e) => {
          const n = e.currentTarget;
          follow.current = n.scrollHeight - n.scrollTop - n.clientHeight < 48;
        }}
        ref={stream}
        role="log"
        aria-label="主会话记录"
      >
        {!entries.length && !pending && (
          <div className="emptyChat">
            {remote && <img className="emptyArt" src="./orbit.svg" alt="" />}
            <History />
            <h3>先记下一个问题</h3>
            <p>下一次可以从话题列表引用它，接着聊。</p>
            {remote && (
              <div className="starters">
                {["比较两个方案", "梳理一份材料", "探索一个想法"].map(
                  (s, i) => (
                    <button
                      key={s}
                      onClick={() => {
                        write(
                          (d) =>
                            d ||
                            [
                              "请帮我比较这两个方案，重点考虑",
                              "请梳理附件里的关键结论、依据和待验证的问题。",
                              "我想探索一个新想法，请先帮我找出关键假设。",
                            ][i],
                        );
                        field.current?.focus();
                      }}
                    >
                      {s}
                    </button>
                  ),
                )}
              </div>
            )}
          </div>
        )}
        {entries.map((entry) => (
          <section className={"turn " + (entry.role || "")} key={entry.id}>
            <div className="turnLabel">
              <span>
                {entry.role === "assistant"
                  ? "X　"
                  : entry.role === "user"
                    ? "我　"
                    : ""}
                {entry.label || "本机记录"}
              </span>
              {remote && entry.role === "user" && (
                <button
                  type="button"
                  disabled={remote.busy}
                  onClick={() => remote.erase(entry)}
                >
                  删除
                </button>
              )}
              {entry.role === "assistant" && <CopyReply text={entry.text} />}
              {remote && entry.role === "user" && (
                <button
                  type="button"
                  disabled={remote.busy}
                  onClick={() => remote.remember(entry)}
                >
                  记忆
                </button>
              )}
              <button
                onClick={() => insert(entry.id)}
                disabled={
                  refs.includes(entry.id) ||
                  (entry.retired && entry.role === "assistant")
                }
              >
                <Quote size={14} />
                {refs.includes(entry.id) ? "已引用" : "引用"}
              </button>
            </div>
            {entry.retired && (
              <small>
                {entry.role === "assistant"
                  ? "依据已更新，旧回答仅供查看。"
                  : "原话已订正，自动接续已排除。仍可主动引用原话。"}
              </small>
            )}
            <div className="chips">{entry.refs.map((id) => chip(id))}</div>
            {entry.activity?.length ? (
              <Progress steps={entry.activity} />
            ) : null}
            <Body item={entry} />
            <Files
              items={entry.files}
              refresh={remote?.refresh}
              again={remote ? files.again : undefined}
              busy={remote?.busy || files.loading}
            />
          </section>
        ))}
        {pending && (
          <>
            <section className="turn user pending">
              <div className="turnLabel">我</div>
              <p>{pending.question}</p>
            </section>
            <section className="turn assistant pending" aria-busy="true">
              <div className="turnLabel">X</div>
              <Progress steps={pending.steps} live />
              {pending.steps.at(-1)?.kind === "update" && (
                <Reply text={pending.steps.at(-1)!.text} />
              )}
              {pending.text && <Reply text={pending.text} />}
            </section>
          </>
        )}
      </div>
      <form
        className="compose"
        onDragOver={(e) => {
          if (remote) e.preventDefault();
        }}
        onDrop={(e) => {
          if (remote && e.dataTransfer.files.length) {
            e.preventDefault();
            if (!remote.busy) void files.add(e.dataTransfer.files);
          }
        }}
        onPaste={(e) => {
          if (remote && e.clipboardData.files.length) {
            e.preventDefault();
            if (!remote.busy) void files.add(e.clipboardData.files);
          }
        }}
        onSubmit={(e) => {
          e.preventDefault();
          if (!canSend || missing || remote?.busy || files.loading) return;
          if (remote) {
            remote.prepare(
              draft.trim() || "请查看这些附件并概括要点。",
              refs,
              () => {
                files.clear();
                setNewTopic(false);
                const sent = draft;
                link([]);
                write("");
                return () => {
                  setNewTopic(newTopic);
                  write(sent);
                  link(refs);
                };
              },
              files.media,
              { newTopic },
            );
            return;
          }
          save(appendEntry(entries, draft.trim(), refs, crypto.randomUUID()));
          link([]);
          write("");
        }}
      >
        <div className="composeContext">
          {remote && <DraftAttachments state={files} busy={remote.busy} />}
          <div className="chips">{refs.map((id) => chip(id, true))}</div>
        </div>
        {remote && <AttachmentPanel state={files} busy={remote.busy} />}
        <textarea
          aria-label="主会话输入"
          ref={field}
          value={draft}
          readOnly={remote?.busy && !pending}
          onKeyDown={(e) => {
            if (
              remote &&
              !pending &&
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              matchMedia("(pointer:fine)").matches
            ) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          onChange={(e) => write(e.target.value)}
          rows={2}
          maxLength={2000}
          placeholder={
            pending
              ? "可以先写下一条，回复完成后再发送…"
              : remote && newTopic
                ? "新话题，不带入之前的对话…"
                : remote && !refs.length && entries.length
                  ? "接着聊，或引用其他话题…"
                  : "写下问题，或引用之前的话题…"
          }
        />
        <div className="composeActions">
          <button type="button" aria-label="话题列表" onClick={() => open()}>
            <History size={17} />
            话题列表
          </button>
          {remote && !refs.length && (
            <button
              className="newTopic"
              type="button"
              aria-pressed={newTopic}
              title="本次不带入之前的对话，发送后接续新话题"
              onClick={() => {
                setNewTopic((v) => !v);
                field.current?.focus();
              }}
            >
              {newTopic && <Check size={14} />}新话题
            </button>
          )}
          <button
            type="submit"
            aria-label={remote ? (remote.busy ? "处理中" : "发送") : "本地发送"}
            disabled={!canSend || missing || remote?.busy || files.loading}
          >
            {remote ? (remote.busy ? "处理中" : "发送") : "本地发送"}{" "}
            <ArrowUp size={17} />
          </button>
        </div>
      </form>
      {remote && (
        <p className="attachmentHint">
          问题交给远程 Codex。同话题可读取有效附件，脚本离线执行。上传草稿暂存
          30 分钟。
        </p>
      )}
      <p className="chatNote" role={missing ? "alert" : undefined}>
        {missing
          ? "请先移除已失效的引用。"
          : remote
            ? "默认接续最近完成的话题，最多带入 8 条消息。可引用旧话题或另起新话题。"
            : "仅记录在本机，尚未接入 AI。请使用测试内容。"}
      </p>
      <dialog ref={dialog} aria-labelledby="refTitle" className="refDialog">
        <button
          className="close"
          aria-label="关闭"
          onClick={() => dialog.current?.close()}
        >
          <X size={18} />
        </button>
        <h2 id="refTitle">{preview ? "引用原文" : "话题列表"}</h2>
        {preview ? (
          <>
            <Body item={preview} />
            <Files items={preview.files} />
            {choose(preview)}
          </>
        ) : (
          <>
            <label className="search">
              <Search size={18} />
              <input
                aria-label="搜索话题"
                value={query}
                onChange={(e) => {
                  focusTopic(undefined);
                  search(e.target.value);
                }}
                placeholder="搜索话题或原文"
              />
            </label>
            <p>展开话题，选择要带回主会话的原文。</p>
            {!results.length && (
              <p>
                {entries.length ? "没有找到匹配的记录。" : "主会话还没有记录。"}
              </p>
            )}
            {results.map((items) => (
              <details
                key={items[0].topic}
                open={topic || query.trim() ? true : undefined}
              >
                <summary>
                  {titleOf(items[0].text)} <small>· {items.length} 条</small>
                </summary>
                {items.map((m) => (
                  <div key={m.id} className="quoteRow">
                    <Body item={m} />
                    <Files items={m.files} />
                    {choose(m)}
                  </div>
                ))}
              </details>
            ))}
          </>
        )}
      </dialog>
    </div>
  );
}
