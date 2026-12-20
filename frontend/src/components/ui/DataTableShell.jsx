export default function DataTableShell({
  caption,
  columns = [],
  rows = [],
  emptyState,
}) {
  return (
    <div className="table-scroll" role="region" aria-label={caption || "Data table"} tabIndex={0}>
      <table className="data-table">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col" className={column.align === "right" ? "text-right" : ""}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length > 0 ? (
            rows.map((row) => (
              <tr key={row.id}>
                {columns.map((column) => (
                  <td
                    key={column.key}
                    className={column.align === "right" ? "text-right" : ""}
                  >
                    {row[column.key]}
                  </td>
                ))}
              </tr>
            ))
          ) : (
            <tr className="data-table-empty-row">
              <td colSpan={Math.max(columns.length, 1)}>{emptyState}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
