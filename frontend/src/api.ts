const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!response.ok) {
    let message = "Request failed";
    try { message = (await response.json()).detail || message; } catch { /* no body */ }
    throw new ApiError(response.status, message);
  }
  return response.json() as Promise<T>;
}

export const audioUrl = (ingestionId: number) =>
  `${API_BASE}/api/v1/recordings/${ingestionId}/audio`;

export const transcriptUrl = (evaluationId: number) =>
  `${API_BASE}/api/v1/evaluations/${evaluationId}/transcript`;

export type UploadMetadata = {
  agentName?: string; callDate?: string; duration?: string; hangup?: string;
  transferExt?: string; interactionId?: string; segmentNumber?: number; totalSegments?: number;
};

export async function uploadRecording(file: File, metadata: UploadMetadata, onProgress: (percent: number) => void) {
  const params = new URLSearchParams({ filename: file.name });
  if (metadata.agentName) params.set("agent_name", metadata.agentName);
  if (metadata.callDate) params.set("call_date", metadata.callDate);
  if (metadata.duration) params.set("duration", metadata.duration);
  if (metadata.hangup) params.set("hangup", metadata.hangup);
  if (metadata.transferExt) params.set("transfer_ext", metadata.transferExt);
  if (metadata.interactionId) params.set("interaction_id", metadata.interactionId);
  if (metadata.segmentNumber) params.set("segment_number", String(metadata.segmentNumber));
  if (metadata.totalSegments) params.set("total_segments", String(metadata.totalSegments));
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 10 * 60 * 1000);
  onProgress(5);
  try {
    const response = await fetch(`${API_BASE}/api/v1/recordings/upload?${params}`, {
      method: "POST",
      body: file,
      credentials: "include",
      cache: "no-store",
      headers: { "Content-Type": "application/octet-stream" },
      signal: controller.signal,
    });
    onProgress(95);
    let payload: { detail?: string; status?: string; ingestion_id?: number; filename?: string; size?: number } = {};
    try { payload = await response.json(); } catch { /* handled below */ }
    if (!response.ok) throw new ApiError(response.status, payload.detail || "Upload failed");
    onProgress(100);
    return payload as { status: string; ingestion_id: number; filename: string; size: number };
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("Upload timed out. Check the network connection and try again.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}
