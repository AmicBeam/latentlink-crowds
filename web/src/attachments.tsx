import { useRef, useState } from "react";
import {
  Download,
  FileText,
  Paperclip,
  Trash2,
  X,
  FileOutput,
  Plus,
} from "lucide-react";
import type { Attachment } from "./model";
import "./attachments.css";

export type Media = { files: string[]; temporary: boolean; output: string };
const allowed =
  ".png,.jpg,.jpeg,.webp,.pdf,.docx,.txt,.md,.csv,.json,.log,.py,.sh,.ts,.js,.yaml,.yml,.xml,.html,.css,.sql,.toml,.srt";
const uploadExtensions = new Set(allowed.split(","));
function canReattach(name: string) {
  return uploadExtensions.has(name.slice(name.lastIndexOf(".")).toLowerCase());
}
export const formats: Record<string, string> = {
  "": "对话回复",
  md: "Markdown 文档",
  txt: "TXT 文本",
  csv: "CSV 表格",
  png: "PNG 图文卡片",
};
function size(n: number) {
  return n >= 1048576
    ? (n / 1048576).toFixed(1) + " MiB"
    : Math.max(1, Math.round(n / 1024)) + " KiB";
}
function path(file: Attachment) {
  return "/api/files/" + file.id;
}
async function request(url: string, options: RequestInit) {
  const response = await fetch(url, options);
  if (response.status === 401) location.reload();
  if (!response.ok)
    throw Error(
      (await response.json().catch(() => null))?.detail ||
        "附件操作失败，请检查网络和文件大小。",
    );
  return response.json();
}
async function remove(file: Attachment) {
  await request(path(file) + "/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
}

export function Files({
  items,
  onRemove,
  again,
  busy = false,
  refresh,
}: {
  items?: Attachment[];
  onRemove?: (file: Attachment) => void;
  again?: (file: Attachment) => void;
  busy?: boolean;
  refresh?: () => void;
}) {
  const dlg = useRef<HTMLDialogElement>(null);
  const [zoom, show] = useState<Attachment>();
  const [error, report] = useState("");
  if (!items?.length) return null;
  return (
    <div className="files">
      {items.map((f) => {
        const expired = f.expired || f.expires <= Date.now() / 1000;
        const url = path(f);
        return (
          <div className="file" key={f.id}>
            <div className="fileRow">
              {!expired && f.image ? (
                <button
                  type="button"
                  className="thumb"
                  aria-label={"预览 " + f.name}
                  onClick={() => {
                    show(f);
                    dlg.current?.showModal();
                  }}
                >
                  <img
                    loading="lazy"
                    src={url + "?preview=true"}
                    alt={f.name}
                  />
                </button>
              ) : (
                <FileText size={22} />
              )}
              <div className="fileName">
                <strong>{f.name}</strong>
                <small>
                  {size(f.size)} ·{" "}
                  {expired
                    ? "已过期或移除"
                    : onRemove
                      ? f.image
                        ? "待发送图片"
                        : "待发送正文"
                      : new Date(f.expires * 1000).toLocaleDateString("zh-CN") +
                        " 到期"}
                </small>
              </div>
              {!expired && !onRemove && (
                <a
                  href={url}
                  download={f.name}
                  title="下载原件"
                  aria-label={"下载 " + f.name}
                >
                  <Download size={18} />
                </a>
              )}
              {onRemove && (
                <button
                  type="button"
                  aria-label={"移除 " + f.name}
                  disabled={busy}
                  onClick={() => onRemove(f)}
                >
                  <X size={17} />
                </button>
              )}
              {!expired && again && canReattach(f.name) && (
                <button
                  type="button"
                  title="再次附加到输入框"
                  aria-label={"再次附加 " + f.name}
                  disabled={busy}
                  onClick={() => again(f)}
                >
                  <Plus size={16} />
                </button>
              )}
              {!expired && refresh && (
                <button
                  type="button"
                  disabled={busy}
                  aria-label={"删除 " + f.name}
                  onClick={async () => {
                    if (
                      !confirm(
                        "删除所有设备上这份附件的服务器副本？消息和已经引用过的内容会保留。",
                      )
                    )
                      return;
                    try {
                      await remove(f);
                      refresh();
                    } catch {
                      report("删除失败，请刷新后重试。");
                    }
                  }}
                >
                  <Trash2 size={16} />
                </button>
              )}
            </div>
            {!!f.cut && !expired && (
              <small className="cut">正文已截断，仅使用前 12,000 字。</small>
            )}
            {onRemove && f.body && (
              <details>
                <summary>检查提取的正文</summary>
                <pre>{f.body}</pre>
              </details>
            )}
          </div>
        );
      })}
      {error && <p role="alert">{error}</p>}
      <dialog
        className="lightbox"
        ref={dlg}
        aria-label="图片预览"
        onClose={() => show(undefined)}
      >
        <button
          type="button"
          className="close"
          aria-label="关闭图片"
          onClick={() => dlg.current?.close()}
        >
          <X size={18} />
        </button>
        {zoom && <img src={path(zoom) + "?preview=true"} alt={zoom.name} />}
      </dialog>
    </div>
  );
}

export function useFiles() {
  const [items, set] = useState<Attachment[]>([]);
  const [temporary, keep] = useState(false);
  const [output, format] = useState("");
  const [error, report] = useState("");
  const [loading, wait] = useState(false);
  const locked = useRef(false);
  async function add(files: FileList) {
    if (locked.current || !files.length) return;
    const batch = Array.from(files);
    if (
      items.length + batch.length > 4 ||
      batch.some((f) => !f.size || f.size > 8 * 1024 ** 2) ||
      [...items, ...batch].reduce((s, f) => s + f.size, 0) > 16 * 1024 ** 2
    ) {
      report("最多 4 份，单份非空且不超过 8 MiB，合计最多 16 MiB。");
      return;
    }
    report("");
    locked.current = true;
    wait(true);
    try {
      for (const file of batch) {
        const data = await request("/api/files", {
          method: "POST",
          headers: {
            "Content-Type": "application/octet-stream",
            "X-File-Name": encodeURIComponent(file.name),
          },
          body: file,
        });
        set((prev) => [...prev, data]);
      }
    } catch (e) {
      report(e instanceof Error ? e.message : "上传失败");
    } finally {
      locked.current = false;
      wait(false);
    }
  }
  async function again(file: Attachment) {
    if (locked.current) return;
    if (
      items.length >= 4 ||
      items.reduce((s, f) => s + f.size, file.size) > 16 * 1024 ** 2
    ) {
      report("本轮附件数量或总量已达上限。");
      return;
    }
    locked.current = true;
    wait(true);
    report("");
    try {
      const data = await request(path(file) + "/attach", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      set((prev) => [...prev, data]);
    } catch (e) {
      report(e instanceof Error ? e.message : "附件已失效");
    } finally {
      locked.current = false;
      wait(false);
    }
  }
  async function drop(file: Attachment) {
    if (locked.current) return;
    locked.current = true;
    wait(true);
    try {
      await remove(file);
      set((prev) => prev.filter((f) => f.id !== file.id));
      report("");
    } catch {
      report("移除失败，请稍后重试。");
    } finally {
      locked.current = false;
      wait(false);
    }
  }
  function clear() {
    set([]);
    format("");
    keep(false);
    report("");
  }
  const media: Media = { files: items.map((f) => f.id), temporary, output };
  return {
    items,
    media,
    add,
    again,
    drop,
    clear,
    loading,
    keep,
    format,
    error,
  };
}

export function DraftAttachments({
  state,
  busy,
}: {
  state: ReturnType<typeof useFiles>;
  busy: boolean;
}) {
  const disabled = busy || state.loading;
  return (
    <>
      <Files items={state.items} busy={disabled} onRemove={state.drop} />
      {state.items.length > 0 && (
        <label className="inline">
          <input
            type="checkbox"
            checked={state.media.temporary}
            disabled={disabled}
            onChange={(e) => state.keep(e.target.checked)}
          />
          原件仅用于本轮，结束后移除
        </label>
      )}
      {state.error && <p role="alert">{state.error}</p>}
    </>
  );
}

export function AttachmentPanel({
  state,
  busy,
}: {
  state: ReturnType<typeof useFiles>;
  busy: boolean;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const disabled = busy || state.loading;
  return (
    <div className="attachmentPanel">
      <div className="attachmentTools">
        <input
          hidden
          ref={picker}
          type="file"
          aria-label="上传图片或文件"
          multiple
          accept={allowed}
          disabled={disabled}
          onChange={(e) => {
            if (e.target.files) void state.add(e.target.files);
            e.target.value = "";
          }}
        />
        <button
          type="button"
          aria-label={state.loading ? "解析中…" : "图片 / 文件"}
          title="每轮最多 4 份，单份 8 MiB，合计 16 MiB"
          disabled={disabled}
          onClick={() => picker.current?.click()}
        >
          <Paperclip size={16} />
          {state.loading ? "解析中…" : "图片 / 文件"}
        </button>
        <label>
          <FileOutput size={16} />
          <select
            aria-label="回复格式"
            disabled={disabled}
            value={state.media.output}
            onChange={(e) => state.format(e.target.value)}
          >
            {Object.entries(formats).map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        </label>
      </div>
    </div>
  );
}
