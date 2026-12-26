export type User = {
  id: string;
  username: string;
  role: "owner" | "admin" | "user";
  status: string;
  grants: Record<string, string[]>;
};
export type Job = {
  job_id: string;
  status: string;
  task_type: string;
  template_id: string;
  created_at: number;
  updated_at: number;
  progress: number;
  result: Record<string, unknown> | null;
  error: string | null;
  requirements: Record<string, number>;
  node_id?: string;
  queue_reason?: string | null;
};
export type Parameters = {
  context_length: number;
  max_tokens: number;
  temperature: number;
  top_p: number;
  top_k: number;
  repetition_penalty: number;
  seed: number;
  thinking: boolean;
  kv_cache_type: string;
  kv_capacity_mb: number;
  prefix_reuse: boolean;
  flash_attention: boolean;
  vision: boolean;
};
export type Model = {
  name: string;
  template_id: string;
  parameters: Partial<Parameters>;
  image_parameters: Record<string, number | string>;
  video_parameters?: Record<string, number | string>;
  id: string;
  task_type: string;
  synthetic: boolean;
  online: boolean;
};
export type Template = {
  public: boolean;
  id: string;
  name: string;
  kind: string;
  worker: string;
  config: Record<string, unknown>;
};
export type Node = {
  id: string;
  name: string;
  os: string;
  status: string;
  disabled: boolean;
  last_seen: number;
  policy: Record<string, unknown>;
  local_policy: Record<string, unknown>;
  capabilities: {
    physical: Record<string, number>;
    allocatable: Record<string, number>;
    available: Record<string, number>;
    gpu?: { name?: string; total_mb?: number; free_mb?: number }[];
    cpu_load: number;
    memory_load: number;
    workers: string[];
    managed_commit_budget_mb: number;
    managed_available_memory_mb: Record<string, number>;
  };
};
export type Service = {
  encoding?: { duration_ms: number; tokens: number; peak_mb: number } | null;
  id: string;
  definition_id: string;
  node_id: string;
  state: string;
  desired_state: string;
  active_requests: number;
  error: string | null;
};
export type Artifact = {
  id: string;
  name: string;
  download_url: string;
  size: number;
  sha256: string;
  expires_at: number;
};
let csrf = "";
export function setCsrf(value: string) {
  csrf = value;
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      ...headers,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(method === "GET" ? {} : { "X-CSRF-Token": csrf }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.error?.message || `请求失败 (${response.status})`);
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}
export async function listAll<T>(path: string, field = "items"): Promise<T[]> {
  const items: T[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await api<Record<string, T[]>>(
      `${path}?limit=100&offset=${offset}`,
    );
    items.push(...page[field]);
    if (page[field].length < 100) return items;
  }
}
export async function streamChat(
  model: string,
  messages: { role: string; content: string }[],
  onContent: (content: string) => void,
) {
  const response = await fetch("/v1/chat/completions", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify({ model, messages, stream: true }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.error?.message || "推理请求失败");
  }
  if (!response.body) throw new Error("浏览器不支持流式响应");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let end: number;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        for (const line of frame.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          const raw = line.slice(6);
          if (raw === "[DONE]") return;
          const data = JSON.parse(raw);
          if (data.error) throw new Error(data.error.message);
          onContent(data.choices?.[0]?.delta?.content || "");
        }
      }
      if (done) throw new Error("响应意外中断；请在任务工作台核对结果后重试");
    }
  } finally {
    reader.releaseLock();
  }
}
