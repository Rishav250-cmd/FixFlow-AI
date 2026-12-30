import { useEffect, useState } from 'react'
import EditForm from './EditForm.jsx'
import ReviewForm from './ReviewForm.jsx'
import { decide, getApprovals } from './api.js'
import { LEVEL, STATUS, formatPlace, formatRange, formatTime } from './labels.js'
import { BUTTON, Failure, INPUT, QUIET_BUTTON, Row } from './ui.jsx'

const CHECK_AGAIN = 10_000 // milliseconds. New proposals appear without pressing Refresh.

// What the admin reads after each decision. The graph continues in the background.
const DONE = {
  approve: 'is approved. The booking is being confirmed. If the time was just taken, a new proposal appears here.',
  edit: 'is approved with your change. If the time was just taken, a new proposal appears here.',
  reject: 'is rejected. The student is told.',
  continue: 'continues with your answer. If the agents have a proposal, it appears here.',
  close: 'is closed. The student is told.',
}

/** Rejecting and closing need a reason, so the text opens first and a second button sends it. */
function WithReason({ label, disabled, onSend }) {
  const [open, setOpen] = useState(false)
  if (!open) return <button type="button" disabled={disabled} onClick={() => setOpen(true)} className={QUIET_BUTTON}>{label}</button>
  const send = (event) => {
    event.preventDefault()
    const reason = new FormData(event.target).get('reason').trim()
    if (reason) onSend(reason)
  }
  return (
    <form onSubmit={send} aria-label={label} className="w-full">
      <label className="font-medium">
        Reason, which the student can read
        <input name="reason" required maxLength={500} autoComplete="off" className={`font-normal ${INPUT}`} />
      </label>
      <div className="mt-2 flex gap-3">
        <button type="submit" disabled={disabled} className={BUTTON}>{label} this complaint</button>
        <button type="button" onClick={() => setOpen(false)} className={QUIET_BUTTON}>Cancel</button>
      </div>
    </form>
  )
}

function Item({ item, onDecided }) {
  const [sending, setSending] = useState(false)
  const [failure, setFailure] = useState('')
  const [editing, setEditing] = useState(false)
  const { proposal } = item
  const needsHelp = item.kind === 'admin_review'
  const title = proposal.summary ?? item.description

  const send = async (decision) => {
    setSending(true)
    setFailure('')
    try {
      await decide(item.approval_id, decision)
      onDecided(`${item.complaint_id} ${DONE[decision.action]}`)
    } catch (error) {
      if (error.code === 'already_decided') return onDecided(`${item.complaint_id}: ${error.message}`)
      setFailure([error.message, ...Object.values(error.fields ?? {})].join(' '))
      setSending(false)
    }
  }

  return (
    <li aria-label={item.complaint_id} className="rounded-lg border border-slate-300 p-4">
      <h2 className="text-xl font-semibold break-words">{title}</h2>
      <p className="mt-1 text-sm text-slate-600">
        <a href={`#/complaints/${item.complaint_id}`} className="underline">{item.complaint_id}</a>
        {' · '}{formatPlace(item)} · waiting since {formatTime(item.waiting_since)}
      </p>
      {item.is_emergency && <p className="mt-2 font-medium text-red-700">Marked as an emergency</p>}
      {proposal.notice && <p className="mt-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2">{proposal.notice}</p>}

      <dl className="mt-3 divide-y divide-slate-200 border-y border-slate-200">
        <Row label="Needs your help">{needsHelp && proposal.reason}</Row>
        <Row label="Student wrote">{title !== item.description && item.description}</Row>
        <Row label={needsHelp ? 'Old booking' : 'Proposed booking'}>
          {proposal.reservation && `${proposal.reservation.technician_id}, ${formatRange(proposal.reservation)}`}
        </Row>
        <Row label="Priority">{LEVEL[item.priority]}</Row>
        <Row label="Why this department">{proposal.routing_reason}</Row>
        <Row label="Why this technician">{proposal.scheduling_reason}</Row>
        <Row label="Similar complaints">
          {proposal.similar_complaints.map(({ complaint_id, description, status }) =>
            `${complaint_id}, ${description} (${STATUS[status]})`).join('\n')}
        </Row>
        <Row label="Same kind in 30 days">{proposal.recurring_count > 0 && String(proposal.recurring_count)}</Row>
      </dl>

      {failure && <div className="mt-4"><Failure message={failure} /></div>}
      {needsHelp && (
        <ReviewForm proposal={proposal} disabled={sending} onContinue={(values) => send({ action: 'continue', values })} />
      )}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {editing && (
          <EditForm reservation={proposal.reservation} disabled={sending} onCancel={() => setEditing(false)}
            onSend={(change) => send({ action: 'edit', ...change })} />
        )}
        {!needsHelp && !editing && (
          <>
            <button type="button" disabled={sending} onClick={() => send({ action: 'approve' })} className={BUTTON}>Approve</button>
            <button type="button" disabled={sending} onClick={() => setEditing(true)} className={QUIET_BUTTON}>
              Change technician or time
            </button>
          </>
        )}
        <WithReason label={needsHelp ? 'Close' : 'Reject'} disabled={sending}
          onSend={(reason) => send({ action: needsHelp ? 'close' : 'reject', reason })} />
      </div>
    </li>
  )
}

export default function ApprovalQueue() {
  const [queue, setQueue] = useState(null)
  const [failure, setFailure] = useState('')
  const [message, setMessage] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    getApprovals()
      .then((answer) => {
        if (!active) return
        setQueue(answer)
        setFailure('')
      })
      .catch((error) => active && setFailure(error.message))
    return () => { active = false }
  }, [attempt])

  useEffect(() => {
    const timer = setInterval(() => setAttempt((old) => old + 1), CHECK_AGAIN)
    return () => clearInterval(timer)
  }, [])

  // The old list stays until the new one is there, so half-filled forms of other complaints are kept.
  const reload = (text = '') => {
    setMessage(text)
    setAttempt((old) => old + 1)
  }

  return (
    <section>
      <a href="#/" className="text-sm underline">Home</a>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">Approvals{queue && ` (${queue.total})`}</h1>
        <button type="button" onClick={() => reload()} className={QUIET_BUTTON}>Refresh</button>
      </div>
      <p role="status" className="mt-4">{message || (!queue && !failure && 'Loading approvals…')}</p>
      {failure && <div className="mt-4"><Failure message={failure} onRetry={() => reload(message)} /></div>}
      {queue?.total === 0 && <p className="mt-4 text-slate-600">Nothing is waiting for you.</p>}
      {queue && (
        <ul className="mt-4 space-y-6">
          {queue.items.map((item) => (
            <Item key={item.approval_id} item={item} onDecided={reload} />
          ))}
        </ul>
      )}
      {queue && queue.total > queue.items.length && (
        <p className="mt-4 text-slate-600">These are the {queue.items.length} most urgent ones.</p>
      )}
    </section>
  )
}
