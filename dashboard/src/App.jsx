import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom"
import AppShell from "@/components/layout/AppShell"
import AddKnowledge from "@/pages/AddKnowledge"
import FacultyDirectory from "@/pages/FacultyDirectory"
import FinanceImport from "@/pages/FinanceImport"
import FlaggedConversations from "@/pages/FlaggedConversations"
import KnowledgeBase from "@/pages/KnowledgeBase"
import MenuSettings from "@/pages/MenuSettings"
import KnowledgeDocument from "@/pages/KnowledgeDocument"
import Login from "@/pages/Login"
import RegisteredPhoneImport from "@/pages/RegisteredPhoneImport"
import StudentLookup from "@/pages/StudentLookup"
import SupportInbox from "@/pages/SupportInbox"
import Dashboard from "@/pages/Dashboard"
import { getToken } from "@/lib/api"

function Protected({ children }) {
    if (!getToken()) return <Navigate to="/login" replace />
    return <AppShell>{children}</AppShell>
}

export default function App() {
    return (
        <BrowserRouter>
            <Routes>
                <Route path="/login" element={<Login />} />
                <Route
                    path="/"
                    element={
                        <Protected>
                            <Dashboard />
                        </Protected>
                    }
                />
                <Route
                    path="/knowledge-base"
                    element={
                        <Protected>
                            <KnowledgeBase />
                        </Protected>
                    }
                />
                <Route
                    path="/knowledge-base/upload"
                    element={
                        <Protected>
                            <AddKnowledge />
                        </Protected>
                    }
                />
                <Route
                    path="/knowledge-base/:documentId"
                    element={
                        <Protected>
                            <KnowledgeDocument />
                        </Protected>
                    }
                />
                <Route
                    path="/flagged"
                    element={
                        <Protected>
                            <FlaggedConversations />
                        </Protected>
                    }
                />
                <Route
                    path="/students"
                    element={
                        <Protected>
                            <StudentLookup />
                        </Protected>
                    }
                />
                <Route
                    path="/registered-phones"
                    element={
                        <Protected>
                            <RegisteredPhoneImport />
                        </Protected>
                    }
                />
                <Route
                    path="/menu"
                    element={
                        <Protected>
                            <MenuSettings />
                        </Protected>
                    }
                />
                <Route
                    path="/faculty"
                    element={
                        <Protected>
                            <FacultyDirectory />
                        </Protected>
                    }
                />
                <Route
                    path="/finance"
                    element={
                        <Protected>
                            <FinanceImport />
                        </Protected>
                    }
                />
                <Route
                    path="/support"
                    element={
                        <Protected>
                            <SupportInbox />
                        </Protected>
                    }
                />
                <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
        </BrowserRouter>
    )
}
