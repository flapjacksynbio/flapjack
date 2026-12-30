/* eslint-env jest */
import React, { act } from 'react'
import { createRoot } from 'react-dom/client'
import api from '../../api'
import ProviderSelection from './ProviderSelection'

jest.mock('../../api', () => ({ get: jest.fn() }))
jest.mock('../Common/SearchField', () => () => null)
jest.mock('antd', () => ({
  App: { useApp: () => ({ message: {} }) },
  Row: 'div',
  Col: 'div',
  Empty: () => null,
  Spin: () => null,
  Tag: ({ children, onClose }) => <button onClick={onClose}>{children}</button>,
  Typography: { Text: ({ children }) => children },
  Checkbox: ({ checked, onChange, children }) => (
    <label>
      <input type="checkbox" checked={checked} onChange={onChange} />
      {children}
    </label>
  ),
}))

const first = { id: 2, name: 'Host' }
const second = { id: 7, name: 'Host' }
const unique = { id: 3, name: 'Other' }
const toggle = jest.fn()
let container
let root

beforeEach(() => {
  jest.clearAllMocks()
  global.IS_REACT_ACT_ENVIRONMENT = true
  container = document.createElement('div')
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  delete global.IS_REACT_ACT_ENVIRONMENT
})

const render = (results, selected) =>
  act(async () => {
    api.get.mockResolvedValueOnce({ results, count: results.length })
    root.render(
      <ProviderSelection url="strain" selected={selected} setSelected={toggle} />,
    )
  })

const labels = (selector) =>
  Array.from(container.querySelectorAll(selector), (node) => node.textContent)

it('distinguishes duplicate chassis checkboxes and tags and toggles by ID', async () => {
  await render([first, second, unique], [first, second, unique])
  expect(labels('label')).toEqual(['#2 Host', '#7 Host', 'Other'])
  expect(labels('button')).toEqual(['#2 Host', '#7 Host', 'Other'])
  act(() => container.querySelectorAll('input')[1].click())
  expect(toggle).toHaveBeenCalledWith(expect.objectContaining(second), false)
  act(() => container.querySelector('button').click())
  expect(toggle).toHaveBeenCalledWith(first, false)
})

it('compares a selected chassis with options on a different search page', async () => {
  await render([second, unique], [first])
  expect(labels('label')).toEqual(['#7 Host', 'Other'])
  expect(labels('button')).toEqual(['#2 Host'])
  act(() => container.querySelector('input').click())
  expect(toggle).toHaveBeenCalledWith(expect.objectContaining(second), true)
})

it('keeps literal ID-like names distinct from generated labels', async () => {
  const literal = { id: 8, name: '#2 Host' }
  await render([first, second, literal], [first, second, literal])
  expect(new Set(labels('label')).size).toBe(3)
  expect(labels('button')).toEqual(labels('label'))
})
