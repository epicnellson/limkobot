import { useRef, useState } from "react"
import { CircleAlert, CircleCheck, FileText, History, Upload } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import ErrorState from "@/components/shared/ErrorState"
import StatusDot from "@/components/shared/StatusDot"
import { useToast } from "@/components/shared/use-toast"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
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

const ACTION_STYLES = {
    update: "bg-muted text-foreground",
    create: "bg-success/15 text-success",
    unchanged: "bg-muted text-muted-foreground",
    skip: "bg-muted text-muted-foreground",
    conflict: "bg-destructive/15 text-destructive",
}

function formatTime(value) {
    if (!value) return "-"
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return "-"
    return date.toLocaleString()
}

export default function RegisteredPhoneImport() {
    const fileInput = useRef(null)
    const [file, setFile] = useState(null)
    const [idColumn, setIdColumn] = useState("")
    const [phoneColumn, setPhoneColumn] = useState("")
    const [nameColumn, setNameColumn] = useState("")
    const [report, setReport] = useState(null)
    const [error, setError] = useState(null)
    const [busy, setBusy] = useState(false)
    const [busyAction, setBusyAction] = useState(null)
    const [confirmOpen, setConfirmOpen] = useState(false)
    const toast = useToast()

    const history = useApiData("/admin/registered-phones/imports", { pollMs: 15000 })

    function chooseFile(nextFile) {
        setError(null)
        setReport(null)
        if (!nextFile) {
            setFile(null)
            return
        }
        if (nextFile.size > MAX_FILE_BYTES) {
            setError("Roster file is larger than 2 MB.")
            setFile(null)
            return
        }
        setFile(nextFile)
    }

    async function runImport(dryRun) {
        if (!file) {
            const message = "Choose a CSV file first."
            setError(message)
            toast.error(message)
            return
        }
        setBusy(true)
        setBusyAction(dryRun ? "preview" : "apply")
        setError(null)
        try {
            const formData = new FormData()
            formData.append("file", file)
            formData.append("dry_run", String(dryRun))
            if (idColumn.trim()) formData.append("id_column", idColumn.trim())
            if (phoneColumn.trim()) formData.append("phone_column", phoneColumn.trim())
            if (nameColumn.trim()) formData.append("name_column", nameColumn.trim())
            const result = await api("/admin/registered-phones/import", {
                method: "POST",
                formData,
            })
            setReport(result)
            if (!dryRun) {
                history.refetch()
                toast.success("Roster import applied")
            } else {
                toast.success("Preview ready")
            }
        } catch (raised) {
            setError(raised.message)
            toast.error("Import failed. Check the file and try again.")
        } finally {
            setBusy(false)
            setBusyAction(null)
        }
    }

    function submit(dryRun) {
        if (dryRun) {
            runImport(true)
            return
        }
        if (!file) {
            const message = "Choose a CSV file first."
            setError(message)
            toast.error(message)
            return
        }
        setConfirmOpen(true)
    }

    const imports = history.data ?? []
    const reportRows = report?.rows ?? []

    return (
        <>
            <PageHeader
                title="Registered Phones"
                description="Import the registrar roster so student IDs can be verified by WhatsApp code."
            />

            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
                <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />

                    <div className="border-b border-border/70 px-(--surface-padding) pt-5 pb-4">
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Roster import
                        </p>
                        <h2 className="mt-1 font-heading text-xl font-semibold tracking-tight">
                            Upload roster
                        </h2>
                        <p className="mt-1 max-w-xl text-sm text-pretty text-muted-foreground">
                            CSV or TSV with a header row containing a student ID column and a
                            phone column. Preview first, then apply.
                        </p>
                    </div>

                    <div className="space-y-5 p-(--surface-padding)">
                        <div className="space-y-2">
                            <div className="flex items-center justify-between gap-3">
                                <Label htmlFor="roster-file">Roster file</Label>
                                <span className="text-[11px] text-muted-foreground">
                                    Max 2 MB
                                </span>
                            </div>
                            <div className="rounded-nested border border-border/70 bg-muted/20 p-3">
                                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                                    <div className="flex min-w-0 items-center gap-3">
                                        <span
                                            className={`grid size-10 shrink-0 place-items-center rounded-nested border border-border/70 bg-card ${
                                                file ? "text-success" : "text-muted-foreground"
                                            }`}
                                        >
                                            {file ? (
                                                <CircleCheck className="size-4" aria-hidden="true" />
                                            ) : (
                                                <FileText className="size-4" aria-hidden="true" />
                                            )}
                                        </span>
                                        <div className="min-w-0">
                                            <p
                                                className={`truncate text-sm ${
                                                    file
                                                        ? "font-medium text-foreground"
                                                        : "text-muted-foreground"
                                                }`}
                                            >
                                                {file ? file.name : "No file selected"}
                                            </p>
                                            <p className="mt-0.5 text-xs text-muted-foreground">
                                                {file
                                                    ? `${(file.size / 1024).toFixed(1)} KB Â· CSV, TSV or TXT`
                                                    : "Choose a CSV, TSV or TXT file up to 2 MB."}
                                            </p>
                                        </div>
                                    </div>
                                    <input
                                        id="roster-file"
                                        ref={fileInput}
                                        type="file"
                                        accept={ACCEPTED_TYPES}
                                        className="hidden"
                                        onChange={(event) =>
                                            chooseFile(event.target.files?.[0] ?? null)
                                        }
                                    />
                                    <Button
                                        type="button"
                                        variant="outline"
                                        size="sm"
                                        className="w-full shrink-0 sm:w-auto"
                                        onClick={() => fileInput.current?.click()}
                                        disabled={busy}
                                    >
                                        <Upload /> {file ? "Replace file" : "Choose file"}
                                    </Button>
                                </div>
                            </div>
                        </div>

                        <div className="space-y-3">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                                <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                                    Column mapping
                                </p>
                                <p className="text-xs text-muted-foreground">
                                    Leave blank to auto-detect.
                                </p>
                            </div>
                            <div className="grid gap-3 sm:grid-cols-3">
                                <div className="space-y-2">
                                    <Label htmlFor="id-column">Student ID column</Label>
                                    <Input
                                        id="id-column"
                                        value={idColumn}
                                        onChange={(event) => setIdColumn(event.target.value)}
                                        placeholder="Auto-detect"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label htmlFor="phone-column">Phone column</Label>
                                    <Input
                                        id="phone-column"
                                        value={phoneColumn}
                                        onChange={(event) =>
                                            setPhoneColumn(event.target.value)
                                        }
                                        placeholder="Auto-detect"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label htmlFor="name-column">Name column (optional)</Label>
                                    <Input
                                        id="name-column"
                                        value={nameColumn}
                                        onChange={(event) => setNameColumn(event.target.value)}
                                        placeholder="Auto-detect"
                                    />
                                </div>
                            </div>
                        </div>

                        {error ? (
                            <Alert variant="destructive" className="rounded-nested">
                                <CircleAlert />
                                <AlertDescription>{error}</AlertDescription>
                            </Alert>
                        ) : null}

                        <div className="space-y-3">
                            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                                <Button
                                    type="button"
                                    className="w-full sm:w-auto"
                                    onClick={() => submit(true)}
                                    disabled={busy || !file}
                                    aria-busy={busyAction === "preview"}
                                >
                                    {busyAction === "preview" ? <Spinner /> : <CircleCheck />}
                                    Preview (dry run)
                                </Button>
                                <Button
                                    type="button"
                                    variant="outline"
                                    className="w-full sm:w-auto"
                                    onClick={() => submit(false)}
                                    disabled={busy || !file}
                                    aria-busy={busyAction === "apply"}
                                >
                                    {busyAction === "apply" ? <Spinner /> : <Upload />}
                                    Apply import
                                </Button>
                            </div>
                            {busy ? (
                                <p
                                    className="flex items-center gap-2 text-xs text-muted-foreground"
                                    role="status"
                                >
                                    {busyAction === "preview"
                                        ? "Running dry-run previewâ€¦"
                                        : "Applying roster importâ€¦"}
                                </p>
                            ) : null}
                        </div>
                    </div>
                </Card>

                <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />

                    <div className="flex items-start justify-between gap-3 border-b border-border/70 px-(--surface-padding) pt-5 pb-4">
                        <div>
                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                Activity
                            </p>
                            <h2 className="mt-1 font-heading text-xl font-semibold tracking-tight">
                                Recent imports
                            </h2>
                        </div>
                        {!history.isLoading && !history.error ? (
                            <span className="rounded-full border border-border/70 px-2 py-0.5 text-[11px] text-muted-foreground tabular-nums">
                                {imports.length} total
                            </span>
                        ) : null}
                    </div>

                    {history.error ? (
                        <ErrorState
                            title="History unavailable"
                            message={history.error.message}
                            onRetry={history.refetch}
                        />
                    ) : history.isLoading ? (
                        <div className="divide-y divide-border/60" aria-hidden="true">
                            {[0, 1, 2].map((row) => (
                                <div
                                    key={row}
                                    className="space-y-2 px-(--surface-padding) py-4"
                                >
                                    <Skeleton className="h-4 w-2/3" />
                                    <Skeleton className="h-3 w-full" />
                                    <Skeleton className="h-3 w-24" />
                                </div>
                            ))}
                        </div>
                    ) : imports.length === 0 ? (
                        <div className="flex flex-col items-center gap-4 px-(--surface-padding) py-12 text-center">
                            <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                                <History className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="font-heading text-lg font-semibold tracking-tight">
                                    No imports yet
                                </p>
                                <p className="mx-auto mt-1 max-w-xs text-sm text-pretty text-muted-foreground">
                                    Applied roster imports will appear here.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <div className="divide-y divide-border/60">
                            {imports.map((item) => (
                                <div
                                    key={item.import_id}
                                    className="px-(--surface-padding) py-4"
                                >
                                    <div className="flex items-start justify-between gap-3">
                                        <p className="min-w-0 truncate text-sm font-medium">
                                            {item.filename || "roster"}
                                        </p>
                                        <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
                                            {formatTime(item.created_at)}
                                        </span>
                                    </div>
                                    <p className="mt-1 text-xs text-muted-foreground">
                                        <span className="tabular-nums text-foreground">
                                            {item.total_rows}
                                        </span>{" "}
                                        rows Â·{" "}
                                        <span className="tabular-nums text-foreground">
                                            {item.updated}
                                        </span>{" "}
                                        updated Â·{" "}
                                        <span className="tabular-nums text-foreground">
                                            {item.created}
                                        </span>{" "}
                                        created
                                    </p>
                                    {Number(item.conflicts) > 0 ? (
                                        <p className="mt-1 text-xs text-destructive tabular-nums">
                                            {item.conflicts} conflicts
                                        </p>
                                    ) : null}
                                </div>
                            ))}
                        </div>
                    )}
                </Card>
            </div>

            {report ? (
                <Card className="mt-6 gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />

                    <div className="flex flex-col gap-3 border-b border-border/70 px-(--surface-padding) pt-5 pb-4 sm:flex-row sm:items-start sm:justify-between">
                        <div>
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
                                {report.total_rows} rows: {report.updated} updated,{" "}
                                {report.created} created, {report.unchanged} unchanged,{" "}
                                {report.skipped} skipped, {report.conflicts} conflicts
                            </p>
                        </div>
                        <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                            <span className="rounded-nested border border-border/70 bg-muted/20 px-2.5 py-1">
                                ID:{" "}
                                <span className="font-mono text-foreground">
                                    {report.mapping?.id || "-"}
                                </span>
                            </span>
                            <span className="rounded-nested border border-border/70 bg-muted/20 px-2.5 py-1">
                                Phone:{" "}
                                <span className="font-mono text-foreground">
                                    {report.mapping?.phone || "-"}
                                </span>
                            </span>
                        </div>
                    </div>

                    <div className="border-b border-border/70 p-(--surface-padding)">
                        <div className="overflow-x-auto rounded-nested border border-border/70">
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-b border-border/70 hover:bg-transparent">
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Line
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Student ID
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Phone
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Action
                                        </TableHead>
                                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                            Details
                                        </TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {reportRows.length === 0 ? (
                                        <TableRow>
                                            <TableCell
                                                colSpan={5}
                                                className="px-3 py-10 text-center text-sm text-muted-foreground"
                                            >
                                                No row details were returned for this report.
                                            </TableCell>
                                        </TableRow>
                                    ) : (
                                        reportRows.map((row) => (
                                            <TableRow
                                                key={`${row.line}-${row.student_id}-${row.phone}`}
                                                className="border-b border-border/50 last:border-b-0 hover:bg-muted/40"
                                            >
                                                <TableCell className="px-3 py-3 align-top text-muted-foreground tabular-nums">
                                                    {row.line}
                                                </TableCell>
                                                <TableCell className="px-3 py-3 align-top font-mono text-xs whitespace-nowrap">
                                                    {row.student_id || "-"}
                                                </TableCell>
                                                <TableCell className="px-3 py-3 align-top tabular-nums whitespace-nowrap">
                                                    {row.phone || "-"}
                                                </TableCell>
                                                <TableCell className="px-3 py-3 align-top">
                                                    <span
                                                        className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${
                                                            ACTION_STYLES[row.action] ??
                                                            "bg-muted text-muted-foreground"
                                                        }`}
                                                    >
                                                        {row.action}
                                                    </span>
                                                </TableCell>
                                                <TableCell className="px-3 py-3 align-top text-muted-foreground">
                                                    {row.reason ||
                                                        (row.fields ?? []).join(", ") ||
                                                        "-"}
                                                </TableCell>
                                            </TableRow>
                                        ))
                                    )}
                                </TableBody>
                            </Table>
                        </div>
                    </div>

                    {report.truncated ? (
                        <p className="px-(--surface-padding) py-3 text-xs text-muted-foreground">
                            Showing the first {reportRows.length} rows.
                        </p>
                    ) : null}
                </Card>
            ) : null}

            <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title="Apply roster import?"
                description="This will apply this roster import to students.registered_phone."
                confirmLabel="Apply import"
                cancelLabel="Cancel"
                destructive
                onConfirm={() => runImport(false)}
            />
        </>
    )
}
