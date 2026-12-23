import { useState } from "react"
import { Search, SearchX, UserRound } from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import SearchField from "@/components/shared/SearchField"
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

export default function StudentLookup() {
    const [query, setQuery] = useState("")
    const { data, error, isLoading, refetch } = useApiData("/admin/users")

    const allStudents = (data ?? []).filter((account) => account.role === "student")
    const normalizedQuery = query.trim().toLowerCase()
    const visibleStudents = normalizedQuery
        ? allStudents.filter((student) =>
              [student.full_name, student.phone, student.student_id].some((value) =>
                  String(value ?? "")
                      .toLowerCase()
                      .includes(normalizedQuery)
              )
          )
        : allStudents

    return (
        <>
            <PageHeader
                title="Student Lookup"
                description="Find a student by name, phone number or student ID."
            />

            <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                <div className="h-1 bg-foreground" aria-hidden="true" />

                <div className="flex flex-col gap-4 px-(--surface-padding) pt-5 pb-4 sm:flex-row sm:items-end sm:justify-between">
                    <div className="min-w-0">
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Directory
                        </p>
                        <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                            <h2 className="font-heading text-2xl leading-tight font-semibold tracking-tight">
                                Students
                            </h2>
                            <p className="text-xs text-muted-foreground tabular-nums">
                                {error
                                    ? "Couldn't load students"
                                    : isLoading
                                      ? "Loading students…"
                                      : `${visibleStudents.length} of ${allStudents.length} shown`}
                            </p>
                        </div>
                    </div>
                    <SearchField
                        value={query}
                        onChange={setQuery}
                        label="Search students"
                        placeholder="Name, phone or student ID…"
                        className="w-full sm:w-72"
                    />
                </div>

                {error ? (
                    <div className="border-t border-border/70">
                        <ErrorState
                            title="Students unavailable"
                            message={error.message}
                            onRetry={refetch}
                        />
                    </div>
                ) : isLoading ? (
                    <div
                        className="space-y-4 border-t border-border/70 p-(--surface-padding)"
                        aria-hidden="true"
                    >
                        {[0, 1, 2, 3].map((row) => (
                            <div key={row} className="flex items-start justify-between gap-4">
                                <div className="min-w-0 flex-1 space-y-2">
                                    <Skeleton className="h-4 w-2/3 max-w-56" />
                                    <Skeleton className="h-3 w-32" />
                                </div>
                                <Skeleton className="h-4 w-16 shrink-0" />
                            </div>
                        ))}
                    </div>
                ) : allStudents.length === 0 ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <UserRound className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                No students yet
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Student accounts will appear here once they are created.
                            </p>
                        </div>
                    </div>
                ) : !normalizedQuery ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <Search className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                Start with a search
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Enter a name, phone number or student ID to find a student
                                record.
                            </p>
                        </div>
                    </div>
                ) : visibleStudents.length === 0 ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <SearchX className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                No students found
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Check the name, phone or student ID and try again.
                            </p>
                        </div>
                        <Button variant="outline" size="sm" onClick={() => setQuery("")}>
                            Clear search
                        </Button>
                    </div>
                ) : (
                    <div className="border-t border-border/70 p-(--surface-padding)">
                        <div className="overflow-x-auto rounded-nested border border-border/70">
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-b border-border/70 hover:bg-transparent">
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Student
                                        </TableHead>
                                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground md:table-cell">
                                            Phone
                                        </TableHead>
                                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground sm:table-cell">
                                            Student ID
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-right text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Verification
                                        </TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {visibleStudents.map((student) => (
                                        <TableRow
                                            key={student.id}
                                            className="border-b border-border/50 last:border-b-0 hover:bg-muted/40"
                                        >
                                            <TableCell className="px-3 py-3 align-top whitespace-normal">
                                                <span className="flex items-start gap-2.5">
                                                    <UserRound
                                                        className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                                                        aria-hidden="true"
                                                    />
                                                    <span className="min-w-0">
                                                        <span className="block text-sm font-medium">
                                                            {student.full_name ||
                                                                "Unnamed student"}
                                                        </span>
                                                        <span className="mt-1 flex flex-wrap gap-x-2.5 gap-y-0.5 text-xs text-muted-foreground">
                                                            <span className="tabular-nums md:hidden">
                                                                {student.phone || "—"}
                                                            </span>
                                                            <span className="font-mono tabular-nums sm:hidden">
                                                                {student.student_id || "—"}
                                                            </span>
                                                        </span>
                                                    </span>
                                                </span>
                                            </TableCell>
                                            <TableCell className="hidden px-3 py-3 align-top text-muted-foreground tabular-nums whitespace-nowrap md:table-cell">
                                                {student.phone || "—"}
                                            </TableCell>
                                            <TableCell className="hidden px-3 py-3 align-top font-mono text-xs text-muted-foreground tabular-nums whitespace-nowrap sm:table-cell">
                                                {student.student_id || "—"}
                                            </TableCell>
                                            <TableCell className="px-3 py-3 text-right align-top">
                                                <StatusDot
                                                    tone={
                                                        student.is_verified
                                                            ? "resolved"
                                                            : "pending"
                                                    }
                                                    className="text-xs font-medium whitespace-nowrap"
                                                >
                                                    {student.is_verified
                                                        ? "Verified"
                                                        : "Not verified"}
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
