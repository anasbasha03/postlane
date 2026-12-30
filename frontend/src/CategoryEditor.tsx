import { useState } from "react";
import { api, Category } from "./api";
export default function CategoryEditor({
  category: c,
  admin,
  onChange,
}: {
  category: Category;
  admin: boolean;
  onChange: () => void;
}) {
  const [editing, setEditing] = useState(false),
    [name, setName] = useState(c.name),
    [description, setDescription] = useState(c.description),
    [fields, setFields] = useState(c.extraction_fields.join(", ")),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function change(method: string, suffix = "", body?: unknown) {
    setBusy(true);
    setError("");
    try {
      await api("/dashboard/categories/" + c.id + suffix, {
        method,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      setEditing(false);
      onChange();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="rule">
      <strong>
        {c.name}
        {c.archived_at ? " · Archived" : ""}
      </strong>
      {c.description && <p>{c.description}</p>}
      <div className="tags">
        {c.extraction_fields.map((f) => (
          <span key={f}>{f}</span>
        ))}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {c.system_role && <span className="tag">Gmail-managed</span>}
      {admin && !c.system_role && (
        <>
          <div className="category-actions">
            <button disabled={busy} onClick={() => setEditing(!editing)}>
              Edit
            </button>
            <button
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    c.archived_at
                      ? "Restore this category for future analysis?"
                      : "Archive this category? Existing emails and history will remain.",
                  )
                )
                  change("POST", "/archive", { archived: !c.archived_at });
              }}
            >
              {c.archived_at ? "Restore" : "Archive"}
            </button>
            <button
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    "Delete this unused category? Categories with any email or AI history cannot be deleted.",
                  )
                )
                  change("DELETE");
              }}
            >
              Delete unused
            </button>
          </div>
          {editing && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                change("PUT", "", {
                  name,
                  description,
                  extraction_fields: fields
                    .split(",")
                    .map((f) => f.trim())
                    .filter(Boolean),
                });
              }}
            >
              <label>
                Category name
                <input
                  required
                  maxLength={100}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <label>
                Classification instructions
                <textarea
                  maxLength={3000}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </label>
              <label>
                Extraction fields
                <input
                  value={fields}
                  onChange={(e) => setFields(e.target.value)}
                />
              </label>
              <button className="primary" disabled={busy}>
                Save category
              </button>
              <button type="button" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </form>
          )}
        </>
      )}
    </div>
  );
}
