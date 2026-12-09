import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StaticAuth } from './auth/auth'
import { StaticConfig } from './config'
import { IntroProvider } from './intro'
import { Frame } from './shell/Frame'
import { ADMIN, CONFIG, mockApi } from './test/render'

function show() {
  return render(
    <MemoryRouter><StaticAuth me={ADMIN}><StaticConfig config={CONFIG}>
      <IntroProvider><Frame><p>body</p></Frame></IntroProvider>
    </StaticConfig></StaticAuth></MemoryRouter>,
  )
}

describe('M12.1: the subtitle follows the documents', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('shows what the documents are about, not the fixed site name', async () => {
    mockApi({ '/app/intro': { site: 'Haas CNC machine manuals', about: 'x', questions: [], documents: 12 } })
    show()
    expect(await screen.findByText('Haas CNC machine manuals')).toBeInTheDocument()
    expect(screen.queryByText(CONFIG.site)).not.toBeInTheDocument()
  })

  it('says so when the knowledge base is empty', async () => {
    mockApi({ '/app/intro': { site: '', about: '', questions: [], documents: 0 } })
    show()
    expect(await screen.findByText('No documents yet')).toBeInTheDocument()
  })
})
