import { useState } from "react"
import { CircleAlert, CircleCheck, Save } from "lucide-react"
import PageHeader from "@/components/layout/PageHeader"
import ErrorState from "@/components/shared/ErrorState"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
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
            setDraft(null)
            refetch()
        } catch (raised) {
            setSaveError(raised.message)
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

            {message ? (
                <Alert className="mb-4">
                    <CircleCheck />
                    <AlertDescription>{message}</AlertDescription>
                </Alert>
            ) : null}
            {saveError ? (
                <Alert variant="destructive" className="mb-4">
                    <CircleAlert />
                    <AlertDescription>{saveError}</AlertDescription>
                </Alert>
            ) : null}

            {isLoading ? (
                <p className="text-sm text-muted-foreground">Loading menu...</p>
            ) : (
                <div className="space-y-4">
                    {items.map((item, index) => (
                        <Card key={item.key} className="p-4">
                            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                                <div>
                                    <p className="text-sm font-semibold">{item.title || item.key}</p>
                                    <p className="text-xs text-muted-foreground">{item.key}</p>
                                </div>
                                <label className="flex items-center gap-2 text-xs">
                                    <input
                                        type="checkbox"
                                        checked={item.enabled}
                                        onChange={(event) =>
                                            updateItem(index, "enabled", event.target.checked)
                                        }
                                    />
                                    Enabled
                                </label>
                            </div>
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
                                        value={item.sort_order}
                                        onChange={(event) =>
                                            updateItem(index, "sort_order", event.target.value)
                                        }
                                    />
                                </div>
                            </div>
                            <div className="mt-3 space-y-2">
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
                        </Card>
                    ))}
                </div>
            )}
        </>
    )
}
