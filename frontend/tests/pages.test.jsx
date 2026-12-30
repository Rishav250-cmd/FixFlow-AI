// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import hostels from '../../data/seed/hostels.json'
import contract from '../../docs/api-contract.md?raw'

// The pages run as in the real app. Only fetch is replaced, so api.js is tested too.
vi.stubEnv('VITE_API_URL', 'http://api.test/api/v1')
const { default: App } = await import('../src/App.jsx')

// The example answers in the contract. If the contract changes, these tests notice it.
const examples = [...contract.split('### `GET /complaints`\n')[1].matchAll(/```json\n([\s\S]*?)```/g)]
const ITEM = JSON.parse(examples[0][1]).items[0]
const DETAIL = { ...ITEM, ...JSON.parse(examples[1][1]) }
const LOGIN = JSON.parse(contract.split('### `POST /auth/login`\n')[1].match(/Response `200`:\n\n```json\n([\s\S]*?)```/)[1])
const STUDENT = LOGIN.user
const ADMIN = { ...STUDENT, user_id: 'A01', role: 'admin', name: 'Admin 01', building_id: null, room_number: null }
const NEW = { ...DETAIL, summary: null, category: null, priority: null, workflow_stage: 'analysing', department: null,
  appointment: null, photos: [], room_number: null, student_window: null }

let answers
const calls = () => fetch.mock.calls.map(([url]) => url.replace('http://api.test/api/v1', ''))
const list = (items, total = items.length) => ({ items, page: 1, page_size: 10, total })
const failed = (status, code, message) => ({ status, error: { code, message, fields: null } })
const expired = failed(401, 'not_logged_in', 'Please log in.')
const notFound = { status: 404, error: { code: 'not_found', message: 'This complaint does not exist.', fields: null } }

beforeEach(() => {
  localStorage.setItem('access_token', 'saved-token')
  answers = { '/auth/me': STUDENT }
  window.scrollTo = () => {}
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const answer = answers[url.replace('http://api.test/api/v1', '')]
    if (!answer) throw new TypeError('offline')
    return { ok: !answer.error, status: answer.status ?? 200, json: async () => answer }
  }))
})
afterEach(cleanup)

function open(address) {
  window.location.hash = address
  return render(<App />)
}

const follow = async (link) => {
  fireEvent.click(link)
  window.location.hash = link.getAttribute('href')
  await waitFor(() => expect(window.location.hash).toBe(link.getAttribute('href')))
}

const row = (label) => screen.queryByText(label, { selector: 'dt' })?.nextSibling.textContent

// List

test('the home page links to the list', async () => {
  answers['/complaints?page=1&page_size=10'] = list([ITEM])
  open('#/')
  await follow(await screen.findByRole('link', { name: 'My complaints' }))
  expect(await screen.findByRole('heading', { name: 'My complaints' })).toBeTruthy()
})

test('the list shows text, place, date, status and stage', async () => {
  const fresh = { ...ITEM, complaint_id: 'CF-1202', summary: null, room_number: null, workflow_stage: null }
  answers['/complaints?page=1&page_size=10'] = list([ITEM, fresh])
  open('#/complaints')
  expect(screen.getByRole('status').textContent).toMatch('Loading')
  const [first, second] = (await screen.findAllByRole('listitem')).map((item) => item.textContent)
  expect(first).toBe('Ceiling fan is noisy and slowCF-1201 · Chandrashekhar Azad, room 214 · 3 Jan 2027'
    + 'RegisteredWaiting for approval')
  // Without a summary, the student's own words are shown.
  expect(second).toBe('Fan is noisyCF-1202 · Chandrashekhar Azad · 3 Jan 2027Registered')
  expect(screen.queryByRole('navigation')).toBeNull()
})

test('an empty list says so', async () => {
  answers['/complaints?page=1&page_size=10'] = list([])
  open('#/complaints')
  expect(await screen.findByText(/no complaints yet/)).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Report a problem' }).getAttribute('href')).toBe('#/report')
})

