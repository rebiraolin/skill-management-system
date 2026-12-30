/* Five level dots for a skill: filled up to the current level, with a thin
   centered ring marking the required level while it is unmet. The ring is a
   separate absolutely-positioned border so it stays perfectly circular and
   centered regardless of the dot's own color/scale transitions. */
export default function LevelDots({ current = 0, required = 0 }) {
  return (
    <span className="inline-flex items-center gap-1" aria-hidden="true">
      {[1, 2, 3, 4, 5].map((level) => (
        <span
          key={level}
          className="relative inline-flex h-2 w-2 items-center justify-center"
        >
          <span
            className={`h-1.5 w-1.5 rounded-full transition-colors duration-200 ease-out ${
              level <= current ? "bg-primary" : "bg-muted-foreground/25"
            }`}
          />
          {level === required && current < required && (
            <span className="absolute -inset-0.5 rounded-full border border-primary" />
          )}
        </span>
      ))}
    </span>
  );
}
