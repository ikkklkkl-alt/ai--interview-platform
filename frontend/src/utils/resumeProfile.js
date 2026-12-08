export function cloneProfile(profile) {
  return JSON.parse(JSON.stringify(profile))
}

const cleanLines = values => (values || []).map(value => value.trim()).filter(Boolean)

/** Keep all parsed fields, including fields outside the editable sections. */
export function prepareProfile(profile) {
  const result = cloneProfile(profile)
  result.skills = cleanLines(result.skills)
  result.projects = (result.projects || []).map(project => ({
    ...project, tech_stack: cleanLines(project.tech_stack), highlights: cleanLines(project.highlights)
  }))
  result.work_experience = (result.work_experience || []).map(work => ({
    ...work, achievements: cleanLines(work.achievements)
  }))
  return result
}