test('paging works and the page is kept after opening a complaint', async () => {
  const items = Array.from({ length: 11 }, (_, index) => ({ ...ITEM, complaint_id: `CF-${1300 - index}` }))
  answers['/complaints?page=1&page_size=10'] = list(items.slice(0, 10), 11)
  answers['/complaints?page=2&page_size=10'] = list(items.slice(10), 11)
  answers['/complaints/CF-1290'] = { ...DETAIL, complaint_id: 'CF-1290' }
  open('#/complaints')
  expect(await screen.findAllByRole('listitem')).toHaveLength(10)
  expect(screen.getByRole('button', { name: 'Newer' }).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: 'Older' }))
  const link = await screen.findByRole('link', { name: /CF-1290/ })
  expect(screen.getByText('Page 2 of 2')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Older' }).disabled).toBe(true)
  await follow(link)
  await screen.findByText('What you wrote')
  await follow(screen.getByRole('link', { name: 'My complaints' }))
  expect(await screen.findByText('Page 2 of 2')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Newer' }))
  expect(await screen.findByText('Page 1 of 2')).toBeTruthy()
})

test('the list can be loaded again after an error', async () => {
  open('#/complaints')
  expect((await screen.findByRole('alert')).textContent).toMatch('FixFlow cannot be reached')
  answers['/complaints?page=1&page_size=10'] = list([ITEM])
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findAllByRole('listitem')).toHaveLength(1)
  expect(screen.queryByRole('alert')).toBeNull()
})

// Detail

test('the detail page shows every part of the contract example', async () => {
  const after = { photo_id: '9', kind: 'after', url: 'http://api.test/after', created_at: DETAIL.created_at }
  answers['/complaints/CF-1201'] = { ...DETAIL, status: 'assigned', photos: [...DETAIL.photos, after] }
  open('#/complaints/CF-1201')
  expect(await screen.findByRole('heading', { name: DETAIL.summary })).toBeTruthy()
  expect(row('Status')).toBe('Assigned')
  expect(row('What you wrote')).toBe('Fan is noisy')
  expect(row('Reported')).toBe('3 Jan 2027, 10:00')
  expect(row('You are free')).toBe('4 Jan 2027, 14:00 to 17:00')
  expect(row('Appointment')).toBe('4 Jan 2027, 14:00 to 14:30 with Technician 02')
  expect(row('Department')).toBe('Electrical Maintenance')
  expect(row('Priority')).toBe('High')
  expect(screen.getAllByRole('img').map((image) => [image.alt, image.getAttribute('src')])).toEqual([
    ['The problem', DETAIL.photos[0].url], ['After the repair', 'http://api.test/after']])
})

test('progress is shown only until the complaint is assigned', async () => {
  const assigned = { ...ITEM, complaint_id: 'CF-1202', status: 'assigned', workflow_stage: 'done' }
  answers['/complaints?page=1&page_size=10'] = list([ITEM, assigned])
  answers['/complaints/CF-1201'] = DETAIL
  answers['/complaints/CF-1202'] = { ...DETAIL, ...assigned }
  open('#/complaints')
  const [first, second] = (await screen.findAllByRole('listitem')).map((item) => item.textContent)
  expect(first).toMatch(/RegisteredWaiting for approval$/)
  expect(second).toMatch(/Assigned$/)
  await follow(screen.getByRole('link', { name: /CF-1201/ }))
  await screen.findByText('What you wrote')
  expect(row('Progress')).toBe('Waiting for approval')
  cleanup()
  open('#/complaints/CF-1202')
  await screen.findByText('What you wrote')
  expect(row('Progress')).toBeUndefined()
})

test('empty values are left out', async () => {
  answers['/complaints/CF-1201'] = NEW
  const { container } = open('#/complaints/CF-1201')
  expect(await screen.findByRole('heading', { name: 'New complaint' })).toBeTruthy()
  expect(row('Appointment')).toBe('Shown here after an admin approves it')
  const labels = [...container.querySelectorAll('dt')].map((label) => label.textContent)
  expect(labels).toEqual(['Status', 'Progress', 'What you wrote', 'Reported', 'Appointment'])
  expect(screen.queryByRole('img')).toBeNull()
  expect(container.textContent).not.toMatch(/null|undefined|Invalid|NaN/)
})

test('a resolved complaint shows its result, not its progress', async () => {
  answers['/complaints/CF-1201'] = { ...DETAIL, status: 'resolved', resolution: 'rejected', workflow_stage: 'done',
    resolution_note: 'Not a campus building.', resolved_at: '2027-01-04T20:00:00Z', due_at: DETAIL.created_at }
  open('#/complaints/CF-1201')
  await screen.findByText('Result')
  expect([row('Result'), row('Note')]).toEqual(['Rejected', 'Not a campus building.'])
  expect(row('Resolved')).toBe('5 Jan 2027, 01:30') // campus time
  expect([row('Progress'), row('Planned to finish by')]).toEqual([undefined, undefined])
})

