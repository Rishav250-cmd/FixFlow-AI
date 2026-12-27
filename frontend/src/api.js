// The only file that talks to the API described in docs/api-contract.md.
// Until VITE_API_URL is set, mockApi.js answers instead.

import { ApiError } from './ApiError.js'
import * as mock from './mockApi.js'

const API_URL = import.meta.env.VITE_API_URL

export const isMock = !API_URL

async function request(path, options = {}) {
  // The login screen will store the token here once it exists.
  const token = localStorage.getItem('access_token')
  let response
  try {
    response = await fetch(API_URL + path, {
      ...options,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
  } catch {
    throw new ApiError({ code: 'offline', message: 'FixFlow cannot be reached. Please try again.' })
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(body?.error ?? { code: 'server_error', message: 'Something went wrong. Please try again.' })
  }
  return body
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
