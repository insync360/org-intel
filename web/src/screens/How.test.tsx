import { screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { renderAt } from '../test/render'
import { How } from './How'

it('names the models in use from the config, not from the page', () => {
  renderAt(<How />, '/how')
  expect(screen.getAllByText('nemotron-3.5-super')).toHaveLength(2) // facts and router use the same model
  expect(screen.getByText('nemotron-3.5-rerank')).toBeInTheDocument()
  expect(screen.getByText('Kestrel Thermal, Plant 2')).toBeInTheDocument()
})
