import { useState } from "react"
import { Link } from "react-router-dom"
import { FileText, Folder, Pencil, Plus, SearchX, Trash2 } from "lucide-react"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import SearchField from "@/components/shared/SearchField"
import { useToast } from "@/components/shared/use-toast"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button, buttonVariants } from "@/components/ui/button"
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
import { api, getUser } from "@/lib/api"
import { formatDate } from "@/lib/format"

const UNCATEGORIZED = "Uncategorized"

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
    return sourceLabels[value.toLowerCase()] ?? value
}

function categoryOf(document) {
    const value = String(document.category ?? "").trim()
    return value || UNCATEGORIZED
}

function sortCategories(a, b) {
    if (a === UNCATEGORIZED) return 1
    if (b === UNCATEGORIZED) return -1
    return a.localeCompare(b)
}

function groupByCategory(documents) {
    const groups = new Map()
    for (const document of documents) {
        const category = categoryOf(document)
        if (!groups.has(category)) groups.set(category, [])
        groups.get(category).push(document)
    }
    return [...groups.entries()].sort(([a], [b]) => sortCategories(a, b))
}

function DocumentTable({ documents, isAdmin, onDelete, deletingId }) {
    return (
        <div className="overflow-x-auto rounded-nested border border-border/70">
            <Table>
                <TableHeader>
                    <TableRow className="border-b border-border/70 hover:bg-transparent">
                        <TableHead className="h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                            Title
                        </TableHead>
                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground sm:table-cell">
                            Category
                        </TableHead>
                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground lg:table-cell">
                            Source
                        </TableHead>
                        <TableHead className="hidden h-9 px-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground md:table-cell">
                            Added
                        </TableHead>
                        {isAdmin ? (
                            <TableHead className="h-9 px-3 text-right text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                Actions
                            </TableHead>
                        ) : null}
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {documents.map((document) => (
                        <TableRow
                            key={document.id}
                            className="border-b border-border/50 last:border-b-0 hover:bg-muted/40"
                        >
                            <TableCell className="px-3 py-3 font-medium">
                                <span className="flex min-w-0 items-start gap-3">
                                    <FileText
                                        className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                                        aria-hidden="true"
                                    />
                                    {isAdmin ? (
                                        <Link
                                            to={`/knowledge-base/${document.id}`}
                                            className="min-w-0 break-words hover:underline"
                                        >
                                            {document.title || "Untitled"}
                                        </Link>
                                    ) : (
                                        <span className="min-w-0 break-words">
                                            {document.title || "Untitled"}
                                        </span>
                                    )}
                                </span>
                            </TableCell>
                            <TableCell className="hidden px-3 py-3 text-muted-foreground sm:table-cell">
                                {document.category || "—"}
                            </TableCell>
                            <TableCell className="hidden px-3 py-3 text-muted-foreground lg:table-cell">
                                {sourceLabel(document.source_type)}
                            </TableCell>
                            <TableCell className="hidden px-3 py-3 whitespace-nowrap text-muted-foreground tabular-nums md:table-cell">
                                {formatDate(document.created_at)}
                            </TableCell>
                            {isAdmin ? (
                                <TableCell className="px-3 py-3">
                                    <div className="flex items-center justify-end gap-1">
                                        <Link
                                            to={`/knowledge-base/${document.id}`}
                                            className={buttonVariants({
                                                variant: "ghost",
                                                size: "icon-xs",
                                            })}
                                            aria-label={`Edit ${document.title || "document"}`}
                                            title="View and edit"
                                        >
                                            <Pencil />
                                        </Link>
                                        <Button
                                            type="button"
                                            variant="ghost"
                                            size="icon-xs"
                                            aria-label={`Delete ${document.title || "document"}`}
                                            title="Delete"
                                            disabled={deletingId === document.id}
                                            onClick={() => onDelete?.(document)}
                                        >
                                            <Trash2 />
                                        </Button>
                                    </div>
                                </TableCell>
                            ) : null}
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
        </div>
    )
}

function LoadingSkeleton() {
    return (
        <div className="px-(--surface-padding) py-4" aria-hidden="true">
            <div className="space-y-0">
                <Skeleton className="mb-3 h-3 w-28" />
                {[0, 1, 2, 3, 4].map((row) => (
                    <div
                        key={row}
                        className="flex items-center gap-4 border-b border-border/50 py-3.5 last:border-b-0"
                    >
                        <Skeleton className="size-4 shrink-0 rounded-sm" />
                        <div className="min-w-0 flex-1 space-y-2">
                            <Skeleton className="h-4 w-2/3 max-w-64" />
                            <Skeleton className="h-3 w-1/3 max-w-40 md:hidden" />
                        </div>
                        <Skeleton className="hidden h-4 w-24 sm:block" />
                        <Skeleton className="hidden h-4 w-20 lg:block" />
                        <Skeleton className="h-7 w-14 rounded-nested" />
                    </div>
                ))}
            </div>
        </div>
    )
}

export default function KnowledgeBase() {
    const [query, setQuery] = useState("")
    const [activeCategory, setActiveCategory] = useState("all")
    const [deletingId, setDeletingId] = useState(null)
    const [actionError, setActionError] = useState(null)
    const [pendingDelete, setPendingDelete] = useState(null)
    const toast = useToast()
    const isAdmin = getUser()?.role === "admin"
    const { data, error, isLoading, refetch } = useApiData("/documents")

    const allDocuments = data ?? []
    const normalizedQuery = query.trim().toLowerCase()
    const queryMatches = normalizedQuery
        ? allDocuments.filter((document) =>
              [document.title, document.category, document.source_type].some((value) =>
                  String(value ?? "")
                      .toLowerCase()
                      .includes(normalizedQuery)
              )
          )
        : allDocuments

    const counts = new Map()
    for (const document of queryMatches) {
        const category = categoryOf(document)
        counts.set(category, (counts.get(category) ?? 0) + 1)
    }
    const categoryNames = [...counts.keys()].sort(sortCategories)
    if (activeCategory !== "all" && !counts.has(activeCategory)) {
        categoryNames.push(activeCategory)
    }

    const visibleDocuments =
        activeCategory === "all"
            ? queryMatches
            : queryMatches.filter((document) => categoryOf(document) === activeCategory)
    const groups = groupByCategory(visibleDocuments)

    function clearFilters() {
        setQuery("")
        setActiveCategory("all")
    }

    function handleDelete(document) {
        if (deletingId) return
        setPendingDelete(document)
    }

    async function confirmDelete() {
        const document = pendingDelete
        if (!document || deletingId) return
        const name = document.title || "document"
        try {
            setDeletingId(document.id)
            setActionError(null)
            await api(`/documents/${document.id}`, { method: "DELETE" })
            refetch()
            toast.success(`Deleted “${name}”`)
        } catch (raised) {
            setActionError(raised.message)
            toast.error(raised.message || "Couldn't delete document")
        } finally {
            setDeletingId(null)
        }
    }

    return (
        <>
            <PageHeader
                title="Knowledge Base"
                description="Documents the assistant uses when answering student questions."
                actions={
                    isAdmin ? (
                        <Link
                            to="/knowledge-base/upload"
                            className={buttonVariants()}
                        >
                            <Plus />
                            Add knowledge
                        </Link>
                    ) : null
                }
            />

            <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                <div className="h-1 bg-foreground" aria-hidden="true" />

                <div className="flex flex-col gap-4 px-(--surface-padding) pt-5 pb-4 md:flex-row md:items-end md:justify-between">
                    <div className="min-w-0">
                        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                            Library
                        </p>
                        <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                            <h2 className="font-heading text-2xl leading-tight font-semibold tracking-tight">
                                Documents
                            </h2>
                            <p className="text-xs text-muted-foreground tabular-nums">
                                {error
                                    ? "Couldn't load documents"
                                    : isLoading
                                      ? "Loading documents…"
                                      : `${visibleDocuments.length} of ${allDocuments.length} shown`}
                            </p>
                        </div>
                    </div>
                    <SearchField
                        value={query}
                        onChange={setQuery}
                        label="Search documents"
                        placeholder="Search title, category or source…"
                        className="w-full md:w-72"
                    />
                </div>

                {actionError ? (
                    <div className="border-t border-border/70 px-(--surface-padding) py-2.5">
                        <Alert variant="destructive" role="alert">
                            <AlertDescription>{actionError}</AlertDescription>
                        </Alert>
                    </div>
                ) : null}

                {!error && !isLoading && allDocuments.length > 0 ? (
                    <div
                        className="flex flex-wrap items-center gap-1.5 border-t border-border/70 px-(--surface-padding) py-2.5"
                        role="group"
                        aria-label="Filter by category"
                    >
                        <Button
                            type="button"
                            size="sm"
                            variant={activeCategory === "all" ? "secondary" : "ghost"}
                            aria-pressed={activeCategory === "all"}
                            onClick={() => setActiveCategory("all")}
                        >
                            All
                            <span className="text-xs text-muted-foreground tabular-nums">
                                {queryMatches.length}
                            </span>
                        </Button>
                        {categoryNames.map((category) => (
                            <Button
                                key={category}
                                type="button"
                                size="sm"
                                variant={
                                    activeCategory === category ? "secondary" : "ghost"
                                }
                                aria-pressed={activeCategory === category}
                                onClick={() => setActiveCategory(category)}
                            >
                                {category}
                                <span className="text-xs text-muted-foreground tabular-nums">
                                    {counts.get(category) ?? 0}
                                </span>
                            </Button>
                        ))}
                    </div>
                ) : null}

                {error ? (
                    <div className="border-t border-border/70">
                        <ErrorState
                            title="Documents unavailable"
                            message={error.message}
                            onRetry={refetch}
                        />
                    </div>
                ) : isLoading ? (
                    <div className="border-t border-border/70">
                        <LoadingSkeleton />
                    </div>
                ) : allDocuments.length === 0 ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <FileText className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                No documents yet
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Upload a file or add text so the assistant has something
                                to answer from.
                            </p>
                        </div>
                        {isAdmin ? (
                            <Link
                                to="/knowledge-base/upload"
                                className={buttonVariants({ variant: "outline", size: "sm" })}
                            >
                                <Plus />
                                Add knowledge
                            </Link>
                        ) : null}
                    </div>
                ) : visibleDocuments.length === 0 ? (
                    <div className="flex flex-col items-center gap-4 border-t border-border/70 px-(--surface-padding) py-14 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border/70 text-muted-foreground">
                            <SearchX className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                No matching documents
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Try a different title, category or source.
                            </p>
                        </div>
                        <Button variant="outline" size="sm" onClick={clearFilters}>
                            Clear filters
                        </Button>
                    </div>
                ) : (
                    <div className="space-y-6 border-t border-border/70 p-(--surface-padding)">
                        {groups.map(([category, documents]) => (
                            <section key={category} className="space-y-2.5">
                                <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                                    <h3 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                                        <Folder className="size-3.5" aria-hidden="true" />
                                        {category}
                                    </h3>
                                    <span className="text-xs text-muted-foreground tabular-nums">
                                        {documents.length}{" "}
                                        {documents.length === 1 ? "document" : "documents"}
                                    </span>
                                </div>
                                <DocumentTable
                                    documents={documents}
                                    isAdmin={isAdmin}
                                    onDelete={handleDelete}
                                    deletingId={deletingId}
                                />
                            </section>
                        ))}
                    </div>
                )}
            </Card>

            <ConfirmDialog
                open={pendingDelete !== null}
                onOpenChange={(open) => {
                    if (!open) setPendingDelete(null)
                }}
                title="Delete document?"
                description={
                    pendingDelete
                        ? `“${pendingDelete.title || "this document"}” will be removed along with its search chunks.`
                        : ""
                }
                confirmLabel="Delete"
                cancelLabel="Cancel"
                destructive
                onConfirm={confirmDelete}
            />
        </>
    )
}
