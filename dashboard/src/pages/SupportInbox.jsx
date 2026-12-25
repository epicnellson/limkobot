import { useEffect, useRef, useState } from "react"
import {
    Bell,
    BellOff,
    CheckCheck,
    CircleAlert,
    HandHelping,
    Inbox,
    MessageSquareReply,
    Mic,
    Send,
    Square,
    TriangleAlert,
    Upload,
    Volume2,
    X,
} from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import StatusDot from "@/components/shared/StatusDot"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { useApiData } from "@/hooks/use-api-data"
import { api, getUser } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const POLL_MS = 4000
const ALERTS_KEY = "limkobot_support_alerts"
const MAX_RECORD_MS = 60

const filters = [
    { value: "open", label: "Open" },
    { value: "resolved", label: "Resolved" },
    { value: "all", label: "All" },
]

const statusTones = { waiting: "pending", assigned: "medium", resolved: "resolved" }

const surfaceClass =
    "flex min-h-0 flex-col gap-0 overflow-hidden rounded-surface border-t-2 border-t-foreground py-0 [--card-spacing:var(--surface-padding)]"

function statusTone(status) {
    return statusTones[String(status ?? "").toLowerCase()] ?? "neutral"
}

function statusLabel(status) {
    const label = String(status ?? "")
    return label ? label.charAt(0).toUpperCase() + label.slice(1) : "Waiting"
}

function shortId(value) {
    return value ? String(value).slice(0, 8) : "—"
}

function initials(value) {
    const words = String(value ?? "").trim().split(/\s+/).filter(Boolean)
    if (!words.length) return "?"
    const letters =
        words.length > 1 ? words[0][0] + words[words.length - 1][0] : words[0].slice(0, 2)
    return letters.toUpperCase()
}

function notifyPermission() {
    if (typeof Notification === "undefined") return "unsupported"
    return Notification.permission
}

function beep() {
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext
        if (!AudioCtx) return
        const context = new AudioCtx()
        const oscillator = context.createOscillator()
        const gain = context.createGain()
        oscillator.frequency.value = 880
        gain.gain.value = 0.06
        oscillator.connect(gain)
        gain.connect(context.destination)
        oscillator.start()
        oscillator.stop(context.currentTime + 0.18)
        oscillator.onended = () => context.close()
    } catch {
        // Alerts are best-effort.
    }
}

function storedAlertsPreference() {
    try {
        return localStorage.getItem(ALERTS_KEY) !== "off"
    } catch {
        return true
    }
}

