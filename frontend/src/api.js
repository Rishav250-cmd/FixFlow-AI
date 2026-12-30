// The only file that talks to the API described in docs/api-contract.md.
// Until VITE_API_URL is set, mockApi.js answers instead.

import { ApiError } from './ApiError.js'
import * as mock from './mockApi.js'

const API_URL = import.meta.env.VITE_API_URL
const TOKEN = 'access_token' // its name in the browser's storage

export const isMock = !API_URL

export const isLoggedIn = () => isMock || Boolean(localStorage.getItem(TOKEN))

// App uses this to show the login page as soon as the token is gone.
let onLogout = () => {}
export const whenLoggedOut = (action) => { onLogout = action }

/** The server keeps no session, so forgetting the token is enough. */
export function logOut() {
  localStorage.removeItem(TOKEN)
  onLogout()
}

/** Calls onChange when another tab logs in or out. Returns a function that stops it. */
export function watchOtherTabs(onChange) {
  const check = (event) => (event.key === TOKEN || event.key === null) && onChange()
  window.addEventListener('storage', check)
  return () => window.removeEventListener('storage', check)
}

async function request(path, options = {}) {
  const token = localStorage.getItem(TOKEN)
  let response
  try {
    response = await fetch(API_URL + path, {
      ...options,
      headers: { ...options.headers, ...(token && { Authorization: `Bearer ${token}` }) },
    })
  } catch {
    throw new ApiError({ code: 'offline', message: 'FixFlow cannot be reached. Please try again.' })
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    // The token has expired. A late answer to an old token must not end a newer login.
    if (body?.error?.code === 'not_logged_in' && token === localStorage.getItem(TOKEN)) logOut()
    throw new ApiError(body?.error ?? { code: 'server_error', message: 'Something went wrong. Please try again.' })
  }
  return body
}

/** Logs in, keeps the token and returns the user. */
export async function logIn(email, password) {
  const answer = await request('/auth/login', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }),
  })
  localStorage.setItem(TOKEN, answer.access_token)
  return answer.user
}

export const getMe = () => (isMock ? mock.getMe() : request('/auth/me'))

export const getBuildings = () => (isMock ? mock.getBuildings() : request('/buildings'))

/** One page of complaints, newest first. For example getComplaints({ page: 2, status: 'resolved' }). */
export const getComplaints = (params = {}) =>
  isMock ? mock.getComplaints(params) : request(`/complaints?${new URLSearchParams(params)}`)

export const getComplaint = (id) =>
  isMock ? mock.getComplaint(id) : request(`/complaints/${encodeURIComponent(id)}`)

export const createComplaint = (data) =>
  isMock ? mock.createComplaint(data) : request('/complaints', { method: 'POST', body: data })

// The pages below are not for students. Demo mode always has a student, so it needs no answers for them.

const sendJson = (path, method, body) =>
  request(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

/** What waits for an admin, the most urgent first. */
export const getApprovals = () => request('/approvals?page_size=100')

/** For example decide(id, { action: 'approve' }). The booking follows a moment after the answer. */
export const decide = (approvalId, decision) =>
  sendJson(`/approvals/${encodeURIComponent(approvalId)}/decision`, 'POST', decision)

export const getTechnicians = () => request('/technicians')

/** Free times. The window is { window_start, window_end, duration_minutes }. */
export const getSlots = (technicianId, window) =>
  request(`/technicians/${encodeURIComponent(technicianId)}/slots?${new URLSearchParams(window)}`)

/** The status is in_progress or resolved. The note is only for resolved. */
export const updateStatus = (id, status, note) =>
  sendJson(`/complaints/${encodeURIComponent(id)}/status`, 'PATCH', { status, ...(note && { note }) })

export function addAfterPhoto(id, file) {
  const data = new FormData()
  data.append('photo', file)
  return request(`/complaints/${encodeURIComponent(id)}/photos`, { method: 'POST', body: data })
}
