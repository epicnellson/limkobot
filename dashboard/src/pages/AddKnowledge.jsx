import { useId, useRef, useState } from "react"
import { Link } from "react-router-dom"
import {
    AlignLeft,
    ArrowLeft,
    CircleAlert,
    CircleCheck,
    FileText,
    Inbox,
    ShieldAlert,
    Upload,
    X,
} from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api, getUser } from "@/lib/api"
import { cn } from "@/lib/utils"

const MAX_FILE_BYTES = 10 * 1024 * 1024
const ACCEPTED_EXTENSIONS = [
    ".pdf",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".jpg",
    ".jpeg",
    ".png",
]
const ACCEPTED_TYPES =
    ".pdf,.txt,.md,.markdown,.html,.htm,.jpg,.jpeg,.png,application/pdf,text/plain,text/markdown,text/html,image/jpeg,image/png"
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

function formatBytes(bytes) {
    if (!bytes) return "0 KB"
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatTime(value) {
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return "Just now"
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
}

function fileTitle(file) {
    return file.name.replace(/\.[^.]+$/, "")
}

function fileKey(file) {
    return `${file.name}:${file.size}:${file.lastModified}`
}

function detectedSummary(detected) {
    if (!detected) return ""
    const parts = []
    if (detected.semesters?.length) {
        parts.push(`Semester ${detected.semesters.join(", ")}`)
    }
    if (detected.programmes?.length) {
        parts.push(detected.programmes.join(" · "))
    }
    return parts.join(" · ")
}

export default function AddKnowledge() {
    const user = getUser()
    const isAdmin = user?.role === "admin"
    const categoryListId = useId()

    const [mode, setMode] = useState("file")
    const [title, setTitle] = useState("")
    const [category, setCategory] = useState("")
    const [files, setFiles] = useState([])
    const [content, setContent] = useState("")
    const [isDragging, setIsDragging] = useState(false)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [uploadProgress, setUploadProgress] = useState("")
    const [status, setStatus] = useState(null)
    const [added, setAdded] = useState([])
    const fileInputRef = useRef(null)

    if (!isAdmin) {
        return (
            <>
                <PageHeader
                    title="Add knowledge"
                    description="Seed the assistant with documents and notes before retrieval is enabled."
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
                    <div className="flex flex-col items-center gap-3 p-10 text-center">
                        <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                            <ShieldAlert className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="text-sm font-medium">Admin access required</p>
                            <p className="mt-1 text-sm text-muted-foreground">
                                Only administrators can add knowledge to the assistant.
                            </p>
                        </div>
                    </div>
                </Card>
            </>
        )
    }

    function resetFileInput() {
        if (fileInputRef.current) fileInputRef.current.value = ""
    }

    function chooseFiles(selection) {
        const incoming = Array.from(selection || [])
        if (!incoming.length) return

        const accepted = []
        let errorMessage = ""
        for (const candidate of incoming) {
            const extension = candidate.name
                .slice(candidate.name.lastIndexOf("."))
                .toLowerCase()
            if (!ACCEPTED_EXTENSIONS.includes(extension)) {
                errorMessage =
                    "Unsupported file type. Use PDF, TXT, MD, HTML, JPG or PNG."
                continue
            }
            if (candidate.size > MAX_FILE_BYTES) {
                errorMessage = "One or more files are too large. The limit is 10 MB each."
                continue
            }
            accepted.push(candidate)
        }

        if (!accepted.length) {
            setStatus({ type: "error", message: errorMessage })
            return
        }

        setFiles((current) => {
            const known = new Set(current.map(fileKey))
            const merged = [...current]
            for (const candidate of accepted) {
                if (!known.has(fileKey(candidate))) {
                    known.add(fileKey(candidate))
                    merged.push(candidate)
                }
            }
            return merged
        })
        if (accepted.length === 1 && files.length === 0) {
            setTitle((current) => current || fileTitle(accepted[0]))
        }
        setStatus(errorMessage ? { type: "error", message: errorMessage } : null)
    }

    function removeFile(index) {
        const next = files.filter((_, position) => position !== index)
        setFiles(next)
        if (next.length === 0) {
            setTitle("")
            resetFileInput()
        }
    }

    function switchMode(nextMode) {
        if (nextMode === mode) return
        setMode(nextMode)
        setStatus(null)
    }

    async function handleSubmit(event) {
        event.preventDefault()
        if (isSubmitting) return

        const trimmedTitle = title.trim()
        const isFileMode = mode === "file"
        const needsTitle = !isFileMode || files.length <= 1
        if (needsTitle && !trimmedTitle) {
            setStatus({ type: "error", message: "Add a title before saving." })
            return
        }

        if (isFileMode) {
            if (!files.length) {
                setStatus({
                    type: "error",
                    message: "Choose one or more files to upload.",
                })
                return
            }

            const targets = files.map((selected) => ({
                file: selected,
                title:
                    files.length === 1 ? trimmedTitle : fileTitle(selected),
            }))
            const queuedCategory = category.trim()

            try {
                setIsSubmitting(true)
                setStatus(null)
                const uploaded = []
                const failures = []

                for (let index = 0; index < targets.length; index += 1) {
                    const { file: selected, title: targetTitle } =
                        targets[index]
                    setUploadProgress(
                        `Uploading ${index + 1}/${targets.length}…`
                    )

                    const formData = new FormData()
                    formData.append("file", selected)
                    formData.append("title", targetTitle)
                    if (queuedCategory) {
                        formData.append("category", queuedCategory)
                    }

                    try {
                        const result = await api("/admin/knowledge-base", {
                            method: "POST",
                            formData,
                        })
                        uploaded.push({
                            key: fileKey(selected),
                            saved: {
                                id: result?.doc_id || `${Date.now()}-${index}`,
                                title: result?.title || targetTitle,
                                category: result?.category || queuedCategory,
                                source: "file",
                                fileName: selected.name,
                                detected: result?.detected || null,
                                addedAt:
                                    result?.updated_at ||
                                    result?.created_at ||
                                    new Date().toISOString(),
                            },
                        })
                    } catch (error) {
                        failures.push(`${selected.name}: ${error.message}`)
                    }
                }

                if (uploaded.length) {
                    setAdded((current) => [
                        ...uploaded.map((item) => item.saved),
                        ...current,
                    ])
                    const done = new Set(uploaded.map((item) => item.key))
                    setFiles((current) =>
                        current.filter(
                            (selected) => !done.has(fileKey(selected))
                        )
                    )
                }

                if (!failures.length) {
                    setStatus({
                        type: "success",
                        message: `Added ${uploaded.length} file${
                            uploaded.length === 1 ? "" : "s"
                        } to the knowledge base.`,
                    })
                    setTitle("")
                    resetFileInput()
                } else if (!uploaded.length) {
                    setStatus({
                        type: "error",
                        message: `Could not upload ${failures.length} file${
                            failures.length === 1 ? "" : "s"
                        }. ${failures[0]}`,
                    })
                } else {
                    setStatus({
                        type: "error",
                        message: `Added ${uploaded.length} of ${
                            targets.length
                        } files; ${failures.length} still selected. ${
                            failures[0]
                        }`,
                    })
                }
            } finally {
                setUploadProgress("")
                setIsSubmitting(false)
            }
            return
        }

        if (!content.trim()) {
            setStatus({
                type: "error",
                message: "Paste the information you want the assistant to know.",
            })
            return
        }

        try {
            setIsSubmitting(true)
            setStatus(null)
            const result = await api("/documents", {
                method: "POST",
                body: {
                    title: trimmedTitle,
                    source_type: "manual",
                    category: category.trim() || null,
                    content: content.trim(),
                },
            })
            const saved = {
                id: result?.id || `${Date.now()}`,
                title: result?.title || trimmedTitle,
                category: result?.category || category.trim(),
                source: "text",
                addedAt:
                    result?.created_at ||
                    result?.updated_at ||
                    new Date().toISOString(),
            }
            setAdded((current) => [saved, ...current])
            setStatus({
                type: "success",
                message: `“${saved.title}” was saved as a text source.`,
            })
            setTitle("")
            setContent("")
        } catch (error) {
            setStatus({ type: "error", message: error.message })
        } finally {
            setIsSubmitting(false)
        }
    }

    const success = status?.type === "success"

    return (
        <>
            <PageHeader
                title="Add knowledge"
                description="Upload a file or paste text to seed the assistant. Chunking and embeddings will run once RAG is enabled."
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

            <div className="grid items-start gap-4 lg:grid-cols-3">
                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)] lg:col-span-2">
                    <div className="flex flex-col gap-3 border-b px-(--surface-padding) py-3 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                            <h2 className="text-sm font-semibold">
                                {mode === "file" ? "Upload files" : "Paste information"}
                            </h2>
                            <p className="mt-0.5 text-xs text-muted-foreground">
                                {mode === "file"
                                    ? "PDF, TXT, MD, HTML, JPG or PNG — up to 10 MB."
                                    : "Add policies, notices or answers the assistant should use."}
                            </p>
                        </div>
                        <div className="flex items-center gap-1" role="group" aria-label="Knowledge source type">
                            <Button
                                type="button"
                                size="sm"
                                variant={mode === "file" ? "secondary" : "ghost"}
                                aria-pressed={mode === "file"}
                                onClick={() => switchMode("file")}
                            >
                                <Upload />
                                File
                            </Button>
                            <Button
                                type="button"
                                size="sm"
                                variant={mode === "text" ? "secondary" : "ghost"}
                                aria-pressed={mode === "text"}
                                onClick={() => switchMode("text")}
                            >
                                <AlignLeft />
                                Text
                            </Button>
                        </div>
                    </div>

                    <form onSubmit={handleSubmit} aria-busy={isSubmitting} className="space-y-4 p-(--surface-padding)">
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

                        {mode === "file" ? (
                            <div className="space-y-2">
                                <Label htmlFor="knowledge-file">Documents</Label>
                                <input
                                    ref={fileInputRef}
                                    id="knowledge-file"
                                    type="file"
                                    accept={ACCEPTED_TYPES}
                                    multiple
                                    aria-describedby="knowledge-file-hint"
                                    className="peer sr-only"
                                    onChange={(event) => {
                                        chooseFiles(event.target.files)
                                        event.target.value = ""
                                    }}
                                />
                                <label
                                    htmlFor="knowledge-file"
                                    onDragOver={(event) => {
                                        event.preventDefault()
                                        setIsDragging(true)
                                    }}
                                    onDragLeave={() => setIsDragging(false)}
                                    onDrop={(event) => {
                                        event.preventDefault()
                                        setIsDragging(false)
                                        chooseFiles(event.dataTransfer.files)
                                    }}
                                    className={cn(
                                        "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-nested border border-dashed px-4 py-6 text-center transition-colors peer-focus-visible:border-ring peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50",
                                        isDragging
                                            ? "border-ring bg-accent/60"
                                            : "border-border hover:bg-muted/50"
                                    )}
                                >
                                    <Upload
                                        className="size-5 text-muted-foreground"
                                        aria-hidden="true"
                                    />
                                    <span className="text-sm font-medium">
                                        Choose files or drag them here
                                    </span>
                                    <span className="text-xs text-muted-foreground">
                                        Select several at once — each file is added separately.
                                    </span>
                                </label>
                                {files.length ? (
                                    <ul className="divide-y rounded-nested border border-border">
                                        {files.map((selected, index) => (
                                            <li
                                                key={fileKey(selected)}
                                                className="flex items-center gap-3 px-3 py-2"
                                            >
                                                <FileText
                                                    className="size-4 shrink-0 text-muted-foreground"
                                                    aria-hidden="true"
                                                />
                                                <div className="min-w-0 flex-1">
                                                    <p className="truncate text-sm font-medium">
                                                        {selected.name}
                                                    </p>
                                                    <p className="text-xs text-muted-foreground tabular-nums">
                                                        {formatBytes(selected.size)}
                                                    </p>
                                                </div>
                                                <Button
                                                    type="button"
                                                    variant="ghost"
                                                    size="icon-xs"
                                                    aria-label={`Remove ${selected.name}`}
                                                    onClick={() => removeFile(index)}
                                                    disabled={isSubmitting}
                                                >
                                                    <X />
                                                </Button>
                                            </li>
                                        ))}
                                    </ul>
                                ) : null}
                                <p
                                    id="knowledge-file-hint"
                                    className="text-xs text-muted-foreground"
                                >
                                    {files.length > 1
                                        ? `${files.length} files selected — filenames are used as titles.`
                                        : "PDF, TXT, MD, HTML, JPG or PNG · 10 MB maximum per file."}
                                </p>
                            </div>
                        ) : null}

                        <div className="grid gap-4 sm:grid-cols-3">
                            <div className="space-y-2 sm:col-span-2">
                                <Label htmlFor="knowledge-title">Title</Label>
                                <Input
                                    id="knowledge-title"
                                    value={title}
                                    onChange={(event) => setTitle(event.target.value)}
                                    placeholder="e.g. 2026 fee schedule"
                                    maxLength={255}
                                    aria-required={mode === "text" || files.length <= 1}
                                    disabled={isSubmitting}
                                />
                                {mode === "file" && files.length > 1 ? (
                                    <p className="text-xs text-muted-foreground">
                                        Optional for multiple files — filenames are used
                                        as titles.
                                    </p>
                                ) : null}
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="knowledge-category">
                                    Category{" "}
                                    <span className="font-normal text-muted-foreground">
                                        optional
                                    </span>
                                </Label>
                                <Input
                                    id="knowledge-category"
                                    list={categoryListId}
                                    value={category}
                                    onChange={(event) => setCategory(event.target.value)}
                                    placeholder="e.g. Fees"
                                    maxLength={50}
                                    disabled={isSubmitting}
                                />
                                <datalist id={categoryListId}>
                                    {CATEGORY_SUGGESTIONS.map((suggestion) => (
                                        <option key={suggestion} value={suggestion} />
                                    ))}
                                </datalist>
                            </div>
                        </div>

                        {mode === "text" ? (
                            <div className="space-y-2">
                                <Label htmlFor="knowledge-content">Information</Label>
                                <Textarea
                                    id="knowledge-content"
                                    value={content}
                                    onChange={(event) => setContent(event.target.value)}
                                    placeholder="Paste the content the assistant should know…"
                                    className="min-h-48 resize-y"
                                    aria-required="true"
                                    disabled={isSubmitting}
                                />
                                <p className="text-xs text-muted-foreground tabular-nums">
                                    {content.length.toLocaleString()} characters
                                </p>
                            </div>
                        ) : null}

                        <div className="flex items-center justify-end gap-2 border-t pt-4">
                            <Button type="submit" disabled={isSubmitting}>
                                {isSubmitting ? (
                                    <>
                                        <Spinner />
                                        {mode === "file"
                                            ? uploadProgress || "Uploading…"
                                            : "Saving…"}
                                    </>
                                ) : (
                                    <>
                                        {mode === "file" ? <Upload /> : <AlignLeft />}
                                        {mode === "file"
                                            ? files.length > 1
                                                ? `Upload ${files.length} files`
                                                : "Upload document"
                                            : "Save information"}
                                    </>
                                )}
                            </Button>
                        </div>
                    </form>
                </Card>

                <Card className="gap-0 rounded-surface py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex items-center justify-between gap-3 border-b px-(--surface-padding) py-3">
                        <h2 className="text-sm font-semibold">Added this session</h2>
                        <span className="text-xs text-muted-foreground tabular-nums">
                            {added.length} added
                        </span>
                    </div>

                    {added.length === 0 ? (
                        <div className="flex flex-col items-center gap-3 p-8 text-center">
                            <span className="grid size-10 place-items-center rounded-nested bg-muted text-muted-foreground">
                                <Inbox className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="text-sm font-medium">Nothing added yet</p>
                                <p className="mt-1 text-sm text-muted-foreground">
                                    Uploads and text sources appear here after they are saved.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <ul className="divide-y">
                            {added.map((item) => (
                                <li
                                    key={item.id}
                                    className="flex items-start gap-3 px-(--surface-padding) py-3 animate-in fade-in-0 duration-200"
                                >
                                    <span className="grid size-8 shrink-0 place-items-center rounded-nested bg-muted text-muted-foreground">
                                        {item.source === "file" ? (
                                            <FileText className="size-4" aria-hidden="true" />
                                        ) : (
                                            <AlignLeft className="size-4" aria-hidden="true" />
                                        )}
                                    </span>
                                    <div className="min-w-0 flex-1">
                                        <p className="truncate text-sm font-medium">
                                            {item.title}
                                        </p>
                                        <p className="mt-0.5 truncate text-xs text-muted-foreground">
                                            {item.source === "file" ? "File" : "Text"}
                                            {item.category ? ` · ${item.category}` : ""}
                                            {" · "}
                                            <span className="tabular-nums">
                                                {formatTime(item.addedAt)}
                                            </span>
                                        </p>
                                        {item.detected ? (
                                            <p className="mt-0.5 truncate text-xs text-muted-foreground">
                                                {detectedSummary(item.detected)}
                                            </p>
                                        ) : null}
                                    </div>
                                </li>
                            ))}
                        </ul>
                    )}
                </Card>
            </div>
        </>
    )
}
