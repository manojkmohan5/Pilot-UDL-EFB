/** On a manual's page: the open forms linked to that manual, such as Manual feedback, each with a
 * Fill in link. Shown only when there is one to fill in. When the forms cannot be loaded it shows
 * nothing either: the manual is still read as before, and the Forms page lists every form and says
 * what went wrong. */
import { Link } from "react-router-dom";

import "./forms.css";
import { names, useForms } from "./queries";

export function ManualForms({ docId }: { docId: string }) {
  const forms = useForms(docId);
  const open = (forms.data?.forms ?? []).filter((f) => f.can.fill.ok);
  if (open.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="manual-forms-heading">
      <div className="panel-head">
        <h2 id="manual-forms-heading" className="panel-title">
          Forms for this manual
        </h2>
        <Link className="btn btn-sm" to="/forms">
          All forms
        </Link>
      </div>
      <ul className="fm-manual">
        {open.map((f) => (
          <li key={f.id}>
            <span>
              <Link to={`/forms/${f.id}`}>Fill in {f.title}</Link>
              <span className="muted"> · sent to {names(f.recipients)}</span>
            </span>
            {f.description && <span className="muted">{f.description}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}
