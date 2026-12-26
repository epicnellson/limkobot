import { useId, useRef, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import {
    ArrowLeft,
    CircleAlert,
    CircleCheck,
    FileText,
    Paperclip,
    Save,
    ShieldAlert,
    Trash2,
    Upload,
} from "lucide-react"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import { useToast } from "@/components/shared/use-toast"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { useApiData } from "@/hooks/use-api-data"
import { api, getUser } from "@/lib/api"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const CATEGORY_SUGGESTIONS = [
    "Admissions",
    "Fees",
    "Programmes",
    "Academics",
    "Student Portal",
    "University",
    "Policies",
    "Extracurricular Activities",
]

const ORIGINAL_EXTENSIONS = [".pdf", ".jpg", ".jpeg", ".png"]
const ORIGINAL_ACCEPT =
    ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
const CLASS_LIST_HINTS = [
    "class list",
    "classlist",
    "class-list",
    "student list",
    "students list",
    "attendance list",
    "updated list",
    "update list",
    "exam list",
    "examination list",
    "exam schedule",
    "examination schedule",
    "exam timetable",
    "examination timetable",
    "title of examination",
    "nominal roll",
    "matric",
    "index number",
    "index no",
    "timetable",
    "time table",
    "semester list",
]

function looksLikeClassList(...parts) {
    const sample = parts.filter(Boolean).join(" ").toLowerCase()
    return CLASS_LIST_HINTS.some((hint) => sample.includes(hint))
}

function formatBytes(bytes) {
    if (!bytes) return "0 KB"
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const sourceLabels = {
    manual: "Manual entry",
    pdf: "PDF",
    txt: "Text",
    md: "Markdown",
    markdown: "Markdown",
    html: "HTML",
    htm: "HTML",
    image: "Image",
}

function sourceLabel(value) {
    if (!value) return "—"
    return sourceLabels[String(value).toLowerCase()] ?? value
}

function MetaItem({ label, children, className }) {
    return (
        <div className="min-w-0">
            <dt className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                {label}
            </dt>
            <dd className={cn("mt-1 text-xs break-words", className)}>{children}</dd>
        </div>
    )
}

function DocumentSkeleton() {
    return (
        <div role="status" aria-busy="true">
            <span className="sr-only">Loading document…</span>
            <div className="space-y-5 p-(--surface-padding)" aria-hidden="true">
                <div className="flex flex-col gap-4 border-b border-border/70 pb-4 md:flex-row md:items-start md:justify-between">
                    <div className="space-y-2">
                        <Skeleton className="h-2.5 w-20" />
                        <Skeleton className="h-7 w-44 max-w-full" />
                    </div>
                    <div className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
                        {[0, 1, 2, 3].map((item) => (
                            <div key={item} className="space-y-1.5">
                                <Skeleton className="h-2.5 w-12" />
                                <Skeleton className="h-3.5 w-20 max-w-full" />
                            </div>
                        ))}
                    </div>
                </div>
                <div className="grid gap-4 sm:grid-cols-3">
                    <div className="space-y-2 sm:col-span-2">
                        <Skeleton className="h-3.5 w-12" />
                        <Skeleton className="h-8 w-full" />
                    </div>
                    <div className="space-y-2">
                        <Skeleton className="h-3.5 w-16" />
                        <Skeleton className="h-8 w-full" />
                    </div>
                </div>
                <div className="space-y-2">
                    <Skeleton className="h-3.5 w-14" />
                    <Skeleton className="h-72 w-full sm:h-96" />
                </div>
            </div>
        </div>
    )
}

export default function KnowledgeDocument() {
    const { documentId } = useParams()
    const navigate = useNavigate()
    const isAdmin = getUser()?.role === "admin"
    const categoryListId = useId()
    const toast = useToast()
    const { data, error, isLoading, refetch } = useApiData(
        `/documents/${documentId}`
    )
    const {
        data: originals,
        error: originalsError,
        isLoading: originalsLoading,
        refetch: refetchOriginals,
    } = useApiData(`/documents/${documentId}/original`)

    const [draft, setDraft] = useState(null)
    const [isSaving, setIsSaving] = useState(false)
    const [isDeleting, setIsDeleting] = useState(false)
    const [isOriginalBusy, setIsOriginalBusy] = useState(false)
    const [originalAttachable, setOriginalAttachable] = useState(true)
    const [status, setStatus] = useState(null)
    const [isDeleteOpen, setIsDeleteOpen] = useState(false)
    const originalInputRef = useRef(null)
    const active = draft && draft.id === data?.id ? draft : null
    const title = active?.title ?? data?.title ?? ""
    const category = active?.category ?? data?.category ?? ""
    const content = active?.content ?? data?.content ?? ""
    const originalAsset = Array.isArray(originals) ? originals[0] : null
    const classListTitle = looksLikeClassList(title)

    function edit(fields) {
        setDraft({ id: data.id, title, category, content, ...fields })
    }

    if (!isAdmin) {
        return (
            <>
                <PageHeader title="Document" description="Knowledge base document." />
                <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="h-1 bg-foreground" aria-hidden="true" />
                    <div className="flex flex-col items-center gap-3 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <ShieldAlert className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                Admin access required
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Only administrators can view or manage knowledge documents.
                            </p>
                        </div>
                    </div>
                </Card>
            </>
        )
    }

    async function handleSave(event) {
        event.preventDefault()
        if (isSaving || isDeleting) return

        const trimmedTitle = title.trim()
        const trimmedContent = content.trim()
        if (!trimmedTitle) {
            const message = "Title is required."
            setStatus({ type: "error", message })
            toast.error(message)
            return
        }
        if (!trimmedContent) {
            const message = "Content cannot be empty."
            setStatus({ type: "error", message })
            toast.error(message)
            return
        }

        try {
            setIsSaving(true)
            setStatus(null)
            const result = await api(`/documents/${documentId}`, {
                method: "PATCH",
                body: {
                    title: trimmedTitle,
                    category: category.trim() || null,
                    content: trimmedContent,
                },
            })
            setDraft({
                id: data.id,
                title: result?.title ?? trimmedTitle,
                category: result?.category ?? "",
                content: result?.content ?? trimmedContent,
            })
            setStatus({
                type: "success",
                message: "Changes saved and re-indexed for search.",
            })
            toast.success("Changes saved")
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            toast.error(raised.message || "Couldn't save changes")
        } finally {
            setIsSaving(false)
        }
    }

    function clearOriginalInput() {
        if (originalInputRef.current) originalInputRef.current.value = ""
    }

    async function handleOriginalFile(file) {
        if (!file || isOriginalBusy) return
        const extension = file.name
            .slice(file.name.lastIndexOf("."))
            .toLowerCase()
        if (!ORIGINAL_EXTENSIONS.includes(extension)) {
            const message = "Unsupported file type. Use PDF, JPG or PNG."
            setStatus({ type: "error", message })
            toast.error(message)
            clearOriginalInput()
            return
        }
        const formData = new FormData()
        formData.append("file", file)
        formData.append(
            "attachable",
            String(
                originalAttachable &&
                    !classListTitle &&
                    !looksLikeClassList(file.name)
            )
        )
        try {
            setIsOriginalBusy(true)
            setStatus(null)
            await api(`/documents/${documentId}/original`, {
                method: "PUT",
                formData,
            })
            refetchOriginals()
            setOriginalAttachable(true)
            setStatus({
                type: "success",
                message: originalAsset
                    ? "Original file replaced."
                    : "Original file attached.",
            })
            toast.success(
                originalAsset ? "Original file replaced" : "Original file attached"
            )
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            toast.error(raised.message || "Couldn't save original file")
        } finally {
            clearOriginalInput()
            setIsOriginalBusy(false)
        }
    }

    async function toggleOriginalAttachable(asset) {
        if (!asset || isOriginalBusy) return
        try {
            setIsOriginalBusy(true)
            setStatus(null)
            await api(`/admin/media/${asset.id}`, {
                method: "PATCH",
                body: { attachable: !asset.attachable },
            })
            refetchOriginals()
            toast.success(
                !asset.attachable
                    ? "Original file will be sent on request"
                    : "Original file will no longer be sent"
            )
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            toast.error(raised.message || "Couldn't update original file")
        } finally {
            setIsOriginalBusy(false)
        }
    }

    async function removeOriginal() {
        if (!originalAsset || isOriginalBusy) return
        try {
            setIsOriginalBusy(true)
            setStatus(null)
            await api(`/documents/${documentId}/original`, {
                method: "DELETE",
            })
            refetchOriginals()
            setStatus({
                type: "success",
                message: "Original file removed.",
            })
            toast.success("Original file removed")
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            toast.error(raised.message || "Couldn't remove original file")
        } finally {
            setIsOriginalBusy(false)
        }
    }

    function handleDelete() {
        if (isSaving || isDeleting) return
        setIsDeleteOpen(true)
    }

    async function confirmDelete() {
        if (isSaving || isDeleting) return
        const name = (data?.title ?? title).trim() || "this document"
        try {
            setIsDeleting(true)
            setStatus(null)
            await api(`/documents/${documentId}`, { method: "DELETE" })
            toast.success(`Deleted “${name}”`)
            navigate("/knowledge-base")
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            toast.error(raised.message || "Couldn't delete document")
            setIsDeleting(false)
        }
    }

    const success = status?.type === "success"
    const busy = isSaving || isDeleting || isOriginalBusy
    const deleteName = (data?.title ?? title).trim() || "this document"
    const originalSendEnabled =
        originalAsset?.attachable && !classListTitle

    return (
        <>
            <PageHeader
                title={data?.title || "Document"}
                description="View and edit the text the assistant uses when answering questions."
                actions={
                    <Link
                        to="/knowledge-base"
                        className={buttonVariants({ variant: "outline" })}
                    >
                        <ArrowLeft />
                        Back to library
                    </Link>
                }
            />

            <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                <div className="h-1 bg-foreground" aria-hidden="true" />

                {error ? (
                    <ErrorState
                        title="Document unavailable"
                        message={error.message}
                        onRetry={refetch}
                    />
                ) : isLoading ? (
                    <DocumentSkeleton />
                ) : !data ? (
                    <div className="flex flex-col items-center gap-4 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <FileText className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                Document not found
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                This document may have been deleted, or the link is out of
                                date.
                            </p>
                        </div>
                        <Link
                            to="/knowledge-base"
                            className={buttonVariants({ variant: "outline", size: "sm" })}
                        >
                            <ArrowLeft />
                            Back to library
                        </Link>
                    </div>
                ) : (
                    <form onSubmit={handleSave} aria-busy={busy}>
                        <div className="flex flex-col gap-4 border-b border-border/70 px-(--surface-padding) pt-5 pb-4 md:flex-row md:items-start md:justify-between">
                            <div className="min-w-0">
                                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                    Knowledge base
                                </p>
                                <h2 className="mt-1 font-heading text-2xl leading-tight font-semibold tracking-tight break-words">
                                    Edit document
                                </h2>
                            </div>
                            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
                                <MetaItem
                                    label="Source"
                                    className="font-medium text-foreground"
                                >
                                    {sourceLabel(data?.source_type)}
                                </MetaItem>
                                <MetaItem label="Added" className="tabular-nums text-muted-foreground">
                                    {formatDateTime(data?.created_at)}
                                </MetaItem>
                                <MetaItem label="Updated" className="tabular-nums text-muted-foreground">
                                    {formatDateTime(data?.updated_at)}
                                </MetaItem>
                                <MetaItem
                                    label="Indexed"
                                    className={cn(
                                        "font-medium",
                                        data?.chunked
                                            ? "text-foreground"
                                            : "text-muted-foreground"
                                    )}
                                >
                                    {data?.chunked ? "Yes" : "No"}
                                </MetaItem>
                            </dl>
                        </div>

                        <div className="space-y-5 p-(--surface-padding)">
                            <div aria-live="polite">
                                {status ? (
                                    <Alert
                                        variant={success ? "default" : "destructive"}
                                        role={success ? "status" : "alert"}
                                        className={cn(
                                            "animate-in fade-in-0 slide-in-from-top-2 duration-200",
                                            success &&
                                                "border-success/30 bg-success/10 text-success [&_[data-slot=alert-description]]:text-success/90"
                                        )}
                                    >
                                        {success ? (
                                            <CircleCheck aria-hidden="true" />
                                        ) : (
                                            <CircleAlert aria-hidden="true" />
                                        )}
                                        <AlertDescription>{status.message}</AlertDescription>
                                    </Alert>
                                ) : null}
                            </div>

                            <div className="grid gap-4 sm:grid-cols-3">
                                <div className="space-y-2 sm:col-span-2">
                                    <Label htmlFor="document-title">Title</Label>
                                    <Input
                                        id="document-title"
                                        value={title}
                                        onChange={(event) => edit({ title: event.target.value })}
                                        maxLength={255}
                                        disabled={busy}
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label htmlFor="document-category">
                                        Category{" "}
                                        <span className="font-normal text-muted-foreground">
                                            optional
                                        </span>
                                    </Label>
                                    <Input
                                        id="document-category"
                                        list={categoryListId}
                                        value={category}
                                        onChange={(event) =>
                                            edit({ category: event.target.value })
                                        }
                                        maxLength={50}
                                        disabled={busy}
                                    />
                                    <datalist id={categoryListId}>
                                        {CATEGORY_SUGGESTIONS.map((suggestion) => (
                                            <option key={suggestion} value={suggestion} />
                                        ))}
                                    </datalist>
                                </div>
                            </div>

                            <div className="space-y-2">
                                <Label htmlFor="document-content">Content</Label>
                                <Textarea
                                    id="document-content"
                                    value={content}
                                    onChange={(event) => edit({ content: event.target.value })}
                                    className="min-h-72 resize-y text-sm leading-relaxed sm:min-h-96"
                                    disabled={busy}
                                />
                                <p className="text-xs text-muted-foreground tabular-nums">
                                    {content.length.toLocaleString()} characters
                                </p>
                            </div>

                            <div className="space-y-3 rounded-nested border border-border p-3">
                                <div className="flex items-start gap-3">
                                    <span className="grid size-8 shrink-0 place-items-center rounded-nested border border-border bg-muted text-muted-foreground">
                                        <Paperclip className="size-4" aria-hidden="true" />
                                    </span>
                                    <div className="min-w-0 flex-1">
                                        <p className="font-heading text-sm font-semibold">
                                            Original file
                                        </p>
                                        <p className="mt-0.5 text-xs text-muted-foreground">
                                            The bot can attach the uploaded PDF or image in
                                            WhatsApp replies.
                                        </p>
                                    </div>
                                    <input
                                        ref={originalInputRef}
                                        id="document-original-file"
                                        type="file"
                                        accept={ORIGINAL_ACCEPT}
                                        className="sr-only"
                                        onChange={(event) => {
                                            handleOriginalFile(event.target.files?.[0])
                                        }}
                                    />
                                    <Button
                                        type="button"
                                        variant="outline"
                                        size="sm"
                                        disabled={busy || originalsLoading}
                                        onClick={() =>
                                            originalInputRef.current?.click()
                                        }
                                    >
                                        {isOriginalBusy ? <Spinner /> : <Upload />}
                                        {isOriginalBusy
                                            ? "Uploading…"
                                            : originalAsset
                                              ? "Replace"
                                              : "Attach"}
                                    </Button>
                                </div>

                                {originalsError ? (
                                    <p role="alert" className="text-xs text-destructive">
                                        {originalsError.message}
                                    </p>
                                ) : originalsLoading ? (
                                    <Skeleton className="h-10 w-full" />
                                ) : originalAsset ? (
                                    <div className="flex flex-col gap-2 rounded-nested border border-border/70 px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
                                        <div className="min-w-0">
                                            <p className="truncate text-sm font-medium">
                                                {originalAsset.filename}
                                            </p>
                                            <p className="text-xs text-muted-foreground tabular-nums">
                                                {originalAsset.kind === "image"
                                                    ? "Image"
                                                    : "PDF"}{" "}
                                                · {formatBytes(originalAsset.size_bytes)}
                                            </p>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-3">
                                            <span className="flex items-center gap-2">
                                                <input
                                                    id="document-original-attachable"
                                                    type="checkbox"
                                                    checked={Boolean(originalSendEnabled)}
                                                    disabled={busy || classListTitle}
                                                    onChange={() =>
                                                        toggleOriginalAttachable(
                                                            originalAsset
                                                        )
                                                    }
                                                    className="size-4 accent-foreground"
                                                />
                                                <Label
                                                    htmlFor="document-original-attachable"
                                                    className="text-xs font-medium"
                                                >
                                                    Send on request
                                                </Label>
                                            </span>
                                            <Button
                                                type="button"
                                                variant="ghost"
                                                size="sm"
                                                disabled={busy}
                                                onClick={removeOriginal}
                                            >
                                                <Trash2 />
                                                Remove
                                            </Button>
                                        </div>
                                    </div>
                                ) : (
                                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-nested border border-border/70 px-3 py-2">
                                        <p className="text-xs text-muted-foreground">
                                            No original file stored yet. Attach the PDF or
                                            image this document came from.
                                        </p>
                                        <span className="flex items-center gap-2">
                                            <input
                                                id="document-original-attachable"
                                                type="checkbox"
                                                checked={
                                                    originalAttachable && !classListTitle
                                                }
                                                disabled={busy || classListTitle}
                                                onChange={(event) =>
                                                    setOriginalAttachable(
                                                        event.target.checked
                                                    )
                                                }
                                                className="size-4 accent-foreground"
                                            />
                                            <Label
                                                htmlFor="document-original-attachable"
                                                className="text-xs font-medium"
                                            >
                                                Send on request
                                            </Label>
                                        </span>
                                    </div>
                                )}

                                {classListTitle ? (
                                    <p className="text-xs text-muted-foreground">
                                        Sending is off for class lists and student records
                                        because they contain personal data.
                                    </p>
                                ) : null}
                            </div>
                        </div>

                        <div className="flex flex-col-reverse gap-2 border-t border-border/70 px-(--surface-padding) py-4 sm:flex-row sm:items-center sm:justify-between">
                            <Button
                                type="button"
                                variant="destructive"
                                onClick={handleDelete}
                                disabled={busy}
                            >
                                {isDeleting ? <Spinner /> : <Trash2 />}
                                {isDeleting ? "Deleting…" : "Delete document"}
                            </Button>
                            <Button type="submit" disabled={busy}>
                                {isSaving ? (
                                    <>
                                        <Spinner />
                                        Saving…
                                    </>
                                ) : (
                                    <>
                                        <Save />
                                        Save changes
                                    </>
                                )}
                            </Button>
                        </div>
                    </form>
                )}
            </Card>

            <ConfirmDialog
                open={isDeleteOpen}
                onOpenChange={setIsDeleteOpen}
                title="Delete document?"
                description={`Delete “${deleteName}”? This removes the document and its search chunks.`}
                confirmLabel="Delete"
                cancelLabel="Cancel"
                destructive
                onConfirm={confirmDelete}
            />
        </>
    )
}
