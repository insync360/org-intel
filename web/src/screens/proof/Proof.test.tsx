import { screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import compare from '../../test/fixtures/compare.json'
import latest from '../../test/fixtures/latest.json'
import { mockApi, renderAt } from '../../test/render'
import { Proof } from './Proof'

afterEach(() => vi.unstubAllGlobals())

it('shows the numbers of the latest runs', async () => {
  mockApi({ '/eval/compare': compare, '/eval/latest?label=router-on': latest, '/eval/latest?label=router-on-no-cache': 404,
    '/documents': { documents: [], totals: { documents: 32, by_type: {}, by_department: {}, facts: {} } } })
  renderAt(<Proof />, '/proof')
  expect(await screen.findByText('35 of 48')).toBeInTheDocument()
  expect(screen.getByText('28 of 48')).toBeInTheDocument()
  expect(screen.getByText('7 Dec 2026')).toBeInTheDocument()
  expect(await screen.findByText('32 in the register')).toBeInTheDocument()
  expect(screen.getByText('Numbers and totals')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Proof' })).toHaveClass('active')
})

it('says plainly when the API is down', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
  renderAt(<Proof />, '/proof')
  expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach the API')
})

it('says plainly when the API has a problem', async () => {
  mockApi({ '/eval/compare': 500, '/eval/latest?label=router-on': 500 })
  renderAt(<Proof />, '/proof')
  expect(await screen.findByRole('alert')).toHaveTextContent('The API had a problem (500)')
})
