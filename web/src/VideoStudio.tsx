// Author: FubukiHanasaki
import { useRef, useState } from "react";
import type { Job, Model } from "./api";
import { GalleryItem } from "./ImageStudio";
import { Icon } from "./Icons";
export function VideoStudio({
  models,
  jobs,
  submit,
  select,
  offset,
  setOffset,
}: {
  models: Model[];
  jobs: Job[];
  submit: (data: unknown, key: string) => Promise<void>;
  select: (id: string) => void;
  offset: number;
  setOffset: (n: number) => void;
}) {
  const available = models.filter((m) => m.task_type === "ai.video");
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [seed, setSeed] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ fingerprint: string; id: string } | null>(null);
  const selected = available.find((m) => m.id === model) || available[0];
  return (
    <div className="image-studio">
      <section className="image-controls panel">
        <div className="studio-form-title">
          <Icon name="video" size={24} />
          <h2>生成视频</h2>
        </div>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              const body = {
                model: selected?.id,
                prompt,
                seed: seed === "" ? null : Number(seed),
              };
              const fingerprint = JSON.stringify(body);
              if (
                !pending.current ||
                pending.current.fingerprint !== fingerprint
              )
                pending.current = { fingerprint, id: crypto.randomUUID() };
              // submit uses PCC's CSRF-aware transport; an unsuccessful submission preserves form inputs.
              await submit(body, pending.current.id);
              pending.current = null;
            } catch (e) {
              setError(e instanceof Error ? e.message : String(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            模型
            <select
              aria-label="视频模型"
              required
              disabled={busy}
              value={selected?.id || ""}
              onChange={(e) => setModel(e.target.value)}
            >
              {!available.length && <option value="">暂无授权视频模型</option>}
              {available.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
            </select>
          </label>
          <div className="model-chips">
            <span>960 × 544</span>
            <span>10.125 秒 · 24fps</span>
            <span>8 步 · 立体声</span>
          </div>
          <label>
            画面与声音描述
            <textarea
              required
              rows={8}
              maxLength={2000}
              value={prompt}
              disabled={busy}
              onChange={(e) => setPrompt(e.target.value)}
            />
          </label>
          <label>
            种子
            <input
              aria-label="视频种子"
              type="number"
              min={0}
              max={9007199254740991}
              step={1}
              placeholder={String(selected?.video_parameters?.seed ?? 20261201)}
              value={seed}
              disabled={busy}
              onChange={(e) => setSeed(e.target.value)}
            />
          </label>
          <small className="field-hint">
            留空使用管理员默认种子。首个档位仅支持文生视频。
          </small>
          {error && (
            <p role="alert" className="notice error-notice">
              {error}
            </p>
          )}
          <button className="primary wide" disabled={busy || !selected}>
            {busy ? "正在提交…" : "生成视频"}
            <Icon name="arrow" size={18} />
          </button>
        </form>
      </section>
      <section className="gallery-workspace">
        <div className="section-title">
          <h2>视频与进度</h2>
          <span className="muted small">{jobs.length} 项</span>
        </div>
        {jobs.length ? (
          <div className="gallery-grid">
            {jobs.map((job) => (
              <GalleryItem key={job.job_id} job={job} select={select} video />
            ))}
          </div>
        ) : (
          <div className="gallery-empty">
            <Icon name="video" size={56} />
            <p>还没有视频任务</p>
          </div>
        )}
        <div className="pagination">
          <button
            disabled={!offset}
            onClick={() => setOffset(Math.max(0, offset - 30))}
          >
            上一页
          </button>
          <span>
            {jobs.length ? offset + 1 : 0}–{offset + jobs.length}
          </span>
          <button
            disabled={jobs.length < 30}
            onClick={() => setOffset(offset + 30)}
          >
            下一页
          </button>
        </div>
      </section>
    </div>
  );
}
