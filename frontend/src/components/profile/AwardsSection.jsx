import ProfileCollectionSection from "./ProfileCollectionSection";
import { formatProfileDate } from "./profileUtils";

const FIELDS = [
  { name: "title", label: "Award title", required: true, wide: true },
  { name: "issuer", label: "Issuing organization" },
  { name: "date", label: "Date received", type: "date" },
  { name: "description", label: "Description", type: "textarea", wide: true, rows: 5 },
];

export default function AwardsSection({ userId, refreshKey = 0 }) {
  return (
    <ProfileCollectionSection
      userId={userId}
      refreshKey={refreshKey}
      table="employee_awards"
      title="Awards"
      icon="award"
      singular="Award"
      description="Record professional honors and formal recognition."
      fields={FIELDS}
      orderField="date"
      renderItem={(item) => ({
        title: item.title,
        subtitle: item.issuer,
        meta: formatProfileDate(item.date),
        description: item.description,
      })}
    />
  );
}
