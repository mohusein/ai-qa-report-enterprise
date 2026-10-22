/** Bound an evidence preview without changing the recording or evidence. */
export function limitPlayback(player: HTMLAudioElement, end: number): () => void {
  if (!Number.isFinite(end) || end <= 0) throw new Error("Invalid clip boundary");
  const boundary = Number.isFinite(player.duration) && player.duration > 0 ? Math.min(end, player.duration) : end;
  if (!Number.isFinite(boundary) || boundary <= 0) throw new Error("Invalid clip boundary");
  const cleanup = () => {
    player.removeEventListener("timeupdate", stop);
    player.removeEventListener("seeking", stop);
    player.removeEventListener("ended", cleanup);
  };
  const stop = () => {
    if (player.currentTime >= boundary) { player.pause(); cleanup(); }
  };
  player.addEventListener("timeupdate", stop);
  player.addEventListener("seeking", stop);
  player.addEventListener("ended", cleanup);
  return cleanup;
}
