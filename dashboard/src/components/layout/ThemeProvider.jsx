import { useCallback, useEffect, useMemo, useState } from "react"
import {
    applyTheme,
    getStoredPreference,
    resolveTheme,
    THEME_STORAGE_KEY,
} from "@/lib/theme"
import { ThemeContext } from "@/lib/theme-context"

export default function ThemeProvider({ children }) {
    const [preference, setPreferenceState] = useState(getStoredPreference)
    const [systemTheme, setSystemTheme] = useState(() => resolveTheme("system"))

    useEffect(() => {
        const query = window.matchMedia("(prefers-color-scheme: dark)")
        function onChange(event) {
            setSystemTheme(event.matches ? "dark" : "light")
        }
        query.addEventListener("change", onChange)
        return () => query.removeEventListener("change", onChange)
    }, [])

    const theme = preference === "system" ? systemTheme : preference

    useEffect(() => {
        applyTheme(theme)
    }, [theme])

    const setPreference = useCallback((next) => {
        setPreferenceState(next)
        try {
            if (next === "system") {
                localStorage.removeItem(THEME_STORAGE_KEY)
            } else {
                localStorage.setItem(THEME_STORAGE_KEY, next)
            }
        } catch {
            // Storage unavailable: keep the in-memory preference.
        }
    }, [])

    const toggleTheme = useCallback(() => {
        setPreference(theme === "dark" ? "light" : "dark")
    }, [setPreference, theme])

    const value = useMemo(
        () => ({ preference, theme, setPreference, toggleTheme }),
        [preference, theme, setPreference, toggleTheme]
    )

    return (
        <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
    )
}
