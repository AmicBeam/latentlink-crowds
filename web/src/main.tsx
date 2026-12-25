import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronRight,
  CirclePause,
  Compass,
  Focus,
  Layers,
  Link2,
  MessagesSquare,
  ListFilter,
  Play,
  Plus,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  discover,
  empty,
  example,
  parseTags,
  remove,
  type Item,
  type Link,
  type Workspace,
} from "./model";
import { Live } from "./live";
import { Conversation } from "./conversation";
import "./style.css";
import "./conversation.css";
import "./workbench.css";
import "./mobile.css";

const store = "latentlink.local-demo.v1";
const tabs = ["发现", "对话", "关注", "材料", "偏好"] as const;
type Tab = (typeof tabs)[number];
const icons = [Compass, MessagesSquare, Focus, Layers, Settings2];
const title = ["我的发现", "主会话", "关注的问题", "我的材料", "个人偏好"];
function initial(): Workspace {
  try {
    const raw = localStorage.getItem(store);
    if (raw) return { ...empty(), ...JSON.parse(raw) };
  } catch {
    /* storage may be unavailable */
  }
  return example();
}
function Tags({ item }: { item: Item }) {
  return (
    <div className="tags">
      {item.tags.map((t) => (
        <span key={t}>{t}</span>
      ))}
    </div>
  );
}
function App() {
  const [w, setW] = useState(initial);
  const [available, setAvailable] = useState(false);
  useEffect(() => {
    if (location.protocol === "file:") return;
    fetch("/api/status", { cache: "no-store" })
      .then(
        (r) =>
          r.ok &&
          r.headers.get("content-type")?.includes("application/json") &&
          setAvailable(true),
      )
      .catch(() => setAvailable(false));
  }, []);
  const [tab, go] = useState<Tab>("发现");
  const [panel, setPanel] = useState<
    "setup" | "goal" | "note" | "detail" | "reset" | null
  >(null);
  const [active, select] = useState<Link>();
  const [message, tell] = useState("");
  const [error, fail] = useState("");
  const dlg = useRef<HTMLDialogElement>(null);
  const links = discover(w);
  useEffect(() => {
    if (panel) dlg.current?.showModal();
    else dlg.current?.close();
    fail("");
  }, [panel]);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => tell(""), 3500);
    return () => clearTimeout(timer);
  }, [message]);
  function save(next: Workspace) {
    if (!next.sample) {
      try {
        localStorage.setItem(store, JSON.stringify(next));
      } catch {
        tell("本机存储不可用，改动仅在本页有效。");
      }
    }
    setW(next);
  }
  function change(t: Tab) {
    go(t);
    window.scrollTo(0, 0);
  }
  function detail(link: Link) {
    select(link);
    setPanel("detail");
  }
  function form(data: FormData) {
    if (panel === "setup") {
      const next = {
        ...(w.sample ? empty() : w),
        name: String(data.get("name")).trim(),
        detailed: data.get("depth") === "long",
        match: data.has("match"),
      };
      save(next);
      change("发现");
    } else {
      const text = String(data.get("text")).trim();
      const tags = parseTags(String(data.get("tags")));
      if (!text || !tags.length) return fail("请填写内容和至少一个标签。");
      const item = { text, tags, id: crypto.randomUUID() };
      const field = panel === "goal" ? "goals" : "notes";
      const next = { ...w, [field]: [item, ...w[field]] };
      const hits = discover(next).length - links.length;
      save(next);
      change(hits ? "发现" : field === "goals" ? "关注" : "材料");
      tell(
        hits
          ? "找到 " + hits + " 条新关联"
          : "已添加到" + (w.sample ? "示例空间" : "本机"),
      );
    }
    setPanel(null);
  }
  const addingGoal = panel === "goal";
  return (
    <>
      <header>
        <div className="bar">
          <button className="brand" onClick={() => change("发现")}>
            <img src="./mark.svg" alt="" />
            LatentLink <small>CROWDS</small>
          </button>
          <nav>
            {tabs.map((t, i) => {
              const I = icons[i];
              return (
                <button
                  key={t}
                  aria-current={tab === t ? "page" : undefined}
                  onClick={() => change(t)}
                >
                  <I size={19} />
                  {t}
                </button>
              );
            })}
          </nav>
          <button className="profile" onClick={() => setPanel("setup")}>
            <span>{w.sample ? "初始化个人空间" : w.name || "本机用户"}</span>
            <ChevronRight size={16} />
          </button>
        </div>
      </header>
      <main>
        {available && (
          <a className="liveLink" href="#try">
            进入 X 个人试用 <ArrowUpRight size={15} />
          </a>
        )}
        <div className="label">
          <i />
          {w.sample ? "示例空间 · 合成材料" : "个人空间 · 仅本机"}
          <span> / </span> {w.match ? "标签匹配已开启" : "匹配已暂停"}
        </div>
        <div className="heading">
          <h1>{title[tabs.indexOf(tab)]}</h1>
          {tab !== "偏好" && tab !== "对话" && (
            <button
              className="solid"
              onClick={() => setPanel(tab === "关注" ? "goal" : "note")}
            >
              <Plus size={18} />
              {tab === "关注" ? "添加关注" : "添加材料"}
            </button>
          )}
        </div>
        <Conversation
          key={w.sample ? "example" : "personal"}
          visible={tab === "对话"}
          entries={w.entries}
          save={(entries) => save({ ...w, entries })}
        />
        {tab === "发现" && (
          <>
            {links.length > 0 ? (
              links.map((link, i) => {
                const featured = i === 0;
                const device = link.key === "buy/a",
                  subtitles = link.key === "sub/b";
                return (
                  <article
                    key={link.key}
                    className={featured ? "hero" : "result"}
                  >
                    {featured && <img src="./orbit.svg" alt="" />}
                    <section>
                      <div className="eyebrow">
                        <Sparkles size={16} />
                        {device
                          ? "认知更新"
                          : subtitles
                            ? "流程优化"
                            : "待核实的关联"}{" "}
                        <span> / </span> {link.goal.tags.length} 个条件匹配
                      </div>
                      <h2>
                        {device
                          ? "旧款 A 有了独立实测"
                          : subtitles
                            ? "改字幕时，可以保留时间轴"
                            : link.goal.text}
                      </h2>
                      {w.detailed && (
                        <p>
                          {device
                            ? "系统 3.2 下，单屏运行两小时未中断。多屏表现仍待验证。"
                            : subtitles
                              ? "按序号替换文字，试试省去重新对齐的步骤。"
                              : link.note.text}
                        </p>
                      )}
                      <button className="action" onClick={() => detail(link)}>
                        查看依据 <ArrowUpRight size={17} />
                      </button>
                    </section>
                  </article>
                );
              })
            ) : (
              <section className="box">
                <Link2 />
                <h2>{w.match ? "还没有匹配的材料" : "本地匹配已暂停"}</h2>
                <p>
                  {w.match
                    ? "先写下一个待解决的问题，再添加带相同标签的材料。只有全部条件吻合才会列出线索。"
                    : "可以继续整理问题和材料。启用后，系统会在本机按标签重新匹配。"}
                </p>
                <button
                  className="action"
                  onClick={() =>
                    setPanel(
                      !w.match ? "setup" : w.goals.length ? "note" : "goal",
                    )
                  }
                >
                  {!w.match
                    ? "设置偏好"
                    : w.goals.length
                      ? "添加材料"
                      : "添加关注"}
                  <ArrowRight size={16} />
                </button>
              </section>
            )}
            <div className="sub">
              <h3>正在关注</h3>
              <button onClick={() => change("关注")}>
                全部关注 <ArrowRight size={16} />
              </button>
            </div>
            <div className="list">
              {w.goals
                .filter((g) => !g.paused)
                .slice(0, 3)
                .map((g) => (
                  <button
                    className="row"
                    key={g.id}
                    onClick={() => change("关注")}
                  >
                    <Focus size={18} />
                    <span>{g.text}</span>
                    <ChevronRight size={16} />
                  </button>
                ))}
              <button className="row add" onClick={() => setPanel("goal")}>
                <Plus size={18} />
                添加关注
              </button>
            </div>
          </>
        )}
        {(tab === "关注" || tab === "材料") && (
          <>
            <p>
              {tab === "关注"
                ? "每个问题的标签都是必需条件。暂停后，相应线索会从发现页移除。"
                : "材料的标签完全覆盖关注条件时，会在发现页生成一条待核实的线索。"}
            </p>
            {(tab === "关注" ? w.goals : w.notes).map((item) => (
              <section className="box" key={item.id}>
                <p className="copy">{item.text}</p>
                <Tags item={item} />
                <div className="actions">
                  {tab === "关注" && (
                    <button
                      onClick={() =>
                        save({
                          ...w,
                          goals: w.goals.map((g) =>
                            g.id === item.id ? { ...g, paused: !g.paused } : g,
                          ),
                        })
                      }
                    >
                      {item.paused ? (
                        <Play size={16} />
                      ) : (
                        <CirclePause size={16} />
                      )}
                      {item.paused ? "恢复" : "暂停"}
                    </button>
                  )}
                  <button
                    onClick={() => {
                      if (confirm("删除这条记录和相关线索？"))
                        save(remove(w, item.id));
                    }}
                  >
                    <Trash2 size={16} />
                    删除
                  </button>
                </div>
              </section>
            ))}
            {!(tab === "关注" ? w.goals : w.notes).length && (
              <div className="box">暂无记录</div>
            )}
          </>
        )}
        {tab === "偏好" && (
          <section className="box">
            <ListFilter />
            <h2>{w.sample ? "体验示例" : w.name || "本机用户"}</h2>
            <p>
              {w.detailed ? "展示摘要与依据" : "仅展示标题与依据入口"} ·{" "}
              {w.match ? "允许本机按标签匹配" : "已暂停匹配"}
            </p>
            <p>
              此原型不发送消息、不调用模型、不联网查询。示例中的改动刷新后重置。初始化后，内容以明文保存在当前浏览器，请仅用测试材料。
            </p>
            <div className="actions">
              <button className="solid" onClick={() => setPanel("setup")}>
                {w.sample ? "初始化个人空间" : "修改偏好"}
              </button>
              {!!w.hidden.length && (
                <button onClick={() => save({ ...w, hidden: [] })}>
                  恢复已隐藏线索
                </button>
              )}
              <button onClick={() => setPanel("reset")}>清空并返回示例</button>
            </div>
          </section>
        )}
        <footer>LatentLink CROWDS　 /　 本地交互原型 · 未连接 AI</footer>
      </main>
      <dialog
        ref={dlg}
        onCancel={() => setPanel(null)}
        aria-labelledby="panelTitle"
      >
        <button
          className="close"
          aria-label="关闭"
          onClick={() => setPanel(null)}
        >
          <X size={19} />
        </button>
        {panel === "detail" && active && (
          <>
            <div className="eyebrow">
              <Link2 size={17} />
              本地关联
            </div>
            <h2 id="panelTitle">这条发现从何而来？</h2>
            <h4>关注的问题</h4>
            <p className="copy">{active.goal.text}</p>
            <h4>材料原文</h4>
            <p className="copy">{active.note.text}</p>
            <Tags item={active.goal} />
            <p>这些标签在两条记录中完全匹配。结论仍需你核实。</p>
            <div className="actions">
              <button
                className="solid"
                onClick={() => {
                  save({ ...w, hidden: [...w.hidden, active.key] });
                  setPanel(null);
                  tell("已隐藏这条线索，可在偏好中恢复");
                }}
              >
                <Check size={17} />
                已知，隐藏
              </button>
              <button
                onClick={() => {
                  change("关注");
                  setPanel(null);
                }}
              >
                管理关注
              </button>
            </div>
          </>
        )}
        {panel === "setup" && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              form(new FormData(e.currentTarget));
            }}
          >
            <div className="eyebrow">
              <Settings2 size={17} />
              本机设置
            </div>
            <h2 id="panelTitle">{w.sample ? "初始化个人空间" : "修改偏好"}</h2>
            <label>
              怎么称呼你（可选）
              <input
                name="name"
                maxLength={16}
                defaultValue={w.name}
                placeholder="本机用户"
              />
            </label>
            <label>
              发现页的信息量
              <select name="depth" defaultValue={w.detailed ? "long" : "short"}>
                <option value="long">标题与摘要</option>
                <option value="short">只看标题</option>
              </select>
            </label>
            <label className="inline">
              <input
                type="checkbox"
                name="match"
                defaultChecked={!w.sample && w.match}
              />
              允许在本机匹配问题和材料
            </label>
            <p>
              {w.sample ? "从空白空间开始，示例不会导入。" : ""}
              记录以明文存入当前浏览器，可在偏好中清空。请勿输入隐私或密钥。
            </p>
            <button className="solid">
              {w.sample ? "创建本机空间" : "保存偏好"}
              <ArrowRight size={17} />
            </button>
          </form>
        )}
        {(panel === "note" || addingGoal) && (
          <form
            key={panel}
            onSubmit={(e) => {
              e.preventDefault();
              form(new FormData(e.currentTarget));
            }}
          >
            <div className="eyebrow">
              <BookOpen size={17} />
              {w.sample ? "示例空间 · 刷新后重置" : "个人空间 · 仅本机"}
            </div>
            <h2 id="panelTitle">{addingGoal ? "添加关注" : "添加材料"}</h2>
            <label>
              {addingGoal ? "你想解决什么问题？" : "材料原文"}
              <textarea
                required
                name="text"
                maxLength={1000}
                rows={4}
                placeholder={
                  addingGoal
                    ? "例如，哪种工具可以离线整理笔记？"
                    : "请使用合成测试材料"
                }
              />
            </label>
            <label>
              {addingGoal ? "必需条件" : "材料标签"}
              <input
                required
                name="tags"
                maxLength={130}
                placeholder="离线、笔记"
              />
            </label>
            <p>
              用逗号或顿号分隔。
              {w.match
                ? "匹配时会忽略英文字母大小写。"
                : "当前匹配已暂停，可在偏好开启。"}
            </p>
            {error && <p role="alert">{error}</p>}
            <button className="solid">
              保存
              <Check size={17} />
            </button>
          </form>
        )}
        {panel === "reset" && (
          <>
            <h2 id="panelTitle">清空本机空间？</h2>
            <p>个人偏好、主会话、问题和材料都将移除，操作无法撤销。</p>
            <button
              className="solid"
              onClick={() => {
                try {
                  localStorage.removeItem(store);
                } catch {
                  tell("存储不可用，无法确认清除");
                  return;
                }
                setW(example());
                setPanel(null);
                change("发现");
              }}
            >
              确认清空
            </button>
          </>
        )}
      </dialog>
      {message && <div role="status">{message}</div>}
    </>
  );
}
if (!location.hash && location.protocol === "https:") {
  void fetch("/api/status", { cache: "no-store" })
    .then(async (r) => {
      if (r.ok && (await r.json()).authorized && !location.hash)
        location.replace("#try");
    })
    .catch(() => {}); // Keep the local example usable offline.
}
window.addEventListener("hashchange", () => location.reload());
createRoot(document.getElementById("root")!).render(
  location.hash === "#try" && location.protocol !== "file:" ? (
    <Live />
  ) : (
    <App />
  ),
);

if (
  import.meta.env.PROD &&
  location.protocol !== "file:" &&
  "serviceWorker" in navigator
) {
  navigator.serviceWorker
    .register("./sw.js")
    .catch(() => console.warn("离线资源不可用"));
}
