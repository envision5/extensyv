import { Navigate, Route, Routes } from 'react-router-dom'
import { isGuestRole, useMe } from './api/client'
import AppShell from './components/shell/AppShell'
import Home from './pages/Home'
import Meenoes from './pages/Meenoes'
import Setup from './pages/Setup'
import MeenoeLayout, { MeenoeOverview } from './pages/MeenoePage'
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
import MeenoeOutcome from './pages/MeenoeOutcome'
import NotFound from './pages/NotFound'
import { MeenoeActions, MeenoeDocuments, MeenoeFlow, MeenoeFollowUpsTab } from './pages/MeenoeTabs'

/** Guests only see the Meenoes they were invited to and their Inbox. */
function HomeOrGuest() {
  const role = useMe().data?.membership.role
  return isGuestRole(role) ? <Navigate to="/meenoes" replace /> : <Home />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<AppShell />}>
        <Route path="/" element={<HomeOrGuest />} />
        <Route path="/meenoes" element={<Meenoes />} />
        <Route path="/meenoes/new" element={<Setup />} />
        <Route path="/meenoes/:id/mandate" element={<Mandate />} />
        <Route path="/meenoes/:id" element={<MeenoeLayout />}>
          <Route index element={<MeenoeOverview />} />
          <Route path="outcome" element={<MeenoeOutcome />} />
          <Route path="room" element={<Room />} />
          <Route path="actions" element={<MeenoeActions />} />
          <Route path="flow" element={<MeenoeFlow />} />
          <Route path="followups" element={<MeenoeFollowUpsTab />} />
          <Route path="documents" element={<MeenoeDocuments />} />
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
