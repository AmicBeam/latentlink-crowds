import { memo, useEffect, useState } from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { Check, ChevronRight, Copy, LoaderCircle } from "lucide-react";
import type { Activity } from "./model";
import "./reply.css";

const plugins = [gfm];
export const Reply = memo(function Reply({ text }: { text: string }) {
  return (
    <div className="reply">
      <Markdown
        remarkPlugins={plugins}
        skipHtml
        components={{
          a: ({ href, children }) =>
            href && /^https?:\/\//i.test(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer nofollow">
                {children}
              </a>
            ) : (
              <>{children}</>
            ),
          img: ({ alt }) => <span>{alt || "图片"}</span>,
          table: ({ children }) => (
            <div className="tableScroll">
              <table>{children}</table>
            </div>
          ),
          input: ({ checked }) => (
            <span aria-label={checked ? "已完成" : "未完成"}>
              {checked ? "☑ " : "☐ "}
            </span>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  );
});

export function CopyReply({ text }: { text: string }) {
  const [label, set] = useState("复制");
  useEffect(() => {
    if (label === "复制") return;
    const id = setTimeout(() => set("复制"), 1900);
    return () => clearTimeout(id);
  }, [label]);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set("已复制");
        } catch {
          set("复制失败");
        }
      }}
    >
      {label === "已复制" ? <Check size={14} /> : <Copy size={14} />}
      {label}
    </button>
  );
}

export function Progress({
  steps,
  live = false,
}: {
  steps: Activity[];
  live?: boolean;
}) {
  const [start] = useState(() => Date.now());
  const [elapsed, set] = useState(0);
  useEffect(() => {
    if (!live) return;
    const id = setInterval(
      () => set(Math.floor((Date.now() - start) / 1000)),
      1000,
    );
    return () => clearInterval(id);
  }, [live, start]);
  const latest = steps.at(-1);
  const status =
    latest?.kind === "update" ? "X 更新了进度" : latest?.text || "正在连接";
  return (
    <details className="progress">
      <summary>
        {live ? (
          <LoaderCircle className="spinning" size={15} />
        ) : (
          <Check size={15} />
        )}
        <span aria-live="polite">{live ? status : "执行记录"}</span>
        <time>{live ? elapsed : ((latest?.ms ?? 0) / 1000).toFixed(1)} 秒</time>
        <ChevronRight size={14} />
      </summary>
      <ol>
        {steps.map((step, i) => (
          <li key={i}>
            <time>{(step.ms / 1000).toFixed(1)} s</time>
            <span>{step.text}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
