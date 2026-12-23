import { useRef, useState } from "react"
import { CircleAlert, CircleCheck, FileText, Upload } from "lucide-react"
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
import { api } from "@/lib/api"

const MAX_FILE_BYTES = 2 * 1024 * 1024
const ACCEPTED_TYPES = ".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"

export default function FinanceImport() {
    const fileInput = useRef(null)
    const toast = useToast()
    const [file, setFile] = useState(null)
    const [report, setReport] = useState(null)
    const [error, setError] = useState(null)
    const [busyAction, setBusyAction] = useState(null)
    const [lastAttempt, setLastAttempt] = useState(null)
    const [confirmOpen, setConfirmOpen] = useState(false)

    const busy = busyAction !== null
    const requestError = error && lastAttempt !== null
    const rowErrors = report?.errors ?? []
    const stats = report
        ? [
              { label: "Rows", value: report.rows },
              { label: "Created", value: report.created },
              { label: "Updated", value: report.updated },
              { label: "Errors", value: rowErrors.length },
          ]
        : []

    function chooseFile(nextFile) {
        setError(null)
        setReport(null)
        setLastAttempt(null)
        if (!nextFile) {
            setFile(null)
            return
        }
        if (nextFile.size > MAX_FILE_BYTES) {
            setError("Finance file is larger than 2 MB.")
            setFile(null)
            return
        }
        setFile(nextFile)
    }

    function removeFile() {
        chooseFile(null)
        if (fileInput.current) fileInput.current.value = ""
    }

    function submit(dryRun) {
        if (!file) {
            setError("Choose a CSV file first.")
            return
        }
        if (!dryRun) {
            setConfirmOpen(true)
            return
        }
        runImport(true)
    }

    async function runImport(dryRun) {
        setBusyAction(dryRun ? "preview" : "apply")
        setError(null)
        setLastAttempt(null)
        try {
            const formData = new FormData()
            formData.append("file", file)
            formData.append("dry_run", String(dryRun))
            const result = await api("/admin/finance/import", {
                method: "POST",
                formData,
            })
            setReport(result)
            toast.success(dryRun ? "Preview ready." : "Import applied.")
        } catch (raised) {
            setError(raised.message)
            setLastAttempt(dryRun)
            toast.error(dryRun ? "Preview failed." : "Import failed.")
        } finally {
            setBusyAction(null)
        }
    }

    return (
        <>
            <PageHeader
                title="Finance Import"
                description="Import per-student balances for the Finance menu. Students only see their own record."
            />

            <Card className="mt-6 gap-0 overflow-hidden rounded-surface border-border/70 py-0">
                <div className="h-1 bg-foreground" aria-hidden="true" />
                <div className="p-4 sm:p-6">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <div>
                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                Balance import
                            </p>
                            <h2 className="mt-1 text-base font-semibold tracking-tight text-foreground">
                                Upload a file
                            </h2>
                        </div>
                        <p className="text-xs text-muted-foreground">Up to 2 MB</p>
                    </div>

                    <input
                        ref={fileInput}
                        type="file"
                        accept={ACCEPTED_TYPES}
                        className="hidden"
                        onChange={(event) =>
                            chooseFile(event.target.files?.[0] ?? null)
                        }
                    />

                    <div className="mt-5 flex flex-col gap-4 rounded-nested border border-dashed border-border bg-muted/30 p-4 sm:flex-row sm:items-center sm:justify-between">
                        <div className="flex min-w-0 items-center gap-3">
                            <span className="grid size-10 shrink-0 place-items-center rounded-md border border-border bg-background text-foreground">
                                <FileText className="size-4" aria-hidden="true" />
                            </span>
                            <div className="min-w-0">
                                <p className="truncate text-sm font-medium text-foreground">
                                    {file ? file.name : "No file selected"}
                                </p>
                                <p className="mt-0.5 text-xs text-pretty text-muted-foreground">
                                    {file
                                        ? `${(file.size / 1024).toFixed(1)} KB`
                                        : "CSV with student ID, phone, name, programme, amounts and last payment date"}
                                </p>
                            </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                            <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="w-full justify-center sm:w-auto"
                                onClick={() => fileInput.current?.click()}
                                disabled={busy}
                            >
                                <Upload /> {file ? "Replace file" : "Choose file"}
                            </Button>
                            {file ? (
                                <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    onClick={removeFile}
                                    disabled={busy}
                                >
                                    Remove
                                </Button>
                            ) : null}
                        </div>
                    </div>

                    {error && !requestError ? (
                        <Alert variant="destructive" className="mt-4">
                            <CircleAlert />
                            <AlertDescription>{error}</AlertDescription>
                        </Alert>
                    ) : null}

                    <div className="mt-5 flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
                        <p className="max-w-md text-xs text-pretty text-muted-foreground">
                            Preview checks the rows without saving changes. Apply
                            updates existing students.
                        </p>
                        <div className="flex flex-col gap-2 sm:flex-row">
                            <Button
                                type="button"
                                className="w-full sm:w-auto"
                                onClick={() => submit(true)}
                                disabled={busy || !file}
                            >
                                {busyAction === "preview" ? (
                                    <Spinner />
                                ) : (
                                    <CircleCheck />
                                )}
                                {busyAction === "preview"
                                    ? "Previewing..."
                                    : "Preview"}
                            </Button>
                            <Button
                                type="button"
                                variant="outline"
                                className="w-full sm:w-auto"
                                onClick={() => submit(false)}
                                disabled={busy || !file}
                            >
                                {busyAction === "apply" ? <Spinner /> : null}
                                {busyAction === "apply"
                                    ? "Applying..."
                                    : "Apply import"}
                            </Button>
                        </div>
                    </div>
                </div>
            </Card>

            <Card className="mt-6 gap-0 overflow-hidden rounded-surface border-border/70 py-0">
                <div className="h-1 bg-foreground" aria-hidden="true" />
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-4 sm:px-6">
                    <div>
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Report
                        </p>
                        <h2 className="mt-1 text-base font-semibold tracking-tight text-foreground">
                            {report
                                ? report.dry_run
                                    ? "Preview report"
                                    : "Import applied"
                                : "Import report"}
                        </h2>
                    </div>
                    {report && !busy && !requestError ? (
                        <StatusDot
                            tone={report.dry_run ? "pending" : "resolved"}
                        >
                            {report.dry_run ? "Preview" : "Applied"}
                        </StatusDot>
                    ) : null}
                </div>

                <div className="p-4 sm:p-6">
                    {busy ? (
                        <div
                            className="space-y-3"
                            role="status"
                            aria-live="polite"
                        >
                            <div className="flex items-center gap-2 text-xs text-muted-foreground">
                                <Spinner />
                                {busyAction === "preview"
                                    ? "Checking rows..."
                                    : "Applying import..."}
                            </div>
                            <Skeleton className="h-16 w-full rounded-nested" />
                            <Skeleton className="h-4 w-2/3" />
                            <Skeleton className="h-4 w-1/2" />
                        </div>
                    ) : requestError ? (
                        <ErrorState
                            title={
                                lastAttempt
                                    ? "Preview failed"
                                    : "Import failed"
                            }
                            message={error}
                            onRetry={() => submit(lastAttempt)}
                        />
                    ) : report ? (
                        <>
                            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-nested border border-border bg-border lg:grid-cols-4">
                                {stats.map((stat) => (
                                    <div
                                        key={stat.label}
                                        className="flex items-baseline justify-between gap-3 bg-card px-4 py-3"
                                    >
                                        <dt className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                            {stat.label}
                                        </dt>
                                        <dd className="text-right text-xl font-semibold tabular-nums text-foreground sm:text-2xl">
                                            {stat.value}
                                        </dd>
                                    </div>
                                ))}
                            </dl>

                            {rowErrors.length > 0 ? (
                                <div className="mt-5">
                                    <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                        Row errors
                                    </p>
                                    <div className="mt-2 overflow-x-auto rounded-nested border border-border">
                                        <Table>
                                            <TableHeader>
                                                <TableRow>
                                                    <TableHead className="w-20 text-right">
                                                        Line
                                                    </TableHead>
                                                    <TableHead>Error</TableHead>
                                                </TableRow>
                                            </TableHeader>
                                            <TableBody>
                                                {rowErrors.map(
                                                    (item, index) => (
                                                        <TableRow
                                                            key={`${item.line}-${index}`}
                                                        >
                                                            <TableCell className="text-right font-medium tabular-nums">
                                                                {item.line}
                                                            </TableCell>
                                                            <TableCell className="whitespace-normal">
                                                                {item.error}
                                                            </TableCell>
                                                        </TableRow>
                                                    )
                                                )}
                                            </TableBody>
                                        </Table>
                                    </div>
                                </div>
                            ) : (
                                <p className="mt-4 text-xs text-muted-foreground">
                                    No row errors.
                                </p>
                            )}
                        </>
                    ) : (
                        <div className="flex flex-col items-center gap-3 py-8 text-center">
                            <span className="grid size-10 place-items-center rounded-md border border-border bg-muted/40 text-muted-foreground">
                                <FileText
                                    className="size-4"
                                    aria-hidden="true"
                                />
                            </span>
                            <div>
                                <p className="text-sm font-medium text-foreground">
                                    No report yet
                                </p>
                                <p className="mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                    Choose a CSV file and run Preview to check
                                    the rows before applying.
                                </p>
                            </div>
                        </div>
                    )}
                </div>
            </Card>

            <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title="Apply this finance import?"
                description="Existing students will be updated."
                confirmLabel="Apply import"
                cancelLabel="Cancel"
                onConfirm={() => runImport(false)}
            />
        </>
    )
}
