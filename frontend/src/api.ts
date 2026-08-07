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

  const paramMappings: [string, string | number | undefined][] = [
    ["agent_name", metadata.agentName],
    ["call_date", metadata.callDate],
    ["duration", metadata.duration],
    ["hangup", metadata.hangup],
    ["transfer_ext", metadata.transferExt],
    ["interaction_id", metadata.interactionId],
    ["segment_number", metadata.segmentNumber],
    ["total_segments", metadata.totalSegments],
  ];

  for (const [key, val] of paramMappings) {
    if (val !== undefined && val !== null) {
      params.set(key, String(val));
    }
  }

  const controller = new AbortController();
  // Set a 30-minute timeout for large audio files
  const timeout = window.setTimeout(() => controller.abort(), 30 * 60 * 1000);

  try {
    onProgress(0);

    const segmentText = `segment ${metadata.segmentNumber ?? "?"}/${metadata.totalSegments ?? "?"}`;
    const sizeMb = (file.size / 1024 / 1024).toFixed(2);
    console.log(`[UPLOAD START] ${file.name} | ${segmentText} | ${sizeMb} MB`);

    const response = await fetch(
      `${API_BASE}/api/v1/recordings/upload?${params.toString()}`,{
        method: "POST",
        body: file,
        credentials: "include",
        cache: "no-store",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
        },
        signal: controller.signal,
      },
    );

    onProgress(95);

    let payload: Partial<UploadResponse> = {};
    try {
      payload = await response.json();
    } catch {
      // Non-JSON response payload
    }

    if (!response.ok) {
      throw new ApiError(
        response.status,
        payload.detail || `Upload failed (${response.status})`,
      );
    }

    if (!payload.ingestion_id) {
      throw new Error(
        `Server accepted ${file.name} but did not return an ingestion_id.`,
      );
    }

    onProgress(100);
    console.log(`[UPLOAD COMPLETE] ${file.name} | ingestion_id=${payload.ingestion_id}`);

    return payload as UploadResponse;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error(`Upload timed out for ${file.name}.`);
    }

    console.error(`[UPLOAD FAILED] ${file.name}`, error);
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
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

  for (let segments = 0; i < totalSegments; segments++) {
    const file = files[i];

    const result = await uploadRecording(
      file,
      {
        ...metadata,
        interactionId:
          metadata.interactionId || `multipart-${crypto.randomUUID()}`,
        segmentNumber: i + 1,
        totalSegments,
      },
      (segmentProgress) => {
        const overallProgress =
          ((i * 100) + segmentProgress) / totalSegments;

        onProgress(Math.round(overallProgress));
      },
    );

    results.push(result);
  }

  onProgress(100);

  return results;
}

