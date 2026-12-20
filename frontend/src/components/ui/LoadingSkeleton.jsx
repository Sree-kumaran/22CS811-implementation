export default function LoadingSkeleton({ lines = 3, label = "Loading content" }) {
  return (
    <div className="skeleton-group" role="status" aria-live="polite" aria-label={label}>
      {Array.from({ length: lines }, (_, index) => (
        <div
          key={index}
          className={`skeleton-line ${index === lines - 1 ? "skeleton-line-short" : ""}`.trim()}
        />
      ))}
      <span className="sr-only">{label}</span>
    </div>
  );
}