test('the original of a duplicate is a link only if the student can open it', async () => {
  answers['/complaints/CF-1201'] = { ...NEW, duplicate_of: { complaint_id: 'CF-1190', status: 'assigned' } }
  answers['/complaints/CF-1190'] = notFound
  open('#/complaints/CF-1201')
  expect((await screen.findByText(/already reported as/)).textContent).toMatch('CF-1190 (Assigned)')
  await waitFor(() => expect(calls()).toContain('/complaints/CF-1190'))
  expect(screen.queryByRole('link', { name: 'CF-1190' })).toBeNull()
  expect(row('Appointment')).toBeUndefined()

  answers['/complaints/CF-1190'] = { ...DETAIL, complaint_id: 'CF-1190' }
  fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  const link = await screen.findByRole('link', { name: 'CF-1190' })
  await follow(link)
  expect(await screen.findByText(/CF-1190 · /)).toBeTruthy()
})

test('a missing complaint and an outage look different', async () => {
  answers['/complaints/CF-9999'] = notFound
  open('#/complaints/CF-9999')
  expect(await screen.findByRole('heading', { name: 'Complaint not found' })).toBeTruthy()
  cleanup()
  open('#/complaints/CF-1201')
  expect((await screen.findByRole('alert')).textContent).toMatch('cannot be reached')
  answers['/complaints/CF-1201'] = DETAIL
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('heading', { name: DETAIL.summary })).toBeTruthy()
})

test('parts without an endpoint are not offered', async () => {
  answers['/complaints/CF-1201'] = { ...DETAIL, status: 'resolved', resolution: 'repaired', resolved_at: DETAIL.created_at }
  open('#/complaints/CF-1201')
  await screen.findByText('Result')
  expect(screen.getAllByRole('button').map((button) => button.textContent)).toEqual(['Log out', 'Refresh'])
  expect(document.body.textContent).not.toMatch(/rating|not fixed|undo|notification/i)
})

// Login and roles

const logIn = (email, password) => {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
}

const tokens = () => fetch.mock.calls.map(([, options]) => options.headers.Authorization)

