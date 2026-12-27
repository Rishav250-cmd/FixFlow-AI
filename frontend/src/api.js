// The only file that talks to the API described in docs/api-contract.md.
// The API is not built yet. Until VITE_API_URL is set, mockApi.js answers instead.

import * as mock from './mockApi.js'

const API_URL = import.meta.env.VITE_API_URL

export const isMock = !API_URL

export class ApiError extends Error {
  constructor({ code, message, fields }) {
    super(message)
    this.code = code
    this.fields = fields ?? {}
  }
}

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

export const createComplaint = (data) =>
  isMock ? mock.createComplaint(data) : request('/complaints', { method: 'POST', body: data })
