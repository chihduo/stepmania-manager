// Adapted from StepMania Utils/Footnotes. See web/footnotes/StepMania-LICENSE.txt.
export function nativeMount() {
  return { getContext: () => ({}), addEventListener() {}, removeEventListener() {} }
}
