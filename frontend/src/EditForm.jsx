import { useEffect, useState } from 'react'
import { getSlots, getTechnicians } from './api.js'
import { campusDate, campusTime } from './complaint.js'
import { formatTimes } from './labels.js'
import { BUTTON, Failure, INPUT, QUIET_BUTTON } from './ui.jsx'

const MINUTE = 60 * 1000

/** The whole campus day, or what is left of it, because the API only accepts times in the future. */
export function dayWindow(date, now = new Date()) {
  const start = new Date(campusTime(date, '00:00'))
  const soon = new Date(Math.ceil(now.getTime() / MINUTE) * MINUTE + 2 * MINUTE)
  const end = new Date(start.getTime() + 24 * 60 * MINUTE)
  return { window_start: (start > now ? start : soon).toISOString().replace('.000Z', '+00:00'),
    window_end: end.toISOString().replace('.000Z', '+00:00') }
}

/** Another technician of the same department, or another free time. The repair takes as long as proposed. */
export default function EditForm({ reservation, disabled, onSend, onCancel }) {
  const [technicians, setTechnicians] = useState(null)
  const [technicianId, setTechnicianId] = useState(reservation.technician_id)
  const [date, setDate] = useState(campusDate(reservation.start))
  const [slots, setSlots] = useState(null)
  const [failure, setFailure] = useState('')
  const minutes = (new Date(reservation.end) - new Date(reservation.start)) / MINUTE

  useEffect(() => {
    let active = true
    getTechnicians()
      .then(({ items }) => {
        const department = items.find((item) => item.technician_id === reservation.technician_id)?.department_id
        if (active) setTechnicians(items.filter((item) => item.department_id === department && item.availability === 'available'))
      })
      .catch((error) => active && setFailure(error.message))
    return () => { active = false }
  }, [reservation.technician_id])

  useEffect(() => {
    let active = true
    setSlots(null)
    setFailure('')
    if (!date) return undefined
    if (date < campusDate(new Date())) {
      setFailure('Please choose today or a later day.')
      return undefined
    }
    getSlots(technicianId, { ...dayWindow(date), duration_minutes: minutes })
      .then(({ items }) => active && setSlots(items))
      .catch((error) => active && setFailure([error.message, ...Object.values(error.fields ?? {})].join(' ')))
    return () => { active = false }
  }, [technicianId, date, minutes])

  const send = (event) => {
    event.preventDefault()
    const slot = slots?.[new FormData(event.target).get('slot')]
    if (slot) onSend({ technician_id: technicianId, start: slot.start, end: slot.end })
  }

  return (
    <form onSubmit={send} aria-label="Change technician or time" className="w-full space-y-4">
      <label className="block font-medium">
        Technician
        <select value={technicianId} onChange={(event) => setTechnicianId(event.target.value)} disabled={disabled || !technicians}
          className={`font-normal ${INPUT}`}>
          {!technicians && <option value={technicianId}>{technicianId}</option>}
          {technicians?.map((item) => (
            <option key={item.technician_id} value={item.technician_id}>
              {item.name} ({item.active_jobs} {item.active_jobs === 1 ? 'job' : 'jobs'})
            </option>
          ))}
        </select>
      </label>
      <label className="block font-medium">
        Day
        <input type="date" value={date} onChange={(event) => setDate(event.target.value)} disabled={disabled} required
          className={`font-normal ${INPUT}`} />
      </label>
      {slots?.length === 0 && <p>No free time on this day.</p>}
      {slots?.length > 0 && (
        <label className="block font-medium">
          Free time
          <select key={`${technicianId} ${date}`} name="slot" required defaultValue="" disabled={disabled}
            className={`font-normal ${INPUT}`}>
            <option value="" disabled>Choose one</option>
            {slots.map((slot, index) => <option key={slot.start} value={index}>{formatTimes(slot)}</option>)}
          </select>
        </label>
      )}
      {failure && <Failure message={failure} />}
      <div className="flex gap-3">
        <button type="submit" disabled={disabled || !slots?.length} className={BUTTON}>Approve this change</button>
        <button type="button" onClick={onCancel} className={QUIET_BUTTON}>Cancel</button>
      </div>
    </form>
  )
}
