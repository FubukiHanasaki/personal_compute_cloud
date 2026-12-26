import { VideoStudio } from "./VideoStudio";
import React, {
  FormEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { createRoot } from "react-dom/client";
import {
  api,
  listAll,
  setCsrf,
  type User,
  type Job,
  type Model,
  type Template,
  type Node,
  type Service,
  type Artifact,
} from "./api";
import "./style.css";
import { NodeDetail, NodeGallery } from "./NodeGallery";
import { Progress } from "./Visuals";
import { TemplateEditor } from "./TemplateEditor";
import { GrantEditor } from "./GrantEditor";

import { ArtifactPreview } from "./ArtifactPreview";
import { Icon, Logo } from "./Icons";
import { Overview, JobTable, JobStatus, jobKind } from "./Overview";
import { ChatWorkspace } from "./ChatWorkspace";
import { ImageStudio } from "./ImageStudio";

import { Shell, Dialog, type View } from "./Shell";
const labels: Record<string, string> = {
  queued: "排队中",
  claimed: "已领取",
  running: "执行中",
  completed: "已完成",
  failed: "失败",
  cancel_requested: "正在取消",
  cancelled: "已取消",
  reconciling: "待核对",
  online: "在线",
  stale: "心跳过期",
  offline: "离线",
  disabled: "已禁用",
  stopped: "已停止",
  starting: "启动中",
  ready: "就绪",
  idle: "空闲",
  stopping: "停止中",
  error: "错误",
  shared: "共享",
  private: "私人",
  reserved: "预留",
  maintenance: "维护",
};
const stamp = (value: number) =>
  new Date(value * 1000).toLocaleString("zh-CN", { hour12: false });
const message = (error: unknown) =>
  error instanceof Error ? error.message : String(error);
const pretty = (data: unknown) => JSON.stringify(data, null, 2);
function Badge({ value }: { value: string }) {
  return <span className={`badge ${value}`}>{labels[value] || value}</span>;
}
function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="empty">
      <Icon name="folder" size={32} />
      {children}
    </div>
  );
}
function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const data = await api<{ user: User; csrf_token: string }>(
        "/api/v1/auth/login",
        "POST",
        { username, password },
      );
      setCsrf(data.csrf_token);
      onLogin(data.user);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-shell">
      <header className="system-bar">
        <Logo />
      </header>
      <div className="login-story" aria-hidden="true">
        <svg viewBox="0 0 600 640" fill="none">
          <defs>
            <linearGradient id="layer" x2="1" y2="1">
              <stop stopColor="#a6c8ff" />
              <stop offset="1" stopColor="#0043ce" />
            </linearGradient>
            <pattern
              id="mesh"
              width="80"
              height="40"
              patternUnits="userSpaceOnUse"
            >
              <path
                d="M0 20 40 0 80 20 40 40Z"
                stroke="#78a9ff"
                strokeWidth=".7"
              />
            </pattern>
          </defs>
          <path
            fill="url(#mesh)"
            opacity=".28"
            d="M0 320 300 170 600 320 300 470Z"
          />
          {[3, 2, 1, 0].map((i) => (
            <g
              key={i}
              transform={"translate(0 " + i * 62 + ")"}
              stroke="#d0e2ff"
              strokeWidth=".9"
            >
              <path
                d="M100 220 300 120 500 220 300 320Z"
                fill="url(#layer)"
                fillOpacity={i === 0 ? 1 : 0.38}
              />
              <path
                d="M100 220v15l200 100 200-100v-15M300 320v15"
                fill="#0043ce"
                fillOpacity=".7"
              />
              <path d="M100 220 300 320 500 220" />
            </g>
          ))}
          <path
            d="M100 220V110M300 320V80M500 220V110"
            stroke="#d0e2ff"
            strokeDasharray="3 5"
          />
          {[100, 300, 500].map((x) => (
            <circle
              key={x}
              cx={x}
              cy={x === 300 ? 80 : 110}
              r="5"
              fill="white"
            />
          ))}
        </svg>
      </div>
      <main className="login-main">
        <form onSubmit={submit}>
          <h1>登录工作空间</h1>
          <label>
            用户名
            <input
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label>
            密码
            <input
              type="password"
              required
              maxLength={256}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <p role="alert" className="notice error-notice">
              {error}
            </p>
          )}
          <button className="primary wide" disabled={busy}>
            {busy ? "正在登录…" : "进入控制台 →"}
          </button>
        </form>
      </main>
    </div>
  );
}

