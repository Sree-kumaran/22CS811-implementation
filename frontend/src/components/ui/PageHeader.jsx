export default function PageHeader({ title, description, badge, actions }) {
  return (
    <div className="page-header">
      <div className="page-header-copy">
        {badge && <div className="page-header-badge">{badge}</div>}
        <h1 className="page-header-title">{title}</h1>
        {description && <p className="page-header-description">{description}</p>}
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </div>
  );
}
