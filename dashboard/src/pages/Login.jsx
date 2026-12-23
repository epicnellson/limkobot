import { useState } from "react"
import { Navigate, useNavigate } from "react-router-dom"
import { CircleAlert } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Spinner } from "@/components/ui/spinner"
import { api, getToken, setSession } from "@/lib/api"

export default function Login() {
    const navigate = useNavigate()
    const [email, setEmail] = useState("")
    const [password, setPassword] = useState("")
    const [showPassword, setShowPassword] = useState(false)
    const [loading, setLoading] = useState(false)
    const [error, setError] = useState("")

    if (getToken()) return <Navigate to="/" replace />

    async function handleSubmit(event) {
        event.preventDefault()
        setError("")
        setLoading(true)

        try {
            const data = await api("/auth/staff/login", {
                method: "POST",
                body: { email, password },
                auth: false,
            })
            setSession(data.token, data.user)
            navigate("/", { replace: true })
        } catch (err) {
            setError(err.message)
        } finally {
            setLoading(false)
        }
    }

    return (
        <main className="flex min-h-screen items-center justify-center px-4 py-10 sm:px-6">
            <div className="w-full max-w-md animate-in fade-in-0 duration-500 motion-reduce:animate-none">
                <form
                    onSubmit={handleSubmit}
                    aria-busy={loading}
                    className="overflow-hidden rounded-surface bg-card ring-1 ring-foreground/10"
                >
                    <div aria-hidden="true" className="h-1 w-full bg-foreground" />

                    <div className="p-(--surface-padding)">
                        <div className="flex items-baseline justify-between gap-4 border-b border-foreground/15 pb-4">
                            <p className="font-heading text-lg font-semibold tracking-tight">
                                Limkobot
                            </p>
                            <p className="text-xs text-muted-foreground">Staff console</p>
                        </div>

                        <div className="mt-7 mb-7">
                            <h1 className="font-heading text-[2rem] leading-[1.1] font-semibold tracking-tight text-balance sm:text-4xl">
                                Sign in to your workspace.
                            </h1>
                            <p className="mt-3 text-sm leading-relaxed text-pretty text-muted-foreground">
                                Use your staff credentials to continue.
                            </p>
                        </div>

                        <div className="space-y-5">
                            {error ? (
                                <Alert
                                    role="alert"
                                    className="animate-in fade-in-0 duration-200 border-foreground/30 bg-transparent"
                                >
                                    <CircleAlert aria-hidden="true" />
                                    <AlertDescription>
                                        <span className="font-medium text-foreground">
                                            Unable to sign in.{" "}
                                        </span>
                                        {error}
                                    </AlertDescription>
                                </Alert>
                            ) : null}

                            <div className="space-y-2">
                                <Label htmlFor="email">Email address</Label>
                                <Input
                                    id="email"
                                    type="email"
                                    autoComplete="email"
                                    placeholder="you@university.edu"
                                    value={email}
                                    onChange={(event) => setEmail(event.target.value)}
                                    disabled={loading}
                                    className="h-11 border-foreground/25 bg-transparent focus-visible:border-foreground focus-visible:ring-1 focus-visible:ring-foreground/30"
                                    required
                                />
                            </div>

                            <div className="space-y-2">
                                <div className="flex items-center justify-between gap-4">
                                    <Label htmlFor="password">Password</Label>
                                    <button
                                        type="button"
                                        onClick={() => setShowPassword((shown) => !shown)}
                                        aria-label={showPassword ? "Hide password" : "Show password"}
                                        aria-pressed={showPassword}
                                        className="rounded-nested text-xs font-medium text-muted-foreground underline-offset-4 transition-colors hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"
                                    >
                                        {showPassword ? "Hide" : "Show"}
                                    </button>
                                </div>
                                <Input
                                    id="password"
                                    type={showPassword ? "text" : "password"}
                                    autoComplete="current-password"
                                    value={password}
                                    onChange={(event) => setPassword(event.target.value)}
                                    disabled={loading}
                                    className="h-11 border-foreground/25 bg-transparent focus-visible:border-foreground focus-visible:ring-1 focus-visible:ring-foreground/30"
                                    required
                                />
                            </div>

                            <Button
                                type="submit"
                                disabled={loading}
                                className="h-11 w-full bg-foreground font-medium text-background hover:bg-foreground/90 focus-visible:ring-foreground/40"
                            >
                                {loading ? (
                                    <>
                                        <Spinner />
                                        Signing in…
                                    </>
                                ) : (
                                    "Sign in"
                                )}
                            </Button>
                        </div>

                        <div className="mt-6 border-t border-foreground/15 pt-4 text-xs text-muted-foreground">
                            <p>Authorized staff only.</p>
                            <nav aria-label="Legal" className="mt-2 flex items-center gap-4">
                                <a
                                    href="/privacy.html"
                                    className="underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"
                                >
                                    Privacy
                                </a>
                                <a
                                    href="/data-deletion.html"
                                    className="underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-2"
                                >
                                    Data deletion
                                </a>
                            </nav>
                        </div>
                    </div>
                </form>
            </div>
        </main>
    )
}
