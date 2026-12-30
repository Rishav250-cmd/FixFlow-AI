import { useEffect, useState } from 'react'
import { getComplaints } from './api.js'
import { LIST_TITLE, STATUS, formatDate, formatPlace, progress } from './labels.js'
import { BUTTON, Failure, QUIET_BUTTON } from './ui.jsx'

const PAGE_SIZE = 10

/** The page number lives in App, so it is still the same after opening a complaint and going back. */
export default function ComplaintList({ role, page, onPage }) {
  const [result, setResult] = useState(null)
  const [failure, setFailure] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setResult(null)
    setFailure('')
    getComplaints({ page, page_size: PAGE_SIZE })
      .then((answer) => active && setResult(answer))
      .catch((error) => active && setFailure(error.message))
    return () => { active = false }
  }, [page, attempt])

  const pages = result ? Math.max(1, Math.ceil(result.total / PAGE_SIZE)) : 1

  return (
    <section>
      <a href="#/" className="text-sm underline">Home</a>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">{LIST_TITLE[role]}</h1>
        {role === 'student' && <a href="#/report" className={BUTTON}>Report a problem</a>}
      </div>

      {failure && (
        <div className="mt-6"><Failure message={failure} onRetry={() => setAttempt(attempt + 1)} /></div>
      )}
      {!result && !failure && <p role="status" className="mt-6 text-slate-600">Loading complaints…</p>}
      {result?.total === 0 && (
        <p className="mt-6 text-slate-600">
          {role === 'student' ? 'You have no complaints yet. When you report a problem, it appears here.'
            : 'There is nothing here yet.'}
        </p>
      )}

      {result?.items.length > 0 && (
        <ul className="mt-6 space-y-3">
          {result.items.map((item) => (
            <li key={item.complaint_id}>
              <a href={`#/complaints/${item.complaint_id}`}
                className="block rounded-lg border border-slate-200 p-4 hover:border-slate-500">
                <p className="line-clamp-2 font-medium break-words">{item.summary ?? item.description}</p>
                <p className="mt-1 text-sm text-slate-600">
                  {item.complaint_id} · {formatPlace(item)} · {formatDate(item.created_at)}
                </p>
                <p className="mt-2 text-sm">
                  <span className="rounded-full bg-slate-100 px-2 py-1 font-medium">{STATUS[item.status]}</span>
                  {progress(item) && <span className="ml-2 text-slate-600">{progress(item)}</span>}
                </p>
              </a>
            </li>
          ))}
        </ul>
      )}

      {(pages > 1 || page > 1) && (
        <nav aria-label="Pages" className="mt-6 flex items-center gap-4">
          <button type="button" className={QUIET_BUTTON} disabled={page <= 1} onClick={() => onPage(page - 1)}>Newer</button>
          <span className="text-sm">Page {page}{result && ` of ${pages}`}</span>
          <button type="button" className={QUIET_BUTTON} disabled={!result || page >= pages}
            onClick={() => onPage(page + 1)}>
            Older
          </button>
        </nav>
      )}
    </section>
  )
}
