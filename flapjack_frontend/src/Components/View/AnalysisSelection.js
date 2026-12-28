import React from 'react'
import analysisOptions from './analysisOptions'
import PropTypes from 'prop-types'
import { Select, Form } from 'antd'

/** Renders Analysis Selection form items */
export const renderItem = (props, i, formInstance) => {
  const {
    isFormItem = false,
    renderer: Renderer,
    requiresForm = false,
    initial_value,
    ...otherProps
  } = props

  if (requiresForm) otherProps.formInstance = formInstance

  if (!isFormItem) {
    const { name, label, valuePropName, rules, extra, ...other } = otherProps
    return (
      <Form.Item
        key={i}
        name={name}
        initialValue={initial_value}
        label={label}
        valuePropName={valuePropName}
        rules={rules}
        extra={extra}
      >
        <Renderer {...other} />
      </Form.Item>
    )
  }

  return <Renderer key={i} {...otherProps} />
}

renderItem.propTypes = {
  isFormItem: PropTypes.bool,
  requiresForm: PropTypes.bool,
  renderer: PropTypes.any.isRequired,
}

/**
 * Selection of analysis parameters
 * @param {object} props
 * @param {*} formInstance Ant Design form instance for analysis parameter selection
 */
const AnalysisSelection = ({ formInstance }) => {
  const selectedType = Form.useWatch('type', formInstance) || 'None'

  // Different analyses reuse field names with incompatible choices.
  // Reset before mounting the next set of controls.
  const resetOptions = () => {
    const fields = Object.keys(formInstance.getFieldsValue()).filter(
      (key) => key !== 'type',
    )
    formInstance.resetFields(fields)
  }

  return (
    <Form form={formInstance} labelCol={{ span: 14 }} size="small" preserve={false}>
      <Form.Item name="type" initialValue="None" style={{ marginBottom: 10 }}>
        <Select
          onChange={resetOptions}
          options={Object.keys(analysisOptions).map((opt) => ({
            value: opt,
            label: opt,
          }))}
        />
      </Form.Item>
      <React.Fragment key={selectedType}>
        {analysisOptions[selectedType].map((fieldProps, i) =>
          renderItem(fieldProps, i, formInstance),
        )}
      </React.Fragment>
    </Form>
  )
}

AnalysisSelection.propTypes = {
  formInstance: PropTypes.object.isRequired,
}

export default AnalysisSelection
