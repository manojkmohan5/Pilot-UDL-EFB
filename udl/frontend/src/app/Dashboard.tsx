import { useQuery } from "@tanstack/react-query";
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from "framer-motion";
import { useEffect } from "react";
import { Link } from "react-router-dom";

import { api } from "./api";
import { EASE } from "./Hero";
import { Icon } from "./Icon";
import { usePageTitle } from "./pageTitle";
import { DOC_TYPE_LABEL, type Document } from "./types";

export const DOCUMENTS_KEY = ["documents"] as const;

export function useDocuments() {
  return useQuery({ queryKey: DOCUMENTS_KEY, queryFn: () => api<Document[]>("/api/documents/") });
}

/** Counts up to the number when it first shows. Screen readers, and anyone who asks for less
 * motion, get the number at once. */
function CountUp({ to }: { to: number }) {
  const reduce = useReducedMotion();
  const count = useMotionValue(reduce ? to : 0);
  const shown = useTransform(count, Math.round);
  useEffect(() => {
    if (reduce) {
      count.set(to);
      return;
    }
    const controls = animate(count, to, { duration: 0.9, ease: EASE });
    return () => controls.stop();
  }, [count, to, reduce]);
  return (
    <>
      <span className="sr-only">{to}</span>
      <motion.span aria-hidden="true">{shown}</motion.span>
    </>
  );
}

export function Dashboard() {
  usePageTitle("Dashboard");
  const documents = useDocuments();

  if (documents.isPending) {
    return (
      <p className="page-status" role="status">
        Loading documents…
      </p>
    );
  }
  if (documents.isError) {
    return (
      <p className="page-status" role="alert">
        Could not load documents: {documents.error.message}
      </p>
    );
  }

  const docs = documents.data;
  const revisions = docs.flatMap((d) => d.revisions);
  const count = (state: string) => revisions.filter((r) => r.state === state).length;
  const cards = [
    { label: "In force", value: count("in_force"), icon: "shield" },
    { label: "Scheduled", value: count("scheduled"), icon: "calendar" },
    { label: "In review", value: count("review"), icon: "review" },
    { label: "Drafts", value: count("draft"), icon: "doc" },
  ] as const;

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Overview</p>
        <h1>Dashboard</h1>
        <p className="lede">Every document, the revision pilots use today, and what is coming next.</p>
      </header>

      <ul className="cards" aria-label="Revision counts">
        {cards.map((card) => (
          <li className="card" key={card.label}>
            <span className="card-value">
              <CountUp to={card.value} />
            </span>
            <span className="card-label">{card.label}</span>
            <Icon name={card.icon} size={22} />
          </li>
        ))}
      </ul>

      <section className="panel" aria-labelledby="docs-heading">
        <div className="panel-head">
          <h2 id="docs-heading" className="panel-title">
            Documents
          </h2>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Document</th>
                <th scope="col">Type</th>
                <th scope="col">In force</th>
                <th scope="col">Next</th>
                <th scope="col">In progress</th>
                <th scope="col">Owner contact</th>
              </tr>
            </thead>
            <tbody>
              {docs.map((doc) => {
                const next = doc.upcoming[0];
                const inProgress = doc.revisions.filter((r) => ["draft", "review", "approved"].includes(r.state));
                return (
                  <tr key={doc.doc_id}>
                    <th scope="row">
                      <Link to={`/library/${doc.doc_id}`}>{doc.title}</Link>
                      <span className="mono muted block">{doc.doc_id}</span>
                    </th>
                    <td>{DOC_TYPE_LABEL[doc.doc_type]}</td>
                    <td>
                      {doc.in_force ? (
                        <>
                          {doc.in_force.label}
                          {doc.in_force.issue && <span className="muted block">{doc.in_force.issue}</span>}
                        </>
                      ) : (
                        "None"
                      )}
                    </td>
                    <td>
                      {next ? (
                        <>
                          {next.label} <span className="state" data-state="scheduled">Scheduled</span>
                          {next.issue && <span className="muted block">{next.issue}</span>}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {inProgress.length
                        ? inProgress.map((r) => (
                            <span key={r.id} className="block">
                              {r.label} <span className="state" data-state={r.state}>{r.state_label}</span>
                            </span>
                          ))
                        : "—"}
                    </td>
                    <td>{doc.owner_contact?.name ?? "Not set"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