export default function SupportInbox() {
    const me = getUser()
    const [filter, setFilter] = useState("open")
    const [selectedId, setSelectedId] = useState(null)
    const [alertsOn, setAlertsOn] = useState(storedAlertsPreference)
    const [permission, setPermission] = useState(notifyPermission)

    const { data, error, isLoading, refetch } = useApiData("/admin/support/tickets", {
        params: { status_filter: filter },
        pollMs: POLL_MS,
    })
    const { data: openData } = useApiData("/admin/support/tickets", {
        params: { status_filter: "open" },
        pollMs: POLL_MS,
    })
    const { data: notifications } = useApiData("/admin/support/notifications")

    const tickets = data ?? []
    const openTickets = openData ?? []
    const openCount = openTickets.length
    const waitingCount = openTickets.filter(
        (ticket) => ticket.status === "waiting"
    ).length

    const seenWaiting = useRef(null)
    const baseTitle = useRef(
        typeof document === "undefined" ? "" : document.title
    )

    useEffect(() => {
        if (!openData) return
        const waiting = openData.filter((ticket) => ticket.status === "waiting")
        if (seenWaiting.current === null) {
            seenWaiting.current = new Set(waiting.map((ticket) => ticket.id))
            return
        }
        const previous = seenWaiting.current
        seenWaiting.current = new Set(waiting.map((ticket) => ticket.id))
        const fresh = waiting.filter((ticket) => !previous.has(ticket.id))
        if (!fresh.length) return

        if (!alertsOn) return
        const latest = fresh[fresh.length - 1]
        beep()
        if (notifyPermission() !== "granted") return
        try {
            const note = new Notification("New support request", {
                body: `${latest.student_name || latest.student_phone || "A student"}: ${
                    latest.subject || "needs help"
                }`,
                tag: latest.id,
            })
            note.onclick = () => {
                window.focus()
                setSelectedId(latest.id)
                note.close()
            }
        } catch {
            // Some browsers refuse notifications on insecure origins.
        }
    }, [openData, alertsOn])

    useEffect(() => {
        const base = baseTitle.current
        document.title = waitingCount ? `(${waitingCount}) ${base}` : base
        return () => {
            document.title = base
        }
    }, [waitingCount])

    async function toggleAlerts() {
        if (alertsOn) {
            setAlertsOn(false)
            localStorage.setItem(ALERTS_KEY, "off")
            return
        }
        if (typeof Notification !== "undefined" && Notification.permission === "default") {
            const result = await Notification.requestPermission()
            setPermission(result)
        }
        setAlertsOn(true)
        localStorage.setItem(ALERTS_KEY, "on")
    }

    return (
        <>
            <PageHeader
                title="Support Inbox"
                description={
                    error || isLoading ? (
                        "Live WhatsApp conversations handled by staff."
                    ) : (
                        <>
                            Live WhatsApp conversations —{" "}
                            <span className="tabular-nums">{openCount}</span> open (
                            <span className="tabular-nums">{waitingCount}</span>{" "}
                            waiting),{" "}
                            <span className="tabular-nums">{tickets.length}</span> total.
                        </>
                    )
                }
            />

            {notifications &&
            !notifications.email_configured &&
            !notifications.whatsapp_configured ? (
                <Alert className="mb-4 rounded-surface">
                    <TriangleAlert aria-hidden="true" />
                    <AlertDescription>
                        Support alerts are not set up yet. Add{" "}
                        <code className="font-mono text-xs">EMAIL_USER</code>,{" "}
                        <code className="font-mono text-xs">EMAIL_PASSWORD</code> and{" "}
                        <code className="font-mono text-xs">SUPPORT_NOTIFY_EMAILS</code>, or set{" "}
                        <code className="font-mono text-xs">ADMIN_PHONE</code>, on Render so staff
                        are alerted when a student asks for support.
                    </AlertDescription>
                </Alert>
            ) : null}

            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,21rem)_minmax(0,1fr)] xl:grid-cols-[minmax(0,23rem)_minmax(0,1fr)]">
                <Card className={cn(surfaceClass, "h-[70dvh] lg:h-[calc(100dvh-12rem)]")}>
                    <div className="flex shrink-0 flex-col gap-3 border-b px-(--surface-padding) pb-3 pt-4">
                        <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                                <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted-foreground">
                                    Inbox
                                </p>
                                <h2 className="mt-1 font-heading text-lg font-semibold leading-none tracking-tight">
                                    Conversations
                                </h2>
                            </div>
                            <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                onClick={toggleAlerts}
                                aria-pressed={alertsOn}
                                className="shrink-0"
                                title={
                                    permission === "unsupported"
                                        ? "Desktop notifications are unavailable here"
                                        : alertsOn
                                          ? "Turn support alerts off"
                                          : "Turn support alerts on"
                                }
                            >
                                {alertsOn ? <Bell /> : <BellOff />}
                                <span className="sr-only">
                                    {alertsOn ? "Alerts on" : "Alerts off"}
                                </span>
                            </Button>
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <div
                                className="flex items-center gap-0.5 rounded-nested border bg-muted/40 p-0.5"
                                role="group"
                                aria-label="Filter tickets"
                            >
                                {filters.map((item) => (
                                    <Button
                                        key={item.value}
                                        type="button"
                                        size="sm"
                                        variant={
                                            filter === item.value ? "secondary" : "ghost"
                                        }
                                        aria-pressed={filter === item.value}
                                        className="motion-reduce:transition-none"
                                        onClick={() => setFilter(item.value)}
                                    >
                                        {item.label}
                                    </Button>
                                ))}
                            </div>
                            <p className="min-h-4 text-[11px] uppercase tracking-[0.12em] text-muted-foreground tabular-nums">
                                {error
                                    ? "Unavailable"
                                    : isLoading && !data
                                      ? "Loading tickets…"
                                      : `${tickets.length} shown`}
                            </p>
                        </div>
                    </div>

                    {error ? (
                        <ErrorState
                            title="Tickets unavailable"
                            message={error.message}
                            onRetry={refetch}
                        />
                    ) : isLoading && !data ? (
                        <div className="space-y-5 p-(--surface-padding)">
                            {[0, 1, 2].map((row) => (
                                <div key={row} className="flex items-start gap-3">
                                    <Skeleton className="size-6 shrink-0 rounded-full motion-reduce:animate-none" />
                                    <div className="flex-1 space-y-2">
                                        <Skeleton className="h-3 w-28 motion-reduce:animate-none" />
                                        <Skeleton className="h-4 w-2/3 motion-reduce:animate-none" />
                                        <Skeleton className="h-3 w-20 motion-reduce:animate-none" />
                                    </div>
                                </div>
                            ))}
                        </div>
                    ) : tickets.length === 0 ? (
                        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-10 text-center">
                            <span className="grid size-11 place-items-center rounded-nested border bg-muted/40 text-muted-foreground">
                                <Inbox className="size-5" aria-hidden="true" />
                            </span>
                            <div className="max-w-xs">
                                <p className="font-heading text-base font-semibold">
                                    {filter === "open"
                                        ? "Inbox is clear"
                                        : "No tickets here"}
                                </p>
                                <p className="mt-1 text-sm text-pretty text-muted-foreground">
                                    {filter === "open"
                                        ? "No students are waiting for staff right now."
                                        : "Try another filter to see more tickets."}
                                </p>
                            </div>
                        </div>
                    ) : (
                        <ul className="min-h-0 flex-1 divide-y overflow-y-auto overscroll-contain">
                            {tickets.map((ticket) => {
                                const active = ticket.id === selectedId
                                const name =
                                    ticket.student_name ||
                                    ticket.student_phone ||
                                    "Unknown student"
                                return (
                                    <li key={ticket.id}>
                                        <button
                                            type="button"
                                            onClick={() => setSelectedId(ticket.id)}
                                            aria-current={active ? "true" : undefined}
                                            className={cn(
                                                "flex w-full items-start gap-3 border-l-2 border-l-transparent px-(--surface-padding) py-3 text-left transition-colors hover:bg-muted/40 focus-visible:outline-2 focus-visible:-outline-offset-2 motion-reduce:transition-none",
                                                active && "border-l-foreground bg-muted/50"
                                            )}
                                        >
                                            <Avatar size="sm" className="mt-0.5">
                                                <AvatarFallback>
                                                    {initials(name)}
                                                </AvatarFallback>
                                            </Avatar>
                                            <span className="min-w-0 flex-1 space-y-1">
                                                <span className="flex items-center justify-between gap-3">
                                                    <StatusDot
                                                        tone={statusTone(ticket.status)}
                                                        className="text-[11px] font-medium uppercase tracking-[0.12em]"
                                                    >
                                                        {statusLabel(ticket.status)}
                                                    </StatusDot>
                                                    <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
                                                        {formatDateTime(
                                                            ticket.last_activity_at ??
                                                                ticket.created_at
                                                        )}
                                                    </span>
                                                </span>
                                                <span className="block truncate text-sm font-medium">
                                                    {name}
                                                </span>
                                                <span className="block truncate text-xs text-muted-foreground">
                                                    {ticket.subject || "Support request"}
                                                </span>
                                            </span>
                                        </button>
                                    </li>
                                )
                            })}
                        </ul>
                    )}
                </Card>

                {selectedId ? (
                    <TicketPanel
                        key={selectedId}
                        ticketId={selectedId}
                        meId={me?.id}
                        onChanged={refetch}
                    />
                ) : (
                    <Card className={cn(surfaceClass, "h-[55dvh] min-h-64 lg:h-[calc(100dvh-12rem)]")}>
                        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-12 text-center">
                            <span className="grid size-11 place-items-center rounded-nested border bg-muted/40 text-muted-foreground">
                                <MessageSquareReply className="size-5" aria-hidden="true" />
                            </span>
                            <div className="max-w-sm">
                                <p className="font-heading text-base font-semibold">
                                    Select a conversation
                                </p>
                                <p className="mt-1 text-sm text-pretty text-muted-foreground">
                                    Pick a ticket to read the history, claim it and reply to
                                    the student.
                                </p>
                            </div>
                        </div>
                    </Card>
                )}
            </div>
        </>
    )
}

