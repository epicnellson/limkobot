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
import { useToast } from "@/components/shared/use-toast"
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
    const toast = useToast()

    const [mode, setMode] = useState("file")
    const [title, setTitle] = useState("")
    const [category, setCategory] = useState("")
    const [files, setFiles] = useState([])
    const [content, setContent] = useState("")
    const [isDragging, setIsDragging] = useState(false)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [uploadProgress, setUploadProgress] = useState("")
    const [status, setStatus] = useState(null)
    const [sendOriginal, setSendOriginal] = useState(true)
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
                            className={cn(
                                buttonVariants({ variant: "outline" }),
                                "w-full justify-center sm:w-auto"
                            )}
                        >
                            <ArrowLeft />
                            Back to library
                        </Link>
                    }
                />
                <Card className="gap-0 rounded-surface border-t-2 border-t-foreground py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex flex-col items-center gap-4 p-10 text-center">
                        <span className="grid size-11 place-items-center rounded-nested border border-border bg-muted text-muted-foreground">
                            <ShieldAlert className="size-4" aria-hidden="true" />
                        </span>
                        <div>
                            <p className="font-heading text-base font-semibold tracking-tight">
                                Admin access required
                            </p>
                            <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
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
            toast.error(errorMessage)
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
        if (errorMessage) toast.error(errorMessage)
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
            toast.error("Add a title before saving.")
            return
        }

        if (isFileMode) {
            if (!files.length) {
                setStatus({
                    type: "error",
                    message: "Choose one or more files to upload.",
                })
                toast.error("Choose one or more files to upload.")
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
                    formData.append(
                        "attachable",
                        String(
                            sendOriginal &&
                                !looksLikeClassList(targetTitle, selected.name)
                        )
                    )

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
                    const message = `Added ${uploaded.length} file${
                        uploaded.length === 1 ? "" : "s"
                    } to the knowledge base.`
                    setStatus({
                        type: "success",
                        message,
                    })
                    toast.success(message)
                    setTitle("")
                    resetFileInput()
                } else if (!uploaded.length) {
                    const message = `Could not upload ${failures.length} file${
                        failures.length === 1 ? "" : "s"
                    }. ${failures[0]}`
                    setStatus({
                        type: "error",
                        message,
                    })
                    toast.error(message)
                } else {
                    const message = `Added ${uploaded.length} of ${
                        targets.length
                    } files; ${failures.length} still selected. ${
                        failures[0]
                    }`
                    setStatus({
                        type: "error",
                        message,
                    })
                    toast.error(message)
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
            toast.error("Paste the information you want the assistant to know.")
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
            const message = `“${saved.title}” was saved as a text source.`
            setStatus({
                type: "success",
                message,
            })
            toast.success(message)
            setTitle("")
            setContent("")
        } catch (error) {
            setStatus({ type: "error", message: error.message })
            toast.error(error.message)
        } finally {
            setIsSubmitting(false)
        }
    }

    const success = status?.type === "success"
    const classListDetected =
        mode === "file" &&
        (looksLikeClassList(title) ||
            files.some((selected) => looksLikeClassList(selected.name)))
    const effectiveSendOriginal = sendOriginal && !classListDetected

    return (
        <>
            <PageHeader
                title="Add knowledge"
                description="Upload a file or paste text to seed the assistant. Chunking and embeddings will run once RAG is enabled."
                actions={
                    <Link
                        to="/knowledge-base"
                        className={cn(
                            buttonVariants({ variant: "outline" }),
                            "w-full justify-center sm:w-auto"
                        )}
                    >
                        <ArrowLeft />
                        Back to library
                    </Link>
                }
            />

            <div className="grid items-start gap-6 lg:grid-cols-3 xl:gap-8">
                <Card className="gap-0 rounded-surface border-t-2 border-t-foreground py-0 [--card-spacing:var(--surface-padding)] lg:col-span-2">
                    <div className="flex flex-col gap-4 border-b border-border px-(--surface-padding) py-4 sm:flex-row sm:items-end sm:justify-between">
                        <div className="min-w-0">
                            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted-foreground">
                                New source
                            </p>
                            <h2 className="mt-1 font-heading text-lg font-semibold tracking-tight">
                                {mode === "file" ? "Upload files" : "Paste information"}
                            </h2>
                            <p className="mt-1 text-xs text-muted-foreground">
                                {mode === "file"
                                    ? "PDF, TXT, MD, HTML, JPG or PNG — up to 10 MB."
                                    : "Add policies, notices or answers the assistant should use."}
                            </p>
                        </div>
                        <div
                            className="inline-flex w-full items-center gap-1 rounded-nested border border-border p-0.5 sm:w-auto"
                            role="group"
                            aria-label="Knowledge source type"
                        >
                            <Button
                                type="button"
                                size="sm"
                                variant={mode === "file" ? "secondary" : "ghost"}
                                aria-pressed={mode === "file"}
                                className="flex-1 sm:flex-none"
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
                                className="flex-1 sm:flex-none"
                                onClick={() => switchMode("text")}
                            >
                                <AlignLeft />
                                Text
                            </Button>
                        </div>
                    </div>

                    <form onSubmit={handleSubmit} aria-busy={isSubmitting} className="space-y-5 p-(--surface-padding)">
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
                                <Label
                                    htmlFor="knowledge-file"
                                    className="text-xs font-medium uppercase tracking-[0.12em] text-muted-foreground"
                                >
                                    Documents
                                </Label>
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
                                        "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-nested border border-dashed px-4 py-8 text-center transition-colors peer-focus-visible:border-ring peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50",
                                        isDragging
                                            ? "border-foreground bg-accent/60"
                                            : "border-border hover:border-foreground/40 hover:bg-muted/40"
                                    )}
                                >
                                    <Upload
                                        className="size-5 text-muted-foreground"
                                        aria-hidden="true"
                                    />
                                    <span className="font-heading text-sm font-semibold">
                                        Choose files or drag them here
                                    </span>
                                    <span className="text-xs text-muted-foreground">
                                        Select several at once — each file is added separately.
                                    </span>
                                </label>
                                {files.length ? (
                                    <ul className="divide-y divide-border overflow-hidden rounded-nested border border-border">
                                        {files.map((selected, index) => (
                                            <li
                                                key={fileKey(selected)}
                                                className="flex items-center gap-3 px-3 py-2.5"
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
                                <Label
                                    htmlFor="knowledge-title"
                                    className="text-xs font-medium uppercase tracking-[0.12em] text-muted-foreground"
                                >
                                    Title
                                </Label>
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
                                <Label
                                    htmlFor="knowledge-category"
                                    className="text-xs font-medium uppercase tracking-[0.12em] text-muted-foreground"
                                >
                                    Category{" "}
                                    <span className="font-normal normal-case tracking-normal text-muted-foreground/80">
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
                                <Label
                                    htmlFor="knowledge-content"
                                    className="text-xs font-medium uppercase tracking-[0.12em] text-muted-foreground"
                                >
                                    Information
                                </Label>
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

                        {mode === "file" ? (
                            <div className="rounded-nested border border-border p-3">
                                <div className="flex items-start gap-3">
                                    <input
                                        id="knowledge-send-original"
                                        type="checkbox"
                                        checked={effectiveSendOriginal}
                                        disabled={isSubmitting || classListDetected}
                                        onChange={(event) =>
                                            setSendOriginal(event.target.checked)
                                        }
                                        className="mt-0.5 size-4 accent-foreground"
                                    />
                                    <div className="min-w-0">
                                        <Label
                                            htmlFor="knowledge-send-original"
                                            className="text-sm font-medium"
                                        >
                                            Send the original file when students ask for it
                                        </Label>
                                        <p className="mt-0.5 text-xs text-muted-foreground">
                                            {classListDetected
                                                ? "Turned off automatically because class lists and student records contain personal data."
                                                : "The assistant can attach this PDF or image in WhatsApp replies."}
                                        </p>
                                    </div>
                                </div>
                            </div>
                        ) : null}

                        <div className="flex flex-col-reverse items-stretch gap-2 border-t border-foreground pt-4 sm:flex-row sm:items-center sm:justify-end">
                            <Button
                                type="submit"
                                disabled={isSubmitting}
                                className="w-full sm:w-auto"
                            >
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

                <Card className="gap-0 rounded-surface border-t-2 border-t-foreground py-0 [--card-spacing:var(--surface-padding)]">
                    <div className="flex items-center justify-between gap-3 border-b border-border px-(--surface-padding) py-4">
                        <h2 className="font-heading text-base font-semibold tracking-tight">
                            Added this session
                        </h2>
                        <span className="text-xs text-muted-foreground tabular-nums">
                            {added.length} added
                        </span>
                    </div>

                    {added.length === 0 ? (
                        <div className="flex flex-col items-center gap-3 p-8 text-center">
                            <span className="grid size-11 place-items-center rounded-nested border border-border bg-muted text-muted-foreground">
                                <Inbox className="size-4" aria-hidden="true" />
                            </span>
                            <div>
                                <p className="font-heading text-sm font-semibold">
                                    Nothing added yet
                                </p>
                                <p className="mt-1 text-sm text-muted-foreground">
                                    Uploads and text sources appear here after they are saved.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <ul className="divide-y divide-border">
                            {added.map((item) => (
                                <li
                                    key={item.id}
                                    className="flex items-start gap-3 px-(--surface-padding) py-3.5 animate-in fade-in-0 duration-200"
                                >
                                    <span className="grid size-8 shrink-0 place-items-center rounded-nested border border-border bg-muted text-muted-foreground">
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
                                        <p className="mt-1 truncate text-xs text-muted-foreground">
                                            {item.source === "file" ? "File" : "Text"}
                                            {item.category ? ` · ${item.category}` : ""}
                                            {" · "}
                                            <span className="tabular-nums">
                                                {formatTime(item.addedAt)}
                                            </span>
                                        </p>
                                        {item.detected ? (
                                            <p className="mt-1 truncate text-xs text-muted-foreground">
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
