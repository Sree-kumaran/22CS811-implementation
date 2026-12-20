export default function SectionCard({
  id,
  title,
  subtitle,
  action,
  children,
  className = "",
  noBodyPadding = false,
}) {
  const headingId = id ? `${id}-heading` : undefined;

  return (
    <section
      className={`section-card ${className}`.trim()}
      aria-labelledby={title ? headingId : undefined}
    >
      {(title || action) && (
        <header className="section-card-header">
          <div className="section-card-headings">
            {title && (
              <h2 id={headingId} className="section-card-title">
                {title}
              </h2>
            )}
            {subtitle && <p className="section-card-subtitle">{subtitle}</p>}
          </div>
          {action && <div className="section-card-action">{action}</div>}
        </header>
      )}
      <div className={noBodyPadding ? "section-card-body-flush" : "section-card-body"}>
        {children}
      </div>
    </section>
  );
}