function TicketPanel({ ticketId, meId, onChanged }) {
    const { data, error, isLoading, refetch } = useApiData(
        `/admin/support/tickets/${ticketId}`,
        { pollMs: POLL_MS }
    )
    const { data: canned } = useApiData("/support/canned-replies")
    const [reply, setReply] = useState("")
    const [extra, setExtra] = useState([])
    const [actionError, setActionError] = useState("")
    const [busy, setBusy] = useState("")
    const listRef = useRef(null)
    const stickToBottom = useRef(true)

    const messages = data?.messages ?? []
    const merged = [
        ...messages,
        ...extra.filter((item) => !messages.some((message) => message.id === item.id)),
    ]
    const messageCount = merged.length

    useEffect(() => {
        const list = listRef.current
        if (!list || !stickToBottom.current) return
        list.scrollTop = list.scrollHeight
    }, [messageCount])

    const resolved = data?.status === "resolved"
    const claimedByMe = Boolean(meId) && data?.assigned_user_id === meId
    const claimedByOther =
        Boolean(data?.assigned_user_id) && data?.assigned_user_id !== meId
    const canClaim = Boolean(data) && !resolved && !data?.assigned_user_id
    const canReply = Boolean(data) && !resolved && claimedByMe
    const canResolve =
        Boolean(data) && !resolved && (claimedByMe || !data?.assigned_user_id)
    const studentName =
        data?.student_name || data?.student_phone || "Unknown student"

    function onListScroll() {
        const list = listRef.current
        if (!list) return
        stickToBottom.current =
            list.scrollHeight - list.scrollTop - list.clientHeight < 80
    }

    async function run(action, request, { after } = {}) {
        setBusy(action)
        setActionError("")
        try {
            const result = await request()
            if (after) after(result)
            refetch()
            onChanged?.()
        } catch (raised) {
            setActionError(raised.message)
        } finally {
            setBusy("")
        }
    }

    function claim() {
        run("claim", () =>
            api(`/admin/support/tickets/${ticketId}/claim`, { method: "POST" })
        )
    }

    async function send() {
        const body = reply.trim()
        if (!body || !canReply || busy === "send") return
        await run(
            "send",
            () =>
                api(`/admin/support/tickets/${ticketId}/messages`, {
                    method: "POST",
                    body: { body },
                }),
            {
                after: (message) => {
                    setReply("")
                    setExtra((current) => [...current, message])
                },
            }
        )
    }

    function onComposerKeyDown(event) {
        if (event.key !== "Enter" || event.shiftKey) return
        if (event.nativeEvent.isComposing) return
        event.preventDefault()
        send()
    }

    async function sendVoice(blob) {
        const form = new FormData()
        const extension = blob.type.includes("mp4")
            ? "m4a"
            : blob.type.includes("ogg")
              ? "ogg"
              : blob.type.includes("mpeg")
                ? "mp3"
                : "webm"
        form.append("audio", blob, `voice.${extension}`)
        const message = await api(`/admin/support/tickets/${ticketId}/voice`, {
            method: "POST",
            formData: form,
        })
        setExtra((current) => [...current, message])
        stickToBottom.current = true
        refetch()
        onChanged?.()
    }

    function resolve() {
        run("resolve", () =>
            api(`/admin/support/tickets/${ticketId}/resolve`, { method: "POST" })
        )
    }

    if (error) {
        return (
            <Card className={surfaceClass}>
                <ErrorState
                    title="Conversation unavailable"
                    message={error.message}
                    onRetry={refetch}
                />
            </Card>
        )
    }

    if (isLoading && !data) {
        return (
            <Card className={cn(surfaceClass, "h-[55dvh] min-h-64 lg:h-[calc(100dvh-12rem)]")}>
                <div className="space-y-4 p-(--surface-padding)">
                    <div className="flex items-start gap-3">
                        <Skeleton className="size-8 shrink-0 rounded-full motion-reduce:animate-none" />
                        <div className="flex-1 space-y-2">
                            <Skeleton className="h-5 w-40 motion-reduce:animate-none" />
                            <Skeleton className="h-3 w-64 motion-reduce:animate-none" />
                        </div>
                    </div>
                    <div className="space-y-3 pt-4">
                        {[0, 1, 2, 3].map((row) => (
                            <Skeleton
                                key={row}
                                className="h-12 w-full motion-reduce:animate-none"
                            />
                        ))}
                    </div>
                </div>
            </Card>
        )
    }

    return (
        <Card className={cn(surfaceClass, "h-[70dvh] lg:h-[calc(100dvh-12rem)]")}>
            <div className="flex shrink-0 flex-col gap-3 border-b px-(--surface-padding) py-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex min-w-0 items-start gap-3">
                    <Avatar className="mt-0.5">
                        <AvatarFallback>{initials(studentName)}</AvatarFallback>
                    </Avatar>
                    <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                            <h2 className="truncate font-heading text-base font-semibold leading-tight sm:text-lg">
                                {studentName}
                            </h2>
                            <StatusDot
                                tone={statusTone(data.status)}
                                className="text-[11px] font-medium uppercase tracking-[0.12em]"
                            >
                                {statusLabel(data.status)}
                            </StatusDot>
                        </div>
                        <p className="mt-1 truncate text-xs text-muted-foreground">
                            {data.subject || "Support request"} ·{" "}
                            <span className="font-mono tabular-nums">
                                {shortId(data.conversation_id)}
                            </span>
                            {data.student_phone ? ` · ${data.student_phone}` : ""}
                        </p>
                    </div>
                </div>

                <div className="flex shrink-0 items-center gap-2">
                    {canClaim ? (
                        <Button
                            type="button"
                            size="sm"
                            onClick={claim}
                            disabled={busy === "claim"}
                        >
                            {busy === "claim" ? <Spinner /> : <HandHelping />}
                            Claim
                        </Button>
                    ) : null}
                    {canResolve ? (
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={resolve}
                            disabled={busy === "resolve"}
                        >
                            {busy === "resolve" ? <Spinner /> : <CheckCheck />}
                            Resolve
                        </Button>
                    ) : null}
                </div>
            </div>

            {claimedByOther ? (
                <div className="shrink-0 border-b bg-muted/40 px-(--surface-padding) py-2">
                    <p className="text-xs text-muted-foreground">
                        Another staff member has claimed this ticket. You can watch, but
                        only they can reply.
                    </p>
                </div>
            ) : null}

            {!resolved && data?.bot_paused ? (
                <div className="shrink-0 border-b bg-muted/40 px-(--surface-padding) py-2">
                    <p className="text-xs text-muted-foreground">
                        Bot paused for this student until resolved.
                    </p>
                </div>
            ) : null}

            <div
                ref={listRef}
                onScroll={onListScroll}
                className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-(--surface-padding) py-4"
            >
                {merged.length === 0 ? (
                    <p className="py-8 text-center text-sm text-muted-foreground">
                        No messages yet.
                    </p>
                ) : (
                    merged.map((message) => (
                        <MessageBubble key={message.id} message={message} />
                    ))
                )}
            </div>

            <div className="shrink-0 space-y-3 border-t px-(--surface-padding) py-3">
                {actionError ? (
                    <Alert variant="destructive" role="alert">
                        <CircleAlert aria-hidden="true" />
                        <AlertDescription>{actionError}</AlertDescription>
                    </Alert>
                ) : null}

                {!resolved && !claimedByMe ? (
                    <p className="text-xs text-muted-foreground">
                        {canClaim
                            ? "Claim this ticket to reply to the student."
                            : "Only the assigned staff member can reply."}
                    </p>
                ) : null}

                {canReply && canned?.length ? (
                    <div className="flex max-h-20 flex-wrap gap-1.5 overflow-y-auto">
                        {canned.map((item) => (
                            <Button
                                key={item.body}
                                type="button"
                                size="sm"
                                variant="outline"
                                className="h-auto max-w-full justify-start whitespace-normal py-1 text-left text-xs motion-reduce:transition-none"
                                onClick={() => setReply(item.body)}
                            >
                                <span className="line-clamp-1">{item.body}</span>
                            </Button>
                        ))}
                    </div>
                ) : null}

                <form
                    onSubmit={(event) => {
                        event.preventDefault()
                        send()
                    }}
                    aria-busy={busy === "send"}
                    className="space-y-2"
                >
                    <Textarea
                        value={reply}
                        onChange={(event) => setReply(event.target.value)}
                        onKeyDown={onComposerKeyDown}
                        placeholder={
                            canReply
                                ? "Write a reply — Enter sends, Shift+Enter adds a line…"
                                : "Claim the ticket to reply…"
                        }
                        className="min-h-20 resize-none"
                        maxLength={4096}
                        disabled={!canReply || busy === "send"}
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs text-muted-foreground tabular-nums">
                            {reply.length.toLocaleString()} / 4,096
                        </span>
                        <div className="flex items-center gap-2">
                            <VoiceControls
                                disabled={!canReply || Boolean(busy)}
                                onRecorded={sendVoice}
                                onError={setActionError}
                            />
                            <Button
                                type="submit"
                                size="sm"
                                disabled={!canReply || !reply.trim() || busy === "send"}
                            >
                                {busy === "send" ? <Spinner /> : <Send />}
                                Send
                            </Button>
                        </div>
                    </div>
                </form>
            </div>
        </Card>
    )
}

