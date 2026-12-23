import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Sparkles } from "lucide-react";
import "./introduction.css";

const defaults = {
  name: "",
  background: "",
  intent: "",
  goal: "",
  detail: "",
  language: "跟随提问",
  length: "适中",
  evidence: "按需说明",
};
export type Profile = typeof defaults;
export type Intro = {
  revision: number;
  state: "new" | "saved" | "skipped";
  profile: Profile | null;
};
const prompts: Record<string, string> = {
  做决定: "什么条件会让你改变选择？",
  探索新想法: "你最想验证的猜想是什么？",
  改善流程: "哪一步最花时间，或者总得反复做？",
  解决问题: "已经试过什么，卡在了哪一步？",
};
const labels: Record<keyof Profile, string> = {
  name: "称呼",
  background: "日常与兴趣",
  intent: "帮助方向",
  goal: "近期目标",
  detail: "补充条件",
  language: "语言",
  length: "篇幅",
  evidence: "依据",
};

type Props = {
  intro: Intro;
  busy: boolean;
  error: string;
  save: (p: Profile | null) => void;
  cancel: () => void;
  ask: (goal: string, receive: (question: string) => void) => void;
};
export function Introduction({ intro, busy, error, save, cancel, ask }: Props) {
  const [step, go] = useState(0);
  const [draft, change] = useState(intro.profile ?? defaults);
  const [follow, setFollow] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    title.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [step]);
  function edit(key: keyof Profile, value: string) {
    if (key === "goal" || key === "intent") setFollow("");
    change({ ...draft, [key]: value });
  }
  const items = (Object.keys(labels) as (keyof Profile)[]).filter((k) =>
    draft[k].trim(),
  );
  function pick(key: "language" | "length" | "evidence", options: string[]) {
    return (
      <label>
        {labels[key]}
        <select value={draft[key]} onChange={(e) => edit(key, e.target.value)}>
          {options.map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
      </label>
    );
  }
  const first = intro.state === "new";
  return (
    <section className="intro">
      <div className="introHead">
        <span>让 X 了解你　{step + 1} / 4</span>
        <button disabled={busy} onClick={first ? () => save(null) : cancel}>
          {first ? "跳过，直接开始" : "取消修改"}
        </button>
      </div>
      <div className="steps" aria-hidden>
        {[0, 1, 2, 3].map((n) => (
          <i key={n} className={n <= step ? "done" : ""} />
        ))}
      </div>
      <div className="box">
        <div className="introTitle">
          <div>
            <strong>
              {["从一件事开始", "补充一点背景", "交流偏好", "保存前确认"][step]}
            </strong>
            <h1 ref={title} tabIndex={-1}>
              {
                [
                  "最近想解决什么？",
                  "还有哪些关键条件？",
                  "怎样回答对你更有用？",
                  "这是我对你的了解",
                ][step]
              }
            </h1>
          </div>
          {step === 0 && <img src="./orbit.svg" alt="" />}
        </div>
        <fieldset disabled={busy}>
          {step === 0 && (
            <>
              <p>我是 X。说一件最近在想的事就好，后面的问题都可以跳过。</p>
              <div className="intents">
                {Object.keys(prompts).map((k) => (
                  <button
                    key={k}
                    aria-pressed={draft.intent === k}
                    onClick={() => edit("intent", draft.intent === k ? "" : k)}
                  >
                    {k}
                  </button>
                ))}
              </div>
              <textarea
                aria-label="近期目标"
                rows={4}
                maxLength={600}
                value={draft.goal}
                onChange={(e) => edit("goal", e.target.value)}
                placeholder="比如，我想做一款个人助手，还没想清楚第一个用户为什么会留下来。"
              />
              <small>草稿不会自动保存。请勿填写密钥或敏感信息。</small>
            </>
          )}
          {step === 1 && (
            <>
              {draft.goal.trim() && <p className="story">{draft.goal}</p>}
              <label>
                <span aria-live="polite">
                  {follow ||
                    prompts[draft.intent] ||
                    "哪些条件或限制会影响你的判断？"}
                </span>
                <textarea
                  aria-label="补充条件"
                  rows={3}
                  maxLength={600}
                  value={draft.detail}
                  onChange={(e) => edit("detail", e.target.value)}
                  placeholder="比如，每周只有两小时，想先找到最省时间的办法。"
                />
              </label>
              {draft.goal.trim() && !follow && (
                <div className="probe">
                  <small>
                    可选 · 只把上面的近期目标交给远程
                    Codex，消耗一次推理。追问不会写入个人资料。
                  </small>
                  <button onClick={() => ask(draft.goal, setFollow)}>
                    <Sparkles size={15} />
                    {busy ? "正在思考…" : "允许发送目标，让 X 追问一句"}
                  </button>
                </div>
              )}
              <label>
                平时在做什么？还有哪些兴趣或经验？
                <textarea
                  aria-label="日常与兴趣"
                  rows={3}
                  maxLength={600}
                  value={draft.background}
                  onChange={(e) => edit("background", e.target.value)}
                  placeholder="比如，我做产品设计，周末学摄影，熟悉视频剪辑。"
                />
              </label>
            </>
          )}
          {step === 2 && (
            <>
              <label>
                希望我怎么称呼你？
                <input
                  maxLength={40}
                  value={draft.name}
                  onChange={(e) => edit("name", e.target.value)}
                  placeholder="可以留空"
                />
              </label>
              <div className="prefs">
                {pick("language", ["跟随提问", "简体中文", "English"])}
                {pick("length", ["简短", "适中", "详细"])}
              </div>
              {pick("evidence", ["按需说明", "列出依据与不确定性"])}
              <p>
                回答偏好会出现在发送预览里。称呼、目标和其他背景要在主会话单独勾选才会带入。
              </p>
            </>
          )}
          {step === 3 && (
            <>
              <dl>
                {items.map((k) => (
                  <div key={k}>
                    <dt>{labels[k]}</dt>
                    <dd>{draft[k]}</dd>
                  </div>
                ))}
              </dl>
              <p>
                确认后，这些内容会以明文保存在 X
                服务器上，已授权设备共享，随时可修改或删除。保存不会调用模型，也不会开启后台跟踪或通知。
              </p>
            </>
          )}
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <div className="introActions">
          {step > 0 ? (
            <button disabled={busy} onClick={() => go(step - 1)}>
              上一步
            </button>
          ) : (
            <small>全部选填</small>
          )}
          <button
            className="solid"
            disabled={busy}
            onClick={() => (step < 3 ? go(step + 1) : save(draft))}
          >
            {step === 3 ? (
              <>
                <Check size={16} />
                确认保存
              </>
            ) : (
              <>
                {step === 2 ? "查看我的资料" : "继续"}
                <ArrowRight size={16} />
              </>
            )}
          </button>
        </div>
      </div>
      {intro.profile && (
        <button
          className="clear"
          disabled={busy}
          onClick={() => {
            if (confirm("删除所有设备共享的个人资料？既有对话和记忆会保留。"))
              save(null);
          }}
        >
          删除个人资料
        </button>
      )}
    </section>
  );
}
