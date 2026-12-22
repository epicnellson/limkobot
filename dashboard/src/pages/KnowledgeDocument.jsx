import { useId, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import {
    ArrowLeft,
    CircleAlert,
    CircleCheck,
    FileText,
    Save,
    ShieldAlert,
    Trash2,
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

    const [draft, setDraft] = useState(null)
    const [isSaving, setIsSaving] = useState(false)
    const [isDeleting, setIsDeleting] = useState(false)
    const [status, setStatus] = useState(null)
    const [isDeleteOpen, setIsDeleteOpen] = useState(false)
    const active = draft && draft.id === data?.id ? draft : null
    const title = active?.title ?? data?.title ?? ""
    const category = active?.category ?? data?.category ?? ""
    const content = active?.content ?? data?.content ?? ""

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
    const busy = isSaving || isDeleting
    const deleteName = (data?.title ?? title).trim() || "this document"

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
