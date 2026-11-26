/** Small, pure helpers for voice mode, so the component and its tests agree. */
export const RECORDER_MIMES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus', 'audio/ogg']
/** The first recording format the browser supports, or undefined to let it choose. */
export function pickRecorderMime(isSupported: (mime: string) => boolean): string | undefined {
  return RECORDER_MIMES.find((m) => isSupported(m))
}
/** Whether this browser can record at all. */
export const canRecord = (): boolean =>
  typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'
export const MAX_CLIP_SECONDS = 55
export const MAX_CLIP_BYTES = 900_000
/** A data URL for a base64 clip, to hand to an <audio> element. */
export const clipUrl = (b64: string, mime: string): string => `data:${mime};base64,${b64}`
export type ClipProblem = 'empty' | 'too_big' | 'too_short'
/** Whether a recording is worth sending. A tap that records nothing is not an answer. */
export function clipProblem(bytes: number, seconds: number): ClipProblem | null {
  if (bytes === 0) return 'empty'
  if (bytes > MAX_CLIP_BYTES) return 'too_big'
  return seconds < 0.4 ? 'too_short' : null
}
