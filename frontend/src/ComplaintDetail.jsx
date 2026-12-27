// Not shown, because the API cannot do these yet: live agent steps, rating, reopening and
// undoing a wrong duplicate match.

import { useEffect, useState } from 'react'
import { getComplaint } from './api.js'
import { LEVEL, RESOLUTION, STAGE, STATUS, formatPlace, formatRange, formatTime } from './labels.js'

const BUTTON = 'rounded-md border border-slate-400 px-3 py-2 text-sm font-medium hover:bg-slate-100'

/** One line of the page. A field without a value is left out. */
function Row({ label, children }) {
  return children ? (
    <div className="py-3 sm:grid sm:grid-cols-3 sm:gap-4">
      <dt className="text-sm font-medium text-slate-600">{label}</dt>
      <dd className="break-words whitespace-pre-line sm:col-span-2">{children}</dd>
    </div>
  ) : null
}

/** The original may belong to another student. Then its number is shown, but there is nothing to open. */
function DuplicateOf({ original }) {
  const [mine, setMine] = useState(false)
  useEffect(() => {
    let active = true
    getComplaint(original.complaint_id).then(() => active && setMine(true)).catch(() => {})
    return () => { active = false }
  }, [original.complaint_id])

  const id = original.complaint_id
  return (
    <p className="mt-6 rounded-md border border-sky-300 bg-sky-50 px-3 py-2">
      This problem was already reported as{' '}
      {mine ? <a href={`#/complaints/${id}`} className="font-medium underline">{id}</a> : <strong>{id}</strong>}
      {' '}({STATUS[original.status]}). Both are handled together.
    </p>
  )
}

export default function ComplaintDetail({ id }) {
  const [complaint, setComplaint] = useState(null)
  const [failure, setFailure] = useState(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setComplaint(null)
    setFailure(null)
    getComplaint(id)
      .then((answer) => active && setComplaint(answer))
      .catch((error) => active && setFailure(error))
    return () => { active = false }
  }, [id, attempt])

  const back = <a href="#/complaints" className="text-sm underline">My complaints</a>
  const reload = () => setAttempt(attempt + 1)

  if (failure?.code === 'not_found') {
    return (
      <section>
        {back}
        <h1 className="mt-2 text-3xl font-bold">Complaint not found</h1>
        <p className="mt-4">{id} does not exist, or it belongs to someone else.</p>
      </section>
    )
  }
  if (failure) {
    return (
      <section>
        {back}
        <div role="alert" className="mt-6">
          <p className="text-red-700">{failure.message}</p>
          <button type="button" onClick={reload} className={`mt-3 ${BUTTON}`}>Try again</button>
        </div>
      </section>
    )
  }
  if (!complaint) return <section>{back}<p role="status" className="mt-6 text-slate-600">Loading {id}…</p></section>

  const { appointment, photos, status, workflow_stage: stage } = complaint
  return (
    <section>
      {back}
      <h1 className="mt-2 text-3xl font-bold break-words">{complaint.summary ?? 'New complaint'}</h1>
      <p className="mt-2 text-slate-600">{complaint.complaint_id} · {formatPlace(complaint)}</p>
      {complaint.is_emergency && <p className="mt-2 font-medium text-red-700">Marked as an emergency</p>}
      {complaint.duplicate_of && <DuplicateOf original={complaint.duplicate_of} />}

      <dl className="mt-6 divide-y divide-slate-200 border-y border-slate-200">
        <Row label="Status">{STATUS[status]}</Row>
        <Row label="Progress">{status !== 'resolved' && STAGE[stage]}</Row>
        <Row label="Result">{RESOLUTION[complaint.resolution]}</Row>
        <Row label="Note">{complaint.resolution_note}</Row>
        <Row label="Resolved">{complaint.resolved_at && formatTime(complaint.resolved_at)}</Row>
        <Row label="What you wrote">{complaint.description}</Row>
        <Row label="Reported">{formatTime(complaint.created_at)}</Row>
        <Row label="You are free">{complaint.student_window && formatRange(complaint.student_window)}</Row>
        <Row label="Appointment">
          {appointment
            ? `${formatRange(appointment)} with ${appointment.technician_name}`
            : status === 'registered' && !complaint.duplicate_of && 'Shown here after an admin approves it'}
        </Row>
        <Row label="Category">{complaint.category}</Row>
        <Row label="Department">{complaint.department?.name}</Row>
        <Row label="Priority">{LEVEL[complaint.priority]}</Row>
        <Row label="Planned to finish by">
          {status !== 'resolved' && complaint.due_at && formatTime(complaint.due_at)}
        </Row>
      </dl>

      {photos.length > 0 && (
        <>
          <h2 className="mt-6 text-xl font-semibold">Photos</h2>
          <ul className="mt-3 flex flex-wrap gap-3">
            {photos.map((photo) => (
              <li key={photo.photo_id}>
                <img src={photo.url} alt={photo.kind === 'after' ? 'After the repair' : 'The problem'}
                  className="h-48 rounded-md border border-slate-300 object-contain" />
                <p className="mt-1 text-sm text-slate-600">{photo.kind === 'after' ? 'After the repair' : 'Before'}</p>
              </li>
            ))}
          </ul>
        </>
      )}
      <button type="button" onClick={reload} className={`mt-6 ${BUTTON}`}>Refresh</button>
    </section>
  )
}
