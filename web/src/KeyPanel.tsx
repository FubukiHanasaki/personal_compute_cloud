// Author: FubukiHanasaki
import { useState, type FormEvent } from "react";
import { api, type User } from "./api";
import { Icon } from "./Icons";
import { Dialog } from "./Shell";
import "./keys.css";

export type KeyInfo = {
  id: string;
  scopes: string[];
  expires_at: number;
  revoked_at: number | null;
};

const permissions: Record<string, string> = {
  "jobs:read": "查看任务",
  "jobs:write": "管理任务",
  "models:read": "查看模型",
  "nodes:read": "查看节点",
  "embeddings:write": "向量编码",
  admin: "管理员权限",
};

function CreateKey({
  role,
  reload,
  close,
}: {
  role: User["role"];
  reload: () => Promise<void>;
  close: () => void;
}) {
  const [scopes, setScopes] = useState([
    "jobs:read",
    "jobs:write",
    "models:read",
  ]);
  const [duration, setDuration] = useState("24");
  const [raw, setRaw] = useState("");
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !scopes.length || raw) return;
    const hours =
      duration === "custom"
        ? new FormData(event.currentTarget).get("hours")
        : duration;
    setError("");
    setBusy(true);
    try {
      const data = await api<{ key: string }>("/api/v1/keys", "POST", {
        scopes,
        expires_seconds: Number(hours) * 3600,
      });
      setRaw(data.key);
      void reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "创建密钥失败");
    } finally {
      setBusy(false);
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(raw);
      setCopied(true);
      setError("");
    } catch {
      setError("无法访问剪贴板，请选中密钥手动复制。");
    }
  }
  function dismiss() {
    if (busy) return;
    if (raw && !copied && !confirm("关闭后无法再次查看密钥。确认已保存？"))
      return;
    close();
  }
  return (
    <Dialog drawer name={raw ? "密钥已创建" : "创建密钥"} close={dismiss}>
      <div className="tool-body key-body">
        {raw ? (
          <>
            <p role="status">密钥仅显示一次，请在关闭前复制并妥善保存。</p>
            <code className="key-value">{raw}</code>
          </>
        ) : (
          <form id="create-key" onSubmit={create}>
            <fieldset disabled={busy}>
              <legend>权限范围</legend>
              <div className="scope-choices">
                {Object.entries(permissions).map(([scope, label]) =>
                  scope === "admin" &&
                  role !== "admin" &&
                  role !== "owner" ? null : (
                    <label key={scope} className="choice">
                      <input
                        type="checkbox"
                        checked={scopes.includes(scope)}
                        onChange={(event) =>
                          setScopes(
                            event.target.checked
                              ? [...scopes, scope]
                              : scopes.filter((s) => s !== scope),
                          )
                        }
                      />
                      <span>
                        {label}
                        <code>{scope}</code>
                      </span>
                    </label>
                  ),
                )}
              </div>
              {!scopes.length && <small>请至少选择一项权限。</small>}
              {scopes.includes("admin") && (
                <p className="notice error-notice">
                  管理员密钥可调用当前账号有权访问的全部接口。
                </p>
              )}
            </fieldset>
            <label>
              有效期
              <select
                disabled={busy}
                value={duration}
                onChange={(event) => setDuration(event.target.value)}
              >
                <option value="24">1 天</option>
                <option value="168">7 天</option>
                <option value="720">30 天</option>
                <option value="2160">90 天</option>
                <option value="custom">自定义</option>
              </select>
            </label>
            {duration === "custom" && (
              <label>
                有效时长（小时）
                <input
                  disabled={busy}
                  name="hours"
                  type="number"
                  min={1}
                  max={2160}
                  required
                  placeholder="1–2160"
                />
              </label>
            )}
          </form>
        )}
        {error && (
          <p role="alert" className="notice error-notice">
            {error}
          </p>
        )}
      </div>
      <footer>
        <button onClick={dismiss} disabled={busy}>
          {raw ? "完成" : "取消"}
        </button>
        {raw ? (
          <button className="primary" onClick={copy}>
            {copied ? "已复制" : "复制密钥"}
          </button>
        ) : (
          <button
            className="primary"
            form="create-key"
            disabled={busy || !scopes.length}
          >
            {busy ? "创建中…" : "创建密钥"} <Icon name="plus" size={16} />
          </button>
        )}
      </footer>
    </Dialog>
  );
}

export function KeyPanel({
  keys,
  role,
  reload,
  revoke,
}: {
  keys: KeyInfo[];
  role: User["role"];
  reload: () => Promise<void>;
  revoke: (id: string) => Promise<void>;
}) {
  const [creating, setCreating] = useState(false);
  const [filter, setFilter] = useState("");
  const now = Date.now() / 1000;
  const rows = keys.map((key) => ({
    ...key,
    state:
      key.revoked_at !== null
        ? "已撤销"
        : key.expires_at <= now
          ? "已过期"
          : "有效",
  }));
  const filtered = rows.filter((row) => !filter || row.state === filter);
  return (
    <section className="panel key-panel">
      <div className="panel-heading">
        <select
          className="compact-select"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          aria-label="按密钥状态筛选"
        >
          <option value="">全部状态</option>
          <option>有效</option>
          <option>已过期</option>
          <option>已撤销</option>
        </select>
        <button className="primary" onClick={() => setCreating(true)}>
          创建密钥 <Icon name="plus" size={16} />
        </button>
      </div>
      {filtered.length ? (
        <table aria-label="API 密钥">
          <thead>
            <tr>
              <th>密钥 ID</th>
              <th>状态</th>
              <th>权限范围</th>
              <th>到期时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((key) => {
              const id = key.id.slice(0, 10);
              return (
                <tr key={key.id}>
                  <td>
                    <code title={key.id}>{id}</code>
                  </td>
                  <td>
                    <span
                      className={
                        key.state === "有效" ? "badge active" : "badge muted"
                      }
                    >
                      {key.state}
                    </span>
                  </td>
                  <td>
                    <div className="key-scopes">
                      {key.scopes.map((scope) => (
                        <code key={scope} title={permissions[scope]}>
                          {scope}
                        </code>
                      ))}
                    </div>
                  </td>
                  <td>
                    <span className="key-expiry">到期时间 </span>
                    {new Date(key.expires_at * 1000).toLocaleString("zh-CN", {
                      hour12: false,
                    })}
                  </td>
                  <td>
                    {key.state === "有效" && (
                      <button
                        className="danger-text"
                        aria-label={`撤销密钥 ${id}`}
                        onClick={() => {
                          if (
                            confirm(
                              `撤销密钥 ${id}？使用它的应用将无法再访问。`,
                            )
                          )
                            void revoke(key.id);
                        }}
                      >
                        撤销
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="empty">
          <Icon name="lock" size={32} />
          {filter ? "没有符合条件的密钥" : "暂无 API 密钥"}
        </div>
      )}
      {creating && (
        <CreateKey
          role={role}
          close={() => setCreating(false)}
          reload={() => {
            setFilter("");
            return reload();
          }}
        />
      )}
    </section>
  );
}
