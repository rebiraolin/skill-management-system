export default function EmptyState({ className = "", children, ...props }) {
  return (
    <div
      className={`flex min-h-[150px] flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed bg-muted/40 px-6 py-7 text-center text-sm text-muted-foreground ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
