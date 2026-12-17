import { useRef, useState } from "react"
import { CircleAlert, CircleCheck, Phone, Upload } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import ErrorState from "@/components/shared/ErrorState"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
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
    update: "bg-amber-100 text-amber-900",
    create: "bg-emerald-100 text-emerald-900",
    unchanged: "bg-muted text-muted-foreground",
    skip: "bg-muted text-muted-foreground",
    conflict: "bg-red-100 text-red-900",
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

    async function submit(dryRun) {
        if (!file) {
            setError("Choose a CSV file first.")
            return
        }
        if (!dryRun) {
            const confirmed = window.confirm(
                "Apply this roster import to students.registered_phone?"
            )
            if (!confirmed) return
        }
        setBusy(true)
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
            if (!dryRun) history.refetch()
        } catch (raised) {
            setError(raised.message)
        } finally {
            setBusy(false)
        }
    }

    return (
        <>
            <PageHeader
                title="Registered Phones"
                description="Import the registrar roster so student IDs can be verified by SMS code."
            />

            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="border-b px-(--surface-padding) py-4">
                        <h2 className="text-sm font-semibold">Upload roster</h2>
                        <p className="mt-1 text-xs text-muted-foreground">
                            CSV or TSV with a header row containing a student ID column
                            and a phone column. Preview first, then apply.
                        </p>
                    </div>

                    <div className="space-y-4 p-(--surface-padding)">
                        <div className="space-y-2">
                            <Label htmlFor="roster-file">Roster file</Label>
                            <div className="flex flex-wrap items-center gap-3">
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
                                    onClick={() => fileInput.current?.click()}
                                    disabled={busy}
                                >
                                    <Upload /> Choose file
                                </Button>
                                <span className="truncate text-xs text-muted-foreground">
                                    {file
                                        ? `${file.name} (${(file.size / 1024).toFixed(1)} KB)`
                                        : "No file selected"}
                                </span>
                            </div>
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
                                    onChange={(event) => setPhoneColumn(event.target.value)}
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

                        {error ? (
                            <Alert variant="destructive">
                                <CircleAlert />
                                <AlertDescription>{error}</AlertDescription>
                            </Alert>
                        ) : null}

                        <div className="flex flex-wrap gap-2">
                            <Button
                                type="button"
                                onClick={() => submit(true)}
                                disabled={busy || !file}
                            >
                                {busy ? <Spinner /> : <CircleCheck />} Preview (dry run)
                            </Button>
                            <Button
                                type="button"
                                variant="outline"
                                onClick={() => submit(false)}
                                disabled={busy || !file}
                            >
                                Apply import
                            </Button>
                        </div>
                    </div>
                </Card>

                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="border-b px-(--surface-padding) py-4">
                        <h2 className="text-sm font-semibold">Recent imports</h2>
                    </div>
                    {history.error ? (
                        <ErrorState
                            title="History unavailable"
                            message={history.error.message}
                            onRetry={history.refetch}
                        />
                    ) : (
                        <div className="divide-y">
                            {(history.data ?? []).length === 0 ? (
                                <p className="p-(--surface-padding) text-xs text-muted-foreground">
                                    No imports applied yet.
                                </p>
                            ) : (
                                (history.data ?? []).map((item) => (
                                    <div
                                        key={item.import_id}
                                        className="px-(--surface-padding) py-3 text-xs"
                                    >
                                        <p className="truncate font-medium">
                                            {item.filename || "roster"}
                                        </p>
                                        <p className="mt-1 text-muted-foreground">
                                            {item.total_rows} rows - {item.updated} updated,{" "}
                                            {item.created} created, {item.conflicts} conflicts
                                        </p>
                                        <p className="mt-0.5 text-muted-foreground">
                                            {formatTime(item.created_at)}
                                        </p>
                                    </div>
                                ))
                            )}
                        </div>
                    )}
                </Card>
            </div>

            {report ? (
                <Card className="mt-6 gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex flex-col gap-2 border-b px-(--surface-padding) py-4 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                            <h2 className="text-sm font-semibold">
                                {report.dry_run ? "Preview report" : "Import applied"}
                            </h2>
                            <p className="mt-1 text-xs text-muted-foreground">
                                {report.total_rows} rows: {report.updated} updated,{" "}
                                {report.created} created, {report.unchanged} unchanged,{" "}
                                {report.skipped} skipped, {report.conflicts} conflicts
                            </p>
                        </div>
                        <span className="text-xs text-muted-foreground">
                            ID: {report.mapping?.id || "-"} - Phone:{" "}
                            {report.mapping?.phone || "-"}
                        </span>
                    </div>

                    <div className="overflow-x-auto">
                        <Table>
                            <TableHeader>
                                <TableRow>
                                    <TableHead>Line</TableHead>
                                    <TableHead>Student ID</TableHead>
                                    <TableHead>Phone</TableHead>
                                    <TableHead>Action</TableHead>
                                    <TableHead>Details</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {(report.rows ?? []).map((row) => (
                                    <TableRow key={`${row.line}-${row.student_id}-${row.phone}`}>
                                        <TableCell className="tabular-nums">{row.line}</TableCell>
                                        <TableCell>{row.student_id || "-"}</TableCell>
                                        <TableCell className="tabular-nums">{row.phone || "-"}</TableCell>
                                        <TableCell>
                                            <span
                                                className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${
                                                    ACTION_STYLES[row.action] ??
                                                    "bg-muted text-muted-foreground"
                                                }`}
                                            >
                                                {row.action}
                                            </span>
                                        </TableCell>
                                        <TableCell className="text-muted-foreground">
                                            {row.reason || (row.fields ?? []).join(", ") || "-"}
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </div>
                    {report.truncated ? (
                        <p className="border-t px-(--surface-padding) py-2 text-xs text-muted-foreground">
                            Showing the first {report.rows.length} rows.
                        </p>
                    ) : null}
                </Card>
            ) : null}
        </>
    )
}
