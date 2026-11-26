import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Mic, Square, Volume2 } from 'lucide-react'
import { api } from '../../api/client'
import { Button, ErrorNote, Notice } from '../ui'
import { MAX_CLIP_SECONDS, canRecord, clipProblem, clipUrl, pickRecorderMime, type ClipProblem } from '../../lib/voice'
import type { PrepSession } from '../../types'
type Heard = { you: string; assistant: string }
/** Talk to the assistant. Hold the button to speak (push to talk); pressing it while the assistant is speaking interrupts it.
 * The browser records, the server turns it into text and forgets the audio, and what is said is kept as sealed text. */
export function VoiceMode({ id, session, refresh }: { id: string; session: PrepSession; refresh: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const status = useQuery({ queryKey: ['speech-status'], queryFn: api.speechStatus, retry: false })
  const [recording, setRecording] = useState(false)
  const [problem, setProblem] = useState<ClipProblem | null>(null)
  const [heard, setHeard] = useState<Heard | null>(null)
  const [speechError, setSpeechError] = useState<string | null>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const startedAt = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const player = useRef<HTMLAudioElement | null>(null)
  const notice = useMutation({ mutationFn: () => api.voiceNotice(id), onSuccess: (s) => refresh(s) })
  const stopSpeaking = useCallback(() => { player.current?.pause(); player.current = null }, [])
  const play = useCallback((b64: string | null, mime: string | null) => {
    stopSpeaking()
    if (!b64 || !mime || mime === 'audio/mock') return
    const a = new Audio(clipUrl(b64, mime))
    player.current = a
    void a.play().catch(() => undefined)  // a browser may block sound until the person has interacted
  }, [stopSpeaking])
  const ask = useMutation({ mutationFn: () => api.voiceAsk(id), onSuccess: (r) => { setSpeechError(r.speech_error); play(r.audio, r.mime) } })
  const turn = useMutation({
    mutationFn: (clip: Blob) => api.voiceTurn(id, clip),
    onSuccess: (r) => { setHeard({ you: r.transcript, assistant: r.reply }); setSpeechError(r.speech_error); refresh(r.session); play(r.audio, r.mime) },
  })
  useEffect(() => () => { stopSpeaking(); if (timer.current) clearTimeout(timer.current); recorder.current?.stream.getTracks().forEach((x) => x.stop()) }, [stopSpeaking])
  const begin = async () => {
    stopSpeaking()  // barge-in: the assistant stops when the person starts
    setProblem(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mime = pickRecorderMime((m) => MediaRecorder.isTypeSupported?.(m) ?? false)
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
      chunks.current = []
      rec.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data) }
      rec.onstop = () => {
        stream.getTracks().forEach((x) => x.stop())
        const clip = new Blob(chunks.current, { type: rec.mimeType || 'audio/webm' })
        const p = clipProblem(clip.size, (Date.now() - startedAt.current) / 1000)
        if (p) setProblem(p)
        else turn.mutate(clip)
      }
      recorder.current = rec
      startedAt.current = Date.now()
      rec.start()
      setRecording(true)
      timer.current = setTimeout(end, MAX_CLIP_SECONDS * 1000)
    } catch {
      setProblem('empty')
    }
  }
  const end = () => {
    if (timer.current) clearTimeout(timer.current)
    if (recorder.current && recorder.current.state !== 'inactive') recorder.current.stop()
    setRecording(false)
  }
  if (status.isPending) return null
  if (!status.data?.configured) return <Notice tone="info">{t('prep.voice.notConfigured')}</Notice>
  if (!canRecord()) return <Notice tone="warning">{t('prep.voice.noMic')}</Notice>
  if (!session.voice.notice_given) {
    return (
      <div className="space-y-3" data-testid="voice-notice">
        <Notice tone="info"><span className="font-medium">{t('prep.voice.noticeTitle')}</span> {t('prep.voice.notice')}</Notice>
        <ErrorNote error={notice.error} />
        <Button variant="primary" loading={notice.isPending} onClick={() => notice.mutate()} data-testid="voice-understand">{t('prep.voice.understand')}</Button>
      </div>
    )
  }
  const current = session.current
  return (
    <div className="space-y-4" data-testid="prep-voice">
      {current && <p className="text-lg font-semibold text-fg" data-testid="voice-question">{current.text}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => ask.mutate()} loading={ask.isPending} data-testid="voice-hear"><Volume2 aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('prep.voice.hear')}</Button>
        <button
          type="button" data-testid="voice-talk" aria-pressed={recording} disabled={turn.isPending}
          onPointerDown={(e) => { e.preventDefault(); if (!recording) void begin() }} onPointerUp={() => recording && end()} onPointerLeave={() => recording && end()}
          onKeyDown={(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); if (recording) end(); else void begin() } }}
          className={`inline-flex h-12 items-center gap-2 rounded-full border px-5 text-base font-medium ${recording ? 'border-danger bg-danger/10 text-danger' : 'border-border-strong bg-panel text-fg hover:bg-hover'} disabled:opacity-50`}
        >
          {recording ? <Square aria-hidden className="h-4 w-4" strokeWidth={2} /> : <Mic aria-hidden className="h-4 w-4" strokeWidth={1.5} />}
          {recording ? t('prep.voice.release') : turn.isPending ? t('prep.voice.working') : t('prep.voice.hold')}
        </button>
      </div>
      {problem && <Notice tone="warning" role="status">{t(`prep.voice.problem.${problem}`)}</Notice>}
      {speechError && <Notice tone="warning">{t('prep.voice.speechError', { error: speechError })}</Notice>}
      <ErrorNote error={turn.error ?? ask.error} />
      {heard && (
        <dl className="space-y-1 rounded-md bg-subtle px-3 py-2 text-base" data-testid="voice-heard" aria-live="polite">
          <div><dt className="inline font-medium">{t('prep.chat.you')}:</dt> <dd className="inline">{heard.you}</dd></div>
          <div><dt className="inline font-medium">{t('prep.chat.assistant')}:</dt> <dd className="inline">{heard.assistant}</dd></div>
        </dl>
      )}
      <p className="text-xs text-muted">{t('prep.voice.kept')}</p>
    </div>
  )
}
