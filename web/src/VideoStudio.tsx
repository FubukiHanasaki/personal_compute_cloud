// Author: FubukiHanasaki
import { useEffect, useRef, useState } from "react";
import type { Job, Model } from "./api";
import { GalleryItem } from "./ImageStudio";
import { Icon } from "./Icons";
function ReferenceImage({ url, index }: { url: string; index: number }) {
  const [preview, setPreview] = useState<string>();
  useEffect(() => {
    const [header, encoded] = url.split(",");
    const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
    const object = URL.createObjectURL(
      new Blob([bytes], { type: header.slice(5).split(";")[0] }),
    );
    setPreview(object);
    return () => URL.revokeObjectURL(object);
  }, [url]);
  return <img src={preview} alt={`参考图 ${index + 1}`} />;
}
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
  const [images, setImages] = useState<{ name: string; url: string }[]>([]);
  const [reading, setReading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ fingerprint: string; id: string } | null>(null);
  const selected = available.find((m) => m.id === model) || available[0];
  const mode = String(selected?.video_parameters?.image_mode || "text");
  const imageLimit = mode === "references" ? 9 : mode === "first_last" ? 2 : 0;
  return (
    <div className="image-studio">
      <section className="image-controls panel">
        <div className="studio-form-title">
          <Icon name="video" size={24} />
          <h2>视频设置</h2>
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
                ...(images.length
                  ? { images: images.map((image) => image.url) }
                  : {}),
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
              disabled={busy || reading}
              value={selected?.id || ""}
              onChange={(e) => {
                setModel(e.target.value);
                setImages([]);
              }}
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
          {imageLimit > 0 && (
            <div className="video-reference-picker">
              <label>
                参考图片（可选，每张 ≤ 2 MiB）
                <input
                  aria-label="视频参考图片"
                  type="file"
                  multiple
                  accept="image/png,image/jpeg,image/webp"
                  disabled={busy || reading}
                  onChange={async (e) => {
                    const files = Array.from(e.target.files || []);
                    e.target.value = "";
                    setError("");
                    setReading(true);
                    try {
                      if (images.length + files.length > imageLimit)
                        throw new Error(`当前模型最多 ${imageLimit} 张参考图`);
                      const added: { name: string; url: string }[] = [];
                      for (const file of files) {
                        if (!file.size || file.size > 2 * 1024 * 1024)
                          throw new Error(`${file.name}：单张不能超过 2 MiB`);
                        if (
                          !["image/png", "image/jpeg", "image/webp"].includes(
                            file.type,
                          )
                        )
                          throw new Error("仅支持 PNG、JPEG、WebP");
                        const url = await new Promise<string>(
                          (resolve, reject) => {
                            const reader = new FileReader();
                            reader.onload = () =>
                              resolve(String(reader.result));
                            reader.onerror = () =>
                              reject(new Error("图片读取失败"));
                            reader.readAsDataURL(file);
                          },
                        );
                        added.push({ name: file.name, url });
                      }
                      setImages((old) => [...old, ...added]);
                    } catch (error) {
                      setError(
                        error instanceof Error ? error.message : String(error),
                      );
                    } finally {
                      setReading(false);
                    }
                  }}
                />
              </label>
              <small className="field-hint">
                {mode === "first_last"
                  ? "第 1 张作为首帧，第 2 张作为尾帧。"
                  : "按图片顺序使用 <Picture 1>、<Picture 2> 等标签描述参考关系。"}
              </small>
              <div className="video-reference-list">
                {images.map((image, index) => (
                  <div key={index}>
                    <ReferenceImage url={image.url} index={index} />
                    <span>
                      {index + 1}. {image.name}
                    </span>
                    <button
                      type="button"
                      disabled={busy || reading || index === 0}
                      aria-label={`前移参考图 ${index + 1}`}
                      onClick={() =>
                        setImages((old) => {
                          const next = [...old];
                          [next[index - 1], next[index]] = [
                            next[index],
                            next[index - 1],
                          ];
                          return next;
                        })
                      }
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      disabled={busy || reading}
                      aria-label={`移除参考图 ${index + 1}`}
                      onClick={() =>
                        setImages((old) => old.filter((_, i) => i !== index))
                      }
                    >
                      移除
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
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
            种子留空使用管理员默认值；不上传参考图时使用文本生成。
          </small>
          {error && (
            <p role="alert" className="notice error-notice">
              {error}
            </p>
          )}
          <button
            className="primary wide"
            disabled={
              busy || reading || !selected || images.length > imageLimit
            }
          >
            {busy ? "正在提交…" : "生成视频"}
            <Icon name="arrow" size={18} />
          </button>
        </form>
      </section>
      <section className="gallery-workspace video-gallery">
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
