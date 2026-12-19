import { useId, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import {
    ArrowLeft,
    CircleAlert,
    CircleCheck,
    Save,
    ShieldAlert,
    Trash2,
} from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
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

export default function KnowledgeDocument() {
    const { documentId } = useParams()
    const navigate = useNavigate()
    const isAdmin = getUser()?.role === "admin"
    const categoryListId = useId()
    const { data, error, isLoading, refetch } = useApiData(
        `/documents/${documentId}`
    )

    const [draft, setDraft] = useState(null)
    const [isSaving, setIsSaving] = useState(false)
    const [isDeleting, setIsDeleting] = useState(false)
    const [status, setStatus] = useState(null)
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
                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex flex-col items-center gap-3 p-10 text-center">
                        <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                            <ShieldAlert className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="text-sm font-medium">Admin access required</p>
                            <p className="mt-1 text-sm text-muted-foreground">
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
            setStatus({ type: "error", message: "Title is required." })
            return
        }
        if (!trimmedContent) {
            setStatus({ type: "error", message: "Content cannot be empty." })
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
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
        } finally {
            setIsSaving(false)
        }
    }

    async function handleDelete() {
        if (isSaving || isDeleting) return
        const name = (data?.title ?? title).trim() || "this document"
        if (
            !window.confirm(
                `Delete “${name}”? This removes the document and its search chunks.`
            )
        ) {
            return
        }
        try {
            setIsDeleting(true)
            setStatus(null)
            await api(`/documents/${documentId}`, { method: "DELETE" })
            navigate("/knowledge-base")
        } catch (raised) {
            setStatus({ type: "error", message: raised.message })
            setIsDeleting(false)
        }
    }

    const success = status?.type === "success"
    const busy = isSaving || isDeleting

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

            <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                {error ? (
                    <ErrorState
                        title="Document unavailable"
                        message={error.message}
                        onRetry={refetch}
                    />
                ) : isLoading ? (
                    <div className="space-y-4 p-(--surface-padding)">
                        <Skeleton className="h-4 w-40" />
                        <Skeleton className="h-8 w-full" />
                        <Skeleton className="h-4 w-28" />
                        <Skeleton className="h-8 w-full" />
                        <Skeleton className="h-56 w-full" />
                    </div>
                ) : (
                    <form onSubmit={handleSave} aria-busy={busy}>
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-(--surface-padding) py-3 text-xs text-muted-foreground">
                            <span>
                                Source:{" "}
                                <span className="font-medium text-foreground">
                                    {sourceLabel(data?.source_type)}
                                </span>
                            </span>
                            <span>
                                Added:{" "}
                                <span className="tabular-nums">
                                    {formatDateTime(data?.created_at)}
                                </span>
                            </span>
                            <span>
                                Updated:{" "}
                                <span className="tabular-nums">
                                    {formatDateTime(data?.updated_at)}
                                </span>
                            </span>
                            <span>
                                Indexed:{" "}
                                <span className="font-medium text-foreground">
                                    {data?.chunked ? "Yes" : "No"}
                                </span>
                            </span>
                        </div>

                        <div className="space-y-4 p-(--surface-padding)">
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
                                    className="min-h-96 resize-y font-mono text-xs leading-relaxed"
                                    disabled={busy}
                                />
                                <p className="text-xs text-muted-foreground tabular-nums">
                                    {content.length.toLocaleString()} characters
                                </p>
                            </div>
                        </div>

                        <div className="flex flex-col-reverse gap-2 border-t px-(--surface-padding) py-4 sm:flex-row sm:items-center sm:justify-between">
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
        </>
    )
}
