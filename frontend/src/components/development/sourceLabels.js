/* Display names for employee_skills.source values (shared by the workspace
   rows and the detail sheet). */
const SOURCE_LABELS = {
  resume: "Resume inferred",
  self_assessed: "Self-assessed",
  cascade: "Prerequisite inferred",
};

export function sourceLabel(source) {
  return SOURCE_LABELS[source] || "Recorded";
}
