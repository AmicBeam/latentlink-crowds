import { useEffect, useRef, useState } from "react";
import {
  Brain,
  FolderOpen,
  Info,
  MessageSquare,
  RefreshCw,
  Settings2,
  X,
} from "lucide-react";

const pages = {
  chat: { name: "主会话", icon: MessageSquare },
  memory: { name: "记忆", icon: Brain },
  files: { name: "附件", icon: FolderOpen },
  settings: { name: "设置", icon: Settings2 },
};
export type MobilePage = keyof typeof pages;

export function useMobileDesk(active: boolean) {
  const desk = useRef<HTMLDivElement>(null);
  const [mobile, setMobile] = useState(
    () => !matchMedia("(min-width: 980px)").matches,
  );
  useEffect(() => {
    const query = matchMedia("(min-width: 980px)");
    const resize = () => setMobile(!query.matches);
    query.addEventListener("change", resize);
    return () => query.removeEventListener("change", resize);
  }, []);
  useEffect(() => {
    const el = desk.current;
    const viewport = window.visualViewport;
    if (!active || !mobile || !el || !viewport) return;
    // Some mobile browsers shrink only the visual viewport for the keyboard.
    const sync = () => {
      if (viewport.scale !== 1) return;
      el.style.setProperty("--screen-height", viewport.height + "px");
      el.style.setProperty("--screen-top", viewport.offsetTop + "px");
      el.toggleAttribute(
        "data-keyboard",
        window.innerHeight - viewport.height > 110,
      );
    };
    sync();
    viewport.addEventListener("resize", sync);
    viewport.addEventListener("scroll", sync);
    return () => {
      viewport.removeEventListener("resize", sync);
      viewport.removeEventListener("scroll", sync);
      el.removeAttribute("data-keyboard");
      el.style.removeProperty("--screen-height");
      el.style.removeProperty("--screen-top");
    };
  }, [active, mobile]);
  return { mobile, desk };
}

export function MobileHeader({
  page,
  busy,
  pending,
  refresh,
}: {
  page: MobilePage;
  busy: boolean;
  pending: boolean;
  refresh: () => void;
}) {
  const info = useRef<HTMLDialogElement>(null);
  return (
    <div className="mobileHeader">
      <img src="./mark.svg" alt="LatentLink" width="30" height="30" />
      <h1>{pages[page].name}</h1>
      {(page === "chat" || pending) && (
        <span className="engine">
          <i />
          {pending ? "正在回复" : "Codex"}
        </span>
      )}
      <button aria-label="使用说明" onClick={() => info.current?.showModal()}>
        <Info size={20} />
      </button>
      <button aria-label="刷新" onClick={refresh} disabled={busy}>
        <RefreshCw size={19} />
      </button>
      <dialog ref={info} aria-label="使用说明">
        <button
          className="close"
          aria-label="关闭说明"
          onClick={() => info.current?.close()}
        >
          <X size={18} />
        </button>
        <h2>使用说明</h2>
        <p>
          主会话默认接续最近完成的话题，最多带入 8
          条消息。点「话题列表」引用旧记录，点「新话题」单独开始。
        </p>
        <p>
          问题交给远程 Codex，脚本离线执行。同话题可读取有效附件，上传草稿暂存
          30 分钟。
        </p>
        <a href="./#example">打开本地示例</a>
      </dialog>
    </div>
  );
}

export function MobileNav({
  page,
  select,
  selected,
}: {
  page: MobilePage;
  select: (page: MobilePage) => void;
  selected: number;
}) {
  return (
    <nav className="mobileNav" aria-label="工作台导航">
      {(Object.keys(pages) as MobilePage[]).map((id) => {
        const { name, icon: Icon } = pages[id];
        return (
          <button
            key={id}
            aria-current={page === id ? "page" : undefined}
            aria-label={"打开" + name}
            onClick={() => select(id)}
          >
            <Icon size={21} />
            {name}
            {id === "memory" && selected > 0 && <span>{selected}</span>}
          </button>
        );
      })}
    </nav>
  );
}
