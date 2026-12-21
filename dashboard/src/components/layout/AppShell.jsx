import { useEffect, useState } from "react"
import { NavLink, useNavigate } from "react-router-dom"
import {
    BookOpenText,
    Building2,
    Flag,
    GraduationCap,
    Headphones,
    LayoutDashboard,
    List,
    LogOut,
    Menu,
    Moon,
    Phone,
    Sun,
    UsersRound,
    Wallet,
    X,
} from "lucide-react"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { useTheme } from "@/hooks/use-theme"
import { clearSession, getUser } from "@/lib/api"
import { cn } from "@/lib/utils"

const navigationGroups = [
    {
        label: "Overview",
        items: [
            { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
        ],
    },
    {
        label: "Workspace",
        items: [
            { to: "/knowledge-base", label: "Knowledge Base", icon: BookOpenText },
            { to: "/support", label: "Support Inbox", icon: Headphones },
            { to: "/flagged", label: "Flagged Conversations", icon: Flag },
        ],
    },
    {
        label: "Directory",
        items: [
            { to: "/students", label: "Student Lookup", icon: UsersRound },
            { to: "/registered-phones", label: "Registered Phones", icon: Phone },
            { to: "/menu", label: "Menu", icon: List },
            { to: "/faculty", label: "Faculty Directory", icon: Building2 },
            { to: "/finance", label: "Finance Import", icon: Wallet },
        ],
    },
]

function initialsFor(name) {
    return (
        name
            ?.trim()
            .split(/\s+/)
            .slice(0, 2)
            .map((part) => part[0])
            .join("")
            .toUpperCase() || "ST"
    )
}

export default function AppShell({ children }) {
    const [menuOpen, setMenuOpen] = useState(false)
    const navigate = useNavigate()
    const { theme, toggleTheme } = useTheme()
    const user = getUser()
    const displayName = user?.full_name || user?.email || "Staff member"
    const nextThemeLabel =
        theme === "dark" ? "Switch to light theme" : "Switch to dark theme"

    useEffect(() => {
        function onKeyDown(event) {
            if (event.key === "Escape") setMenuOpen(false)
        }
        window.addEventListener("keydown", onKeyDown)
        return () => window.removeEventListener("keydown", onKeyDown)
    }, [])

    useEffect(() => {
        if (!menuOpen) return undefined
        const previousOverflow = document.body.style.overflow
        document.body.style.overflow = "hidden"
        return () => {
            document.body.style.overflow = previousOverflow
        }
    }, [menuOpen])

    function logout() {
        clearSession()
        navigate("/login", { replace: true })
    }

    return (
        <div className="min-h-screen">
            {menuOpen && (
                <button
                    type="button"
                    aria-label="Close navigation"
                    onClick={() => setMenuOpen(false)}
                    className="fixed inset-0 z-30 bg-black/40 backdrop-blur-[2px] dark:bg-black/60 lg:hidden"
                />
            )}

            <aside
                id="app-sidebar"
                aria-label="Sidebar"
                className={cn(
                    "fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-sidebar-border bg-sidebar transition-transform duration-200 ease-out lg:translate-x-0",
                    menuOpen
                        ? "translate-x-0 shadow-2xl shadow-black/10"
                        : "-translate-x-full"
                )}
            >
                <div className="flex h-16 shrink-0 items-center gap-3 border-b border-sidebar-border px-4">
                    <span className="grid size-9 shrink-0 place-items-center rounded-nested bg-primary text-primary-foreground">
                        <GraduationCap className="size-[18px]" aria-hidden="true" />
                    </span>
                    <div className="min-w-0">
                        <p className="truncate text-sm font-semibold tracking-tight">
                            Limkobot
                        </p>
                        <p className="truncate text-xs text-muted-foreground">
                            Staff console
                        </p>
                    </div>
                    <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        className="ml-auto lg:hidden"
                        aria-label="Close navigation"
                        onClick={() => setMenuOpen(false)}
                    >
                        <X />
                    </Button>
                </div>

                <nav
                    aria-label="Main navigation"
                    className="flex-1 overflow-y-auto px-3 pb-3"
                >
                    {navigationGroups.map((group) => (
                        <div key={group.label} className="pt-4 first:pt-3">
                            <p className="px-3 pb-1.5 text-[0.6875rem] font-medium uppercase tracking-[0.12em] text-muted-foreground">
                                {group.label}
                            </p>
                            <div className="space-y-0.5">
                                {group.items.map(({ to, label, icon: Icon, end }) => (
                                    <NavLink
                                        key={to}
                                        to={to}
                                        end={end}
                                        onClick={() => setMenuOpen(false)}
                                        className={({ isActive }) =>
                                            cn(
                                                "relative flex items-center gap-2.5 rounded-nested px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring",
                                                isActive
                                                    ? "bg-sidebar-accent text-sidebar-accent-foreground"
                                                    : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
                                            )
                                        }
                                    >
                                        {({ isActive }) => (
                                            <>
                                                {isActive ? (
                                                    <span
                                                        aria-hidden="true"
                                                        className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-primary"
                                                    />
                                                ) : null}
                                                <Icon
                                                    className="size-[18px] shrink-0"
                                                    aria-hidden="true"
                                                />
                                                <span className="truncate">{label}</span>
                                            </>
                                        )}
                                    </NavLink>
                                ))}
                            </div>
                        </div>
                    ))}
                </nav>

                <div className="shrink-0 border-t border-sidebar-border p-3">
                    <div className="flex items-center gap-2.5 px-2 py-1.5">
                        <Avatar size="sm">
                            <AvatarFallback className="bg-sidebar-accent text-[0.6875rem] font-medium text-sidebar-accent-foreground">
                                {initialsFor(displayName)}
                            </AvatarFallback>
                        </Avatar>
                        <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium">{displayName}</p>
                            <p className="truncate text-[0.6875rem] text-muted-foreground">
                                {user?.email || "Signed in"}
                            </p>
                        </div>
                    </div>
                    <div className="mt-1.5 flex items-center gap-1">
                        <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            className="flex-1 justify-start text-muted-foreground hover:text-foreground"
                            onClick={toggleTheme}
                            aria-label={nextThemeLabel}
                            title={nextThemeLabel}
                        >
                            {theme === "dark" ? <Sun /> : <Moon />}
                            <span>{theme === "dark" ? "Light theme" : "Dark theme"}</span>
                        </Button>
                        <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            onClick={logout}
                            aria-label="Sign out"
                            title="Sign out"
                        >
                            <LogOut />
                        </Button>
                    </div>
                </div>
            </aside>

            <div className="lg:pl-64">
                <main className="mx-auto w-full max-w-7xl px-4 pt-6 pb-24 sm:px-6 sm:pt-8 lg:pt-10 lg:pb-12">
                    {children}
                </main>
            </div>

            <button
                type="button"
                aria-label="Open navigation"
                aria-expanded={menuOpen}
                aria-controls="app-sidebar"
                onClick={() => setMenuOpen(true)}
                className="fixed bottom-5 left-5 z-30 grid size-11 place-items-center rounded-full border border-border bg-background text-foreground shadow-lg shadow-black/5 transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background lg:hidden"
            >
                <Menu className="size-5" aria-hidden="true" />
            </button>
        </div>
    )
}
