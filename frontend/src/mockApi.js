// MOCK DATA, used only until the real API exists. Nothing is sent or saved.
// The answers have the same shape as in docs/api-contract.md.

import hostels from '../../data/seed/hostels.json'

const wait = () => new Promise((resolve) => setTimeout(resolve, 400))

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

export async function createComplaint(data) {
  await wait()
  return {
    complaint_id: 'CF-1201',
    description: data.get('description'),
    building_id: data.get('building_id'),
    building_name: hostels.find((hostel) => hostel.building_id === data.get('building_id'))?.name,
    room_number: data.get('room_number'),
    status: 'registered',
    workflow_stage: 'analysing',
  }
}
