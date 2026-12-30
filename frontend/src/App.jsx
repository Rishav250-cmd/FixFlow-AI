import { useCallback, useEffect, useState } from 'react'
import ApprovalQueue from './ApprovalQueue.jsx'
import ComplaintDetail from './ComplaintDetail.jsx'
import ComplaintForm from './ComplaintForm.jsx'
import ComplaintList from './ComplaintList.jsx'
import Login from './Login.jsx'
import TechnicianJobs from './TechnicianJobs.jsx'
import { getMe, isLoggedIn, isMock, logOut, watchOtherTabs, whenLoggedOut } from './api.js'
import { LIST_TITLE } from './labels.js'
import { BUTTON, Failure, QUIET_BUTTON } from './ui.jsx'

const PURPOSE = {
  student: 'Report a problem and track its progress.',
  technician: 'See your jobs, start them and mark them as done.',
  admin: 'Approve the proposed repairs and see every complaint.',
}

function Home({ role }) {
  return (
    <>
      <h1 className="text-4xl font-bold">FixFlow</h1>
      <p className="mt-2 text-lg text-slate-600">From complaint to fix, without the follow-ups.</p>
      <p className="mt-8">{PURPOSE[role]}</p>
      <div className="mt-4 flex flex-wrap items-center gap-4">
        {role === 'student' && <a href="#/report" className={BUTTON}>Report a problem</a>}
        {role === 'admin' && <a href="#/approvals" className={BUTTON}>Approvals</a>}
        <a href="#/complaints" className="font-medium underline">{LIST_TITLE[role]}</a>
      </div>
    </>
  )
}

/** For a page of another role. The API refuses these requests too. */
function NotForYou({ title, children }) {
  return (
    <section>
      <a href="#/" className="text-sm underline">Home</a>
      <h1 className="mt-2 text-3xl font-bold">{title}</h1>
      <p className="mt-4">{children}</p>
    </section>
  )
}

/** The part of the address after #, so the browser's back button and refresh work. */
function useAddress() {
  const [address, setAddress] = useState(window.location.hash)
  useEffect(() => {
    const update = () => {
      setAddress(window.location.hash)
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  return address
}

/** Who is logged in. With a token but without a user, the account is still loading or that failed. */
function useLogin() {
  const [login, setLogin] = useState({ hasToken: isLoggedIn(), user: null, failure: '' })

  const check = useCallback(() => {
    const hasToken = isLoggedIn()
    setLogin({ hasToken, user: null, failure: '' })
    if (!hasToken) return
    getMe()
      .then((user) => setLogin({ hasToken, user, failure: '' }))
      // An expired token was already removed by api.js, which called check again.
      .catch((error) => isLoggedIn() && setLogin({ hasToken, user: null, failure: error.message }))
  }, [])

  useEffect(() => {
    whenLoggedOut(check)
    check()
    return watchOtherTabs(check)
  }, [check])

  return { ...login, check, enter: (user) => setLogin({ hasToken: true, user, failure: '' }) }
}

/** Everything after the login. It starts again for each user, so nothing of the last one is left. */
function Pages({ user }) {
  const address = useAddress()
  const [page, setPage] = useState(1)
  const id = address.match(/^#\/complaints\/([\w-]+)$/)?.[1]

  // The keys start each page and each complaint empty, so old data never shows under a new title.
  if (address === '#/report') {
    return user.role === 'student' ? <ComplaintForm user={user} /> : (
      <NotForYou title="Only students can report a problem">Log in with a student account to send a complaint.</NotForYou>
    )
  }
  if (address === '#/approvals') {
    return user.role === 'admin' ? <ApprovalQueue /> : (
      <NotForYou title="Only admins can approve repairs">Log in with an admin account to see what is waiting.</NotForYou>
    )
  }
  if (address === '#/complaints' && user.role === 'technician') return <TechnicianJobs />
  if (address === '#/complaints') return <ComplaintList key={page} role={user.role} page={page} onPage={setPage} />
  if (id) return <ComplaintDetail key={id} id={id} role={user.role} />
  return <Home role={user.role} />
}

export default function App() {
  const { hasToken, user, failure, check, enter } = useLogin()

  const leave = () => {
    window.location.hash = '#/' // the next person should not land on this person's page
    logOut()
  }

  let screen = <p role="status" className="text-slate-600">Loading…</p>
  if (user) screen = <Pages key={user.user_id} user={user} />
  else if (!hasToken) screen = <Login onLogin={enter} />
  else if (failure) screen = <Failure message={failure} onRetry={check} />

  return (
    <main className="mx-auto min-h-screen max-w-3xl px-6 py-10 text-slate-900">
      {isMock && (
        <p className="mb-6 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Demo mode: the API is not connected, so you see made-up complaints and nothing is sent or saved.
        </p>
      )}
      {!isMock && (user || failure) && (
        <header className="mb-8 flex flex-wrap items-center justify-end gap-3 text-sm">
          {user && <span>{user.name} ({user.role})</span>}
          <button type="button" onClick={leave} className={QUIET_BUTTON}>Log out</button>
        </header>
      )}
      {screen}
    </main>
  )
}
