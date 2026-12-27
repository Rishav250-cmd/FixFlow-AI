// MOCK DATA, used only when VITE_API_URL is not set. Nothing is sent, and new complaints
// disappear when the page is reloaded. The answers have the same shape as in docs/api-contract.md.

import hostels from '../../data/seed/hostels.json'
import { ApiError } from './ApiError.js'

const wait = () => new Promise((resolve) => setTimeout(resolve, 400))

const example = (changes) => ({
  complaint_id: 'CF-1201', description: '', summary: null, category: null, priority: null, is_emergency: false,
  building_id: 'H02', building_name: 'Chandrashekhar Azad', room_number: '214', status: 'registered',
  resolution: null, workflow_stage: 'analysing', appointment: null, due_at: null,
  created_at: '2027-01-03T10:00:00+05:30',
  student_window: { start: '2027-01-04T14:00:00+05:30', end: '2027-01-04T17:00:00+05:30' },
  department: null, photos: [], duplicate_of: null, resolution_note: null, resolved_at: null, rating: null,
  feedback: null, cycle_id: '1', admin: null, ...changes,
})

const ELECTRICAL = { department_id: 'D01', name: 'Electrical Maintenance' }

// Newest first, like the API.
const complaints = [
  example({
    complaint_id: 'CF-1203', description: 'Pankha bahut awaaz karta hai', summary: 'The ceiling fan is noisy.',
    category: 'Electrical', workflow_stage: 'done', duplicate_of: { complaint_id: 'CF-1202', status: 'assigned' },
  }),
  example({
    complaint_id: 'CF-1202', description: 'Fan is noisy and slow', summary: 'The ceiling fan is noisy and slow.',
    category: 'Electrical', priority: 'high', status: 'assigned', workflow_stage: 'done', department: ELECTRICAL,
    appointment: { technician_id: 'T02', technician_name: 'Technician 02',
      start: '2027-01-04T14:00:00+05:30', end: '2027-01-04T14:30:00+05:30' },
    due_at: '2027-01-04T15:30:00+05:30', created_at: '2027-01-02T18:20:00+05:30',
  }),
  example({
    complaint_id: 'CF-1201', description: 'Tube light does not turn on', summary: 'The tube light does not turn on.',
    category: 'Electrical', priority: 'low', status: 'resolved', resolution: 'repaired', workflow_stage: 'done',
    department: ELECTRICAL, resolution_note: 'Replaced the starter.', resolved_at: '2026-12-29T11:45:00+05:30',
    created_at: '2026-12-28T09:10:00+05:30',
    student_window: { start: '2026-12-29T09:00:00+05:30', end: '2026-12-29T17:00:00+05:30' },
  }),
]

const LIST_FIELDS = ['complaint_id', 'description', 'summary', 'category', 'priority', 'is_emergency', 'building_id',
  'building_name', 'room_number', 'status', 'resolution', 'workflow_stage', 'appointment', 'due_at', 'created_at']

export async function getMe() {
  await wait()
  return {
    user_id: 'S01', role: 'student', name: 'Student 01', email: 's01@example.test',
    building_id: 'H02', room_number: '214',
  }
}

export async function getBuildings() {
  await wait()
  return { items: hostels.map(({ building_id, name }) => ({ building_id, name, kind: 'hostel' })) }
}

export async function getComplaints({ page = 1, page_size = 20 } = {}) {
  await wait()
  const items = complaints.slice((page - 1) * page_size, page * page_size)
    .map((complaint) => Object.fromEntries(LIST_FIELDS.map((field) => [field, complaint[field]])))
  return { items, page, page_size, total: complaints.length }
}

export async function getComplaint(id) {
  await wait()
  const complaint = complaints.find(({ complaint_id }) => complaint_id === id)
  if (!complaint) throw new ApiError({ code: 'not_found', message: 'This complaint does not exist.' })
  return complaint
}

export async function createComplaint(data) {
  await wait()
  const now = new Date()
  const complaint = example({
    complaint_id: `CF-${1201 + complaints.length}`,
    description: data.get('description'),
    building_id: data.get('building_id'),
    building_name: hostels.find((hostel) => hostel.building_id === data.get('building_id'))?.name,
    room_number: data.get('room_number'),
    created_at: now.toISOString(),
    student_window: {
      start: data.get('window_start') ?? now.toISOString(),
      end: data.get('window_end') ?? new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000).toISOString(),
    },
    photos: data.getAll('photos').map((file, index) => ({
      photo_id: String(index), kind: 'before', url: URL.createObjectURL(file), created_at: now.toISOString(),
    })),
  })
  complaints.unshift(complaint)
  return complaint
}
