/* eslint-env jest */
import React, { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import api from '../../api'
import apiWebSocket from '../../api/apiWebSocket'
import DataView from './DataView'

jest.mock('../../api', () => ({ get: jest.fn() }))
jest.mock('../../api/apiWebSocket', () => ({ connect: jest.fn() }))
jest.mock('./Plot', () => () => null)
jest.mock('./AnalysisSelection', () => () => null)
jest.mock('./PlotOptions', () => ({ fields }) => (
  <>
    <button onClick={() => fields[0].setSelected('Min/Max')}>Normalize</button>
    <button onClick={() => fields[3].setSelected('All data points')}>Points</button>
    <span>{fields[3].fixed || fields[3].selected}</span>
  </>
))
jest.mock('./ProviderSelection', () => ({ url, selected, setSelected }) => (
  <button onClick={() => setSelected({ id: 1 }, !selected.length)}>{url}</button>
))

// Render the query controls without Ant's animations or a live server.
jest.mock('antd', () => {
  const React = require('react')
  return {
    App: { useApp: () => ({ message: mockMessage }) },
    Form: { useForm: () => [mockForm], useWatch: () => mockForm.type },
    Layout: Object.assign(({ children }) => children, { Content: 'div', Footer: 'div' }),
    Collapse: ({ items }) =>
      items.map(({ key, children, extra }) => (
        <div key={key}>
          {extra}
          {children}
        </div>
      )),
    Button: ({ onClick, disabled, children }) => (
      <button onClick={onClick} disabled={disabled}>
        {children}
      </button>
    ),
    Typography: { Title: () => null },
    Row: 'div',
    Col: ({ children }) => children,
    Progress: () => <span>Loading</span>,
    Empty: () => null,
  }
})

const mockMessage = { warning: jest.fn(), error: jest.fn() }
const mockForm = { validateFields: jest.fn() }
const addPlot = jest.fn()
const Viewer = DataView.WrappedComponent
let root
let container
let requests

beforeEach(() => {
  jest.clearAllMocks()
  global.IS_REACT_ACT_ENVIRONMENT = true
  container = document.createElement('div')
  root = createRoot(container)
  requests = []
  mockForm.type = 'None'
  mockForm.validateFields.mockResolvedValue({ type: 'None' })
  apiWebSocket.connect.mockImplementation(async (path, handlers) => {
    const socket = { send: jest.fn(), close: jest.fn() }
    requests.push({ socket, ...handlers })
    handlers.onConnect({}, socket)
    return socket
  })
})

afterEach(() => {
  act(() => root.unmount())
  delete global.IS_REACT_ACT_ENVIRONMENT
})

const render = (path = '/view') =>
  act(async () => {
    root.render(
      <MemoryRouter initialEntries={[path]}>
        <Viewer title="Test" plotId="tab" onRename={jest.fn()} addPlot={addPlot} />
      </MemoryRouter>,
    )
  })

const click = (label, index = 0) =>
  act(async () => {
    const buttons = Array.from(container.querySelectorAll('button')).filter(
      (item) => item.textContent === label,
    )
    buttons[index].click()
  })

it('keeps manual filters across study changes without fetching child pages', async () => {
  await render()
  await click('study')
  await click('assay')
  await click('signal')
  await click('study')
  await click('study')
  await click('Plot')
  expect(api.get).not.toHaveBeenCalled()
  const { parameters } = JSON.parse(requests[0].socket.send.mock.calls[0][0])
  expect(parameters).toMatchObject({
    study: [1],
    assay: [1],
    signal: [1],
    strain: [],
    media: [],
    vector: [],
  })
})

it('clearing assays includes the whole study without listing its children', async () => {
  await render()
  await click('study')
  await click('assay')
  await click('Clear', 1)
  await click('Plot')
  expect(api.get).not.toHaveBeenCalled()
  const { parameters } = JSON.parse(requests[0].socket.send.mock.calls[0][0])
  expect(parameters).toMatchObject({ study: [1], assay: [] })
})

it('reports failed linked filters and restores successful ones', async () => {
  api.get
    .mockRejectedValueOnce(new Error())
    .mockResolvedValueOnce({ results: [{ id: 7 }] })
  await render('/view?study=9&assay=7')
  expect(mockMessage.error).toHaveBeenCalledTimes(1)
  await click('Plot')
  expect(JSON.parse(requests[0].socket.send.mock.calls[0][0]).parameters.assay).toEqual([
    7,
  ])
})

it('requires a sample filter in addition to signals', async () => {
  await render()
  await click('signal')
  await click('Plot')
  expect(mockMessage.warning).toHaveBeenCalled()
  expect(requests).toHaveLength(0)
})

it.each([
  ['Heatmap', { analyte1: { value: 2 }, analyte2: { value: 2 } }],
  ['Rho', { ref_signal: { value: 2 } }],
  ['Mean Expression', {}],
])('rejects incompatible %s settings', async (type, values) => {
  await render()
  await click('study')
  await click('signal')
  if (type === 'Mean Expression') await click('Normalize')
  mockForm.validateFields.mockResolvedValue({ type, ...values })
  await click('Plot')
  expect(mockMessage.warning).toHaveBeenCalled()
  expect(requests).toHaveLength(0)
})

it('ignores stale results, progress and close events', async () => {
  await render()
  await click('study')
  await click('Plot')
  await click('Plot')
  const [first, second] = requests
  expect(first.socket.close).toHaveBeenCalled()
  act(() => {
    first.onClose()
    second.onReceiveHandlers.plot_data({ data: { figure: '{"data":[2]}' } })
    first.onReceiveHandlers.plot_data({ data: { figure: '{"data":[1]}' } })
    first.onReceiveHandlers.progress_update({ data: { progress: 50 } })
  })
  expect(mockMessage.error).not.toHaveBeenCalled()
  expect(addPlot).toHaveBeenCalledTimes(1)
  expect(addPlot).toHaveBeenCalledWith('tab', { data: [2] })
  expect(container.textContent).not.toContain('Loading')
})

it('closes a late connection and handles premature closure of the current plot', async () => {
  let resolve
  apiWebSocket.connect.mockReturnValueOnce(
    new Promise((done) => {
      resolve = done
    }),
  )
  await render()
  await click('assay')
  await click('Plot')
  await click('Plot')
  const close = jest.fn()
  await act(async () => {
    resolve({ close })
  })
  expect(close).toHaveBeenCalled()
  act(() => requests[0].onClose())
  expect(mockMessage.error).toHaveBeenCalledTimes(1)
  expect(container.textContent).not.toContain('Loading')
})

it.each([
  ['Velocity', 'pre_smoothing', '0'],
  ['Mean Velocity', 'pre_smoothing', '1'],
  ['Max Velocity', 'pre_smoothing', '2'],
  ['Expression Rate (indirect)', 'pre_smoothing', '3.5'],
  ['Velocity', 'post_smoothing', '-1'],
  ['Kymograph', 'post_smoothing', '3.5'],
  ['Expression Rate (inverse)', 'n_gaussians', '0'],
  ['Expression Rate (inverse)', 'n_gaussians', '2.5'],
])('blocks %s with %s = %s before connecting', async (type, field, value) => {
  mockForm.type = type
  mockForm.validateFields.mockResolvedValue({
    type,
    ...(type === 'Kymograph' && { function: 'Expression Rate (indirect)', analyte: 1 }),
    biomass_signal: 2,
    [field]: value,
  })
  await render()
  await click('study')
  await click('Plot')
  expect(requests).toHaveLength(0)
  expect(mockMessage.warning).toHaveBeenCalledWith(expect.stringMatching(/integer/i))
})

it.each(['0', '1', '2', '4', '21'])(
  'sends integer widths including final %s',
  async (post) => {
    mockForm.type = 'Velocity'
    mockForm.validateFields.mockResolvedValue({
      type: 'Velocity',
      pre_smoothing: '4',
      post_smoothing: post,
    })
    await render()
    await click('study')
    await click('Plot')
    const { parameters } = JSON.parse(requests[0].socket.send.mock.calls[0][0])
    expect(parameters.analysis).toEqual({
      type: 'Velocity',
      pre_smoothing: 4,
      post_smoothing: Number(post),
    })
  },
)

it.each([
  'Mean Expression',
  'Max Expression',
  'Mean Velocity',
  'Max Velocity',
  'Alpha',
  'Rho',
])(
  'shows and sends the fixed statistic for %s and restores time series options',
  async (type) => {
    await render()
    await click('study')
    await click('Points')
    await click('Normalize')
    mockForm.type = type
    mockForm.validateFields.mockResolvedValue({ type, biomass_signal: 1, ref_signal: 2 })
    await render()
    expect(container.textContent).toMatch(/mean.*standard deviation/i)
    await click('Plot')
    mockForm.type = 'None'
    mockForm.validateFields.mockResolvedValue({ type: 'None' })
    await render()
    await click('Plot')
    const options = requests.map(
      ({ socket }) => JSON.parse(socket.send.mock.calls[0][0]).parameters.plotOptions,
    )
    expect(options).toMatchObject([
      { plot: 'Mean +/- std', normalize: 'None' },
      { plot: 'All data points', normalize: 'Min/Max' },
    ])
  },
)

it.each([
  ['Heatmap', 'Mean', 'None'],
  ['Kymograph', 'Mean', 'Min/Max'],
  ['Induction Curve', 'All data points', 'None'],
])('uses the available %s display options', async (type, plot, normalize) => {
  await render()
  await click('study')
  await click('Points')
  await click('Normalize')
  mockForm.type = type
  mockForm.validateFields.mockResolvedValue({
    type,
    function: type === 'Kymograph' ? 'Expression Rate (direct)' : 'Mean Expression',
    biomass_signal: 1,
    ...(type === 'Heatmap' ? { analyte1: 1, analyte2: 2 } : { analyte: 1 }),
  })
  await render()
  await click('Plot')
  const { parameters } = JSON.parse(requests[0].socket.send.mock.calls[0][0])
  expect(parameters.plotOptions).toMatchObject({ plot, normalize })
})

it('shows only current plot validation errors and stops waiting', async () => {
  await render()
  await click('study')
  await click('Plot')
  await click('Plot')
  const detail = 'Choose a larger initial smoothing window.'
  act(() => {
    requests[0].onReceiveHandlers.error({ data: 'old error' })
    requests[1].onReceiveHandlers.error({ data: detail })
    requests[1].onClose()
  })
  expect(mockMessage.error).toHaveBeenCalledTimes(1)
  expect(mockMessage.error).toHaveBeenCalledWith(detail)
  expect(requests[1].socket.close).toHaveBeenCalled()
  expect(container.textContent).not.toContain('Loading')
})
