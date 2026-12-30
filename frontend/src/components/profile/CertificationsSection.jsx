import ProfileCollectionSection from "./ProfileCollectionSection";
import { formatProfileDate } from "./profileUtils";

const FIELDS = [
  { name: "name", label: "Certification name", required: true },
  { name: "issuer", label: "Issuing organization" },
  { name: "issue_date", label: "Issue date", type: "date" },
  { name: "expiry_date", label: "Expiry date", type: "date" },
  { name: "credential_id", label: "Credential ID" },
  { name: "credential_url", label: "Credential URL", type: "url", wide: true, placeholder: "https://..." },
];

export default function CertificationsSection({ userId, refreshKey = 0 }) {
  return (
    <ProfileCollectionSection
      userId={userId}
      refreshKey={refreshKey}
      table="employee_certifications"
      title="Certifications"
      icon="certificate"
      singular="Certification"
      description="Document verified credentials and professional development."
      fields={FIELDS}
      orderField="issue_date"
      dateRange={["issue_date", "expiry_date"]}
      renderItem={(item) => ({
        title: item.name,
        subtitle: item.issuer,
        meta: [item.issue_date && `Issued ${formatProfileDate(item.issue_date)}`, item.expiry_date && `Expires ${formatProfileDate(item.expiry_date)}`].filter(Boolean).join(" · "),
        description: item.credential_id ? `Credential ID: ${item.credential_id}` : "",
        link: item.credential_url,
        linkLabel: "View credential",
      })}
    />
  );
}
