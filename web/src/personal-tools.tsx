import { useState, useEffect, useRef } from "react";

const types = {
  skill: "Skill · SKILL.md",
  python: "CLI · Python",
  sh: "CLI · Shell",
  github: "GitHub · 只读凭据",
};
type Kind = keyof typeof types;
type Tool = { name: string; kind: Kind };
export function PersonalTools({
  api,
  disabled,
}: {
  api: <T>(path: string, data?: unknown) => Promise<T>;
  disabled: boolean;
}) {
  const [kind, select] = useState<Kind>("skill");
  const [tools, list] = useState<Tool[]>([]);
  const [status, report] = useState("");
  const [pending, wait] = useState(false);
  const [open, expand] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const github = kind === "github";
  const busy = disabled || pending;
  const reload = async () => list(await api<Tool[]>("tools"));
  useEffect(() => {
    if (open) void reload().catch(() => report("个人工具暂不可用"));
  }, [open]);
  async function save(tool: Tool, remove = false) {
    if (busy) return;
    const content = form.current?.elements.namedItem(
      "content",
    ) as HTMLInputElement;
    const data = remove ? tool : { ...tool, content: content.value };
    if (github && content) content.value = "";
    report("");
    wait(true);
    try {
      await api(remove ? "tools/remove" : "tools", data);
      form.current?.reset();
      await reload();
      report(remove ? "已移除" : "已保存，从下一轮起可用。");
    } catch (e) {
      report(e instanceof Error ? e.message : "操作失败");
    } finally {
      wait(false);
    }
  }
  return (
    <details
      className="connection toolSettings"
      onToggle={(e) => expand(e.currentTarget.open)}
    >
      <summary>个人工具与凭据</summary>
      {open && (
        <>
          <p>仅在本人空间启用。脚本离线运行，同话题未过期的附件可再次读取。</p>
          {tools.map((tool) => (
            <div className="installed" key={tool.name}>
              <div>
                <strong>{tool.name}</strong>
                <small>{types[tool.kind]}</small>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (
                    confirm(
                      "移除 " + tool.name + "？已有的回答和生成文件会保留。",
                    )
                  )
                    void save(tool, true);
                }}
              >
                移除
              </button>
            </div>
          ))}
          <label>
            添加工具
            <select
              value={kind}
              disabled={busy}
              onChange={(e) => {
                select(e.target.value as Kind);
                report("");
              }}
            >
              {(Object.keys(types) as Kind[]).map((k) => (
                <option value={k} key={k}>
                  {types[k]}
                </option>
              ))}
            </select>
          </label>
          <form
            key={kind}
            autoComplete="off"
            ref={form}
            onSubmit={(e) => {
              e.preventDefault();
              const name = (
                e.currentTarget.elements.namedItem(
                  "toolName",
                ) as HTMLInputElement
              ).value.trim();
              void save({ kind, name });
            }}
          >
            <label>
              {github ? "限定仓库" : "工具名"}
              <input
                name="toolName"
                required
                maxLength={github ? 140 : 40}
                autoCapitalize="none"
                spellCheck={false}
                placeholder={github ? "owner/repo" : "小写字母开头，如 report"}
              />
            </label>
            {github ? (
              <>
                <p>
                  公开仓库无需令牌。请只使用限定该仓库、仅有内容读取权限的令牌。凭据加密保存，仅用于
                  GitHub 接口。移除后仍需在 GitHub 撤销原令牌。
                </p>
                <label>
                  GitHub Token
                  <input
                    type="password"
                    autoComplete="off"
                    name="content"
                    maxLength={256}
                    required
                  />
                </label>
              </>
            ) : (
              <>
                <label>
                  {kind === "skill" ? "SKILL.md 正文" : "脚本源码"}
                  <textarea
                    name="content"
                    rows={6}
                    required
                    spellCheck={false}
                    maxLength={18000}
                  />
                </label>
                <p>
                  {kind === "skill"
                    ? "X 可按名称读取这份说明。"
                    : "X 可通过 /commands/工具名 调用脚本。"}
                  只添加可信内容。正文以明文保存，可能发给模型，请勿包含密钥。
                </p>
              </>
            )}
            <button className="solid" type="submit" disabled={busy}>
              保存并启用
            </button>
          </form>
          {status && <small role="status">{status}</small>}
        </>
      )}
    </details>
  );
}
