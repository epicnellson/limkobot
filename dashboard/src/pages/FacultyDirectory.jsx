import { useRef, useState } from "react"
import { Building2, CircleAlert, CircleCheck, FileText, Upload } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import ErrorState from "@/components/shared/ErrorState"
import StatusDot from "@/components/shared/StatusDot"
import { useToast } from "@/components/shared/use-toast"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table"
import { useApiData } from "@/hooks/use-api-data"
import { api } from "@/lib/api"

const MAX_FILE_BYTES = 2 * 1024 * 1024
const ACCEPTED_TYPES = ".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"

export default function FacultyDirectory() {
    const fileInput = useRef(null)
    const [file, setFile] = useState(null)
    const [report, setReport] = useState(null)
    const [error, setError] = useState(null)
    const [busy, setBusy] = useState(false)
    const [busyAction, setBusyAction] = useState(null)
    const [confirmOpen, setConfirmOpen] = useState(false)
    const toast = useToast()
    const directory = useApiData("/admin/faculty", { pollMs: 30000 })

    function chooseFile(nextFile) {
        setError(null)
        setReport(null)
        if (!nextFile) {
            setFile(null)
            return
        }
        if (nextFile.size > MAX_FILE_BYTES) {
            setError("Faculty file is larger than 2 MB.")
            setFile(null)
            return
        }
        setFile(nextFile)
    }

    function removeFile() {
        setFile(null)
        if (fileInput.current) fileInput.current.value = ""
    }

    async function runImport(dryRun) {
        setBusy(true)
        setBusyAction(dryRun ? "preview" : "apply")
        setError(null)
        try {
            const formData = new FormData()
            formData.append("file", file)
            formData.append("dry_run", String(dryRun))
            const result = await api("/admin/faculty/import", {
                method: "POST",
                formData,
            })
            setReport(result)
            if (!dryRun) {
                directory.refetch()
                toast.success("Faculty directory import applied")
            } else {
                toast.success("Preview ready")
            }
        } catch (raised) {
            setError(raised.message)
            toast.error(raised.message)
        } finally {
            setBusy(false)
            setBusyAction(null)
        }
    }

    function submit(dryRun) {
        if (!file) {
            const message = "Choose a CSV file first."
            setError(message)
            toast.error(message)
            return
        }
        if (dryRun) {
            runImport(true)
            return
        }
        setConfirmOpen(true)
    }

    const departments = directory.data?.departments ?? []

    return (
        <>
            <PageHeader
                title="Faculty Directory"
                description="Departments, programmes, HODs and contacts used by the Faculty menu."
            />

            <div className="space-y-6">
                <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />

                    <div className="flex flex-col gap-1 border-b border-border/70 px-(--surface-padding) pt-5 pb-4">
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Import
                        </p>
                        <h2 className="font-heading text-xl font-semibold tracking-tight">
                            Faculty directory import
                        </h2>
                        <p className="mt-1 text-sm text-pretty text-muted-foreground">
                            Preview a file before applying it, or apply it directly to the
                            directory.
                        </p>
                    </div>

                    <div className="space-y-4 p-(--surface-padding)">
                        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                            <div className="flex min-w-0 flex-wrap items-center gap-3">
                                <input
                                    ref={fileInput}
                                    type="file"
                                    accept={ACCEPTED_TYPES}
                                    className="hidden"
                                    aria-label="Faculty CSV file"
                                    onChange={(event) =>
                                        chooseFile(event.target.files?.[0] ?? null)
                                    }
                                />
                                <Button
                                    type="button"
                                    variant="outline"
                                    onClick={() => fileInput.current?.click()}
                                    disabled={busy}
                                >
                                    <Upload /> {file ? "Replace file" : "Choose file"}
                                </Button>
                                {file ? (
                                    <div className="flex min-w-0 items-center gap-2 rounded-nested border border-border/70 bg-muted/20 px-3 py-2">
                                        <FileText
                                            className="size-4 shrink-0 text-muted-foreground"
                                            aria-hidden="true"
                                        />
                                        <div className="min-w-0">
                                            <p className="max-w-52 truncate text-sm font-medium">
                                                {file.name}
                                            </p>
                                            <p className="text-xs text-muted-foreground tabular-nums">
                                                {(file.size / 1024).toFixed(1)} KB
                                            </p>
                                        </div>
                                        <Button
                                            type="button"
                                            variant="ghost"
                                            size="sm"
                                            onClick={removeFile}
                                            disabled={busy}
                                        >
                                            Remove
                                        </Button>
                                    </div>
                                ) : null}
                            </div>

                            <div className="flex flex-wrap gap-2 sm:justify-end">
                                <Button
                                    type="button"
                                    onClick={() => submit(true)}
                                    disabled={busy || !file}
                                >
                                    {busy && busyAction === "preview" ? (
                                        <Spinner />
                                    ) : (
                                        <CircleCheck />
                                    )}
                                    Preview
                                </Button>
                                <Button
                                    type="button"
                                    variant="outline"
                                    onClick={() => submit(false)}
                                    disabled={busy || !file}
                                >
                                    {busy && busyAction === "apply" ? (
                                        <Spinner />
                                    ) : (
                                        <Upload />
                                    )}
                                    Apply import
                                </Button>
                            </div>
                        </div>

                        {!file ? (
                            <p className="text-xs text-pretty text-muted-foreground">
                                CSV with code, name, hod, hod contact, year leaders, contact,
                                programmes
                            </p>
                        ) : null}

                        {busy ? (
                            <p
                                className="flex items-center gap-2 text-xs text-muted-foreground"
                                role="status"
                            >
                                <Spinner />
                                {busyAction === "preview"
                                    ? "Running dry-run preview..."
                                    : "Applying faculty directory import..."}
                            </p>
                        ) : null}

                        {error ? (
                            <Alert variant="destructive">
                                <CircleAlert />
                                <AlertDescription>{error}</AlertDescription>
                            </Alert>
                        ) : null}
                    </div>
                </Card>

                {report ? (
                    <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                        <div className="h-1 bg-foreground" aria-hidden="true" />

                        <div className="border-b border-border/70 px-(--surface-padding) pt-5 pb-4">
                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                Report
                            </p>
                            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                                <h2 className="font-heading text-xl font-semibold tracking-tight">
                                    {report.dry_run ? "Preview report" : "Import applied"}
                                </h2>
                                <StatusDot
                                    tone={report.dry_run ? "pending" : "resolved"}
                                    className="text-xs font-medium whitespace-nowrap"
                                >
                                    {report.dry_run ? "Dry run preview" : "Applied"}
                                </StatusDot>
                            </div>
                            <p className="mt-1 text-sm text-muted-foreground">
                                {report.dry_run
                                    ? "No changes were written to the directory."
                                    : "The faculty directory has been refreshed."}
                            </p>
                        </div>

                        <div className="grid grid-cols-1 divide-y divide-border/70 sm:grid-cols-3 sm:divide-x sm:divide-y-0">
                            <div className="p-(--surface-padding)">
                                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                    Departments
                                </p>
                                <p className="mt-1 font-heading text-2xl font-semibold tracking-tight tabular-nums">
                                    {report.departments ?? 0}
                                </p>
                            </div>
                            <div className="p-(--surface-padding)">
                                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                    Created
                                </p>
                                <p className="mt-1 font-heading text-2xl font-semibold tracking-tight tabular-nums">
                                    {report.created ?? 0}
                                </p>
                            </div>
                            <div className="p-(--surface-padding)">
                                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                    Updated
                                </p>
                                <p className="mt-1 font-heading text-2xl font-semibold tracking-tight tabular-nums">
                                    {report.updated ?? 0}
                                </p>
                            </div>
                        </div>
                    </Card>
                ) : null}

                <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />

                    <div className="flex flex-col gap-3 border-b border-border/70 px-(--surface-padding) pt-5 pb-4 sm:flex-row sm:items-start sm:justify-between">
                        <div>
                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                Directory
                            </p>
                            <h2 className="mt-1 font-heading text-xl font-semibold tracking-tight">
                                Departments
                            </h2>
                        </div>
                        {!directory.isLoading && !directory.error ? (
                            <span className="self-start rounded-full border border-border/70 px-2 py-0.5 text-[11px] text-muted-foreground tabular-nums">
                                {departments.length} total
                            </span>
                        ) : null}
                    </div>

                    {directory.error ? (
                        <ErrorState
                            title="Directory unavailable"
                            message={directory.error.message}
                            onRetry={directory.refetch}
                        />
                    ) : directory.isLoading ? (
                        <div className="divide-y divide-border/60" aria-hidden="true">
                            {[0, 1, 2].map((row) => (
                                <div
                                    key={row}
                                    className="space-y-2 px-(--surface-padding) py-4"
                                >
                                    <div className="flex items-center justify-between gap-3">
                                        <Skeleton className="h-4 w-24" />
                                        <Skeleton className="h-3 w-16" />
                                    </div>
                                    <Skeleton className="h-3 w-2/3" />
                                    <Skeleton className="h-3 w-1/2" />
                                </div>
                            ))}
                        </div>
                    ) : departments.length === 0 ? (
                        <div className="flex flex-col items-center gap-4 px-(--surface-padding) py-14 text-center">
                            <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                                <Building2 className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="font-heading text-lg font-semibold tracking-tight">
                                    No departments yet
                                </p>
                                <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                    Departments will appear here once the faculty directory is
                                    populated.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <>
                            <div className="divide-y divide-border/60 sm:hidden">
                                {departments.map((item) => (
                                    <div
                                        key={item.code}
                                        className="space-y-3 px-(--surface-padding) py-4"
                                    >
                                        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                                            <p className="font-heading text-base font-semibold tracking-tight">
                                                {item.name}
                                            </p>
                                            <span className="rounded-full border border-border/70 px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                                                {item.code}
                                            </span>
                                        </div>
                                        <dl className="grid grid-cols-1 gap-2 text-sm">
                                            <div>
                                                <dt className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                                    HOD
                                                </dt>
                                                <dd className="mt-0.5">
                                                    {item.hod_name || "-"}
                                                </dd>
                                                {item.hod_contact ? (
                                                    <dd className="text-xs break-words text-muted-foreground">
                                                        {item.hod_contact}
                                                    </dd>
                                                ) : null}
                                            </div>
                                            <div>
                                                <dt className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                                    Year leaders
                                                </dt>
                                                <dd className="mt-0.5">
                                                    {item.year_leaders || "-"}
                                                </dd>
                                            </div>
                                            <div>
                                                <dt className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                                    Contact
                                                </dt>
                                                <dd className="mt-0.5 break-words">
                                                    {item.contact || "-"}
                                                </dd>
                                            </div>
                                            <div>
                                                <dt className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                                    Programmes
                                                </dt>
                                                <dd className="mt-0.5 text-xs break-words text-muted-foreground">
                                                    {(item.programmes ?? []).join(", ") || "-"}
                                                </dd>
                                            </div>
                                        </dl>
                                    </div>
                                ))}
                            </div>

                            <div className="hidden p-(--surface-padding) sm:block">
                                <div className="overflow-x-auto rounded-nested border border-border/70">
                                    <Table>
                                        <TableHeader>
                                            <TableRow className="border-b border-border/70 hover:bg-transparent">
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    Code
                                                </TableHead>
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    Name
                                                </TableHead>
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    HOD
                                                </TableHead>
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    Year leaders
                                                </TableHead>
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    Contact
                                                </TableHead>
                                                <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                                    Programmes
                                                </TableHead>
                                            </TableRow>
                                        </TableHeader>
                                        <TableBody>
                                            {departments.map((item) => (
                                                <TableRow
                                                    key={item.code}
                                                    className="border-b border-border/50 last:border-b-0 hover:bg-muted/40"
                                                >
                                                    <TableCell className="px-3 py-3 align-top font-mono text-xs whitespace-nowrap">
                                                        {item.code}
                                                    </TableCell>
                                                    <TableCell className="px-3 py-3 align-top font-medium">
                                                        {item.name}
                                                    </TableCell>
                                                    <TableCell className="px-3 py-3 align-top">
                                                        {item.hod_name || "-"}
                                                        {item.hod_contact ? (
                                                            <span className="block text-xs break-words text-muted-foreground">
                                                                {item.hod_contact}
                                                            </span>
                                                        ) : null}
                                                    </TableCell>
                                                    <TableCell className="px-3 py-3 align-top">
                                                        {item.year_leaders || "-"}
                                                    </TableCell>
                                                    <TableCell className="px-3 py-3 align-top break-words">
                                                        {item.contact || "-"}
                                                    </TableCell>
                                                    <TableCell className="px-3 py-3 align-top text-xs break-words text-muted-foreground">
                                                        {(item.programmes ?? []).join(", ") ||
                                                            "-"}
                                                    </TableCell>
                                                </TableRow>
                                            ))}
                                        </TableBody>
                                    </Table>
                                </div>
                            </div>
                        </>
                    )}
                </Card>
            </div>

            <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title="Apply this faculty directory import?"
                description="Existing departments and contacts will be updated."
                confirmLabel="Apply import"
                cancelLabel="Cancel"
                destructive
                onConfirm={() => runImport(false)}
            />
        </>
    )
}
