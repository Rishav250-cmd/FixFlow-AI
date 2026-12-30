// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import contract from '../../docs/api-contract.md?raw'

// The real page and the real api.js. Only fetch is replaced.
vi.stubEnv('VITE_API_URL', 'http://api.test')
const { default: App } = await import('../src/App.jsx')

const QUEUE = '/approvals?page_size=100'
const ITEM = JSON.parse(contract.split('### `GET /approvals`\n')[1].match(/```json\n([\s\S]*?)```/)[1]).items[0]
const DECIDE = `/approvals/${encodeURIComponent(ITEM.approval_id)}/decision`
const review = (step, changes) => ({ ...ITEM, kind: 'admin_review', priority: null, proposal: {
  type: 'admin_review', complaint_id: 'CF-1201', step, reason: 'The AI was not sure.', similar_complaints: [],
  reservation: null, ...changes } })

let answers
const list = (...items) => ({ items, page: 1, page_size: 100, total: items.length })
const failed = (status, code, message, fields = null) => ({ status, error: { code, message, fields } })
const sent = () => fetch.mock.calls.filter(([, options]) => options.method === 'POST')
  .map(([url, options]) => [url.replace('http://api.test', ''), JSON.parse(options.body)])

beforeEach(() => {
  localStorage.setItem('access_token', 'saved-token')
  window.scrollTo = () => {}
  answers = { '/auth/me': { user_id: 'A01', role: 'admin', name: 'Admin 01' }, [QUEUE]: list(ITEM),
    [DECIDE]: { approval_id: ITEM.approval_id, complaint_id: 'CF-1201', action: 'approve' } }
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const answer = answers[url.replace('http://api.test', '')]
    if (!answer) throw new TypeError('offline')
    return { ok: !answer.error, status: answer.status ?? 200, json: async () => answer }
  }))
})
afterEach(cleanup)

const open = async () => {
  window.location.hash = '#/approvals'
  render(<App />)
  return within(await screen.findByRole('listitem', { name: 'CF-1201' }))
}
const press = (page, name) => fireEvent.click(page.getByRole('button', { name }))
const fill = (page, label, value) => fireEvent.change(page.getByLabelText(label), { target: { value } })
const row = (page, label) => page.getByText(label, { selector: 'dt' }).nextSibling.textContent
const message = (text) => waitFor(() => expect(screen.getByRole('status').textContent).toMatch(text))

test('an admin sees the proposal of the contract and approves it', async () => {
  const item = await open()
  expect(screen.getByRole('heading', { name: 'Approvals (1)' })).toBeTruthy()
  expect(row(item, 'Proposed booking')).toBe('T02, 4 Jan 2027, 14:00 to 14:30')
  expect(row(item, 'Student wrote')).toBe(ITEM.description)
  expect(row(item, 'Similar complaints')).toBe('CF-1190, Fan not working (Assigned)')
  expect(row(item, 'Same kind in 30 days')).toBe('6')
  answers[QUEUE] = list()
  press(item, 'Approve')
  await message(/CF-1201 is approved/)
  expect(await screen.findByText('Nothing is waiting for you.')).toBeTruthy()
  expect(sent()).toEqual([[DECIDE, { action: 'approve' }]])
})

test('a rejection needs a reason', async () => {
  const item = await open()
  press(item, 'Reject')
  press(item, 'Reject this complaint')
  fill(item, /Reason/, '   ')
  fireEvent.submit(item.getByRole('form', { name: 'Reject' }))
  expect(sent()).toEqual([])
  fill(item, /Reason/, ' Not a campus building ')
  fireEvent.submit(item.getByRole('form', { name: 'Reject' }))
  await message(/CF-1201 is rejected/)
  expect(sent()).toEqual([[DECIDE, { action: 'reject', reason: 'Not a campus building' }]])
})

test('each kind of review sends the values of the contract', async () => {
  const similar = [{ complaint_id: 'CF-1190', status: 'assigned', description: 'Fan not working', room_number: '310' }]
  const cases = [
    [review('analyse'), { Category: 'Electrical', Severity: 'high', 'Short summary in English': 'Noisy fan' },
      { category: 'Electrical', severity: 'high', summary: 'Noisy fan', is_emergency: false }],
    [review('investigate', { similar_complaints: similar }), { 'Is this the same problem as another complaint?': 'CF-1190' },
      { duplicate_of: 'CF-1190' }],
    [review('investigate'), { 'Is this the same problem as another complaint?': 'none' }, { duplicate_of: null }],
    [review('route'), { Department: 'D01', Priority: 'high' }, { department_id: 'D01', priority: 'high' }],
    [review('schedule'), { Date: '2030-01-04', From: '14:00', To: '17:00' },
      { student_window: { start: '2030-01-04T14:00:00+05:30', end: '2030-01-04T17:00:00+05:30' } }],
    [review('schedule', { reservation: ITEM.proposal.reservation }), {}, { release_hold: true }],
  ]
  for (const [entry, fields, values] of cases) {
    fetch.mockClear()
    answers[QUEUE] = list(entry)
    const item = await open()
    expect(row(item, 'Needs your help')).toBe('The AI was not sure.')
    expect(item.queryByRole('button', { name: 'Approve' })).toBeNull()
    for (const [label, value] of Object.entries(fields)) fill(item, label, value)
    fireEvent.submit(item.getByRole('form', { name: 'Your answer' }))
    await message(/continues with your answer/)
    expect(sent()).toEqual([[DECIDE, { action: 'continue', values }]])
    cleanup()
  }
})

