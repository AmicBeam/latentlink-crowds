export type Item = {
  id: string;
  text: string;
  tags: string[];
  paused?: boolean;
};
export type Activity = {
  kind: "stage" | "update" | "tool" | "writing" | "done";
  text: string;
  ms: number;
};
export type Attachment = {
  id: string;
  name: string;
  size: number;
  expires: number;
  image: number;
  expired: number;
  cut: number;
  body?: string;
};
export type Entry = {
  retired?: boolean;
  files?: Attachment[];
  activity?: Activity[];
  id: string;
  topic: string;
  text: string;
  refs: string[];
  label?: string;
  role?: "user" | "assistant";
  created?: number;
};

export function appendEntry(
  history: Entry[],
  text: string,
  refs: string[],
  id: string,
): Entry[] {
  const unique = [...new Set(refs)];
  const topics = new Set(
    unique.map((ref) => {
      const original = history.find((m) => m.id === ref);
      if (!original) throw new Error("引用已失效");
      return original.topic;
    }),
  );
  // A comparison across topics must not rewrite either original topic.
  const topic = topics.size === 1 ? [...topics][0] : id;
  return [...history, { id, topic, text, refs: unique }];
}

export type Workspace = {
  entries: Entry[];
  sample: boolean;
  match: boolean;
  detailed: boolean;
  name: string;
  goals: Item[];
  notes: Item[];
  hidden: string[];
};
export type Link = { goal: Item; note: Item; key: string };
export const empty = (): Workspace => ({
  sample: false,
  match: false,
  detailed: true,
  name: "",
  entries: [],
  goals: [],
  notes: [],
  hidden: [],
});
export function example(): Workspace {
  return {
    ...empty(),
    sample: true,
    entries: [
      {
        id: "quote",
        topic: "quote",
        text: "报价有两个方案，按月付或按年付。先把部署费单列。",
        label: "昨天 10:15",
        refs: [],
      },
      {
        id: "game",
        topic: "game",
        text: "配装也有两套，第一套偏输出，第二套偏续航。",
        label: "昨天 20:36",
        refs: [],
      },
      {
        id: "extra",
        topic: "quote",
        text: "年付需要再确认首年的预算。",
        label: "今天 09:10",
        refs: ["quote"],
      },
    ],
    match: true,
    goals: [
      {
        id: "buy",
        text: "旧款 A 升到系统 3.2 后还能稳定使用吗？想看独立实测再决定是否购买。",
        tags: ["旧款 A", "系统 3.2", "独立实测"],
      },
      {
        id: "sub",
        text: "每次改完字幕都要重排时间轴，能少做一步吗？",
        tags: ["字幕", "时间轴"],
      },
      {
        id: "train",
        text: "等下个月的夜间列车开放预订。",
        tags: ["夜间列车", "开放预订"],
      },
    ],
    notes: [
      {
        id: "a",
        text: "独立评测记录 · 旧款 A 升级系统 3.2 后，单屏连续运行两小时未中断。未测试多屏。",
        tags: ["旧款 A", "系统 3.2", "独立实测"],
      },
      {
        id: "b",
        text: "剪辑笔记 · 按原字幕序号替换文字，可以保留原来的时间轴。合并行时还需手动检查。",
        tags: ["字幕", "时间轴", "剪辑"],
      },
      {
        id: "pro",
        text: "此前的评测只使用了 A Pro，无法说明旧款的表现。",
        tags: ["A Pro", "系统 3.2", "独立实测"],
      },
    ],
  };
}
export function parseTags(input: string) {
  return [
    ...new Set(
      input
        .normalize("NFKC")
        .split(/[,、\n]/)
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean),
    ),
  ];
}
// This UI exercise compares explicit labels. It cannot establish truth from text.
export function discover(w: Workspace): Link[] {
  if (!w.match) return [];
  return w.goals
    .filter((g) => !g.paused && g.tags.length)
    .flatMap((goal) =>
      w.notes.flatMap((note) => {
        const key = goal.id + "/" + note.id;
        const labels = new Set(note.tags.map((t) => t.toLowerCase()));
        return !w.hidden.includes(key) &&
          goal.tags.every((t) => labels.has(t.toLowerCase()))
          ? [{ goal, note, key }]
          : [];
      }),
    );
}
export function remove(w: Workspace, id: string): Workspace {
  return {
    ...w,
    goals: w.goals.filter((x) => x.id !== id),
    notes: w.notes.filter((x) => x.id !== id),
    hidden: w.hidden.filter((k) => !k.split("/").includes(id)),
  };
}
