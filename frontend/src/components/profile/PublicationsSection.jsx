import ProfileCollectionSection from "./ProfileCollectionSection";
import { formatProfileDate } from "./profileUtils";

const FIELDS = [
  { name: "title", label: "Publication title", required: true, wide: true },
  { name: "publisher", label: "Publisher" },
  { name: "publication_date", label: "Publication date", type: "date" },
  { name: "url", label: "Publication URL", type: "url", wide: true, placeholder: "https://..." },
  { name: "summary", label: "Summary", type: "textarea", wide: true, rows: 5 },
];

export default function PublicationsSection({ userId, refreshKey = 0 }) {
  return (
    <ProfileCollectionSection
      userId={userId}
      refreshKey={refreshKey}
      table="employee_publications"
      title="Publications"
      icon="publication"
      singular="Publication"
      description="Share published work, articles, papers, and research."
      fields={FIELDS}
      orderField="publication_date"
      renderItem={(item) => ({
        title: item.title,
        subtitle: item.publisher,
        meta: formatProfileDate(item.publication_date),
        description: item.summary,
        link: item.url,
        linkLabel: "View publication",
      })}
    />
  );
}
