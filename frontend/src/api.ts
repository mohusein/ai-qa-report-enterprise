import { boundedRequest, type ApiRequestOptions } from "./request";
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export class ApiError extends Error { constructor(public status:number, message:string){ super(message); } }
export async function api<T>(path:string, options:ApiRequestOptions={}):Promise<T>{
  const { timeoutMs = !options.method || /^(GET|HEAD)$/i.test(options.method) ? 30000 : 180000, ...requestOptions } = options;
  return boundedRequest({ ...requestOptions, timeoutMs }, async signal => {
  const response=await fetch(`${API_BASE}${path}`,{...requestOptions,signal,credentials:"include",headers:{"Content-Type":"application/json",...(options.headers||{})}});
  if(!response.ok){let message="Request failed";try{const detail=(await response.json()).detail;message=typeof detail==="string"?detail:Array.isArray(detail)?detail.map((item:{msg?:string})=>item.msg||"Invalid field value").join("; "):message}catch{}throw new ApiError(response.status,message)}
  return response.json() as Promise<T>;
  });
}
export const audioUrl=(id:number,token?:string)=>`${API_BASE}/api/v1/recordings/${id}/audio${token?`?token=${encodeURIComponent(token)}`:""}`;
export const transcriptUrl=(id:number)=>`${API_BASE}/api/v1/evaluations/${id}/transcript`;
export const exportUrl=(format:"csv"|"xlsx")=>`${API_BASE}/api/v1/exports/calls.${format}`;
export type UploadMetadata={agentName?:string;callDate?:string;interactionId?:string;segmentNumber?:number;totalSegments?:number};
export function uploadRecording(file:File,metadata:UploadMetadata,onProgress:(n:number)=>void):Promise<any>{
  const p=new URLSearchParams({filename:file.name});
  if(metadata.agentName)p.set("agent_name",metadata.agentName);if(metadata.callDate)p.set("call_date",metadata.callDate);
  if(metadata.interactionId)p.set("interaction_id",metadata.interactionId);if(metadata.segmentNumber)p.set("segment_number",String(metadata.segmentNumber));if(metadata.totalSegments)p.set("total_segments",String(metadata.totalSegments));
  return new Promise((resolve,reject)=>{const x=new XMLHttpRequest();x.open("POST",`${API_BASE}/api/v1/recordings/upload?${p}`);x.withCredentials=true;x.timeout=600000;
    x.upload.onprogress=e=>e.lengthComputable&&onProgress(Math.min(99,Math.round(e.loaded/e.total*100)));
    x.onload=()=>{let body:any={};try{body=JSON.parse(x.responseText)}catch{}if(x.status<200||x.status>=300)return reject(new ApiError(x.status,body.detail||"Upload failed"));onProgress(100);resolve(body)};
    x.onerror=()=>reject(new Error("Network upload failure"));x.ontimeout=()=>reject(new Error("Upload timed out"));x.setRequestHeader("Content-Type","application/octet-stream");x.send(file)});
}
