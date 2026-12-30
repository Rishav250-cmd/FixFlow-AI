// Rules for a new complaint, from POST /complaints in docs/api-contract.md.
// The API checks everything again. These checks only help the student sooner.

export const MAX_DESCRIPTION = 2000
export const MAX_PHOTOS = 3
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']

const CAMPUS_OFFSET = '+05:30'

export const campusTime = (date, time) => `${date}T${time}:00${CAMPUS_OFFSET}`

/** The day on campus as the date fields write it, such as 2027-01-04. */
export const campusDate = (value) => new Date(new Date(value).getTime() + 330 * 60 * 1000).toISOString().slice(0, 10)

/** Returns a message if this photo cannot be added, or null. */
export function photoProblem(file, photosAlreadyAdded) {
  if (photosAlreadyAdded >= MAX_PHOTOS) return `You can add up to ${MAX_PHOTOS} photos.`
  if (!PHOTO_TYPES.includes(file.type)) return `${file.name} is not a JPEG, PNG or WebP image.`
  if (file.size > MAX_PHOTO_BYTES) return `${file.name} is larger than 5 MB.`
  return null
}

/** Returns one message per field that has a problem. An empty object means it can be sent. */
export function findProblems(form, now = new Date()) {
  const problems = {}
  const length = form.description.trim().length
  if (length === 0) problems.description = 'Please describe the problem.'
  else if (length > MAX_DESCRIPTION) problems.description = `Please use at most ${MAX_DESCRIPTION} characters.`

  if (!form.building_id) problems.building_id = 'Please choose a building.'

  const { date, from, to } = form
  if (date || from || to) {
    if (!date || !from || !to) problems.window = 'Fill in the date and both times, or leave all three empty.'
    else if (to <= from) problems.window = 'The end time must be after the start time.'
    else if (new Date(campusTime(date, from)) <= now) problems.window = 'Please choose a time in the future.'
  }
  return problems
}

/** Builds the multipart body with the field names the API expects. */
export function toFormData(form, photos) {
  const data = new FormData()
  data.append('description', form.description.trim())
  data.append('building_id', form.building_id)
  if (form.room_number.trim()) data.append('room_number', form.room_number.trim().toUpperCase())
  if (form.date) {
    data.append('window_start', campusTime(form.date, form.from))
    data.append('window_end', campusTime(form.date, form.to))
  }
  for (const photo of photos) data.append('photos', photo)
  return data
}
