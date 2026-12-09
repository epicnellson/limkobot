import { useEffect, useRef, useState } from "react"
import {
    CheckCheck,
    CircleAlert,
    HandHelping,
    Inbox,
    MessageSquareReply,
    Send,
} from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import StatusDot from "@/components/shared/StatusDot"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { useApiData } from "@/hooks/use-api-data"
import { api, getUser } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const POLL_MS = 7000

const filters = [
    { value: "open", label: "Open" },
    { value: "resolved", label: "Resolved" },
    { value: "all", label: "All" },
]

const statusTones = { waiting: "pending", assigned: "medium", resolved: "resolved" }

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

export default function SupportInbox() {
    const me = getUser()
    const [filter, setFilter] = useState("open")
    const [selectedId, setSelectedId] = useState(null)
    const { data, error, isLoading, refetch } = useApiData("/admin/support/tickets", {
        params: { status_filter: filter },
        pollMs: POLL_MS,
    })

    const tickets = data ?? []
    const openCount = tickets.filter(
        (ticket) => ticket.status === "waiting" || ticket.status === "assigned"
    ).length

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
                            <span className="tabular-nums">{openCount}</span> open,{" "}
                            <span className="tabular-nums">{tickets.length}</span> total.
                        </>
                    )
                }
            />

            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex flex-col gap-3 border-b px-(--surface-padding) py-3">
                        <div
                            className="flex items-center gap-1"
                            role="group"
                            aria-label="Filter tickets"
                        >
                            {filters.map((item) => (
                                <Button
                                    key={item.value}
                                    type="button"
                                    size="sm"
                                    variant={filter === item.value ? "secondary" : "ghost"}
                                    aria-pressed={filter === item.value}
                                    onClick={() => setFilter(item.value)}
                                >
                                    {item.label}
                                </Button>
                            ))}
                        </div>
                        <p className="text-xs text-muted-foreground tabular-nums">
                            {error
                                ? "Unavailable"
                                : isLoading && !data
                                  ? "Loading tickets…"
                                  : `${tickets.length} shown`}
                        </p>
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
                                <div key={row} className="space-y-2">
                                    <Skeleton className="h-3 w-28" />
                                    <Skeleton className="h-4 w-2/3" />
                                    <Skeleton className="h-3 w-20" />
                                </div>
                            ))}
                        </div>
                    ) : tickets.length === 0 ? (
                        <div className="flex flex-col items-center gap-3 p-10 text-center">
                            <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                                <Inbox className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="text-sm font-medium">
                                    {filter === "open"
                                        ? "Inbox is clear"
                                        : "No tickets here"}
                                </p>
                                <p className="mt-1 text-sm text-muted-foreground">
                                    {filter === "open"
                                        ? "No students are waiting for staff right now."
                                        : "Try another filter to see more tickets."}
                                </p>
                            </div>
                        </div>
                    ) : (
                        <ul className="max-h-[36rem] divide-y overflow-y-auto">
                            {tickets.map((ticket) => {
                                const active = ticket.id === selectedId
                                return (
                                    <li key={ticket.id}>
                                        <button
                                            type="button"
                                            onClick={() => setSelectedId(ticket.id)}
                                            aria-current={active ? "true" : undefined}
                                            className={cn(
                                                "flex w-full flex-col gap-1.5 px-(--surface-padding) py-3 text-left transition-colors hover:bg-muted/40 focus-visible:outline-2 focus-visible:outline-offset-2",
                                                active && "bg-muted/60"
                                            )}
                                        >
                                            <div className="flex items-center justify-between gap-3">
                                                <StatusDot
                                                    tone={statusTone(ticket.status)}
                                                    className="text-xs font-medium"
                                                >
                                                    {statusLabel(ticket.status)}
                                                </StatusDot>
                                                <span className="text-xs text-muted-foreground tabular-nums">
                                                    {formatDateTime(
                                                        ticket.last_activity_at ??
                                                            ticket.created_at
                                                    )}
                                                </span>
                                            </div>
                                            <p className="truncate text-sm font-medium">
                                                {ticket.student_name ||
                                                    ticket.student_phone ||
                                                    "Unknown student"}
                                            </p>
                                            <p className="truncate text-xs text-muted-foreground">
                                                {ticket.subject || "Support request"}
                                            </p>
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
                    <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                        <div className="flex flex-col items-center gap-3 p-12 text-center">
                            <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                                <MessageSquareReply className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="text-sm font-medium">Select a conversation</p>
                                <p className="mt-1 text-sm text-muted-foreground">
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
    const [actionError, setActionError] = useState("")
    const [busy, setBusy] = useState("")
    const messagesEnd = useRef(null)

    const messages = data?.messages ?? []
    const messageCount = messages.length

    useEffect(() => {
        if (!messageCount) return
        messagesEnd.current?.scrollIntoView({ block: "end" })
    }, [messageCount])

    const resolved = data?.status === "resolved"
    const claimedByMe = Boolean(meId) && data?.assigned_user_id === meId
    const claimedByOther =
        Boolean(data?.assigned_user_id) && data?.assigned_user_id !== meId
    const canClaim = Boolean(data) && !resolved && !data?.assigned_user_id
    const canReply = Boolean(data) && !resolved && claimedByMe
    const canResolve = Boolean(data) && !resolved && (claimedByMe || !data?.assigned_user_id)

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

    async function send(event) {
        event?.preventDefault()
        const body = reply.trim()
        if (!body) return
        await run(
            "send",
            () =>
                api(`/admin/support/tickets/${ticketId}/messages`, {
                    method: "POST",
                    body: { body },
                }),
            { after: () => setReply("") }
        )
    }

    function resolve() {
        run("resolve", () =>
            api(`/admin/support/tickets/${ticketId}/resolve`, { method: "POST" })
        )
    }

    if (error) {
        return (
            <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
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
            <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                <div className="space-y-4 p-(--surface-padding)">
                    <Skeleton className="h-5 w-40" />
                    <Skeleton className="h-3 w-64" />
                    <div className="space-y-3 pt-4">
                        {[0, 1, 2, 3].map((row) => (
                            <Skeleton key={row} className="h-12 w-full" />
                        ))}
                    </div>
                </div>
            </Card>
        )
    }

    return (
        <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
            <div className="flex flex-col gap-3 border-b px-(--surface-padding) py-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <h2 className="truncate text-sm font-semibold">
                            {data.student_name || data.student_phone || "Unknown student"}
                        </h2>
                        <StatusDot
                            tone={statusTone(data.status)}
                            className="text-xs font-medium"
                        >
                            {statusLabel(data.status)}
                        </StatusDot>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {data.subject || "Support request"} ·{" "}
                        <span className="font-mono tabular-nums">
                            {shortId(data.conversation_id)}
                        </span>
                        {data.student_phone ? ` · ${data.student_phone}` : ""}
                    </p>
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
                <div className="border-b px-(--surface-padding) py-2">
                    <p className="text-xs text-muted-foreground">
                        Another staff member has claimed this ticket. You can watch, but
                        only they can reply.
                    </p>
                </div>
            ) : null}

            <div className="max-h-[28rem] space-y-3 overflow-y-auto px-(--surface-padding) py-4">
                {messages.length === 0 ? (
                    <p className="py-8 text-center text-sm text-muted-foreground">
                        No messages yet.
                    </p>
                ) : (
                    messages.map((message) => (
                        <MessageBubble key={message.id} message={message} />
                    ))
                )}
                <div ref={messagesEnd} />
            </div>

            <div className="space-y-3 border-t px-(--surface-padding) py-4">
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
                    <div className="flex flex-wrap gap-1.5">
                        {canned.map((item) => (
                            <Button
                                key={item.body}
                                type="button"
                                size="sm"
                                variant="outline"
                                className="h-auto max-w-full justify-start whitespace-normal py-1 text-left text-xs"
                                onClick={() => setReply(item.body)}
                            >
                                <span className="line-clamp-1">{item.body}</span>
                            </Button>
                        ))}
                    </div>
                ) : null}

                <form onSubmit={send} aria-busy={busy === "send"} className="space-y-2">
                    <Textarea
                        value={reply}
                        onChange={(event) => setReply(event.target.value)}
                        placeholder={
                            canReply
                                ? "Write a reply — it is sent to the student on WhatsApp…"
                                : "Claim the ticket to reply…"
                        }
                        className="min-h-24 resize-y"
                        maxLength={4096}
                        disabled={!canReply || busy === "send"}
                    />
                    <div className="flex items-center justify-between gap-3">
                        <span className="text-xs text-muted-foreground tabular-nums">
                            {reply.length.toLocaleString()} / 4,096
                        </span>
                        <Button
                            type="submit"
                            size="sm"
                            disabled={!canReply || !reply.trim() || busy === "send"}
                        >
                            {busy === "send" ? <Spinner /> : <Send />}
                            Send to WhatsApp
                        </Button>
                    </div>
                </form>
            </div>
        </Card>
    )
}

function MessageBubble({ message }) {
    const outgoing = message.sender !== "user"
    const who =
        message.sender === "agent" ? "Staff" : message.sender === "bot" ? "Assistant" : "Student"

    return (
        <div className={cn("flex", outgoing ? "justify-end" : "justify-start")}>
            <div
                className={cn(
                    "max-w-[85%] space-y-1 rounded-nested px-3 py-2 text-sm",
                    outgoing
                        ? "bg-primary text-primary-foreground"
                        : "bg-muted text-foreground"
                )}
            >
                <div
                    className={cn(
                        "flex items-center gap-2 text-xs",
                        outgoing ? "text-primary-foreground/70" : "text-muted-foreground"
                    )}
                >
                    <span className="font-medium">{who}</span>
                    <span className="tabular-nums">{formatDateTime(message.created_at)}</span>
                </div>
                <p className="whitespace-pre-wrap text-pretty">{message.body}</p>
            </div>
        </div>
    )
}
