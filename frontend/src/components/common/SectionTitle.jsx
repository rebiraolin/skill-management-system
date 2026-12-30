export default function SectionTitle({ children }) {
  return (
    <div className="mb-1 mt-3 flex items-center gap-2 pb-1">
      <span
        className="h-2 w-2 shrink-0 rounded-[2px] bg-primary"
        aria-hidden="true"
      />
      <span className="min-w-0 truncate text-sm font-semibold">{children}</span>
    </div>
  );
}
