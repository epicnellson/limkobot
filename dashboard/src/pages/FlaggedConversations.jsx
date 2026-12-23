import { useState } from "react"
import { Inbox } from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import StatusDot from "@/components/shared/StatusDot"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import { useApiData } from "@/hooks/use-api-data"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const severityTones = { high: "high", medium: "medium", low: "low" }
const filters = [
    { value: "open", label: "Open" },
    { value: "resolved", label: "Resolved" },
    { value: "all", label: "All" },
]

function severityTone(value) {
    return severityTones[String(value ?? "").toLowerCase()] ?? "neutral"
}

function severityLabel(value) {
    const label = String(value ?? "")
    return label ? label.charAt(0).toUpperCase() + label.slice(1) : "Flagged"
}

function shortId(value) {
    return value ? String(value).slice(0, 8) : "—"
}

export default function FlaggedConversations() {
    const [filter, setFilter] = useState("open")
    const { data, error, isLoading, refetch } = useApiData("/admin/flags")

    const allFlags = [...(data ?? [])].sort(
        (left, right) =>
            new Date(right.timestamp ?? 0).getTime() -
            new Date(left.timestamp ?? 0).getTime()
    )
    const visibleFlags = allFlags.filter((flag) =>
        filter === "all" ? true : filter === "open" ? !flag.resolved : flag.resolved
    )
    const openCount = allFlags.filter((flag) => !flag.resolved).length
    const counts = {
        open: openCount,
        resolved: allFlags.length - openCount,
        all: allFlags.length,
    }

    return (
        <>
            <PageHeader
                title="Flagged Conversations"
                description={
                    error || isLoading ? (
                        "Messages escalated by the assistant."
                    ) : (
                        <>
                            Messages escalated by the assistant —{" "}
                            <span className="tabular-nums">{openCount}</span> open,{" "}
                            <span className="tabular-nums">{allFlags.length}</span> total.
                        </>
                    )
                }
            />

            <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                <div className="h-1 bg-foreground" aria-hidden="true" />

                <div className="flex flex-col gap-3 px-(--surface-padding) pt-5 pb-4 sm:flex-row sm:items-end sm:justify-between">
                    <div className="min-w-0">
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Review queue
                        </p>
                        <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                            <h2 className="font-heading text-2xl leading-tight font-semibold tracking-tight">
                                Conversations
                            </h2>
                            <p className="text-xs text-muted-foreground tabular-nums">
                                {error
                                    ? "Unavailable"
                                    : isLoading
                                      ? "Loading flags…"
                                      : `${visibleFlags.length} shown`}
                            </p>
                        </div>
                    </div>
                </div>

                <div
                    className="flex flex-wrap items-center gap-1.5 border-t border-border/70 px-(--surface-padding) py-2.5"
                    role="group"
                    aria-label="Filter conversations"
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
                            {!error && !isLoading ? (
                                <span className="text-xs text-muted-foreground tabular-nums">
                                    {counts[item.value]}
                                </span>
                            ) : null}
                        </Button>
                    ))}
                </div>

                {error ? (
                    <div className="border-t border-border/70">
                        <ErrorState
                            title="Flags unavailable"
                            message={error.message}
                            onRetry={refetch}
                        />
                    </div>
                ) : isLoading ? (
                    <div
                        className="space-y-5 border-t border-border/70 p-(--surface-padding)"
                        aria-hidden="true"
                    >
                        {[0, 1, 2, 3].map((row) => (
                            <div key={row} className="flex items-start gap-4">
                                <div className="min-w-0 flex-1 space-y-2">
                                    <Skeleton className="h-4 w-2/3" />
                                    <Skeleton className="h-3 w-32" />
                                </div>
                                <Skeleton className="h-4 w-16" />
                            </div>
                        ))}
                    </div>
                ) : visibleFlags.length === 0 ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <Inbox className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                {filter === "open"
                                    ? "Nothing needs review"
                                    : "No conversations here"}
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                {filter === "open"
                                    ? "All escalated messages have been resolved."
                                    : "Try another filter to see more conversations."}
                            </p>
                        </div>
                    </div>
                ) : (
                    <div className="border-t border-border/70 p-(--surface-padding)">
                        <div className="overflow-x-auto rounded-nested border border-border/70">
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-b border-border/70 hover:bg-transparent">
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Message
                                        </TableHead>
                                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground sm:table-cell">
                                            Severity
                                        </TableHead>
                                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground lg:table-cell">
                                            Conversation
                                        </TableHead>
                                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground md:table-cell">
                                            Flagged
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-right text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Status
                                        </TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {visibleFlags.map((flag) => (
                                        <TableRow
                                            key={flag.flag_id}
                                            className="border-b border-border/50 last:border-b-0 hover:bg-muted/40"
                                        >
                                            <TableCell className="px-3 py-3 align-top whitespace-normal">
                                                <div className="max-w-xl min-w-0">
                                                    <p
                                                        className={cn(
                                                            "text-sm leading-relaxed text-pretty",
                                                            !flag.message_text &&
                                                                "text-muted-foreground"
                                                        )}
                                                    >
                                                        {flag.message_text ||
                                                            "No message text recorded."}
                                                    </p>
                                                    <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground lg:hidden">
                                                        <StatusDot
                                                            tone={severityTone(flag.severity)}
                                                            className="text-xs font-medium sm:hidden"
                                                        >
                                                            {severityLabel(flag.severity)} priority
                                                        </StatusDot>
                                                        <span className="font-mono tabular-nums lg:hidden">
                                                            log {shortId(flag.log_id)}
                                                        </span>
                                                        <span className="tabular-nums md:hidden">
                                                            {formatDateTime(flag.timestamp)}
                                                        </span>
                                                    </div>
                                                </div>
                                            </TableCell>
                                            <TableCell className="hidden px-3 py-3 align-top sm:table-cell">
                                                <StatusDot
                                                    tone={severityTone(flag.severity)}
                                                    className="text-xs font-medium whitespace-nowrap"
                                                >
                                                    {severityLabel(flag.severity)} priority
                                                </StatusDot>
                                            </TableCell>
                                            <TableCell className="hidden px-3 py-3 align-top font-mono text-xs whitespace-nowrap text-muted-foreground tabular-nums lg:table-cell">
                                                {shortId(flag.log_id)}
                                            </TableCell>
                                            <TableCell className="hidden px-3 py-3 align-top text-xs whitespace-nowrap text-muted-foreground tabular-nums md:table-cell">
                                                {formatDateTime(flag.timestamp)}
                                            </TableCell>
                                            <TableCell className="px-3 py-3 text-right align-top">
                                                <StatusDot
                                                    tone={flag.resolved ? "resolved" : "pending"}
                                                    className="text-xs font-medium whitespace-nowrap"
                                                >
                                                    {flag.resolved ? "Resolved" : "Open"}
                                                </StatusDot>
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    </div>
                )}
            </Card>
        </>
    )
}
