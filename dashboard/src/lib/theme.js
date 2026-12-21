export const THEME_STORAGE_KEY = "limkobot_theme"
export const THEME_PREFERENCES = ["system", "light", "dark"]

export function getStoredPreference() {
    try {
        const value = localStorage.getItem(THEME_STORAGE_KEY)
        return THEME_PREFERENCES.includes(value) ? value : "system"
    } catch {
        return "system"
    }
}

export function resolveTheme(preference) {
    if (preference === "light" || preference === "dark") return preference
    if (typeof window === "undefined" || !window.matchMedia) return "light"
    return window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light"
}

export function applyTheme(theme) {
    const root = document.documentElement
    root.classList.toggle("dark", theme === "dark")
    root.style.colorScheme = theme
}
