/** Stands in for a screen until its workstream lands. Replace it; do not build on it. */
export function Placeholder({ title, workstream, summary }: { title: string; workstream: string; summary: string }) {
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">{workstream}</p>
        <h1>{title}</h1>
      </header>
      <section className="panel" aria-labelledby="placeholder-heading">
        <h2 id="placeholder-heading" className="panel-title">
          Being built
        </h2>
        <p className="panel-body">{summary}</p>
      </section>
    </div>
  );
}
