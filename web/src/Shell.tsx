// Author: FubukiHanasaki
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Icon, Logo } from "./Icons";
import { ThemePicker } from "./ThemePicker";
import { jobKind, JobStatus } from "./Overview";
import type { Job, User } from "./api";
import licenses from "../../agent/pcc_agent/gui_assets/licenses.txt?url";

const pages = {
  overview: ["工作空间", "home", ""],
  jobs: ["计算任务", "jobs", ""],
  chat: ["模型对话", "chat", "创作"],
  images: ["图像创作", "image", "创作"],
  videos: ["视频创作", "video", "创作"],
  nodes: ["计算节点", "nodes", "资源"],
  catalog: ["模型管理", "models", "资源"],
  services: ["服务运行", "activity", "资源"],
  access: ["访问与授权", "lock", "管理"],
  audit: ["操作审计", "document", "管理"],
};
export type View = keyof typeof pages;
const tools = {
  search: "搜索",
  help: "帮助",
  notification: "近期异常",
  account: "我的账号",
  create: "新建任务",
};
export function Dialog({
  name,
  close,
  children,
  drawer = false,
}: {
  name: string;
  close: () => void;
  children: ReactNode;
  drawer?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector<HTMLElement>("[data-focus]")?.focus();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={name}
      className={drawer ? "drawer" : "tool-dialog"}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="dialog-inner">
        <header>
          <h2>{name}</h2>
          <button aria-label="关闭" className="icon-button" onClick={close}>
            <Icon name="close" />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
export function Shell({
  view,
  go,
  user,
  jobs,
  select,
  logout,
  refresh,
  sampledAt,
  children,
}: {
  view: View;
  go: (v: View) => void;
  user: User;
  jobs: Job[];
  select: (id: string) => void;
  logout: () => void;
  refresh: () => void;
  sampledAt: Date | null;
  children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(false),
    [mobile, setMobile] = useState(false);
  const [tool, setTool] = useState<keyof typeof tools | null>(null),
    [query, setQuery] = useState("");
  const menu = useRef<HTMLButtonElement>(null);
  const visible = (Object.keys(pages) as View[]).filter((v) =>
    v === "nodes" && user.grants.view_nodes?.length
      ? true
      : v === "audit"
        ? user.role === "owner"
        : pages[v][2] !== "资源" || user.role !== "user",
  );
  function visit(v: View) {
    setTool(null);
    setMobile(false);
    go(v);
  }
  useEffect(() => {
    if (mobile)
      document
        .querySelector<HTMLButtonElement>("#side [aria-current]")
        ?.focus();
  }, [mobile]);
  useEffect(() => {
    document.title = pages[view][0] + " · PCC";
    window.scrollTo(0, 0);
  }, [view]);
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape" && mobile) {
        setMobile(false);
        menu.current?.focus();
      }
    }
    const screen = matchMedia("(max-width:950px)");
    const reset = () => setMobile(false);
    screen.addEventListener("change", reset);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("keydown", escape);
      screen.removeEventListener("change", reset);
    };
  }, [mobile]);
  const q = query.trim().toLowerCase();
  const rows = jobs.filter((j) =>
    tool === "notification"
      ? ["failed", "reconciling"].includes(j.status)
      : [j.template_id, j.job_id, jobKind(j)[1]]
          .join(" ")
          .toLowerCase()
          .includes(q),
  );
  const results = visible.filter((v) =>
    tool === "create"
      ? ["jobs", "chat", "images", "videos"].includes(v)
      : pages[v][0].includes(q),
  );
  return (
    <div
      className={
        "app " + (collapsed ? "collapsed " : "") + (mobile ? "mobile-open" : "")
      }
    >
      <header className="system-bar">
        <button
          ref={menu}
          aria-controls="side"
          aria-label="切换导航"
          onClick={() =>
            matchMedia("(max-width:950px)").matches
              ? setMobile(!mobile)
              : setCollapsed(!collapsed)
          }
        >
          <Icon name={mobile ? "close" : "menu"} />
        </button>
        <Logo />
        {(["search", "help", "notification"] as const).map((key) => (
          <button
            key={key}
            aria-label={tools[key]}
            title={tools[key]}
            onClick={() => {
              setQuery("");
              setTool(key);
            }}
          >
            <Icon name={key} />
          </button>
        ))}
        <button
          className="account"
          aria-label="我的账号"
          onClick={() => setTool("account")}
        >
          <b>{user.username[0]?.toUpperCase()}</b>
          <span>{user.username}</span>
          <Icon name="chevron--down" size={14} />
        </button>
      </header>
      {mobile && <div className="veil" onClick={() => setMobile(false)} />}
      <aside className="sidebar" id="side">
        <nav aria-label="主导航">
          {visible.map((v, i) => {
            const [label, icon, group] = pages[v];
            return (
              <div key={v}>
                {group && group !== pages[visible[i - 1]][2] && (
                  <small>{group}</small>
                )}
                <button
                  aria-current={view === v ? "page" : undefined}
                  onClick={() => visit(v)}
                >
                  <Icon name={icon} />
                  {label}
                </button>
              </div>
            );
          })}
        </nav>
        <ThemePicker />
      </aside>
      <main className="content" inert={mobile || undefined}>
        <div className="page-heading">
          <h1>{pages[view][0]}</h1>
          <small>
            {sampledAt
              ? "更新于 " + sampledAt.toTimeString().slice(0, 8)
              : "正在刷新"}
          </small>
          <button
            className="icon-button"
            aria-label="刷新"
            title="刷新"
            onClick={refresh}
          >
            <Icon name="refresh" size={18} />
          </button>
          {view === "overview" && (
            <button className="primary" onClick={() => setTool("create")}>
              新建任务
              <Icon name="plus" size={18} />
            </button>
          )}
        </div>
        {children}
      </main>
      {tool && (
        <Dialog name={tools[tool]} close={() => setTool(null)}>
          {tool === "account" ? (
            <div className="tool-body">
              <h3>{user.username}</h3>
              <p>
                {{ owner: "所有者", admin: "管理员", user: "用户" }[user.role]}
              </p>
              <button onClick={() => visit("access")}>访问与授权</button>
              <button
                className="danger"
                onClick={() => {
                  setTool(null);
                  logout();
                }}
              >
                退出登录
                <Icon name="logout" />
              </button>
            </div>
          ) : tool === "help" ? (
            <div className="tool-body">
              <h3>Personal Compute Cloud</h3>
              <p>
                在「计算任务」中点开一行，查看排队原因、执行记录和下载文件。
              </p>
              <p>
                模型按需加载。若模型不可用，请联系管理员检查节点心跳和账号授权。
              </p>
              <p>对话中按 Enter 发送，Shift + Enter 换行。</p>
              <a href={licenses} target="_blank" rel="noreferrer">
                字体与图标许可
              </a>
              <small>FubukiHanasaki</small>
            </div>
          ) : (
            <div className="shortcuts">
              {tool === "search" && (
                <input
                  type="search"
                  data-focus
                  aria-label="搜索页面或本页任务"
                  placeholder="页面、任务 ID 或模板 ID"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              )}
              {tool !== "notification" &&
                results.map((v) => (
                  <button key={v} onClick={() => visit(v)}>
                    <Icon name={pages[v][1]} />
                    {v === "jobs" && tool === "create"
                      ? "数字统计"
                      : pages[v][0]}
                    <Icon name="arrow" />
                  </button>
                ))}
              {tool !== "create" && (
                <>
                  <small>本页任务</small>
                  {rows.length ? (
                    rows.map((j) => (
                      <button
                        key={j.job_id}
                        onClick={() => {
                          setTool(null);
                          setMobile(false);
                          select(j.job_id);
                        }}
                      >
                        {jobKind(j)[1]}
                        <code>{j.job_id.slice(0, 8)}</code>
                        <JobStatus status={j.status} />
                      </button>
                    ))
                  ) : (
                    <p className="empty">
                      {tool === "notification"
                        ? "没有失败或待核对的任务"
                        : "没有匹配的任务"}
                    </p>
                  )}
                </>
              )}
            </div>
          )}
        </Dialog>
      )}
    </div>
  );
}
