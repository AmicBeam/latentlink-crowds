import { useState } from "react";
import {
  ArrowDown,
  ArrowUpRight,
  BookOpen,
  Boxes,
  ChevronRight,
  Compass,
  Hash,
  MessageSquareQuote,
  Search,
  Settings2,
  ShieldCheck,
} from "lucide-react";
import type { Entry } from "./model";

export function TopicRail({
  habits,
  entries,
  open,
  latest,
  settings,
  linked,
  name,
}: {
  entries: Entry[];
  habits?: { topic: string; days: number; boost?: number }[];
  open: (topic?: string) => void;
  latest: () => void;
  settings: () => void;
  linked: boolean;
  name?: string;
}) {
  const [filter, search] = useState("");
  const topics = new Map<string, Entry[]>();
  for (const entry of entries) {
    const group = topics.get(entry.topic) ?? [];
    group.push(entry);
    topics.set(entry.topic, group);
  }
  const days = new Map(habits?.map((h) => [h.topic, h.days + (h.boost ?? 0)]));
  const matches = [...topics.values()]
    .reverse()
    .filter((g) =>
      g.some((m) => m.text.toLowerCase().includes(filter.toLowerCase().trim())),
    )
    .sort(
      (a, b) =>
        (days.get(b[0].topic) || 0) - (days.get(a[0].topic) || 0) ||
        (b.at(-1)?.created ?? 0) - (a.at(-1)?.created ?? 0),
    );
  return (
    <aside className="rail" aria-label="话题导航">
      <div className="railLogo">
        <img alt="" src="./mark.svg" />
        <div>
          LatentLink<small>C R O W D S</small>
        </div>
      </div>
      <button className="railActive" onClick={latest}>
        <MessageSquareQuote size={18} />
        主会话
        <ArrowDown size={15} />
      </button>
      <div className="railTitle">
        <span>话题索引</span>
        <button title="打开全部话题" onClick={() => open()}>
          <BookOpen size={16} />
        </button>
      </div>
      <label className="railFilter">
        <Search size={15} />
        <input
          placeholder="查找话题或内容"
          aria-label="查找话题或内容"
          value={filter}
          onChange={(e) => search(e.target.value)}
        />
      </label>
      <div className="railList">
        {matches.map((items) => (
          <button
            key={items[0].topic}
            onClick={() => open(items[0].topic)}
            title={items[0].text.slice(0, 90)}
          >
            <Hash size={15} />
            <span>{items[0].text}</span>
            <small>{items.length}</small>
            <ChevronRight size={14} />
          </button>
        ))}
        {!matches.length && (
          <div className="railBlank">
            <Boxes size={22} />
            {topics.size ? "没有匹配的话题" : "新问题会在这里形成话题"}
          </div>
        )}
      </div>
      <div className="railBottom">
        <a href="./#example">
          <Compass size={16} />
          本地示例
          <ArrowUpRight size={14} />
        </a>
        <button onClick={settings}>
          <Settings2 size={16} />
          飞书与设备
          <span className={linked ? "paired" : ""}>
            {linked ? "已绑定" : "管理"}
          </span>
        </button>
        <div className="railUser">
          <span>{Array.from(name || "我")[0]}</span>
          <div>
            <strong>{name || "个人空间"}</strong>
            <small>
              <ShieldCheck size={12} />
              仅本人访问
            </small>
          </div>
        </div>
      </div>
    </aside>
  );
}
