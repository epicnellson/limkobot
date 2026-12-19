import { useRef, useState } from "react"
import { CircleAlert, CircleCheck, Upload } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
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
    const [file, setFile] = useState(null)
    const [report, setReport] = useState(null)
    const [error, setError] = useState(null)
    const [busy, setBusy] = useState(false)

    function chooseFile(nextFile) {
        setError(null)
        setReport(null)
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

    async function submit(dryRun) {
        if (!file) {
            setError("Choose a CSV file first.")
            return
        }
        if (!dryRun) {
            const confirmed = window.confirm(
                "Apply this finance import? Existing students will be updated."
            )
            if (!confirmed) return
        }
        setBusy(true)
        setError(null)
        try {
            const formData = new FormData()
            formData.append("file", file)
            formData.append("dry_run", String(dryRun))
            const result = await api("/admin/finance/import", {
                method: "POST",
                formData,
            })
            setReport(result)
        } catch (raised) {
            setError(raised.message)
        } finally {
            setBusy(false)
        }
    }

    return (
        <>
            <PageHeader
                title="Finance Import"
                description="Import per-student balances for the Finance menu. Students only see their own record."
            />

            <Card className="p-4">
                <div className="flex flex-wrap items-center gap-3">
                    <input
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
                            : "CSV with student ID, phone, name, programme, amounts and last payment date"}
                    </span>
                    <div className="ml-auto flex gap-2">
                        <Button
                            type="button"
                            onClick={() => submit(true)}
                            disabled={busy || !file}
                        >
                            {busy ? <Spinner /> : <CircleCheck />} Preview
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
                {error ? (
                    <Alert variant="destructive" className="mt-4">
                        <CircleAlert />
                        <AlertDescription>{error}</AlertDescription>
                    </Alert>
                ) : null}
            </Card>

            {report ? (
                <Card className="mt-6 p-4">
                    <h2 className="text-sm font-semibold">
                        {report.dry_run ? "Preview report" : "Import applied"}
                    </h2>
                    <p className="mt-1 text-xs text-muted-foreground">
                        {report.rows} rows: {report.created} created, {report.updated}{" "}
                        updated, {report.errors?.length ?? 0} errors
                    </p>
                    {(report.errors ?? []).length > 0 ? (
                        <div className="mt-4 overflow-x-auto">
                            <Table>
                                <TableHeader>
                                    <TableRow>
                                        <TableHead>Line</TableHead>
                                        <TableHead>Error</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {report.errors.map((item, index) => (
                                        <TableRow key={`${item.line}-${index}`}>
                                            <TableCell className="tabular-nums">
                                                {item.line}
                                            </TableCell>
                                            <TableCell>{item.error}</TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    ) : null}
                </Card>
            ) : null}
        </>
    )
}
