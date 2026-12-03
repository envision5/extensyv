import { Navigate, Route, Routes } from 'react-router-dom'
import { isGuestRole, useMe } from './api/client'
import AppShell from './components/shell/AppShell'
import Home from './pages/Home'
import Extensyvs from './pages/Extensyvs'
import Setup from './pages/Setup'
import ExtensyvLayout, { ExtensyvOverview } from './pages/ExtensyvPage'
import Mandate from './pages/Mandate'
import Room from './pages/Room'
import Inbox from './pages/Inbox'
import Ledger from './pages/Ledger'
import Login from './pages/Login'
import Account from './pages/Account'
import Admin from './pages/Admin'
import ActionItems from './pages/ActionItems'
import People from './pages/People'
import Documents from './pages/Documents'
import Insights from './pages/Insights'
import ExtensyvOutcome from './pages/ExtensyvOutcome'
import NotFound from './pages/NotFound'
import { ExtensyvActions, ExtensyvDocuments, ExtensyvFlow, ExtensyvFollowUpsTab } from './pages/ExtensyvTabs'

/** Guests only see the Extensyvs they were invited to and their Inbox. */
function HomeOrGuest() {
  const role = useMe().data?.membership.role
  return isGuestRole(role) ? <Navigate to="/extensyvs" replace /> : <Home />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<AppShell />}>
        <Route path="/" element={<HomeOrGuest />} />
        <Route path="/extensyvs" element={<Extensyvs />} />
        <Route path="/extensyvs/new" element={<Setup />} />
        <Route path="/extensyvs/:id/mandate" element={<Mandate />} />
        <Route path="/extensyvs/:id" element={<ExtensyvLayout />}>
          <Route index element={<ExtensyvOverview />} />
          <Route path="outcome" element={<ExtensyvOutcome />} />
          <Route path="room" element={<Room />} />
          <Route path="actions" element={<ExtensyvActions />} />
          <Route path="flow" element={<ExtensyvFlow />} />
          <Route path="followups" element={<ExtensyvFollowUpsTab />} />
          <Route path="documents" element={<ExtensyvDocuments />} />
          <Route path="ledger" element={<Ledger />} />
        </Route>
        <Route path="/inbox" element={<Inbox />} />
        <Route path="/action-items" element={<ActionItems />} />
        <Route path="/ledger" element={<Ledger />} />
        <Route path="/people" element={<People />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/insights" element={<Insights />} />
        <Route path="/account" element={<Account />} />
        <Route path="/admin/*" element={<Admin />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
