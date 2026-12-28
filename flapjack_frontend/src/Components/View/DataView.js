import React from 'react'
import { Row, Col, Empty, Typography, Progress, App } from 'antd'
import Selection from './Selection'
import PropTypes from 'prop-types'
import Plot from './Plot'
import { addPlotToTab } from '../../redux/actions/viewTabs'
import { connect } from 'react-redux'
import apiWebSocket from '../../api/apiWebSocket'
import './View.scss'

/**
 * Manage one plot request at a time for a viewer tab.
 * @param {object} props
 * @param {string} props.title Tab title
 * @param {function(string)} props.onRename Function to change tab title
 * @param {string} props.plotId Redux tab ID
 * @param {object} props.plotData Plotly figure, or an empty object after an empty query
 * @param {function(plotId, plotData)} props.addPlot Function for creating a new plot and storing it in Redux store
 */
const DataView = ({ title, onRename, plotData, plotId, addPlot }) => {
  const { message } = App.useApp()
  const [loadingData, setLoadingData] = React.useState(null)

  const active = React.useRef(null)

  const cancelPlot = () => {
    const request = active.current
    active.current = null
    if (request && request.socket) request.socket.close()
  }

  React.useEffect(() => cancelPlot, [])

  const onPlot = async (values) => {
    cancelPlot()
    // Token lookup is asynchronous, so a newer plot can start before
    // connect even returns the previous socket.
    const request = {}
    active.current = request
    setLoadingData(0)

    const fail = (detail) => {
      if (active.current !== request) return
      cancelPlot()
      setLoadingData(null)
      message.error(
        typeof detail === 'string' ? detail : 'There was an error processing the data.',
      )
    }

    try {
      request.socket = await apiWebSocket.connect('plot/plot', {
        onConnect(event, socket) {
          if (active.current === request) {
            socket.send(JSON.stringify({ type: 'plot', parameters: values }))
          }
        },
        onReceiveHandlers: {
          error: ({ data }) => fail(data),
          progress_update: ({ data }) => {
            if (active.current === request) setLoadingData(data.progress)
          },
          plot_data: ({ data }) => {
            if (active.current !== request) return
            let figure
            try {
              figure = data.figure && JSON.parse(data.figure)
            } catch (error) {
              fail()
              return
            }
            cancelPlot()
            setLoadingData(null)
            addPlot(plotId, figure && figure.data ? figure : {})
          },
        },
        onError: fail,
        onClose: fail,
      })
      if (active.current !== request) request.socket.close()
    } catch (error) {
      fail()
    }
  }

  const renderPlot = () => {
    if (loadingData !== null) {
      // Progress bar
      return <Progress type="circle" percent={loadingData} />
    }

    if (plotData) {
      if (!plotData.data) {
        return <Empty description="No data available for your query." />
      }
      return <Plot data={plotData} title={title} />
    }

    return <Empty description="Select data to plot" />
  }

  return (
    <>
      <Typography.Title
        level={3}
        className="data-view-title"
        editable={{ onChange: onRename }}
      >
        {title}
      </Typography.Title>
      <Row gutter={[20, 20]} className="data-view-layout">
        <Col xs={24} lg={6} className="data-view-sidebar">
          <Selection onSubmit={onPlot} />
        </Col>
        <Col xs={24} lg={18} className="data-view-plot">
          <Row justify="center" className="data-view-plot-content">
            {renderPlot()}
          </Row>
        </Col>
      </Row>
    </>
  )
}

DataView.propTypes = {
  title: PropTypes.string.isRequired,
  onRename: PropTypes.func.isRequired,
  plotData: PropTypes.object,
  addPlot: PropTypes.func.isRequired,
  plotId: PropTypes.string.isRequired,
}

const mapDispatchToProps = (dispatch) => ({
  addPlot: (tabId, plotData) => dispatch(addPlotToTab(tabId, plotData)),
})

export default connect(null, mapDispatchToProps)(DataView)