function VoiceControls({ disabled, onRecorded, onError }) {
    const [recording, setRecording] = useState(false)
    const [elapsed, setElapsed] = useState(0)
    const [sending, setSending] = useState(false)
    const recorderRef = useRef(null)
    const chunksRef = useRef([])
    const streamRef = useRef(null)
    const timerRef = useRef(null)
    const elapsedRef = useRef(0)
    const fileRef = useRef(null)

    function releaseMicrophone() {
        if (timerRef.current) {
            clearInterval(timerRef.current)
            timerRef.current = null
        }
        streamRef.current?.getTracks().forEach((track) => track.stop())
        streamRef.current = null
    }

    useEffect(() => releaseMicrophone, [])

    async function deliver(blob) {
        if (!blob.size) return
        setSending(true)
        try {
            await onRecorded(blob)
        } catch (raised) {
            onError(raised.message)
        } finally {
            setSending(false)
        }
    }

    async function start() {
        if (disabled || recording || sending) return
        if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
            onError("This browser cannot record audio. Upload a voice file instead.")
            return
        }
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
            streamRef.current = stream
            const mimeType = [
                "audio/ogg;codecs=opus",
                "audio/webm;codecs=opus",
                "audio/webm",
                "audio/mp4",
            ].find(
                (candidate) =>
                    MediaRecorder.isTypeSupported?.(candidate) ?? false
            )
            const recorder = new MediaRecorder(
                stream,
                mimeType ? { mimeType } : undefined
            )
            chunksRef.current = []
            recorder.ondataavailable = (event) => {
                if (event.data.size) chunksRef.current.push(event.data)
            }
            recorder.onstop = () => {
                const blob = new Blob(chunksRef.current, {
                    type: recorder.mimeType || mimeType || "audio/webm",
                })
                chunksRef.current = []
                releaseMicrophone()
                setRecording(false)
                setElapsed(0)
                deliver(blob)
            }
            recorderRef.current = recorder
            recorder.start()
            setRecording(true)
            elapsedRef.current = 0
            setElapsed(0)
            timerRef.current = setInterval(() => {
                elapsedRef.current += 1
                setElapsed(elapsedRef.current)
                if (elapsedRef.current >= MAX_RECORD_MS) stopAndSend()
            }, 1000)
        } catch {
            releaseMicrophone()
            onError("Microphone access was blocked. Upload a voice file instead.")
        }
    }

    function stopAndSend() {
        if (recorderRef.current?.state === "recording") {
            recorderRef.current.stop()
        }
    }

    function cancel() {
        const recorder = recorderRef.current
        if (recorder) {
            recorder.onstop = null
            if (recorder.state !== "inactive") recorder.stop()
        }
        chunksRef.current = []
        releaseMicrophone()
        setRecording(false)
        setElapsed(0)
    }

    function upload(event) {
        const file = event.target.files?.[0]
        event.target.value = ""
        if (file) deliver(file)
    }

    return (
        <div className="flex items-center gap-1.5">
            <input
                ref={fileRef}
                type="file"
                accept="audio/*"
                className="sr-only"
                onChange={upload}
                tabIndex={-1}
            />
            {recording ? (
                <>
                    <span className="flex items-center gap-1.5 text-xs font-medium text-destructive tabular-nums">
                        <span className="size-2 animate-pulse rounded-full bg-destructive motion-reduce:animate-none" />
                        {Math.floor(elapsed / 60)}:
                        {String(elapsed % 60).padStart(2, "0")}
                    </span>
                    <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={cancel}
                        title="Discard voice note"
                    >
                        <X />
                        <span className="sr-only">Discard</span>
                    </Button>
                    <Button type="button" size="sm" onClick={stopAndSend}>
                        <Square />
                        Send voice
                    </Button>
                </>
            ) : (
                <>
                    <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={start}
                        disabled={disabled || sending}
                        title="Record a voice note"
                    >
                        {sending ? <Spinner /> : <Mic />}
                        <span className="sr-only">Record voice note</span>
                    </Button>
                    <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => fileRef.current?.click()}
                        disabled={disabled || sending}
                        title="Upload an audio file"
                    >
                        <Upload />
                        <span className="sr-only">Upload audio</span>
                    </Button>
                </>
            )}
        </div>
    )
}

