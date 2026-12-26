// Author: FubukiHanasaki
import { useEffect, useState } from "react";
import { api, type Job, type Node, type Template, type Model } from "./api";
import { Icon } from "./Icons";
import { Rings, Status, hardware } from "./NodeGallery";
import { Progress } from "./Visuals";

const kinds: Record<string, [string, string]> = {
  "compute.stats": ["cpu", "数字统计"],
  "ai.video": ["video", "视频生成"],
  "ai.image": ["image", "图像生成"],
  "ai.chat": ["chat", "模型对话"],
  "ai.embedding": ["data--structured", "向量编码"],
};
export function jobKind(j: Job): [string, string] {
  if (j.task_type === "ai.embedding" && j.template_id.includes("hydro"))
    return ["data--structured", "题面查重"];
  return kinds[j.task_type] || ["jobs", j.task_type];
}
export const jobLabels: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  claimed: "已领取",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  cancel_requested: "正在取消",
  reconciling: "待核对",
};
export function JobStatus({ status }: { status: string }) {
  const icon =
    (
      {
        completed: "checkmark--filled",
        failed: "error--filled",
        reconciling: "warning--filled",
        cancelled: "close",
        queued: "time",
      } as Record<string, string>
    )[status] || "in-progress";
  return (
    <span className={"job-state " + status}>
      <Icon name={icon} size={16} />
      {jobLabels[status] || status}
    </span>
  );
}
type ActivityData = {
  start: number;
  seconds: number;
  average_seconds: number | null;
  buckets: { completed: number; failed: number }[];
};
const percent = (n: number) => Number(n.toFixed(1));
function Activity({
  sampledAt,
  revision,
}: {
  revision: number;
  sampledAt: Date | null;
}) {
  const [period, setPeriod] = useState("24h"),
    [data, setData] = useState<ActivityData | null>(null),
    [error, setError] = useState("");
  const [focus, setFocus] = useState<number | null>(null);
  // Refresh the aggregate less frequently than the live job list.
  const minute = Math.floor((sampledAt?.getTime() || 0) / 60000);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!minute) return;
    let live = true;
    api<ActivityData>("/api/v1/jobs/activity?period=" + period)
      .then((d) => {
        if (live) {
          setData(d);
          setError("");
        }
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [period, minute, retry, revision]);
  const buckets = data?.buckets || [];
  const completed = buckets.reduce((a, b) => a + b.completed, 0);
  const total = completed + buckets.reduce((a, b) => a + b.failed, 0);
  const scale = Math.max(
    4,
    Math.ceil(Math.max(0, ...buckets.map((b) => b.completed + b.failed)) / 4) *
      4,
  );
  const step = period === "24h" ? 4 : 1;
  function label(i: number, exact = false) {
    if (!data) return "";
    const d = new Date((data.start + data.seconds * i) * 1000);
    const day = d.getMonth() + 1 + "/" + d.getDate();
    const clock = d.toTimeString().slice(0, 5);
    return exact ? day + " " + clock : period === "24h" ? clock : day;
  }
  return (
    <section className="panel activity">
      <div className="section-title">
        <h2>任务活动</h2>
        <select
          aria-label="统计时段"
          value={period}
          onChange={(e) => {
            setPeriod(e.target.value);
            setData(null);
            setError("");
            setFocus(null);
          }}
        >
          <option value="24h">过去 24 小时</option>
          <option value="7d">过去 7 天</option>
        </select>
      </div>
      {error ? (
        <div className="empty" role="alert">
          {error}
          <button onClick={() => setRetry((r) => r + 1)}>重试</button>
        </div>
      ) : !data ? (
        <div className="empty">正在加载统计…</div>
      ) : (
        <>
          <div className="stats">
            <div>
              已结束任务<strong>{total}</strong>
            </div>
            <div>
              成功率
              <strong>
                {total ? (
                  <>
                    {percent((100 * completed) / total)}
                    <small>%</small>
                  </>
                ) : (
                  "—"
                )}
              </strong>
            </div>
            <div>
              平均耗时
              <strong>
                {data.average_seconds !== null ? (
                  <>
                    {percent(data.average_seconds)}
                    <small> s</small>
                  </>
                ) : (
                  "—"
                )}
              </strong>
            </div>
          </div>
          {total ? (
            <div
              className="chart"
              role="group"
              aria-label="各时段完成和失败任务数"
              onMouseLeave={() => setFocus(null)}
            >
              {[0, 1, 2, 3, 4].map((i) => (
                <div
                  key={i}
                  className="gridline"
                  style={{ bottom: i * 25 + "%" }}
                >
                  <span>{(scale * i) / 4}</span>
                </div>
              ))}
              {buckets.map((bucket, i) => {
                const text =
                  label(i, true) +
                  " – " +
                  label(i + 1, true) +
                  "，已完成 " +
                  bucket.completed +
                  "，失败 " +
                  bucket.failed;
                return (
                  <button
                    key={i}
                    className={"column " + (focus === i ? "highlight" : "")}
                    aria-label={text}
                    onClick={() => setFocus(i)}
                    onMouseEnter={() => setFocus(i)}
                    onBlur={() => setFocus(null)}
                    onFocus={() => setFocus(i)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") setFocus(null);
                    }}
                  >
                    <i
                      style={{ height: (100 * bucket.failed) / scale + "%" }}
                    />
                    <i
                      style={{ height: (100 * bucket.completed) / scale + "%" }}
                    />
                    {(i % step === 0 || i === buckets.length - 1) && (
                      <span
                        className={
                          period === "24h" && i % 8
                            ? "minor"
                            : period === "7d" && i % 2
                              ? "minor"
                              : ""
                        }
                      >
                        {label(i)}
                      </span>
                    )}
                  </button>
                );
              })}
              {focus !== null && buckets[focus] && (
                <div
                  className="chart-tip"
                  style={{ left: ((focus + 0.5) / buckets.length) * 65 + "%" }}
                >
                  {label(focus, true)} – {label(focus + 1, true)}
                  <br />
                  已完成 {buckets[focus].completed}　失败{" "}
                  {buckets[focus].failed}
                </div>
              )}
            </div>
          ) : (
            <div className="empty">此时段暂无完成或失败的任务</div>
          )}
          <div className="chart-key">
            <span>已完成</span>
            <span>失败</span>
          </div>
        </>
      )}
    </section>
  );
}
type TableProps = {
  jobs: Job[];
  select: (id: string) => void;
  templates: Template[];
};
export function JobTable({ jobs, select, templates }: TableProps) {
  const names = new Map(templates.map((t) => [t.id, t.name]));
  return !jobs.length ? (
    <div className="empty">
      <Icon name="jobs" size={32} />
      暂无任务
    </div>
  ) : (
    <div className="table-scroll">
      <table className="job-table">
        <thead>
          <tr>
            <th>任务类型</th>
            <th>模型 / 模板</th>
            <th>任务 ID</th>
            <th>状态</th>
            <th>执行进度 / 结果</th>
            <th>提交时间 ↓</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {jobs.map((j) => {
            const [icon, type] = jobKind(j);
            const stamp = new Date(j.created_at * 1000);
            return (
              <tr key={j.job_id} onClick={() => select(j.job_id)}>
                <td>
                  <span className="job-kind">
                    <Icon name={icon} size={18} />
                    {type}
                  </span>
                </td>
                <td>{names.get(j.template_id) || j.template_id}</td>
                <td className="mono" title={j.job_id}>
                  {j.job_id.slice(0, 8)}
                </td>
                <td>
                  <JobStatus status={j.status} />
                </td>
                <td>
                  {j.status === "failed" ? (
                    <span className="danger-text" title={j.error || ""}>
                      {j.error || "执行失败"}
                    </span>
                  ) : j.status === "completed" ? (
                    "100%"
                  ) : j.status === "cancelled" ? (
                    "—"
                  ) : j.queue_reason ? (
                    <span title={j.queue_reason}>{j.queue_reason}</span>
                  ) : (
                    <Progress value={j.progress} />
                  )}
                </td>
                <td
                  className="mono nowrap"
                  title={stamp.toLocaleString("zh-CN")}
                >
                  {stamp.toDateString() === new Date().toDateString()
                    ? stamp.toTimeString().slice(0, 8)
                    : stamp.toLocaleDateString("zh-CN", {
                        month: "2-digit",
                        day: "2-digit",
                      }) +
                      " " +
                      stamp.toTimeString().slice(0, 5)}
                </td>
                <td>
                  <button
                    className="icon-button"
                    aria-label={"查看任务 " + j.job_id}
                    title="查看任务"
                    onClick={(e) => {
                      e.stopPropagation();
                      select(j.job_id);
                    }}
                  >
                    <Icon name="chevron--right" size={16} />
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
export function Overview({
  revision,
  jobs,
  select,
  templates,
  nodes,
  go,
  openNode,
  admin,
  models,
  sampledAt,
}: TableProps & {
  revision: number;
  nodes: Node[];
  admin: boolean;
  models: Model[];
  go: (v: "jobs" | "chat" | "images" | "videos" | "nodes") => void;
  openNode: (n: Node, rect: DOMRect) => void;
  sampledAt: Date | null;
}) {
  const [filter, setFilter] = useState("all");
  const visible = jobs.filter((j) => filter === "all" || j.status === filter);
  return (
    <>
      <div className="overview-grid">
        <Activity revision={revision} sampledAt={sampledAt} />
        <section className="panel node-list">
          <div className="section-title">
            <h2>{admin ? "计算节点" : "可用模型"}</h2>
            {admin && (
              <button className="text-button" onClick={() => go("nodes")}>
                管理节点
                <Icon name="arrow" size={16} />
              </button>
            )}
          </div>
          {admin ? (
            nodes.length ? (
              nodes
                .slice()
                .sort(
                  (a, b) =>
                    Number(b.status === "online") -
                    Number(a.status === "online"),
                )
                .slice(0, 2)
                .map((n) => (
                  <button
                    className="node-mini"
                    key={n.id}
                    onClick={(e) =>
                      openNode(n, e.currentTarget.getBoundingClientRect())
                    }
                  >
                    <span className="node-heading">
                      <Icon name="nodes" size={19} />
                      <strong>{n.name}</strong>
                      <Status node={n} />
                      <Icon name="arrow--up-right" size={16} />
                    </span>
                    <span className="hardware">{hardware(n)}</span>
                    <Rings node={n} />
                  </button>
                ))
            ) : (
              <div className="empty">
                <Icon name="nodes" size={36} />
                暂无计算节点
                <button onClick={() => go("nodes")}>接入节点</button>
              </div>
            )
          ) : (
            <div className="shortcuts">
              {(
                [
                  ["chat", "模型对话", "ai.chat", "chat"],
                  ["images", "图像创作", "ai.image", "image"],
                  ["videos", "视频创作", "ai.video", "video"],
                ] as const
              ).map(([view, name, kind, icon]) => (
                <button key={view} onClick={() => go(view)}>
                  <Icon name={icon} />
                  {name}
                  <small>
                    {
                      models.filter((m) => m.task_type === kind && m.online)
                        .length
                    }{" "}
                    个在线
                  </small>
                  <Icon name="arrow" />
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
      <section className="panel">
        <div className="panel-heading">
          <h2>最近任务</h2>
          <select
            className="compact-select"
            aria-label="筛选近期任务"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="all">全部状态</option>
            {Object.entries(jobLabels).map(([key, v]) => (
              <option key={key} value={key}>
                {v}
              </option>
            ))}
          </select>
          <button className="text-button" onClick={() => go("jobs")}>
            全部任务
            <Icon name="arrow" size={16} />
          </button>
        </div>
        <JobTable
          jobs={visible.slice(0, 5)}
          select={select}
          templates={templates}
        />
      </section>
    </>
  );
}
