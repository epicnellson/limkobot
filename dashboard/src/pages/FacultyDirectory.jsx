import { useRef, useState } from "react"
import { CircleAlert, CircleCheck, Upload } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import ErrorState from "@/components/shared/ErrorState"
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

    async function submit(dryRun) {
        if (!file) {
            setError("Choose a CSV file first.")
            return
        }
        if (!dryRun) {
            const confirmed = window.confirm("Apply this faculty directory import?")
            if (!confirmed) return
        }
        setBusy(true)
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
            if (!dryRun) directory.refetch()
        } catch (raised) {
            setError(raised.message)
        } finally {
            setBusy(false)
        }
    }

    const departments = directory.data?.departments ?? []

    return (
        <>
            <PageHeader
                title="Faculty Directory"
                description="Departments, programmes, HODs and contacts used by the Faculty menu."
            />

            <div className="mb-6">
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
                                : "CSV with code, name, hod, hod contact, year leaders, contact, programmes"}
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
                    {report ? (
                        <p className="mt-3 text-xs text-muted-foreground">
                            {report.dry_run ? "Preview" : "Applied"}: {report.departments}{" "}
                            departments, {report.created} created, {report.updated} updated.
                        </p>
                    ) : null}
                </Card>
            </div>

            <Card className="gap-0 rounded-surface py-0">
                <div className="border-b p-4">
                    <h2 className="text-sm font-semibold">Departments</h2>
                </div>
                {directory.error ? (
                    <ErrorState
                        title="Directory unavailable"
                        message={directory.error.message}
                        onRetry={directory.refetch}
                    />
                ) : (
                    <div className="overflow-x-auto">
                        <Table>
                            <TableHeader>
                                <TableRow>
                                    <TableHead>Code</TableHead>
                                    <TableHead>Name</TableHead>
                                    <TableHead>HOD</TableHead>
                                    <TableHead>Year leaders</TableHead>
                                    <TableHead>Contact</TableHead>
                                    <TableHead>Programmes</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {departments.length === 0 ? (
                                    <TableRow>
                                        <TableCell colSpan={6} className="text-muted-foreground">
                                            No departments loaded yet.
                                        </TableCell>
                                    </TableRow>
                                ) : (
                                    departments.map((item) => (
                                        <TableRow key={item.code}>
                                            <TableCell className="font-medium">
                                                {item.code}
                                            </TableCell>
                                            <TableCell>{item.name}</TableCell>
                                            <TableCell>
                                                {item.hod_name || "-"}
                                                {item.hod_contact ? (
                                                    <span className="block text-xs text-muted-foreground">
                                                        {item.hod_contact}
                                                    </span>
                                                ) : null}
                                            </TableCell>
                                            <TableCell>{item.year_leaders || "-"}</TableCell>
                                            <TableCell>{item.contact || "-"}</TableCell>
                                            <TableCell className="text-xs text-muted-foreground">
                                                {(item.programmes ?? []).join(", ") || "-"}
                                            </TableCell>
                                        </TableRow>
                                    ))
                                )}
                            </TableBody>
                        </Table>
                    </div>
                )}
            </Card>
        </>
    )
}