function MessageBubble({ message }) {
    const outgoing = message.sender !== "user"
    const who =
        message.sender === "agent" ? "Staff" : message.sender === "bot" ? "Assistant" : "Student"
    const isVoice = message.message_type === "audio"
    const hasTranscript = isVoice && message.body && message.body !== "[voice note]"

    return (
        <div
            className={cn(
                "flex items-end gap-2",
                outgoing ? "justify-end" : "justify-start"
            )}
        >
            {!outgoing ? (
                <Avatar size="sm" className="mb-0.5">
                    <AvatarFallback>{initials(who)}</AvatarFallback>
                </Avatar>
            ) : null}
            <div
                className={cn(
                    "max-w-[85%] space-y-1 rounded-nested border px-3 py-2 text-sm sm:max-w-[75%]",
                    outgoing
                        ? "border-foreground/10 bg-foreground text-background"
                        : "bg-muted text-foreground"
                )}
            >
                <div
                    className={cn(
                        "flex items-center gap-2 text-xs",
                        outgoing ? "text-background/70" : "text-muted-foreground"
                    )}
                >
                    <span className="font-medium">{who}</span>
                    <span className="tabular-nums">{formatDateTime(message.created_at)}</span>
                </div>
                {isVoice ? (
                    <span className="flex items-center gap-1.5 font-medium">
                        <Volume2 className="size-4" aria-hidden="true" />
                        Voice note
                    </span>
                ) : null}
                {isVoice ? (
                    hasTranscript ? (
                        <p className="whitespace-pre-wrap text-pretty text-xs opacity-80">
                            “{message.body}”
                        </p>
                    ) : null
                ) : (
                    <p className="whitespace-pre-wrap text-pretty">{message.body}</p>
                )}
            </div>
        </div>
    )
}
