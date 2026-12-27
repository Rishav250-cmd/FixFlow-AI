import { useEffect, useState } from 'react'
import ComplaintDetail from './ComplaintDetail.jsx'
import ComplaintForm from './ComplaintForm.jsx'
import ComplaintList from './ComplaintList.jsx'
import { isMock } from './api.js'

const screens = [
  { name: 'Student', purpose: 'Report a problem and track its progress', ready: true },
  { name: 'Technician', purpose: 'See assigned jobs and mark them done' },
  { name: 'Admin', purpose: 'Approve assignments and monitor complaints' },
]

function Home() {
  return (
    <>
      <h1 className="text-4xl font-bold">FixFlow</h1>
      <p className="mt-2 text-lg text-slate-600">From complaint to fix, without the follow-ups.</p>

      <ul className="mt-10 grid gap-4 sm:grid-cols-3">
        {screens.map((screen) => (
          <li key={screen.name} className="rounded-lg border border-slate-200 p-5">
            <h2 className="font-semibold">{screen.name}</h2>
            <p className="mt-1 text-sm text-slate-600">{screen.purpose}</p>
            {screen.ready ? (
              <div className="mt-4 flex flex-col items-start gap-3 text-sm font-medium">
                <a href="#/report" className="rounded-md bg-slate-900 px-3 py-2 text-white hover:bg-slate-700">
                  Report a problem
                </a>
                <a href="#/complaints" className="underline">My complaints</a>
              </div>
            ) : (
              <p className="mt-4 text-sm text-slate-500">Not built yet</p>
            )}
          </li>
        ))}
      </ul>
    </>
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

export default function App() {
  const address = useAddress()
  const [page, setPage] = useState(1)
  const id = address.match(/^#\/complaints\/([\w-]+)$/)?.[1]

  // The keys start each page and each complaint empty, so old data never shows under a new title.
  let screen = <Home />
  if (address === '#/report') screen = <ComplaintForm />
  if (address === '#/complaints') screen = <ComplaintList key={page} page={page} onPage={setPage} />
  if (id) screen = <ComplaintDetail key={id} id={id} />

  return (
    <main className="mx-auto min-h-screen max-w-3xl px-6 py-10 text-slate-900">
      {isMock && (
        <p className="mb-6 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Demo mode: the API is not connected, so you see made-up complaints and nothing is sent or saved.
        </p>
      )}
      {screen}
    </main>
  )
}