function App() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [view, setView] = useState<View>("overview");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [nodes, setNodes] = useState<Node[]>([]);
  const [policyUsers, setPolicyUsers] = useState<User[]>([]);
  const [sampledAt, setSampledAt] = useState<Date | null>(null);
  const [services, setServices] = useState<Service[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [jobOffset, setJobOffset] = useState(0);
  const [videoJobs, setVideoJobs] = useState<Job[]>([]);
  const [videoOffset, setVideoOffset] = useState(0);
  const [imageJobs, setImageJobs] = useState<Job[]>([]);
  const [imageOffset, setImageOffset] = useState(0);
  const requestId = useRef(0);
  const manualRefresh = useRef<() => Promise<void>>(async () => {});
  const [preview, setPreview] = useState<{
    id: string;
    origin: DOMRect;
  } | null>(null);
  const [kind, setKind] = useState("");
  const [serviceFilter, setServiceFilter] = useState("");
  const [revision, setRevision] = useState(0);
  const currentUser = useRef(user);
  currentUser.current = user;
  const closeDetails = useCallback(() => setSelected(null), []);
  const admin = user?.role === "owner" || user?.role === "admin";
  useEffect(() => {
    api<{ user: User; csrf_token: string }>("/api/v1/auth/me")
      .then((d) => {
        setCsrf(d.csrf_token);
        setUser(d.user);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);
  const refresh = useCallback(async () => {
    if (!user) return;
    const request = ++requestId.current;
    try {
      const [j, m, t, images, videos] = await Promise.all([
        api<{ items: Job[] }>(
          `/api/v1/jobs?limit=31&offset=${jobOffset}${kind ? "&task_type=" + kind : ""}`,
        ),
        listAll<Model>("/api/v1/models", "data"),
        listAll<Template>("/api/v1/templates"),
        view === "images"
          ? api<{ items: Job[] }>(
              `/api/v1/jobs?task_type=ai.image&limit=30&offset=${imageOffset}`,
            )
          : null,
        view === "videos"
          ? api<{ items: Job[] }>(
              `/api/v1/jobs?task_type=ai.video&limit=30&offset=${videoOffset}`,
            )
          : null,
      ]);
      if (request !== requestId.current || currentUser.current !== user) return;
      setJobs(j.items.slice(0, 30));
      setHasMore(j.items.length > 30);
      setModels(m);
      setTemplates(t);
      if (images) setImageJobs(images.items);
      if (videos) setVideoJobs(videos.items);
      if (admin || user.grants.view_nodes?.length) {
        const [n, s, u] = await Promise.all([
          listAll<Node>("/api/v1/nodes"),
          admin && view === "services"
            ? listAll<Service>("/api/v1/admin/services")
            : null,
          user.role === "owner"
            ? listAll<User>("/api/v1/admin/users")
            : Promise.resolve([]),
        ]);
        if (request !== requestId.current || currentUser.current !== user)
          return;
        setNodes(n);
        if (s) setServices(s);
        setPolicyUsers(u);
      }
      if (request === requestId.current && currentUser.current === user)
        setSampledAt(new Date());
    } catch (e) {
      if (request === requestId.current && currentUser.current === user)
        setError(message(e));
    }
  }, [user, view, admin, kind, jobOffset, imageOffset, videoOffset]);
  manualRefresh.current = refresh;
  useEffect(() => {
    if (!user) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      clearTimeout(timer);
      if (!document.hidden) await refresh();
      if (live) {
        clearTimeout(timer);
        timer = setTimeout(poll, 5000);
      }
    };
    void poll();
    document.addEventListener("visibilitychange", poll);
    return () => {
      live = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [refresh, user]);
  async function act(task: () => Promise<unknown>, success = "操作已保存") {
    setError("");
    setNotice("");
    try {
      await task();
      if (currentUser.current !== user) return;
      setNotice(success);
      if (success) await manualRefresh.current();
    } catch (e) {
      if (currentUser.current === user) setError(message(e));
    }
  }
  if (loading)
    return (
      <div className="boot">
        <Logo />
        <p>正在连接工作空间…</p>
      </div>
    );
  if (!user)
    return (
      <Login
        onLogin={(next) => {
          setJobs([]);
          setHasMore(false);
          setImageJobs([]);
          setVideoJobs([]);
          setVideoOffset(0);
          setPreview(null);
          setKind("");
          setServiceFilter("");
          setNodes([]);
          setPolicyUsers([]);
          setSampledAt(null);
          setServices([]);
          setTemplates([]);
          setModels([]);
          setSelected(null);
          setJobOffset(0);
          setImageOffset(0);
          setError("");
          setNotice("");
          setView("overview");
          setUser(next);
        }}
      />
    );

  const canManage = (n: Node) =>
    user.role === "owner" ||
    (user.role === "admin" && !!user.grants.nodes?.includes(n.id));
  const currentNode = nodes.find((n) => n.id === preview?.id);
  function openNode(n: Node, origin: DOMRect) {
    setPreview({ id: n.id, origin });
  }
  function go(v: View) {
    setView(v);
    setError("");
    setNotice("");
    if (v !== "jobs") {
      if (jobOffset || kind) setJobs([]);
      setJobOffset(0);
      setKind("");
    }
  }
  const filteredServices = services.filter((s) =>
    [
      s.definition_id,
      templates.find((t) => t.id === s.definition_id)?.name,
      nodes.find((n) => n.id === s.node_id)?.name,
      s.error,
    ]
      .join(" ")
      .toLowerCase()
      .includes(serviceFilter.trim().toLowerCase()),
  );
  return (
    <>
      <Shell
        user={user}
        jobs={jobs}
        view={view}
        go={go}
        sampledAt={sampledAt}
        select={setSelected}
        refresh={() => {
          setRevision((i) => i + 1);
          void refresh();
        }}
        logout={() =>
          void act(async () => {
            await api("/api/v1/auth/logout", "POST");
            setUser(null);
            setCsrf("");
          }, "")
        }
      >
        {error && (
          <div role="alert" className="notice error-notice">
            {error}
            <button aria-label="关闭错误" onClick={() => setError("")}>
              ×
            </button>
          </div>
        )}
        {notice && (
          <div role="status" className="notice">
            {notice}
            <button aria-label="关闭提示" onClick={() => setNotice("")}>
              ×
            </button>
          </div>
        )}
        {view === "overview" && (
          <Overview
            admin={admin}
            revision={revision}
            select={setSelected}
            templates={templates}
            sampledAt={sampledAt}
            openNode={openNode}
            jobs={jobs}
            models={models}
            nodes={nodes}
            go={go}
          />
        )}
        {view === "catalog" && admin && (
          <TemplateEditor
            templates={templates}
            act={act}
            owner={user.role === "owner"}
          />
        )}
        {view === "jobs" && (
          <>
            <ComputeForm
              templates={templates}
              onSubmit={async (data) => {
                await act(
                  () => api("/api/v1/jobs", "POST", data),
                  "任务已加入队列",
                );
              }}
            />
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>任务历史</h2>
                </div>
                <select
                  className="compact-select"
                  aria-label="按任务类型筛选"
                  value={kind}
                  onChange={(e) => {
                    setJobOffset(0);
                    setKind(e.target.value);
                  }}
                >
                  <option value="">全部类型</option>
                  <option value="compute.stats">数字统计</option>
                  <option value="ai.chat">模型对话</option>
                  <option value="ai.image">图像生成</option>
                  <option value="ai.video">视频生成</option>
                  <option value="ai.embedding">向量编码</option>
                </select>
              </div>
              <JobTable
                templates={templates}
                jobs={jobs}
                select={setSelected}
              />
              <div className="pagination">
                <button
                  disabled={!jobOffset}
                  onClick={() => setJobOffset(Math.max(0, jobOffset - 30))}
                >
                  上一页
                </button>
                <span>
                  {jobs.length ? jobOffset + 1 : 0}–{jobOffset + jobs.length}
                </span>
                <button
                  disabled={!hasMore}
                  onClick={() => setJobOffset(jobOffset + 30)}
                >
                  下一页
                </button>
              </div>
            </section>
          </>
        )}
        {view === "chat" && <ChatWorkspace models={models} />}
        {view === "images" && (
          <ImageStudio
            models={models}
            jobs={imageJobs}
            offset={imageOffset}
            setOffset={setImageOffset}
            submit={async (data) => {
              await act(
                () => api("/api/v1/images/generations", "POST", data),
                "图片任务已排队",
              );
            }}
            select={setSelected}
          />
        )}
        {view === "videos" && (
          <VideoStudio
            models={models}
            jobs={videoJobs}
            offset={videoOffset}
            setOffset={setVideoOffset}
            select={setSelected}
            submit={async (data, key) => {
              await api("/api/v1/videos/generations", "POST", data, {
                "Idempotency-Key": key,
              });
              setNotice("视频任务已排队");
              await refresh();
            }}
          />
        )}
        {view === "nodes" && (
          <>
            <div className="node-summary">
              <div>
                <h2>
                  {nodes.filter((n) => n.status === "online").length}
                  <small> / {nodes.length} 个节点在线</small>
                </h2>
              </div>
              <div>
                <strong>
                  {nodes.reduce(
                    (sum, n) => sum + (n.capabilities.allocatable?.cpu || 0),
                    0,
                  )}{" "}
                  核
                </strong>
                <span>总分配 CPU</span>
              </div>
              <div>
                <strong>
                  {(
                    nodes.reduce(
                      (sum, n) =>
                        sum + (n.capabilities.allocatable?.memory_mb || 0),
                      0,
                    ) / 1024
                  ).toFixed(1)}{" "}
                  GiB
                </strong>
                <span>总分配内存</span>
              </div>
            </div>
            {admin && <Enrollment act={act} />}
            <section className="panel node-catalog-panel">
              <div className="panel-heading">
                <h2>节点与资源</h2>
                <span>{nodes.length} 个节点</span>
              </div>
              {!nodes.length ? (
                <Empty>
                  {admin
                    ? "暂无计算节点。签发一次性令牌，在节点上完成注册。"
                    : "暂无可查看的节点。"}
                </Empty>
              ) : (
                <NodeGallery
                  canManage={canManage}
                  nodes={nodes}
                  users={policyUsers}
                  act={act}
                />
              )}
            </section>
          </>
        )}
        {view === "services" && (
          <section className="panel">
            <div className="panel-heading">
              <h2>受管模型服务</h2>
              <span>{filteredServices.length} 个实例</span>
              <input
                type="search"
                aria-label="搜索服务"
                placeholder="搜索服务或节点"
                value={serviceFilter}
                onChange={(e) => setServiceFilter(e.target.value)}
              />
            </div>
            {services.length && !filteredServices.length ? (
              <Empty>没有匹配的服务</Empty>
            ) : !services.length ? (
              <Empty>
                暂无服务实例。批准 AI
                模板后，启用对应适配器的节点将在心跳时关联服务。
              </Empty>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>服务 / 节点</th>
                      <th>状态</th>
                      <th>活动请求</th>
                      <th>期望状态</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredServices.map((s) => (
                      <tr key={s.id}>
                        <td>
                          <strong>
                            {templates.find((t) => t.id === s.definition_id)
                              ?.name || s.definition_id}
                          </strong>
                          <small>
                            {nodes.find((n) => n.id === s.node_id)?.name ||
                              s.node_id.slice(0, 8)}
                          </small>
                          {s.error && (
                            <small className="danger-text">{s.error}</small>
                          )}
                        </td>
                        <td>
                          <Badge value={s.state} />
                          {s.encoding && (
                            <small>
                              最近编码 {s.encoding.duration_ms} ms ·{" "}
                              {Math.round(
                                (1000 * s.encoding.tokens) /
                                  Math.max(1, s.encoding.duration_ms),
                              )}{" "}
                              tokens/s · Torch 峰值 {s.encoding.peak_mb} MiB
                            </small>
                          )}
                        </td>
                        <td className="mono">{s.active_requests}</td>
                        <td>
                          {{
                            ready: "保持加载",
                            stopped: "保持停止",
                            auto: "按需",
                          }[s.desired_state] || s.desired_state}
                        </td>
                        <td>
                          <button
                            onClick={() =>
                              void act(
                                () =>
                                  api(`/api/v1/admin/services/${s.id}`, "PUT", {
                                    desired_state: "ready",
                                  }),
                                "已请求启动",
                              )
                            }
                          >
                            启动
                          </button>{" "}
                          <button
                            onClick={() =>
                              void act(
                                () =>
                                  api(`/api/v1/admin/services/${s.id}`, "PUT", {
                                    desired_state: "stopped",
                                  }),
                                "已请求排空并停止",
                              )
                            }
                          >
                            停止
                          </button>{" "}
                          <button
                            onClick={() =>
                              void act(() =>
                                api(`/api/v1/admin/services/${s.id}`, "PUT", {
                                  desired_state: "auto",
                                }),
                              )
                            }
                          >
                            自动
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
        {view === "access" && (
          <Access
            revision={revision}
            user={user}
            templates={templates}
            nodes={nodes}
            act={act}
          />
        )}
        {view === "audit" && <Audit key={revision} />}
      </Shell>
      {selected && (
        <JobDetails
          id={selected}
          close={closeDetails}
          changed={refresh}
          nodes={nodes}
          templates={templates}
          openNode={openNode}
        />
      )}
      {currentNode && preview && (
        <NodeDetail
          canManage={canManage(currentNode)}
          node={currentNode}
          users={policyUsers}
          act={act}
          origin={preview.origin}
          close={() => setPreview(null)}
        />
      )}
    </>
  );
}
function ComputeForm({
  templates,
  onSubmit,
}: {
  templates: Template[];
  onSubmit: (body: unknown) => Promise<void>;
}) {
  const compute = templates.filter((t) => t.kind === "compute.stats");
  const [id, setId] = useState("");
  const [values, setValues] = useState("1, 2, 3, 4, 5");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="panel quick-submit"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError("");
        try {
          if (!values.trim()) throw new Error("请输入至少一个数字");
          const numbers = values
            .trim()
            .split(/[\s,，]+/)
            .map(Number);
          if (!numbers.length || numbers.some((v) => !Number.isFinite(v)))
            throw new Error("请输入有限数字，以逗号或空格分隔");
          await onSubmit({
            task_type: "compute.stats",
            template_id: id || compute[0]?.id,
            input: { values: numbers },
          });
        } catch (e) {
          setError(message(e));
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <h2>发起计算</h2>
      </div>
      <label>
        任务模板
        <select
          value={id || compute[0]?.id || ""}
          onChange={(e) => setId(e.target.value)}
        >
          <option value="" disabled>
            暂无可用模板
          </option>
          {compute.map((t) => (
            <option value={t.id} key={t.id}>
              {t.name}
            </option>
          ))}
        </select>
      </label>
      <label className="grow">
        输入数字
        <input
          value={values}
          onChange={(e) => setValues(e.target.value)}
          required
          placeholder="例如：1, 2, 3"
        />
      </label>
      <button className="primary" disabled={busy || !compute.length}>
        {busy ? "提交中…" : "+ 提交任务"}
      </button>
      {error && <p className="danger-text">{error}</p>}
    </form>
  );
}
function JobDetails({
  id,
  close,
  changed,
  nodes,
  templates,
  openNode,
}: {
  nodes: Node[];
  templates: Template[];
  openNode: (n: Node, rect: DOMRect) => void;
  id: string;
  close: () => void;
  changed: () => Promise<void>;
}) {
  const [job, setJob] = useState<Job | null>(null);
  const [events, setEvents] = useState<
    { message: string; timestamp: number }[]
  >([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    let polling = false;
    async function load() {
      if (polling || document.hidden) return;
      polling = true;
      try {
        const [j, e, a] = await Promise.all([
          api<Job>(`/api/v1/jobs/${id}`),
          api<{ items: typeof events }>(`/api/v1/jobs/${id}/events`),
          api<{ items: Artifact[] }>(`/api/v1/jobs/${id}/artifacts`),
        ]);
        if (live) {
          setError("");
          setJob(j);
          setEvents(e.items);
          setArtifacts(a.items);
          if (["completed", "failed", "cancelled"].includes(j.status))
            clearInterval(interval);
        }
      } catch (e) {
        if (live) setError(message(e));
      } finally {
        polling = false;
      }
    }
    const interval = setInterval(() => void load(), 2000);
    void load();
    return () => {
      live = false;
      clearInterval(interval);
    };
  }, [id]);

  const node = nodes.find((n) => n.id === job?.node_id);
  const terminal =
    job && ["completed", "failed", "cancelled"].includes(job.status);
  const template = templates.find((t) => t.id === job?.template_id);
  return (
    <Dialog name="任务详情" drawer close={close}>
      <div className="detail-body">
        {error && (
          <p className="notice error-notice" role="alert">
            {error}
          </p>
        )}
        {!job && !error && <p>正在读取任务…</p>}
        {job && (
          <>
            <div className="detail-status">
              <h3>{jobKind(job)[1]}</h3>
              <JobStatus status={job.status} />
            </div>
            <code>{id}</code>
            {job.queue_reason && <p className="notice">{job.queue_reason}</p>}
            {(job.error || job.status === "failed") && (
              <div className="notice error-notice">
                <Icon name="error--filled" />
                <div>
                  <strong>{job.error || "执行失败"}</strong>
                  {job.task_type === "ai.embedding" &&
                    job.status === "failed" && (
                      <p>未返回向量。请检查节点的 GPU 状态和 Agent 日志。</p>
                    )}
                </div>
              </div>
            )}
            <section>
              <h3>执行信息</h3>
              <dl className="pairs">
                <div>
                  <dt>模型 / 模板</dt>
                  <dd>{template?.name || job.template_id}</dd>
                </div>
                {node && (
                  <div>
                    <dt>计算节点</dt>
                    <dd>{node.name}</dd>
                  </div>
                )}
                <div>
                  <dt>提交时间</dt>
                  <dd>{stamp(job.created_at)}</dd>
                </div>
                <div>
                  <dt>{terminal ? "结束时间" : "最后更新"}</dt>
                  <dd>{stamp(job.updated_at)}</dd>
                </div>
                {!terminal && (
                  <div>
                    <dt>执行进度</dt>
                    <dd>
                      <Progress value={job.progress} />
                    </dd>
                  </div>
                )}
              </dl>
            </section>
            {job.result !== null && (
              <section>
                <h3>结果</h3>
                <pre>{pretty(job.result)}</pre>
              </section>
            )}
            {artifacts.length > 0 && (
              <section>
                <h3>工件</h3>
                {artifacts.map((a) => (
                  <div className="artifact" key={a.id}>
                    <ArtifactPreview artifact={a} />
                    <a href={a.download_url}>
                      <Icon name="download" size={16} /> {a.name}
                    </a>
                    <small>
                      {(a.size / 1024).toFixed(1)} KiB · 保留至{" "}
                      {stamp(a.expires_at)}
                    </small>
                    <code>SHA256 {a.sha256}</code>
                  </div>
                ))}
              </section>
            )}
            <section>
              <h3>执行记录</h3>
              <ol className="timeline">
                <li>
                  <time>{stamp(job.created_at)}</time>已提交
                </li>
                {events.map((e, i) => (
                  <li key={i}>
                    <time>{stamp(e.timestamp)}</time>
                    {e.message}
                  </li>
                ))}
                {terminal && (
                  <li className={job.status}>
                    <time>{stamp(job.updated_at)}</time>
                    {labels[job.status]}
                  </li>
                )}
              </ol>
            </section>
          </>
        )}
      </div>
      <footer>
        <button onClick={close}>返回</button>
        {job && !terminal && (
          <button
            className="danger"
            disabled={cancelling || job.status === "cancel_requested"}
            onClick={async () => {
              if (!confirm("确定取消此任务？已执行的计算无法恢复。")) return;
              setCancelling(true);
              try {
                await api("/api/v1/jobs/" + id + "/cancel", "POST");
                await changed();
              } catch (e) {
                setError(message(e));
                setCancelling(false);
              }
            }}
          >
            请求取消
          </button>
        )}
        {node && (
          <button
            className="primary"
            onClick={(e) => {
              openNode(node, e.currentTarget.getBoundingClientRect());
              close();
            }}
          >
            查看节点
            <Icon name="arrow" />
          </button>
        )}
      </footer>
    </Dialog>
  );
}

function Enrollment({
  act,
}: {
  act: (f: () => Promise<unknown>, success?: string) => Promise<void>;
}) {
  const [raw, setRaw] = useState("");
  return (
    <section className="panel enroll">
      <div>
        <h2>接入一个新节点</h2>
        <p>
          安装 Agent，填写服务器地址，再使用一次性令牌绑定。令牌十分钟有效。
        </p>
      </div>
      <button
        className="primary"
        onClick={() =>
          void act(async () => {
            const d = await api<{ token: string }>(
              "/api/v1/admin/registration-tokens",
              "POST",
              {},
            );
            setRaw(d.token);
          }, "一次性令牌已签发")
        }
      >
        签发注册令牌 <Icon name="plus" size={16} />
      </button>
      {raw && (
        <div className="secret-display">
          <strong>仅显示一次，请在节点终端中输入</strong>
          <code>{raw}</code>
          <button onClick={() => setRaw("")}>隐藏</button>
        </div>
      )}
    </section>
  );
}
function Access({
  revision,
  user,
  templates,
  nodes,
  act,
}: {
  revision: number;
  user: User;
  nodes: Node[];
  templates: Template[];
  act: (f: () => Promise<unknown>, success?: string) => Promise<void>;
}) {
  const [keys, setKeys] = useState<
    {
      id: string;
      scopes: string[];
      expires_at: number;
      revoked_at: number | null;
    }[]
  >([]);
  const [raw, setRaw] = useState("");
  const [hours, setHours] = useState(24);
  const [scopes, setScopes] = useState([
    "jobs:read",
    "jobs:write",
    "models:read",
  ]);
  const [users, setUsers] = useState<User[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("user");
  const [grantId, setGrantId] = useState("");
  const [tab, setTab] = useState("keys");
  const load = useCallback(async () => {
    setKeys(await listAll<(typeof keys)[number]>("/api/v1/keys"));
    if (user.role === "owner")
      setUsers(await listAll<User>("/api/v1/admin/users"));
  }, [user.role]);
  useEffect(() => {
    void act(load, "");
  }, [load, revision]);
  return (
    <>
      <div className="tabs" role="group" aria-label="访问设置">
        {[
          ["keys", "API 密钥"],
          ...(user.role === "owner" ? [["users", "用户授权"]] : []),
          ["password", "账号安全"],
        ].map(([key, label]) => (
          <button
            key={key}
            aria-pressed={tab === key}
            className={tab === key ? "active" : ""}
            onClick={() => {
              if (key !== "keys") setRaw("");
              setTab(key);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "keys" && (
        <section className="panel pad">
          <h2>API Key</h2>
          <p>新密钥只显示一次。为不同应用选择最少作用域，默认一天有效。</p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                const d = await api<{ key: string }>("/api/v1/keys", "POST", {
                  scopes,
                  expires_seconds: hours * 3600,
                });
                setRaw(d.key);
                await load();
              }, "密钥已创建");
            }}
          >
            <div className="checkbox-row">
              {[
                "jobs:read",
                "jobs:write",
                "embeddings:write",
                "models:read",
                "nodes:read",
                ...(user.role === "owner" || user.role === "admin"
                  ? ["admin"]
                  : []),
              ].map((scope) => (
                <label key={scope}>
                  <input
                    type="checkbox"
                    checked={scopes.includes(scope)}
                    onChange={(e) =>
                      setScopes(
                        e.target.checked
                          ? [...scopes, scope]
                          : scopes.filter((s) => s !== scope),
                      )
                    }
                  />
                  {scope}
                </label>
              ))}
            </div>
            <label style={{ maxWidth: 180, marginBottom: 16 }}>
              有效时长（小时）
              <input
                type="number"
                min={1}
                max={2160}
                required
                value={hours}
                onChange={(e) => setHours(Number(e.target.value))}
              />
            </label>
            <button className="primary" disabled={!scopes.length}>
              创建密钥 <Icon name="plus" size={16} />
            </button>
          </form>
          {raw && (
            <div className="secret-display">
              <code>{raw}</code>
              <button onClick={() => setRaw("")}>隐藏密钥</button>
            </div>
          )}
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>凭证</th>
                  <th>作用域</th>
                  <th>到期</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {!keys.length && (
                  <tr>
                    <td colSpan={4} className="muted">
                      暂无密钥
                    </td>
                  </tr>
                )}
                {keys.map((k) => (
                  <tr key={k.id}>
                    <td className="mono">{k.id.slice(0, 10)}</td>
                    <td>{k.scopes.join(", ")}</td>
                    <td>{stamp(k.expires_at)}</td>
                    <td>
                      {k.revoked_at ? (
                        "已撤销"
                      ) : (
                        <button
                          onClick={() =>
                            confirm("撤销此密钥？使用它的应用将无法再访问。") &&
                            void act(async () => {
                              await api(`/api/v1/keys/${k.id}/revoke`, "POST");
                              await load();
                            }, "密钥已撤销")
                          }
                        >
                          撤销
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {user.role === "owner" && (
        <>
          {tab === "users" && (
            <section className="panel pad">
              <h2>用户管理</h2>
              <form
                className="form-row"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act(async () => {
                    await api("/api/v1/admin/users", "POST", {
                      username,
                      password,
                      role,
                    });
                    setPassword("");
                    setUsername("");
                    await load();
                  }, "用户已创建");
                }}
              >
                <label>
                  用户名
                  <input
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </label>
                <label>
                  初始密码
                  <input
                    type="password"
                    required
                    minLength={1}
                    maxLength={256}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="new-password"
                  />
                </label>
                <label>
                  角色
                  <select
                    value={role}
                    onChange={(e) => setRole(e.target.value)}
                  >
                    <option value="user">普通用户</option>
                    <option value="admin">管理员</option>
                  </select>
                </label>
                <button className="primary">创建用户</button>
              </form>
              <div className="user-list">
                {users.map((u) => (
                  <div key={u.id}>
                    <strong>{u.username}</strong>
                    <span>
                      {
                        { owner: "所有者", admin: "管理员", user: "普通用户" }[
                          u.role
                        ]
                      }{" "}
                      · {u.status === "active" ? "启用" : "禁用"}
                    </span>
                    {u.role !== "owner" && (
                      <>
                        <button
                          onClick={() => {
                            setGrantId(u.id);
                          }}
                        >
                          编辑授权
                        </button>
                        <button
                          className="danger-text"
                          onClick={() =>
                            confirm(
                              `${u.status === "active" ? "禁用" : "启用"}用户 ${u.username}？${u.status === "active" ? "现有会话和密钥将失效。" : ""}`,
                            ) &&
                            void act(async () => {
                              await api(`/api/v1/admin/users/${u.id}`, "PUT", {
                                status:
                                  u.status === "active" ? "disabled" : "active",
                                grants: u.grants,
                              });
                              await load();
                            })
                          }
                        >
                          {u.status === "active" ? "禁用" : "启用"}
                        </button>
                      </>
                    )}
                  </div>
                ))}
              </div>
              {grantId && users.find((u) => u.id === grantId) && (
                <GrantEditor
                  key={grantId}
                  user={users.find((u) => u.id === grantId)!}
                  templates={templates}
                  nodes={nodes}
                  save={async (f, success) => {
                    await act(async () => {
                      await f();
                      await load();
                    }, success);
                  }}
                  cancel={() => setGrantId("")}
                />
              )}
            </section>
          )}
        </>
      )}
      {tab === "password" && <PasswordChange act={act} />}
    </>
  );
}
function PasswordChange({
  act,
}: {
  act: (f: () => Promise<unknown>, success?: string) => Promise<void>;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  return (
    <section className="panel pad">
      <h2>修改密码</h2>
      <p>修改后所有网页登录会话失效，需要重新登录。</p>
      <form
        className="form-row"
        onSubmit={(e) => {
          e.preventDefault();
          void act(async () => {
            await api("/api/v1/auth/password", "POST", {
              current_password: current,
              new_password: next,
            });
            location.reload();
          });
        }}
      >
        <label>
          当前密码
          <input
            type="password"
            required
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </label>
        <label>
          新密码
          <input
            type="password"
            required
            minLength={1}
            maxLength={256}
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </label>
        <button>更新密码</button>
      </form>
    </section>
  );
}
function Audit() {
  const [rows, setRows] = useState<
    {
      id: string;
      actor: string;
      action: string;
      target: string;
      timestamp: number;
      outcome: string;
    }[]
  >([]);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    api<{ items: typeof rows }>(`/api/v1/admin/audit?limit=50&offset=${offset}`)
      .then((d) => setRows(d.items))
      .catch((e) => setError(message(e)));
  }, [offset]);
  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>审计事件</h2>
        <button
          onClick={() => setOffset(Math.max(0, offset - 50))}
          disabled={!offset}
        >
          较新
        </button>
        <button
          disabled={rows.length < 50}
          onClick={() => setOffset(offset + 50)}
        >
          更早
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>操作</th>
              <th>操作者</th>
              <th>目标</th>
              <th>结果</th>
            </tr>
          </thead>
          <tbody>
            {!rows.length && !error && (
              <tr>
                <td colSpan={5} className="muted">
                  暂无审计事件
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{stamp(r.timestamp)}</td>
                <td className="mono">{r.action}</td>
                <td className="mono" title={r.actor}>
                  {r.actor.slice(0, 12)}
                </td>
                <td className="mono" title={r.target}>
                  {r.target.slice(0, 12)}
                </td>
                <td>{r.outcome}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