test('a review can be closed with a reason', async () => {
  answers[QUEUE] = list(review('route'))
  const item = await open()
  press(item, 'Close')
  fill(item, /Reason/, 'Test complaint')
  fireEvent.submit(item.getByRole('form', { name: 'Close' }))
  await message(/CF-1201 is closed/)
  expect(sent()).toEqual([[DECIDE, { action: 'close', reason: 'Test complaint' }]])
})

test('errors keep the item, and an old item is replaced', async () => {
  answers[DECIDE] = failed(422, 'invalid_input', 'Please check the highlighted fields.', { summary: 'Too long.' })
  const item = await open()
  press(item, 'Approve')
  expect((await item.findByRole('alert')).textContent).toBe('Please check the highlighted fields. Too long.')
  expect(item.getByRole('button', { name: 'Approve' }).disabled).toBe(false)

  answers[DECIDE] = failed(409, 'already_decided', 'Someone has already decided this.')
  answers[QUEUE] = list({ ...ITEM, approval_id: 'next', proposal: { ...ITEM.proposal, notice: 'The slot was taken.' } })
  press(item, 'Approve')
  await message(/already decided/)
  expect(await screen.findByText('The slot was taken.')).toBeTruthy()
})

test('other roles do not get the page', async () => {
  for (const role of ['student', 'technician']) {
    answers['/auth/me'] = { user_id: 'X01', role, name: 'Someone' }
    window.location.hash = '#/approvals'
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Only admins can approve repairs' })).toBeTruthy()
    cleanup()
    window.location.hash = '#/'
    render(<App />)
    await screen.findByRole('link', { name: /My/ })
    expect(screen.queryByRole('link', { name: 'Approvals' })).toBeNull()
    cleanup()
  }
  expect(fetch.mock.calls.some(([url]) => url.includes('/approvals'))).toBe(false)
})

test('new proposals appear by themselves and keep what was typed', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  try {
    const item = await open()
    press(item, 'Reject')
    fill(item, /Reason/, 'Half a sent')
    answers[QUEUE] = list(ITEM, { ...ITEM, approval_id: 'new', complaint_id: 'CF-1202' })
    vi.advanceTimersByTime(10_000)
    expect(await screen.findByRole('listitem', { name: 'CF-1202' })).toBeTruthy()
    expect(item.getByLabelText(/Reason/).value).toBe('Half a sent')
  } finally {
    vi.useRealTimers()
  }
})

// Change technician or time

const person = (technician_id, department_id, availability, active_jobs) =>
  ({ technician_id, name: `Technician ${technician_id.slice(1)}`, department_id, specialization: '', availability, active_jobs })
const SLOT = { start: '2099-01-05T11:00:00+05:30', end: '2099-01-05T11:30:00+05:30' }
const slotsOf = (id, day, next) => `/technicians/${id}/slots?${new URLSearchParams({
  window_start: `${day}T18:30:00+00:00`, window_end: `${next}T18:30:00+00:00`, duration_minutes: 30 })}`

test('an admin changes the technician and the time', async () => {
  const reservation = { ...ITEM.proposal.reservation, start: '2099-01-04T14:00:00+05:30', end: '2099-01-04T14:30:00+05:30' }
  answers[QUEUE] = list({ ...ITEM, proposal: { ...ITEM.proposal, reservation } })
  answers['/technicians'] = { items: [person('T01', 'D01', 'available', 1), person('T02', 'D01', 'available', 5),
    person('T03', 'D01', 'busy', 0), person('T04', 'D02', 'available', 0)] }
  answers[slotsOf('T02', '2099-01-03', '2099-01-04')] = { items: [] }
  answers[slotsOf('T01', '2099-01-03', '2099-01-04')] = { items: [] }
  answers[slotsOf('T01', '2099-01-04', '2099-01-05')] = { items: [SLOT] }

  const item = await open()
  press(item, 'Change technician or time')
  expect(await item.findByText('No free time on this day.')).toBeTruthy()
  expect(item.getByRole('button', { name: 'Approve this change' }).disabled).toBe(true)
  const names = [...item.getByLabelText('Technician').options].map((option) => option.textContent)
  expect(names).toEqual(['Technician 01 (1 job)', 'Technician 02 (5 jobs)'])
  fill(item, 'Technician', 'T01')
  fill(item, 'Day', '2099-01-05')
  await item.findByRole('option', { name: '11:00 to 11:30' })
  fill(item, 'Free time', '0')
  press(item, 'Approve this change')
  await message(/approved with your change/)
  expect(sent()).toEqual([[DECIDE, { action: 'edit', technician_id: 'T01', ...SLOT }]])
})

test('a change can be cancelled, and past days are refused', async () => {
  answers['/technicians'] = { items: [person('T02', 'D01', 'available', 1)] }
  const item = await open()
  press(item, 'Change technician or time')
  fill(item, 'Day', '2020-01-01')
  expect((await item.findByRole('alert')).textContent).toBe('Please choose today or a later day.')
  press(item, 'Cancel')
  expect(item.getByRole('button', { name: 'Approve' })).toBeTruthy()
  expect(sent()).toEqual([])
})
