const screens = [
  { name: 'Student', purpose: 'Report a problem and track its progress' },
  { name: 'Technician', purpose: 'See assigned jobs and mark them done' },
  { name: 'Admin', purpose: 'Approve assignments and monitor complaints' },
]

export default function App() {
  return (
    <main className="mx-auto min-h-screen max-w-4xl px-6 py-16 text-slate-900">
      <h1 className="text-4xl font-bold">FixFlow</h1>
      <p className="mt-2 text-lg text-slate-600">From complaint to fix, without the follow-ups.</p>

      <ul className="mt-10 grid gap-4 sm:grid-cols-3">
        {screens.map((screen) => (
          <li key={screen.name} className="rounded-lg border border-slate-200 p-5">
            <h2 className="font-semibold">{screen.name}</h2>
            <p className="mt-1 text-sm text-slate-600">{screen.purpose}</p>
            <p className="mt-4 text-sm text-slate-500">Not built yet</p>
          </li>
        ))}
      </ul>
    </main>
  )
}
