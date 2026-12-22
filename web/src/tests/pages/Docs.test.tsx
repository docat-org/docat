import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ProjectDetails from '../../models/ProjectDetails'
import Docs from '../../pages/Docs'
import ProjectRepository from '../../repositories/ProjectRepository'

// tell React that this is a test environment, so act() works without warnings
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe('share link', () => {
  let container: HTMLDivElement
  let root: Root

  beforeEach(() => {
    vi.spyOn(ProjectRepository, 'getVersions').mockResolvedValue([
      new ProjectDetails('1.0.0', [], false, new Date())
    ])
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(() => {
    act(() => {
      root.unmount()
    })
    container.remove()
    vi.restoreAllMocks()
  })

  test('should contain the scheme and host, not only the path', async () => {
    await act(async () => {
      root.render(
        <MemoryRouter initialEntries={['/my-project/latest']}>
          <Routes>
            <Route path="/:project/:version/*" element={<Docs />} />
          </Routes>
        </MemoryRouter>
      )
    })

    const shareButton = container.querySelector('button')
    expect(shareButton).not.toBeNull()
    await act(async () => {
      shareButton?.click()
    })

    // the share modal is rendered in a portal on the body
    const shareLink = [...document.body.querySelectorAll('p')].find((p) =>
      p.textContent?.includes('/my-project/')
    )
    expect(shareLink?.textContent).toBe(`${window.location.origin}/my-project/1.0.0/`)
  })
})
