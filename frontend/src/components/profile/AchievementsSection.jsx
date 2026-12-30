import ProfileCollectionSection from "./ProfileCollectionSection";
import { formatProfileDate } from "./profileUtils";

const FIELDS = [
  { name: "title", label: "Achievement title", required: true, wide: true },
  { name: "context", label: "Context", placeholder: "Project, team, client, or organization" },
  { name: "date", label: "Date", type: "date" },
  { name: "description", label: "Description", type: "textarea", wide: true, rows: 5 },
];

export default function AchievementsSection({ userId, refreshKey = 0 }) {
  return (
    <ProfileCollectionSection
      userId={userId}
      refreshKey={refreshKey}
      table="employee_achievements"
      title="Achievements"
      icon="achievement"
      singular="Achievement"
      description="Highlight measurable outcomes, milestones, and contributions."
      fields={FIELDS}
      orderField="date"
      renderItem={(item) => ({
        title: item.title,
        subtitle: item.context,
        meta: formatProfileDate(item.date),
        description: item.description,
      })}
    />
  );
}
