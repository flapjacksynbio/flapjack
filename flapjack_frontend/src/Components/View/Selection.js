import React from 'react'
import PropTypes from 'prop-types'
import { useLocation, useHistory } from 'react-router-dom'
import { Collapse, Button, Layout, Form, App } from 'antd'
import ProviderSelection from './ProviderSelection'
import PlotOptions from './PlotOptions'
import { integerFields } from './integerFields'
import AnalysisSelection from './AnalysisSelection'
import api from '../../api'
import _ from 'lodash'

const filters = [
  { url: 'study', label: 'Studies' },
  { url: 'assay', label: 'Assays' },
  { url: 'vector', label: 'Plasmids' },
  { url: 'strain', label: 'Chassis' },
  { url: 'media', label: 'Media' },
  { url: 'signal', label: 'Signals' },
]

const bars = [
  'Mean Expression',
  'Max Expression',
  'Mean Velocity',
  'Max Velocity',
  'Alpha',
  'Rho',
]

const summaries = [...bars, 'Heatmap', 'Induction Curve']

/** Renders the query form for plot creation */
const Selection = ({ onSubmit }) => {
  const { message } = App.useApp()
  const location = useLocation()
  const history = useHistory()

  // Empty filters are unrestricted on the server. Expanding a study into
  // child IDs would limit it to the first page and replace manual choices.
  const [selected, setSelected] = React.useState({})
  const [analysisForm] = Form.useForm()

  React.useEffect(() => {
    if (!location.search && !location.state) return
    const params = new URLSearchParams(location.search)
    let active = true
    const load = async ({ url, label }) => {
      const id = Number(params.get(url))
      let item = location.state && location.state[url]
      if (!item && id) {
        try {
          const { results } = await api.get(url, null, { id })
          item = results[0]
        } catch (error) {
          // Missing and inaccessible records need the same feedback.
        }
        if (active && !item) message.error('Could not load the ' + label + ' filter.')
      }
      if (active && item) {
        setSelected((current) => ({ ...current, [url]: [item] }))
      }
    }
    Promise.all(filters.map(load)).then(() => {
      if (active) history.replace({ pathname: location.pathname, state: null })
    })
    return () => {
      active = false
    }
  }, [history, location, message])

  const toggle = (url, value, checked) => {
    setSelected((current) => {
      const others = (current[url] || []).filter(({ id }) => id !== value.id)
      return { ...current, [url]: checked ? [...others, value] : others }
    })
  }

  // Plot Options
  const [normalization, setNormalize] = React.useState('None')
  const [subplots, setSubplots] = React.useState('Signal')
  const [markers, setMarkers] = React.useState('Plasmid')
  const [display, setPlot] = React.useState('Mean +/- std')

  // Keep the user's time series choices while showing the effective options.
  const selectedType = Form.useWatch('type', analysisForm)
  const bar = bars.includes(selectedType)
  const grid = ['Heatmap', 'Kymograph'].includes(selectedType)
  const summary = summaries.includes(selectedType)
  const normalize = summary ? 'None' : normalization
  const plot = bar ? 'Mean +/- std' : grid ? 'Mean' : display

  const plotOptionsFields = [
    {
      name: 'Normalize',
      options: ['Temporal Mean', 'Mean/std', 'Min/Max', 'None'],
      selected: normalize,
      setSelected: setNormalize,
      fixed: summary ? 'None for summaries' : undefined,
    },
    {
      name: 'Subplots',
      options: ['Study', 'Assay', 'Plasmid', 'Media', 'Chassis', 'Supplement', 'Signal'],
      selected: subplots,
      setSelected: setSubplots,
      defaultValue: 'Signal',
    },
    {
      name: 'Lines/Markers',
      options: ['Study', 'Assay', 'Plasmid', 'Media', 'Chassis', 'Supplement', 'Signal'],
      selected: markers,
      setSelected: setMarkers,
      defaultValue: 'Plasmid',
    },
    {
      name: 'Plot',
      options: ['Mean', 'Mean +/- std', 'All data points'],
      selected: plot,
      setSelected: setPlot,
      fixed: bar
        ? 'Bars show the group mean ± sample standard deviation.'
        : grid
        ? 'Grid cells show means scaled by the maximum when possible.'
        : undefined,
    },
  ]

  const renderClear = (url) => (
    <Button
      disabled={!(selected[url] || []).length}
      onClick={(e) => {
        e.stopPropagation()
        setSelected((current) => ({ ...current, [url]: [] }))
      }}
      size="small"
      danger
    >
      Clear
    </Button>
  )

  const onPlot = async () => {
    const form = {}
    filters.forEach(({ url }) => {
      form[url] = (selected[url] || []).map(({ id }) => id)
    })

    if (!filters.some(({ url }) => url !== 'signal' && form[url].length)) {
      message.warning('Select a study, assay, plasmid, chassis or medium to plot.')
      return
    }

    form.plotOptions = { normalize, subplots, markers, plot }

    let analysisValues
    try {
      const values = await analysisForm.validateFields()
      analysisValues = Object.entries(values).reduce((acc, [key, value]) => {
        if (_.isPlainObject(value) && value.value) {
          return { ...acc, [key]: value.value }
        }
        return { ...acc, [key]: value }
      }, {})
    } catch (error) {
      // Plotting anyway sent a request with the analysis silently dropped, so
      // the warning said the input was wrong while the chart appeared without it.
      message.warning('Please fill the fields in the analysis form.')
      return
    }

    // Ant's number inputs return strings after editing. Validate before
    // opening a socket and send the same numeric type as untouched defaults.
    for (const [field, { label, min }] of Object.entries(integerFields)) {
      if (!(field in analysisValues)) continue
      const value = Number(analysisValues[field])
      if (!Number.isSafeInteger(value) || value < min) {
        message.warning(label + ' must be an integer of at least ' + min + '.')
        return
      }
      analysisValues[field] = value
    }

    const { type, analyte1, analyte2, ref_signal } = analysisValues
    if (type === 'Heatmap' && analyte1 === analyte2) {
      message.warning('Choose two different chemicals for a heatmap.')
      return
    }
    if (normalize !== 'None' && summaries.includes(type)) {
      message.warning(
        'Set Normalize to None. This analysis returns one value per sample and signal.',
      )
      return
    }
    if (ref_signal && form.signal.length && !form.signal.includes(ref_signal)) {
      message.warning(
        'Include the reference signal in Signals or clear the signal filter.',
      )
      return
    }
    if (type !== 'None') form.analysis = analysisValues

    onSubmit(form)
  }

  // Finish restoring a linked query before allowing edits or submission.
  if (location.search || location.state) return <p>Loading query…</p>

  return (
    <Layout>
      <Layout.Content>
        {/* forceRender on Analysis: its Form instance must exist before the
            panel is opened, or submitting without expanding it reads an
            unmounted form. */}
        <Collapse
          defaultActiveKey={['1']}
          items={[
            {
              key: '1',
              label: 'Query',
              children: (
                <>
                  <p>Leave a filter empty to include all matching records.</p>
                  <Collapse
                    items={filters.map(({ url, label }) => ({
                      key: url,
                      label,
                      extra: renderClear(url),
                      children: (
                        <ProviderSelection
                          url={url}
                          label={label}
                          selected={selected[url] || []}
                          setSelected={(value, checked) => toggle(url, value, checked)}
                        />
                      ),
                    }))}
                  />
                </>
              ),
            },
            {
              key: '2',
              label: 'Analysis',
              forceRender: true,
              children: <AnalysisSelection formInstance={analysisForm} />,
            },
            {
              key: '3',
              label: 'Plot options',
              children: <PlotOptions fields={plotOptionsFields} />,
            },
          ]}
        />
      </Layout.Content>
      <Layout.Footer style={{ padding: 'var(--space-4) 0 0' }}>
        <Button type="primary" onClick={onPlot} block>
          Plot
        </Button>
      </Layout.Footer>
    </Layout>
  )
}

Selection.propTypes = {
  onSubmit: PropTypes.func.isRequired,
}

export default Selection
