// Words and dates that students see, for the values in docs/api-contract.md.

export const STATUS = { registered: 'Registered', assigned: 'Assigned', in_progress: 'In progress', resolved: 'Resolved' }

const STAGE = {
  analysing: 'Reading your complaint',
  investigating: 'Looking for similar complaints',
  routing: 'Choosing a department',
  scheduling: 'Finding a technician',
  awaiting_approval: 'Waiting for approval',
  needs_admin_review: 'Waiting for an admin',
  confirming: 'Confirming the appointment',
  done: 'Checks finished',
  failed: 'Automatic checks failed',
}

/** What the agents are doing now. After the complaint is assigned, the status says enough. */
export const progress = ({ status, workflow_stage }) => (status === 'registered' ? STAGE[workflow_stage] : undefined)

/** The title of the complaint list. The API decides which complaints each role gets. */
export const LIST_TITLE = { student: 'My complaints', technician: 'My jobs', admin: 'All complaints' }

export const RESOLUTION = { repaired: 'Repaired', rejected: 'Rejected' }

export const LEVEL = { low: 'Low', medium: 'Medium', high: 'High' }

// Always campus time, also when the student's computer is set to another time zone.
const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' })
const TIME = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })

export const formatDate = (value) => DAY.format(new Date(value))

export const formatTime = (value) => `${formatDate(value)}, ${TIME.format(new Date(value))}`

/** Only the times, such as 14:00 to 14:30. */
export const formatTimes = ({ start, end }) => `${TIME.format(new Date(start))} to ${TIME.format(new Date(end))}`

export const formatRange = ({ start, end }) =>
  formatDate(start) === formatDate(end)
    ? `${formatDate(start)}, ${formatTimes({ start, end })}`
    : `${formatTime(start)} to ${formatTime(end)}`

export const formatPlace = ({ building_name, room_number }) =>
  room_number ? `${building_name}, room ${room_number}` : building_name
