import assert from 'node:assert/strict'
import { test } from 'vitest'
import { findProblems, photoProblem, toFormData } from '../src/complaint.js'

const now = new Date('2027-01-03T10:00:00+05:30')
const form = { description: ' Fan is noisy ', building_id: 'H03', room_number: ' g102 ',
  date: '2027-01-04', from: '14:00', to: '17:00' }

test('a complete form has no problems', () => {
  assert.deepEqual(findProblems(form, now), {})
})

test('only the description and building are required', () => {
  assert.deepEqual(findProblems({ ...form, room_number: '', date: '', from: '', to: '' }, now), {})
  assert.deepEqual(Object.keys(findProblems({ ...form, description: '  ', building_id: '' }, now)),
    ['description', 'building_id'])
})

test('the description has at most 2000 characters', () => {
  assert.deepEqual(findProblems({ ...form, description: 'x'.repeat(2000) }, now), {})
  assert.ok(findProblems({ ...form, description: 'x'.repeat(2001) }, now).description)
})

test('the time window must be complete, in order and in the future', () => {
  for (const change of [{ date: '' }, { to: '' }, { to: '14:00' }, { to: '13:00' },
    { date: '2027-01-03', from: '10:00', to: '11:00' }]) {
    assert.ok(findProblems({ ...form, ...change }, now).window, JSON.stringify(change))
  }
  assert.deepEqual(findProblems({ ...form, date: '2027-01-03', from: '10:01', to: '11:00' }, now), {})
})

test('photos are limited by number, type and size', () => {
  const photo = { name: 'fan.png', type: 'image/png', size: 5 * 1024 * 1024 }
  assert.equal(photoProblem(photo, 2), null)
  assert.match(photoProblem(photo, 3), /up to 3/)
  assert.match(photoProblem({ ...photo, type: 'image/gif' }, 0), /not a JPEG/)
  assert.match(photoProblem({ ...photo, size: photo.size + 1 }, 0), /larger than 5 MB/)
})

test('the field names match the API contract', () => {
  const data = toFormData(form, [new File(['a'], 'a.png'), new File(['b'], 'b.png')])
  assert.deepEqual([...new Set(data.keys())],
    ['description', 'building_id', 'room_number', 'window_start', 'window_end', 'photos'])
  assert.equal(data.get('description'), 'Fan is noisy')
  assert.equal(data.get('room_number'), 'G102')
  assert.equal(data.get('window_start'), '2027-01-04T14:00:00+05:30')
  assert.equal(data.get('window_end'), '2027-01-04T17:00:00+05:30')
  assert.equal(data.getAll('photos').length, 2)
})

test('empty optional fields are left out', () => {
  const data = toFormData({ ...form, room_number: ' ', date: '', from: '', to: '' }, [])
  assert.deepEqual([...data.keys()], ['description', 'building_id'])
})
