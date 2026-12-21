import { Link } from "react-router-dom"
import {
    ArrowRight,
    BookOpenText,
    ChevronRight,
    CircleCheck,
    Flag,
    MessageSquare,
    Upload,
    UsersRound,
} from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import StatCard from "@/components/shared/StatCard"
import StatusDot from "@/components/shared/StatusDot"
import { buttonVariants } from "@/components/ui/button"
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
import { getUser } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const shortcuts = [
    {
        to: "/knowledge-base/upload",
        label: "Add knowledge",
        icon: Upload,
        adminOnly: true,
    },
    { to: "/knowledge-base", label: "Browse knowledge documents", icon: BookOpenText },
    { to: "/students", label: "Look up a student", icon: UsersRound },
    { to: "/flagged", label: "Review flagged conversations", icon: Flag },
]

const severityTones = { high: "high", medium: "medium", low: "low" }

function severityTone(value) {
    return severityTones[String(value ?? "").toLowerCase()] ?? "neutral"
}

function severityLabel(value) {
    const label = String(value ?? "")
    return label ? label.charAt(0).toUpperCase() + label.slice(1) : "Flagged"
}

function SectionHeading({ title, meta }) {
    return (
        <div className="flex items-center justify-between gap-3 border-b border-border px-(--surface-padding) py-3">
            <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                {title}
            </h2>
            {meta ? (
                <span className="text-xs text-muted-foreground tabular-nums">{meta}</span>
            ) : null}
        </div>
    )
}

export default function Dashboard() {
    const isAdmin = getUser()?.role === "admin"
    const visibleShortcuts = shortcuts.filter((item) => !item.adminOnly || isAdmin)
    const statsRequest = useApiData("/admin/dashboard/stats")
    const flagsRequest = useApiData("/admin/flags", {
        params: { resolved: false },
    })

    const stats = statsRequest.data
    const messageCount = stats?.messages
    const openFlags = flagsRequest.data ?? []
    const recentFlags = openFlags.slice(0, 3)

    const metrics = [
        {
            label: "Users",
            value: stats?.users ?? "—",
            hint: "Registered accounts",
            icon: UsersRound,
            loading: statsRequest.isLoading,
        },
        {
            label: "Open flags",
            value: flagsRequest.error ? "—" : openFlags.length,
            hint: "Awaiting review",
            icon: Flag,
            loading: flagsRequest.isLoading,
        },
        {
            label: "Knowledge documents",
            value: stats?.documents ?? "—",
            hint: "Available to the assistant",
            icon: BookOpenText,
            loading: statsRequest.isLoading,
        },
        {
            label: "Conversations",
            value: stats?.conversations ?? "—",
            hint:
                messageCount === undefined
                    ? "All channels"
                    : `${messageCount.toLocaleString()} ${
                          messageCount === 1 ? "message" : "messages"
                      }`,
            icon: MessageSquare,
            loading: statsRequest.isLoading,
        },
    ]

    return (
        <>
            <PageHeader
                title="Dashboard overview"
                description="A snapshot of student activity and the queues that need your attention."
                actions={
                    <Link to="/flagged" className={buttonVariants()}>
                        Review flags
                        <ArrowRight />
                    </Link>
                }
            />

            <section
                aria-label="Key metrics"
                className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
            >
                {statsRequest.error ? (
                    <Card className="col-span-full gap-0 rounded-surface py-0">
                        <ErrorState
                            title="Metrics unavailable"
                            message={statsRequest.error.message}
                            onRetry={statsRequest.refetch}
                        />
                    </Card>
                ) : (
                    metrics.map((metric) => (
                        <StatCard key={metric.label} {...metric} />
                    ))
                )}
            </section>

            <div className="mt-6 grid gap-4 lg:grid-cols-3">
                <Card className="gap-0 overflow-hidden rounded-surface py-0 [--card-spacing:var(--surface-padding)] lg:col-span-2">
                    <SectionHeading
                        title="Needs attention"
                        meta={
                            flagsRequest.isLoading || flagsRequest.error
                                ? null
                                : `${openFlags.length} open`
                        }
                    />

                    {flagsRequest.error ? (
                        <ErrorState
                            title="Flags unavailable"
                            message={flagsRequest.error.message}
                            onRetry={flagsRequest.refetch}
                            className="p-6"
                        />
                    ) : flagsRequest.isLoading ? (
                        <div className="divide-y divide-border" aria-hidden="true">
                            {[0, 1, 2].map((row) => (
                                <div
                                    key={row}
                                    className="flex flex-wrap items-center gap-x-4 gap-y-2 px-(--surface-padding) py-3"
                                >
                                    <Skeleton className="h-3 w-20" />
                                    <Skeleton className="h-4 flex-1 basis-40" />
                                    <Skeleton className="ml-auto h-3 w-28" />
                                </div>
                            ))}
                        </div>
                    ) : recentFlags.length === 0 ? (
                        <div className="flex flex-col items-center gap-3 p-10 text-center">
                            <span className="grid size-10 place-items-center rounded-nested border border-border bg-muted/40 text-muted-foreground">
                                <CircleCheck className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="text-sm font-medium text-foreground">
                                    No open flags
                                </p>
                                <p className="mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                    Messages escalated by the assistant will appear here.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <Table>
                            <TableHeader>
                                <TableRow className="hover:bg-transparent">
                                    <TableHead className="w-36 pl-(--surface-padding)">
                                        Severity
                                    </TableHead>
                                    <TableHead>Message</TableHead>
                                    <TableHead className="w-40 pr-(--surface-padding) text-right">
                                        Flagged
                                    </TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {recentFlags.map((flag) => (
                                    <TableRow key={flag.flag_id}>
                                        <TableCell className="pl-(--surface-padding) align-top">
                                            <StatusDot
                                                tone={severityTone(flag.severity)}
                                                className="text-xs font-medium"
                                            >
                                                {severityLabel(flag.severity)}
                                            </StatusDot>
                                        </TableCell>
                                        <TableCell className="align-top">
                                            <p className="line-clamp-2 text-sm text-pretty text-muted-foreground">
                                                {flag.message_text ||
                                                    "No message text recorded."}
                                            </p>
                                        </TableCell>
                                        <TableCell className="pr-(--surface-padding) text-right align-top text-xs text-muted-foreground tabular-nums whitespace-nowrap">
                                            {formatDateTime(flag.timestamp)}
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    )}

                    <div className="border-t border-border px-(--surface-padding) py-2">
                        <Link
                            to="/flagged"
                            className={cn(
                                buttonVariants({ variant: "link", size: "sm" }),
                                "px-0"
                            )}
                        >
                            View all conversations
                            <ArrowRight />
                        </Link>
                    </div>
                </Card>

                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <SectionHeading title="Shortcuts" />
                    <nav aria-label="Shortcuts" className="p-2">
                        {visibleShortcuts.map(({ to, label, icon: Icon }) => (
                            <Link
                                key={to}
                                to={to}
                                className="flex items-center gap-3 rounded-nested px-2 py-2.5 text-sm text-foreground transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                            >
                                <Icon
                                    className="size-4 shrink-0 text-muted-foreground"
                                    aria-hidden="true"
                                />
                                <span className="min-w-0 flex-1 text-balance">{label}</span>
                                <ChevronRight
                                    className="size-4 shrink-0 text-muted-foreground"
                                    aria-hidden="true"
                                />
                            </Link>
                        ))}
                    </nav>
                </Card>
            </div>
        </>
    )
}
