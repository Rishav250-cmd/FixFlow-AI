// The values an admin fills in when the agents could not decide. Which ones depends on the step
// that failed: see the table under POST /approvals/{approval_id}/decision in docs/api-contract.md.

import departments from '../../data/seed/departments.json'
import { campusTime } from './complaint.js'
import { LEVEL, STATUS } from './labels.js'
import { BUTTON, INPUT } from './ui.jsx'

const CATEGORIES = ['Electrical', 'Plumbing', 'Civil', 'Housekeeping', 'Network and IT', 'Other']

function Choice({ label, name, children }) {
  return (
    <label className="block font-medium">
      {label}
      <select name={name} required defaultValue="" className={`font-normal ${INPUT}`}>
        <option value="" disabled>Choose one</option>
        {children}
      </select>
    </label>
  )
}

const levels = Object.entries(LEVEL).map(([value, name]) => <option key={value} value={value}>{name}</option>)

function Fields({ proposal }) {
  if (proposal.step === 'analyse') {
    return (
      <>
        <Choice label="Category" name="category">{CATEGORIES.map((name) => <option key={name}>{name}</option>)}</Choice>
        <Choice label="Severity" name="severity">{levels}</Choice>
        <label className="block font-medium">
          Short summary in English
          <input name="summary" required maxLength={200} autoComplete="off" className={`font-normal ${INPUT}`} />
        </label>
        <label className="flex items-center gap-2"><input name="is_emergency" type="checkbox" /> This is an emergency</label>
      </>
    )
  }
  if (proposal.step === 'investigate') {
    return (
      <Choice label="Is this the same problem as another complaint?" name="duplicate_of">
        <option value="none">No, it is a new problem</option>
        {proposal.similar_complaints.map((item) => (
          <option key={item.complaint_id} value={item.complaint_id}>
            Yes: {item.complaint_id}, {item.description} ({STATUS[item.status]})
          </option>
        ))}
      </Choice>
    )
  }
  if (proposal.step === 'route') {
    return (
      <>
        <Choice label="Department" name="department_id">
          {departments.map((item) => <option key={item.department_id} value={item.department_id}>{item.name}</option>)}
        </Choice>
        <Choice label="Priority" name="priority">{levels}</Choice>
      </>
    )
  }
  if (proposal.reservation) return <p>Continue releases the old slot. The agents then look for a new one.</p>
  return (
    <fieldset>
      <legend className="font-medium">When can the technician come?</legend>
      <div className="mt-2 grid gap-4 sm:grid-cols-3">
        <label>Date<input name="date" type="date" required className={INPUT} /></label>
        <label>From<input name="from" type="time" required className={INPUT} /></label>
        <label>To<input name="to" type="time" required className={INPUT} /></label>
      </div>
    </fieldset>
  )
}

function readValues(proposal, data) {
  if (proposal.step === 'analyse') return { ...data, is_emergency: data.is_emergency === 'on' }
  if (proposal.step === 'investigate') return { duplicate_of: data.duplicate_of === 'none' ? null : data.duplicate_of }
  if (proposal.step === 'route') return data
  if (proposal.reservation) return { release_hold: true }
  return { student_window: { start: campusTime(data.date, data.from), end: campusTime(data.date, data.to) } }
}

export default function ReviewForm({ proposal, disabled, onContinue }) {
  const send = (event) => {
    event.preventDefault()
    onContinue(readValues(proposal, Object.fromEntries(new FormData(event.target))))
  }
  return (
    <form onSubmit={send} aria-label="Your answer" className="mt-4 space-y-4">
      <Fields proposal={proposal} />
      <button type="submit" disabled={disabled} className={BUTTON}>Continue</button>
    </form>
  )
}
