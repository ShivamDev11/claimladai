export default function SectionHeading({ id, eyebrow, title, children, className = "" }) {
  return (
    <div className={`section-heading ${className}`}>
      {eyebrow && <div className="eyebrow">{eyebrow}</div>}
      <h2 id={id}>{title}</h2>
      {children && <p>{children}</p>}
    </div>
  );
}
