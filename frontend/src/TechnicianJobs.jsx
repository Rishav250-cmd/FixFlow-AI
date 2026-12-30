import { useEffect, useState } from 'react'
import { addAfterPhoto, getComplaints, updateStatus } from './api.js'
import { PHOTO_TYPES, photoProblem } from './complaint.js'
import { LEVEL, LIST_TITLE, RESOLUTION, formatPlace, formatRange } from './labels.js'
import { BUTTON, Failure, INPUT, QUIET_BUTTON } from './ui.jsx'

const SECTIONS = [
  { status: 'in_progress', title: 'In progress', limit: 100 },
  { status: 'assigned', title: 'To do', limit: 100 },
  { status: 'resolved', title: 'Done', limit: 10 },
]

// The earliest appointment first. Old jobs without an appointment come last.
const byTime = (a, b) => new Date(a.appointment?.start ?? '9999-12-31') - new Date(b.appointment?.start ?? '9999-12-31')

/** The photo is sent first. If the second step then fails, the photo is not sent again. */
function FinishForm({ job, onDone }) {
  const [photo, setPhoto] = useState(null)
  const [photoSaved, setPhotoSaved] = useState(false)
  const [sending, setSending] = useState(false)
  const [failure, setFailure] = useState('')

  const choose = (event) => {
    const file = event.target.files[0] ?? null
    const problem = file && photoProblem(file, 0)
    if (problem) event.target.value = ''
    setFailure(problem ?? '')
    setPhoto(problem ? null : file)
  }

  const finish = async (event) => {
    event.preventDefault()
    const note = new FormData(event.target).get('note').trim()
    setSending(true)
    setFailure('')
    try {
      if (photo && !photoSaved) {
        await addAfterPhoto(job.complaint_id, photo)
        setPhotoSaved(true)
      }
      await updateStatus(job.complaint_id, 'resolved', note)
      onDone(`${job.complaint_id} is done. The student is told.`)
    } catch (error) {
      setFailure(error.message)
      setSending(false)
    }
  }

  return (
    <form onSubmit={finish} aria-label={`Finish ${job.complaint_id}`} className="mt-4 space-y-4">
      {photoSaved ? <p>The photo is saved.</p> : (
        <label className="block font-medium">
          After photo (optional, 5 MB)
          <input type="file" accept={PHOTO_TYPES.join(',')} disabled={sending} onChange={choose} className={`font-normal ${INPUT}`} />
        </label>
      )}
      <label className="block font-medium">
        What did you do? (optional)
        <textarea name="note" rows={2} maxLength={500} disabled={sending} className={`font-normal ${INPUT}`} />
      </label>
      {failure && <Failure message={failure} />}
      <button type="submit" disabled={sending} className={BUTTON}>{sending ? 'Sending…' : 'Mark as done'}</button>
    </form>
  )
}

function Job({ job, onDone }) {
  const [sending, setSending] = useState(false)
  const [failure, setFailure] = useState('')

  const start = async () => {
    setSending(true)
    setFailure('')
    try {
      await updateStatus(job.complaint_id, 'in_progress')
      onDone(`${job.complaint_id} is in progress. The student can see this.`)
    } catch (error) {
      setFailure(error.message)
      setSending(false)
    }
  }

  return (
    <li aria-label={job.complaint_id} className="rounded-lg border border-slate-300 p-4">
      <h3 className="font-medium break-words">{job.summary ?? job.description}</h3>
      <p className="mt-1 text-sm text-slate-600">
        <a href={`#/complaints/${job.complaint_id}`} className="underline">{job.complaint_id}</a> · {formatPlace(job)}
      </p>
      <p className="mt-1 text-sm">
        {job.status === 'resolved' ? RESOLUTION[job.resolution]
          : job.appointment ? formatRange(job.appointment) : 'No appointment'}
        {job.status !== 'resolved' && job.priority && ` · ${LEVEL[job.priority]} priority`}
      </p>
      {job.is_emergency && job.status !== 'resolved' && <p className="mt-1 font-medium text-red-700">Marked as an emergency</p>}
      {failure && <div className="mt-3"><Failure message={failure} /></div>}
      {job.status === 'assigned' && (
        <button type="button" onClick={start} disabled={sending} className={`mt-4 ${BUTTON}`}>Start job</button>
      )}
      {job.status === 'in_progress' && <FinishForm job={job} onDone={onDone} />}
    </li>
  )
}

export default function TechnicianJobs() {
  const [lists, setLists] = useState(null)
  const [failure, setFailure] = useState('')
  const [message, setMessage] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setFailure('')
    Promise.all(SECTIONS.map(({ status, limit }) => getComplaints({ status, page_size: limit })))
      .then((answers) => active && setLists(answers))
      .catch((error) => active && setFailure(error.message))
    return () => { active = false }
  }, [attempt])

  // The old lists stay until the new ones are there, so a note for another job is kept.
  const reload = (text = '') => {
    setMessage(text)
    setAttempt((old) => old + 1)
  }

  return (
    <section>
      <a href="#/" className="text-sm underline">Home</a>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">{LIST_TITLE.technician}</h1>
        <button type="button" onClick={() => reload()} className={QUIET_BUTTON}>Refresh</button>
      </div>
      <p role="status" className="mt-4">{message || (!lists && !failure && 'Loading your jobs…')}</p>
      {failure && <div className="mt-4"><Failure message={failure} onRetry={() => reload(message)} /></div>}
      {lists && SECTIONS.map(({ status, title }, index) => {
        const { items, total } = lists[index]
        return (
          <section key={status} aria-label={title} className="mt-8">
            <h2 className="text-xl font-semibold">{title} ({total})</h2>
            {total === 0 && <p className="mt-2 text-slate-600">No jobs.</p>}
            <ul className="mt-3 space-y-3">
              {(status === 'resolved' ? items : [...items].sort(byTime)).map((job) => (
                <Job key={job.complaint_id} job={job} onDone={reload} />
              ))}
            </ul>
            {total > items.length && <p className="mt-2 text-sm text-slate-600">Only the newest {items.length} are shown.</p>}
          </section>
        )
      })}
    </section>
  )
}
