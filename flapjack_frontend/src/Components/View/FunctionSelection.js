import React from 'react'
import PropTypes from 'prop-types'
import { Select, Form } from 'antd'
import { baseAnalysisOptions } from './analysisOptions'
import { renderItem } from './AnalysisSelection'

/** Field for selecting analysis functions
 * @param {object} props
 * @param {object} props.formInstance Analysis form instance
 * @param {{label: string, value: any}[]} props.options Array of function options. Values match keys in baseAnalysisOptions
 * @param {string} props.label Field label
 * @param {string} props.name Field name
 * @param {object[]} props.rules Antd field rules array
 */
const FunctionSelection = ({ formInstance, options, label, name, rules }) => {
  const selectedFunction = Form.useWatch(name, formInstance)
  const fields = baseAnalysisOptions[selectedFunction] || []

  return (
    <>
      <Form.Item name={name} label={label} rules={rules}>
        <Select options={options} placeholder="Select Function..." />
      </Form.Item>
      <React.Fragment key={selectedFunction}>
        {fields.map((fieldProps, i) => renderItem(fieldProps, i, formInstance))}
      </React.Fragment>
    </>
  )
}

FunctionSelection.propTypes = {
  formInstance: PropTypes.object.isRequired,
  options: PropTypes.arrayOf(
    PropTypes.shape({
      label: PropTypes.string.isRequired,
      value: PropTypes.string.isRequired,
    }).isRequired,
  ).isRequired,
  name: PropTypes.string.isRequired,
  rules: PropTypes.array,
  label: PropTypes.string,
}

export default FunctionSelection
