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

export interface UploadResponse {
  status: string;
  ingestion_id: number;
  filename: string;
  size: number;
  detail?: string;
}


// upload one recording
export async function uploadRecording(
  file: File,
  metadata: UploadMetadata,
  onProgress: (percent: number) => void,
): Promise<UploadResponse> {
  const params = new URLSearchParams({ filename: file.name });
  if (metadata.agentName) params.set("agent_name", metadata.agentName);
  if (metadata.callDate) params.set("call_date", metadata.callDate);
  if (metadata.duration) params.set("duration", metadata.duration);
  if (metadata.hangup) params.set("hangup", metadata.hangup);
  if (metadata.transferExt) params.set("transfer_ext", metadata.transferExt);
  if (metadata.interactionId) params.set("interaction_id", metadata.interactionId);
  if (metadata.segmentNumber) params.set("segment_number", String(metadata.segmentNumber));
  if (metadata.totalSegments) params.set("total_segments", String(metadata.totalSegments));
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `${API_BASE}/api/v1/recordings/upload?${params}`);
    request.withCredentials = true;
    request.timeout = 10 * 60 * 1000;
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = event => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.min(99, Math.round(event.loaded / event.total * 100)));
      }
    };
    request.onload = () => {
      let payload: { detail?: string; status?: string; ingestion_id?: number; filename?: string; size?: number } = {};
      try { payload = JSON.parse(request.responseText || "{}"); } catch { /* handled below */ }
      if (request.status < 200 || request.status >= 300) {
        reject(new ApiError(request.status, payload.detail || "Upload failed"));
        return;
      }
      onProgress(100);
      resolve(payload as { status: string; ingestion_id: number; filename: string; size: number });
    };
    request.onerror = () => reject(new Error("Upload failed. Check the network connection and try again."));
    request.ontimeout = () => reject(new Error("Upload timed out. Check the network connection and try again."));
    request.onabort = () => reject(new Error("Upload was canceled."));
    onProgress(0);
    request.send(file);
  });
}

// upload multiple recordings
export async function uploadMultipleRecordings(
  files: File[],
  metadata: UploadMetadata,
  onProgress: (percent: number) => void,
) {

  const totalSegments = files.length;

  if (totalSegments === 0) {
    throw new Error("No files selected.");
  }

  const results = [];

  for (let segmentIndex = 0; segmentIndex < totalSegments; segmentIndex++) {
    const file = files[segmentIndex];

    const result = await uploadRecording(
      file,
      {
        ...metadata,
        interactionId:
          metadata.interactionId || `multipart-${crypto.randomUUID()}`,
        segmentNumber: segmentIndex + 1,
        totalSegments,
      },
      (segmentProgress) => {
        const overallProgress =
          ((segmentIndex * 100) + segmentProgress) / totalSegments;

        onProgress(Math.round(overallProgress));
      },
    );

    results.push(result);
  }

  onProgress(100);

  return results;
}