test('without a login only the login page is shown, and then the page that was asked for', async () => {
  localStorage.clear()
  open('#/complaints')
  expect(screen.getByRole('heading', { name: 'FixFlow' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Log out' })).toBeNull()
  expect(calls()).toEqual([])

  answers['/auth/login'] = LOGIN
  answers['/complaints?page=1&page_size=10'] = list([ITEM])
  logIn(' s01@example.test ', 'secret password')
  expect(await screen.findByRole('heading', { name: 'My complaints' })).toBeTruthy()
  expect(await screen.findAllByRole('listitem')).toHaveLength(1)
  expect(screen.getByText('Student 01 (student)')).toBeTruthy()
  const [, options] = fetch.mock.calls[0]
  expect(options).toMatchObject({ method: 'POST', headers: { 'Content-Type': 'application/json' } })
  expect(JSON.parse(options.body)).toEqual({ email: 's01@example.test', password: 'secret password' })
  expect(tokens()).toEqual([undefined, `Bearer ${LOGIN.access_token}`])
})

test('a wrong password shows the message and keeps nothing', async () => {
  localStorage.clear()
  answers['/auth/login'] = failed(401, 'wrong_login', 'The email or password is wrong.')
  open('#/')
  logIn('s01@example.test', 'wrong')
  expect((await screen.findByRole('alert')).textContent).toBe('The email or password is wrong.')
  expect(screen.getByLabelText('Email').value).toBe('s01@example.test')
  expect(screen.getByLabelText('Password').value).toBe('')
  expect(localStorage.getItem('access_token')).toBeNull()
})

test('an empty login is not sent', () => {
  localStorage.clear()
  open('#/')
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
  expect(screen.getByRole('alert').textContent).toMatch('enter your email and password')
  expect(calls()).toEqual([])
})

test('an expired login leads back to the login page', async () => {
  answers['/auth/me'] = expired
  open('#/complaints')
  expect(await screen.findByLabelText('Password')).toBeTruthy()
  expect(localStorage.getItem('access_token')).toBeNull()
  cleanup()

  // The same when it expires while the student is reading.
  localStorage.setItem('access_token', 'saved-token')
  answers['/auth/me'] = STUDENT
  answers['/complaints/CF-1201'] = DETAIL
  open('#/complaints/CF-1201')
  await screen.findByText('What you wrote')
  answers['/complaints/CF-1201'] = expired
  fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  expect(await screen.findByLabelText('Password')).toBeTruthy()
  expect(document.body.textContent).not.toMatch('Fan is noisy')
})

test('an outage does not log anyone out', async () => {
  delete answers['/auth/me']
  open('#/')
  expect((await screen.findByRole('alert')).textContent).toMatch('cannot be reached')
  expect(localStorage.getItem('access_token')).toBe('saved-token')
  answers['/auth/me'] = STUDENT
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('link', { name: 'Report a problem' })).toBeTruthy()
})

test('logging out forgets the token and the page', async () => {
  answers['/complaints/CF-1201'] = DETAIL
  open('#/complaints/CF-1201')
  await screen.findByText('What you wrote')
  fireEvent.click(screen.getByRole('button', { name: 'Log out' }))
  expect(await screen.findByLabelText('Password')).toBeTruthy()
  expect([localStorage.getItem('access_token'), window.location.hash]).toEqual([null, '#/'])
  expect(document.body.textContent).not.toMatch('Fan is noisy')
})

test('a login in another tab changes this tab too', async () => {
  open('#/')
  await screen.findByText('Student 01 (student)')
  answers['/auth/me'] = ADMIN
  localStorage.setItem('access_token', 'admin-token')
  fireEvent(window, new StorageEvent('storage', { key: 'access_token' }))
  expect(await screen.findByText('Admin 01 (admin)')).toBeTruthy()
  expect(screen.queryByText('Student 01 (student)')).toBeNull()
})

test('only students are offered the form', async () => {
  answers['/complaints?page=1&page_size=10'] = list([ITEM])
  for (const [role, title] of [['technician', 'My jobs'], ['admin', 'All complaints']]) {
    answers['/auth/me'] = { ...ADMIN, role }
    open('#/')
    await follow(await screen.findByRole('link', { name: title }))
    expect(await screen.findByRole('heading', { name: title })).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'Report a problem' })).toBeNull()
    cleanup()
    open('#/report')
    expect(await screen.findByRole('heading', { name: 'Only students can report a problem' })).toBeTruthy()
    expect(screen.queryByLabelText('What is wrong?')).toBeNull()
    cleanup()
  }
})

test('the form starts with the place of the student and is sent with the login', async () => {
  answers['/buildings'] = { items: hostels.map(({ building_id, name }) => ({ building_id, name, kind: 'hostel' })) }
  answers['/complaints'] = NEW
  open('#/report')
  await screen.findByRole('option', { name: 'Chandrashekhar Azad' })
  expect(screen.getByLabelText('Building').value).toBe('H02')
  expect(screen.getByLabelText('Room (optional)').value).toBe('214')
  fireEvent.change(screen.getByLabelText('What is wrong?'), { target: { value: 'Fan is noisy' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send complaint' }))
  expect((await screen.findByRole('status')).textContent).toMatch('CF-1201')
  const [, options] = fetch.mock.calls.at(-1)
  expect(options.headers).toEqual({ Authorization: 'Bearer saved-token' })
  expect(Object.fromEntries(options.body)).toEqual(
    { description: 'Fan is noisy', building_id: 'H02', room_number: '214' })
})

// Demo mode

test('the made-up answers have the shape of the contract', async () => {
  const mock = await import('../src/mockApi.js')
  const page = await mock.getComplaints({ page: 1, page_size: 2 })
  expect([page.items.length, page.total]).toEqual([2, 3])
  for (const item of page.items) expect(Object.keys(item).sort()).toEqual(Object.keys(ITEM).sort())

  const data = new FormData()
  data.append('description', 'Fan is noisy')
  data.append('building_id', 'H02')
  const made = await mock.createComplaint(data)
  for (const complaint of [made, await mock.getComplaint('CF-1202')]) {
    expect(Object.keys(complaint).sort()).toEqual(Object.keys(DETAIL).sort())
  }
  expect((await mock.getComplaints()).items[0].complaint_id).toBe(made.complaint_id)
  await expect(mock.getComplaint('CF-9')).rejects.toMatchObject({ code: 'not_found' })
})
