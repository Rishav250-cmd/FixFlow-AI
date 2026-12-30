// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import contract from '../../docs/api-contract.md?raw'

// The real page and the real api.js. Only fetch is replaced.
vi.stubEnv('VITE_API_URL', 'http://api.test')
const { default: App } = await import('../src/App.jsx')

const ITEM = JSON.parse(contract.split('### `GET /complaints`\n')[1].match(/```json\n([\s\S]*?)```/)[1]).items[0]
const at = (hour) => ({ technician_id: 'T02', technician_name: 'Technician 02',
  start: `2027-01-04T${hour}:00:00+05:30`, end: `2027-01-04T${hour}:30:00+05:30` })
const job = (id, status, appointment = at('14')) => ({ ...ITEM, complaint_id: id, status, workflow_stage: 'done', appointment,
  resolution: status === 'resolved' ? 'repaired' : null })
const DONE = { complaint_id: 'CF-1201', status: 'resolved', resolution: 'repaired', resolved_at: ITEM.created_at }

let answers
const showJobs = (...jobs) => {
  for (const [status, size] of [['in_progress', 100], ['assigned', 100], ['resolved', 10]]) {
    const items = jobs.filter((item) => item.status === status)
    answers[`GET /complaints?status=${status}&page_size=${size}`] = { items, page: 1, page_size: size, total: items.length }
  }
}
const sent = () => fetch.mock.calls.filter(([, options]) => options.method)
  .map(([url, { method, body }]) => [`${method} ${url.replace('http://api.test', '')}`,
    body instanceof FormData ? Object.fromEntries(body) : JSON.parse(body)])

beforeEach(() => {
  localStorage.setItem('access_token', 'saved-token')
  window.scrollTo = () => {}
  answers = { 'GET /auth/me': { user_id: 'T02', role: 'technician', name: 'Technician 02' },
    'PATCH /complaints/CF-1201/status': DONE }
  vi.stubGlobal('fetch', vi.fn(async (url, { method = 'GET' } = {}) => {
    const answer = answers[`${method} ${url.replace('http://api.test', '')}`]
    if (!answer) throw new TypeError('offline')
    return { ok: !answer.error, status: answer.status ?? 200, json: async () => answer }
  }))
})
afterEach(cleanup)

const open = async () => {
  window.location.hash = '#/complaints'
  render(<App />)
  return within(await screen.findByRole('listitem', { name: 'CF-1201' }))
}
const message = (text) => waitFor(() => expect(screen.getByRole('status').textContent).toMatch(text))
const PHOTO = new File(['x'], 'after.jpg', { type: 'image/jpeg' })

test('jobs are grouped, and the next appointment comes first', async () => {
  showJobs(job('CF-1203', 'assigned', null), job('CF-1202', 'assigned', at('16')), job('CF-1201', 'assigned'),
    job('CF-1200', 'resolved'))
  const first = await open()
  const ids = (name) => within(screen.getByRole('region', { name })).queryAllByRole('listitem').map((item) => item.ariaLabel ?? item.getAttribute('aria-label'))
  expect([ids('In progress'), ids('To do'), ids('Done')]).toEqual([[], ['CF-1201', 'CF-1202', 'CF-1203'], ['CF-1200']])
  expect(screen.getByRole('heading', { name: 'To do (3)' })).toBeTruthy()
  expect(first.getByText('4 Jan 2027, 14:00 to 14:30 · High priority')).toBeTruthy()
  expect(within(screen.getByRole('listitem', { name: 'CF-1200' })).queryByRole('button')).toBeNull()
})

test('a job is started', async () => {
  showJobs(job('CF-1201', 'assigned'))
  const item = await open()
  expect(item.queryByRole('button', { name: 'Mark as done' })).toBeNull()
  showJobs(job('CF-1201', 'in_progress'))
  fireEvent.click(item.getByRole('button', { name: 'Start job' }))
  await message(/CF-1201 is in progress/)
  expect(await screen.findByRole('button', { name: 'Mark as done' })).toBeTruthy()
  expect(sent()).toEqual([['PATCH /complaints/CF-1201/status', { status: 'in_progress' }]])
})

test('a job is finished with a note and a photo, and the photo is sent only once', async () => {
  showJobs(job('CF-1201', 'in_progress'))
  answers['POST /complaints/CF-1201/photos'] = { photo_id: '1', kind: 'after', url: 'http://api.test/1', created_at: ITEM.created_at }
  answers['PATCH /complaints/CF-1201/status'] = { status: 409, error: { code: 'busy_try_again', message: 'Try again soon.', fields: null } }
  const item = await open()
  fireEvent.change(item.getByLabelText(/After photo/), { target: { files: [PHOTO] } })
  fireEvent.change(item.getByLabelText(/What did you do/), { target: { value: ' Replaced the capacitor. ' } })
  fireEvent.click(item.getByRole('button', { name: 'Mark as done' }))
  expect((await item.findByRole('alert')).textContent).toBe('Try again soon.')
  expect(item.getByText('The photo is saved.')).toBeTruthy()

  answers['PATCH /complaints/CF-1201/status'] = DONE
  showJobs(job('CF-1201', 'resolved'))
  fireEvent.click(item.getByRole('button', { name: 'Mark as done' }))
  await message(/CF-1201 is done/)
  const status = ['PATCH /complaints/CF-1201/status', { status: 'resolved', note: 'Replaced the capacitor.' }]
  expect(sent()).toEqual([['POST /complaints/CF-1201/photos', { photo: PHOTO }], status, status])
  expect(await screen.findByRole('heading', { name: 'Done (1)' })).toBeTruthy()
})

test('the note and the photo are optional, and a wrong file is refused', async () => {
  showJobs(job('CF-1201', 'in_progress'))
  const item = await open()
  fireEvent.change(item.getByLabelText(/After photo/), { target: { files: [new File(['x'], 'a.pdf', { type: 'application/pdf' })] } })
  expect(item.getByRole('alert').textContent).toBe('a.pdf is not a JPEG, PNG or WebP image.')
  fireEvent.click(item.getByRole('button', { name: 'Mark as done' }))
  await message(/CF-1201 is done/)
  expect(sent()).toEqual([['PATCH /complaints/CF-1201/status', { status: 'resolved' }]])
})
