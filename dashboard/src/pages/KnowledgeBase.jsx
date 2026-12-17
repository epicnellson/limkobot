import { useState } from "react"
import { Link } from "react-router-dom"
import { FileText, Folder, Pencil, Plus, SearchX, Trash2 } from "lucide-react"
import ErrorState from "@/components/shared/ErrorState"
import PageHeader from "@/components/layout/PageHeader"
import SearchField from "@/components/shared/SearchField"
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
        <div className="overflow-hidden rounded-nested border">
            <Table>
                <TableHeader className="bg-muted/60">
                    <TableRow className="hover:bg-transparent">
                        <TableHead className="px-3 text-xs">Title</TableHead>
                        <TableHead className="px-3 text-xs">Category</TableHead>
                        <TableHead className="px-3 text-xs">Source</TableHead>
                        <TableHead className="px-3 text-xs">Added</TableHead>
                        {isAdmin ? (
                            <TableHead className="px-3 text-right text-xs">Actions</TableHead>
                        ) : null}
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {documents.map((document) => (
                        <TableRow key={document.id}>
                            <TableCell className="px-3 py-3 font-medium">
                                <span className="flex items-center gap-3">
                                    <FileText
                                        className="size-4 shrink-0 text-muted-foreground"
                                        aria-hidden="true"
                                    />
                                    {isAdmin ? (
                                        <Link
                                            to={`/knowledge-base/${document.id}`}
                                            className="min-w-0 truncate hover:underline"
                                        >
                                            {document.title || "Untitled"}
                                        </Link>
                                    ) : (
                                        document.title || "Untitled"
                                    )}
                                </span>
                            </TableCell>
                            <TableCell className="px-3 py-3 text-muted-foreground">
                                {document.category || "—"}
                            </TableCell>
                            <TableCell className="px-3 py-3 text-muted-foreground">
                                {sourceLabel(document.source_type)}
                            </TableCell>
                            <TableCell className="px-3 py-3 text-muted-foreground tabular-nums">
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

export default function KnowledgeBase() {
    const [query, setQuery] = useState("")
    const [activeCategory, setActiveCategory] = useState("all")
    const [deletingId, setDeletingId] = useState(null)
    const [actionError, setActionError] = useState(null)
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

    async function handleDelete(document) {
        if (deletingId) return
        const name = document.title || "this document"
        if (
            !window.confirm(
                `Delete “${name}”? This removes the document and its search chunks.`
            )
        ) {
            return
        }
        try {
            setDeletingId(document.id)
            setActionError(null)
            await api(`/documents/${document.id}`, { method: "DELETE" })
            refetch()
        } catch (raised) {
            setActionError(raised.message)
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

            <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                <div className="flex flex-col gap-3 border-b px-(--surface-padding) py-3 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                        <h2 className="text-sm font-semibold">Documents</h2>
                        <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                            {error
                                ? "Couldn't load documents"
                                : isLoading
                                  ? "Loading documents…"
                                  : `${visibleDocuments.length} of ${allDocuments.length} shown`}
                        </p>
                    </div>
                    <SearchField
                        value={query}
                        onChange={setQuery}
                        label="Search documents"
                        placeholder="Search title, category or source…"
                        className="w-full sm:w-72"
                    />
                </div>

                {actionError ? (
                    <div className="border-b px-(--surface-padding) py-2.5">
                        <Alert variant="destructive" role="alert">
                            <AlertDescription>{actionError}</AlertDescription>
                        </Alert>
                    </div>
                ) : null}

                {!error && !isLoading && allDocuments.length > 0 ? (
                    <div
                        className="flex flex-wrap items-center gap-1.5 border-b px-(--surface-padding) py-2.5"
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
                    <ErrorState
                        title="Documents unavailable"
                        message={error.message}
                        onRetry={refetch}
                    />
                ) : isLoading ? (
                    <div className="p-(--surface-padding)">
                        <div className="space-y-3">
                            {[0, 1, 2, 3].map((row) => (
                                <div key={row} className="grid grid-cols-4 gap-6">
                                    <Skeleton className="col-span-2 h-4" />
                                    <Skeleton className="h-4" />
                                    <Skeleton className="h-4" />
                                </div>
                            ))}
                        </div>
                    </div>
                ) : allDocuments.length === 0 ? (
                    <div className="flex flex-col items-center gap-3 p-10 text-center">
                        <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                            <FileText className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="text-sm font-medium">No documents yet</p>
                            <p className="mt-1 max-w-sm text-sm text-pretty text-muted-foreground">
                                Upload a file or add text so the assistant has something
                                to answer from.
                            </p>
                        </div>
                    </div>
                ) : visibleDocuments.length === 0 ? (
                    <div className="flex flex-col items-center gap-3 p-10 text-center">
                        <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                            <SearchX className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="text-sm font-medium">No matching documents</p>
                            <p className="mt-1 text-sm text-muted-foreground">
                                Try a different title, category or source.
                            </p>
                        </div>
                        <Button variant="outline" size="sm" onClick={clearFilters}>
                            Clear filters
                        </Button>
                    </div>
                ) : (
                    <div className="space-y-5 p-(--surface-padding)">
                        {groups.map(([category, documents]) => (
                            <section key={category} className="space-y-2">
                                <div className="flex items-center justify-between gap-2">
                                    <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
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
        </>
    )
}
