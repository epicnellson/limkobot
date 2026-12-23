import { useState } from "react"
import { CircleCheck, Save } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import ErrorState from "@/components/shared/ErrorState"
import StatusDot from "@/components/shared/StatusDot"
import { useToast } from "@/components/shared/use-toast"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { useApiData } from "@/hooks/use-api-data"
import { api } from "@/lib/api"

function toDraft(items) {
    return (items ?? []).map((item) => ({
        key: item.key,
        title: item.title ?? "",
        description: item.description ?? "",
        content: item.content ?? "",
        sort_order: item.sort_order ?? 0,
        enabled: item.enabled !== false,
    }))
}

export default function MenuSettings() {
    const { data, error, isLoading, refetch } = useApiData("/admin/menu")
    const toast = useToast()
    const [draft, setDraft] = useState(null)
    const [busy, setBusy] = useState(false)
    const [message, setMessage] = useState(null)
    const [saveError, setSaveError] = useState(null)
    const items = draft ?? (data ? toDraft(data) : [])

    function updateItem(index, field, value) {
        setDraft((current) =>
            (current ?? items).map((item, position) =>
                position === index ? { ...item, [field]: value } : item
            )
        )
    }

    async function save() {
        setBusy(true)
        setSaveError(null)
        setMessage(null)
        try {
            const payload = items.map((item) => ({
                key: item.key,
                title: item.title,
                description: item.description,
                content: item.content,
                sort_order: Number(item.sort_order) || 0,
                enabled: Boolean(item.enabled),
            }))
            await api("/admin/menu", { method: "PUT", body: payload })
            setMessage("Menu saved. Students see the change within a minute.")
            toast.success("Menu saved.")
            setDraft(null)
            refetch()
        } catch (raised) {
            setSaveError(raised.message)
            toast.error("Could not save menu.")
        } finally {
            setBusy(false)
        }
    }

    if (error) {
        return (
            <>
                <PageHeader title="Menu" description="Edit the WhatsApp interactive menu." />
                <ErrorState title="Menu unavailable" message={error.message} onRetry={refetch} />
            </>
        )
    }

    return (
        <>
            <PageHeader
                title="Menu"
                description="Edit titles, descriptions, staff content and order for the WhatsApp menu."
                actions={
                    <Button type="button" onClick={save} disabled={busy || isLoading}>
                        {busy ? <Spinner /> : <Save />} Save menu
                    </Button>
                }
            />

            <div className="mt-6 space-y-4">
                {draft !== null && !busy ? (
                    <p className="text-xs text-muted-foreground">
                        <StatusDot tone="pending">Unsaved changes</StatusDot>
                    </p>
                ) : null}
                {busy ? (
                    <p className="text-xs text-muted-foreground">
                        <StatusDot tone="pending">Saving menu...</StatusDot>
                    </p>
                ) : null}

                {message ? (
                    <Alert>
                        <CircleCheck />
                        <AlertDescription>{message}</AlertDescription>
                    </Alert>
                ) : null}
                {saveError ? (
                    <Alert variant="destructive">
                        <AlertDescription>{saveError}</AlertDescription>
                    </Alert>
                ) : null}

                {isLoading ? (
                    <div className="space-y-4">
                        {[0, 1, 2].map((placeholder) => (
                            <Card
                                key={placeholder}
                                className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]"
                            >
                                <div className="h-1 bg-foreground" aria-hidden="true" />
                                <div className="space-y-3 px-(--surface-padding) py-5">
                                    <Skeleton className="h-3 w-16" />
                                    <Skeleton className="h-5 w-1/3" />
                                    <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_7rem]">
                                        <Skeleton className="h-9 w-full" />
                                        <Skeleton className="h-9 w-full" />
                                        <Skeleton className="h-9 w-full" />
                                    </div>
                                    <Skeleton className="h-20 w-full" />
                                </div>
                            </Card>
                        ))}
                    </div>
                ) : items.length === 0 ? (
                    <Card className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]">
                        <div className="h-1 bg-foreground" aria-hidden="true" />
                        <div className="px-(--surface-padding) py-10 text-center">
                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                Menu
                            </p>
                            <p className="mt-2 text-sm font-semibold">No menu items to edit.</p>
                            <p className="mt-1 text-xs text-muted-foreground">
                                The WhatsApp menu returned no items.
                            </p>
                        </div>
                    </Card>
                ) : (
                    <div className="space-y-4">
                        {items.map((item, index) => (
                            <Card
                                key={item.key}
                                className="gap-0 overflow-hidden rounded-surface border-border/70 py-0 [--card-spacing:var(--surface-padding)]"
                            >
                                <div className="h-1 bg-foreground" aria-hidden="true" />

                                <div className="border-b border-border/70 px-(--surface-padding) pt-5 pb-4">
                                    <div className="flex flex-wrap items-center justify-between gap-3">
                                        <div>
                                            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                                                Item <span className="tabular-nums">{String(index + 1).padStart(2, "0")}</span>
                                            </p>
                                            <h2 className="mt-1 text-base font-semibold tracking-tight">
                                                {item.title || item.key}
                                            </h2>
                                            <p className="mt-0.5 font-mono text-xs text-muted-foreground">
                                                {item.key}
                                            </p>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-3">
                                            <StatusDot tone={item.enabled ? "resolved" : "neutral"}>
                                                {item.enabled ? "Enabled" : "Hidden"}
                                            </StatusDot>
                                            <label className="flex items-center gap-2 text-xs font-medium">
                                                <input
                                                    type="checkbox"
                                                    className="size-4 accent-foreground"
                                                    checked={item.enabled}
                                                    onChange={(event) =>
                                                        updateItem(index, "enabled", event.target.checked)
                                                    }
                                                />
                                                Enabled
                                            </label>
                                        </div>
                                    </div>
                                </div>

                                <div className="space-y-4 px-(--surface-padding) py-4">
                                    <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_7rem]">
                                        <div className="space-y-2">
                                            <Label htmlFor={`title-${item.key}`}>Title</Label>
                                            <Input
                                                id={`title-${item.key}`}
                                                value={item.title}
                                                maxLength={80}
                                                onChange={(event) =>
                                                    updateItem(index, "title", event.target.value)
                                                }
                                            />
                                        </div>
                                        <div className="space-y-2">
                                            <Label htmlFor={`description-${item.key}`}>Description</Label>
                                            <Input
                                                id={`description-${item.key}`}
                                                value={item.description}
                                                maxLength={160}
                                                onChange={(event) =>
                                                    updateItem(index, "description", event.target.value)
                                                }
                                            />
                                        </div>
                                        <div className="space-y-2">
                                            <Label htmlFor={`order-${item.key}`}>Order</Label>
                                            <Input
                                                id={`order-${item.key}`}
                                                type="number"
                                                className="tabular-nums"
                                                value={item.sort_order}
                                                onChange={(event) =>
                                                    updateItem(index, "sort_order", event.target.value)
                                                }
                                            />
                                        </div>
                                    </div>
                                    <div className="space-y-2">
                                        <Label htmlFor={`content-${item.key}`}>
                                            Staff content (optional; replaces the knowledge-base answer)
                                        </Label>
                                        <Textarea
                                            id={`content-${item.key}`}
                                            rows={3}
                                            value={item.content}
                                            onChange={(event) =>
                                                updateItem(index, "content", event.target.value)
                                            }
                                        />
                                    </div>
                                </div>
                            </Card>
                        ))}
                    </div>
                )}
            </div>
        </>
    )
}
