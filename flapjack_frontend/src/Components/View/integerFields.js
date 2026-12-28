// The same fields are mounted for top-level and nested analyses.
export const integerFields = {
  pre_smoothing: { label: 'Initial smoothing', min: 3 },
  post_smoothing: { label: 'Final smoothing', min: 0 },
  n_gaussians: { label: 'Num. gaussians', min: 1 },
}
