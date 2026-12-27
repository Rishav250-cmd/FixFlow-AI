import { useEffect, useRef, useState } from 'react'
import { createComplaint, getBuildings, getMe, isMock } from './api.js'
import { MAX_DESCRIPTION, MAX_PHOTOS, PHOTO_TYPES, findProblems, photoProblem, toFormData } from './complaint.js'

const EMPTY = { description: '', building_id: '', room_number: '', date: '', from: '', to: '' }
const INPUT = 'mt-1 w-full rounded-md border border-slate-400 bg-white px-3 py-2 disabled:bg-slate-100'
const BUTTON = 'rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:opacity-60'

function Problem({ id, children }) {
  return children ? <p id={id} className="mt-1 text-sm text-red-700">{children}</p> : null
}

function Photo({ file, onRemove, disabled }) {
  const [url, setUrl] = useState('')
  useEffect(() => {
    const preview = URL.createObjectURL(file)
    setUrl(preview)
    return () => URL.revokeObjectURL(preview)
  }, [file])
  return (
    <li className="w-28">
      {url && <img src={url} alt={file.name} className="h-28 w-28 rounded-md border border-slate-300 object-cover" />}
      <button type="button" onClick={onRemove} disabled={disabled} className="mt-1 text-sm underline"
        aria-label={`Remove ${file.name}`}>
        Remove
      </button>
    </li>
  )
}

export default function ComplaintForm({ onBack }) {
  const [form, setForm] = useState(EMPTY)
  const [photos, setPhotos] = useState([])
  const [buildings, setBuildings] = useState([])
  const [problems, setProblems] = useState({})
  const [failure, setFailure] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(null)
  const formRef = useRef(null)

  useEffect(() => {
    let active = true
    Promise.all([getBuildings(), getMe()])
      .then(([list, me]) => {
        if (!active) return
        setBuildings(list.items)
        // Do not overwrite a building the student has already chosen.
        setForm((old) => old.building_id ? old
          : { ...old, building_id: me.building_id ?? '', room_number: me.room_number ?? '' })
      })
      .catch((error) => active && setFailure(error.message))
    return () => { active = false }
  }, [])

  // After a failed check, move to the first field that needs attention.
  useEffect(() => {
    if (Object.keys(problems).length) formRef.current?.querySelector('[aria-invalid="true"]')?.focus()
  }, [problems])

  const change = (event) => {
    const { name, value } = event.target
    // The room belongs to the old building, so it is cleared with it.
    setForm((old) => ({ ...old, [name]: value, ...(name === 'building_id' && { room_number: '' }) }))
  }

  const addPhotos = (event) => {
    const added = [...photos]
    let problem = null
    for (const file of event.target.files) {
      const found = photoProblem(file, added.length)
      if (found) problem = found
      else added.push(file)
    }
    event.target.value = '' // so the same file can be chosen again after removing it
    setPhotos(added)
    setProblems((old) => ({ ...old, photos: problem }))
  }

  const send = async (event) => {
    event.preventDefault()
    setFailure('')
    const found = findProblems(form)
    setProblems(found)
    if (Object.keys(found).length) return

    setSending(true)
    try {
      setSent(await createComplaint(toFormData(form, photos)))
    } catch (error) {
      const { window_start, window_end, ...fields } = error.fields ?? {}
      const window = window_start ?? window_end
      setProblems(window ? { ...fields, window } : fields)
      setFailure(error.message)
    } finally {
      setSending(false)
    }
  }

  const field = (name, problem = name) => ({
    name, id: name, value: form[name], onChange: change, disabled: sending, className: INPUT,
    'aria-invalid': Boolean(problems[problem]),
    'aria-describedby': problems[problem] ? `${problem}-problem` : undefined,
  })

  const demoNote = isMock && (
    <p className="mt-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      Demo mode: the API is not connected yet, so nothing is sent or saved.
    </p>
  )

  if (sent) {
    return (
      <section>
        <h1 className="text-3xl font-bold">Complaint registered</h1>
        {demoNote}
        <p className="mt-4" role="status">
          Your complaint number is <strong>{sent.complaint_id}</strong>. We are now working out who should fix it.
        </p>
        <button type="button" onClick={onBack} className={`mt-6 ${BUTTON}`}>Done</button>
      </section>
    )
  }

  return (
    <section>
      <button type="button" onClick={onBack} className="text-sm underline">Back</button>
      <h1 className="mt-2 text-3xl font-bold">Report a problem</h1>
      {demoNote}

      <form ref={formRef} onSubmit={send} noValidate className="mt-6 space-y-6">
        <div>
          <label htmlFor="description" className="font-medium">What is wrong?</label>
          <textarea {...field('description')} rows={4} required
            placeholder="For example: my room fan makes a loud noise" />
          <p className="text-right text-sm text-slate-600">{form.description.trim().length} / {MAX_DESCRIPTION}</p>
          <Problem id="description-problem">{problems.description}</Problem>
        </div>

        <div>
          <label htmlFor="photos" className="font-medium">Photos (optional, up to {MAX_PHOTOS}, 5 MB each)</label>
          <input id="photos" type="file" multiple accept={PHOTO_TYPES.join(',')} onChange={addPhotos}
            disabled={sending || photos.length >= MAX_PHOTOS} className={INPUT}
            aria-invalid={Boolean(problems.photos)}
            aria-describedby={problems.photos ? 'photos-problem' : undefined} />
          <Problem id="photos-problem">{problems.photos}</Problem>
          {photos.length > 0 && (
            <ul className="mt-3 flex flex-wrap gap-3">
              {photos.map((file, index) => (
                <Photo key={`${file.name}-${file.lastModified}-${index}`} file={file} disabled={sending}
                  onRemove={() => setPhotos(photos.filter((_, position) => position !== index))} />
              ))}
            </ul>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="building_id" className="font-medium">Building</label>
            <select {...field('building_id')} required>
              <option value="">Choose a building</option>
              {buildings.map(({ building_id, name }) => <option key={building_id} value={building_id}>{name}</option>)}
            </select>
            <Problem id="building_id-problem">{problems.building_id}</Problem>
          </div>
          <div>
            <label htmlFor="room_number" className="font-medium">Room (optional)</label>
            <input {...field('room_number')} type="text" autoComplete="off" placeholder="Such as 214 or G102" />
            <Problem id="room_number-problem">{problems.room_number}</Problem>
          </div>
        </div>

        <fieldset>
          <legend className="font-medium">When can a technician come? (optional)</legend>
          <p className="text-sm text-slate-600">If you leave this empty, any time in the next 7 days is used.</p>
          <div className="mt-2 grid gap-4 sm:grid-cols-3">
            <label>Date<input {...field('date', 'window')} type="date" /></label>
            <label>From<input {...field('from', 'window')} type="time" /></label>
            <label>To<input {...field('to', 'window')} type="time" /></label>
          </div>
          <Problem id="window-problem">{problems.window}</Problem>
        </fieldset>

        {failure && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-red-800">{failure}</p>}
        <button type="submit" disabled={sending} className={BUTTON}>{sending ? 'Sending…' : 'Send complaint'}</button>
      </form>
    </section>
  )
}
