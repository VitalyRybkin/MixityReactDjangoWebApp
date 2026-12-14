import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import CopyAction from './CopyAction.jsx'

let container
let root

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.useRealTimers()
})

it('uses the outlined copy icon and the supplied title for the tooltip and button label', async () => {
    vi.useFakeTimers()
    await act(async () => root.render(<CopyAction title="Копировать заявку" />))
    const button = container.querySelector('button')
    expect(button.type).toBe('button')
    expect(button.getAttribute('aria-label')).toBe('Копировать заявку')
    expect(button.querySelector('[data-testid="ContentCopyOutlinedIcon"]')).not.toBeNull()

    await act(async () => {
        button.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
        vi.advanceTimersByTime(200)
    })
    expect(document.querySelector('[role="tooltip"]').textContent).toBe('Копировать заявку')
})

it('forwards the shared click controls and supplies a generic default label', async () => {
    const onClick = vi.fn()
    const onParentClick = vi.fn()
    await act(async () =>
        root.render(
            <div onClick={onParentClick}>
                <CopyAction stopPropagation preventDefault onClick={onClick} />
            </div>,
        ),
    )
    const button = container.querySelector('button[aria-label="Копировать"]')
    await act(async () => button.click())
    expect(onClick).toHaveBeenCalledOnce()
    expect(onClick.mock.calls[0][0].defaultPrevented).toBe(true)
    expect(onParentClick).not.toHaveBeenCalled()
})

it.each(['disabled', 'loading'])('blocks clicks while %s', async (prop) => {
    const onClick = vi.fn()
    await act(async () => root.render(<CopyAction onClick={onClick} {...{ [prop]: true }} />))
    const button = container.querySelector('button')
    expect(button.disabled).toBe(true)
    await act(async () => button.click())
    expect(onClick).not.toHaveBeenCalled()
})
