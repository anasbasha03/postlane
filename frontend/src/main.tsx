import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Mail as MailIcon,
  Search,
  Inbox,
  ChevronRight,
  ArrowUpRight,
  Sparkles,
  ShieldCheck,
  Settings,
  LogOut,
  RefreshCw,
  Send,
  X,
  ChevronLeft,
  Check,
  CircleHelp,
  Plus,
  ArrowLeft,
} from "lucide-react";
import { api, ApiError, User, Overview, MailPage, Detail, Category } from "./api";
import "./style.css";
import "./themes.css";
import ThemeSwitch from "./ThemeSwitch";
import CategoryEditor from "./CategoryEditor";
import ComposeMessage from "./ComposeMessage";
import SystemSettings from "./SystemSettings";
import ReadableBody from "./ReadableBody";
import EmailBody from "./EmailBody";
import "./product.css";

const date = (value: string) =>
  new Date(value).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
  });
const time = (value: string) =>
  new Date(value).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
const senderName = (value: string) =>
  value.includes("<")
    ? value.split("<")[0].trim().replaceAll('"', "")
    : value.split("@")[0];
const initials = (value: string) =>
  senderName(value)
    .split(/[ ._-]/)
    .slice(0, 2)
    .map((v) => v[0])
    .join("")
    .toUpperCase();

function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [name, setName] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function login(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const result = await api<{ user: User; csrf_token: string }>(
        "/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ login_name: name, password }),
        },
      );
      sessionStorage.setItem("csrf", result.csrf_token);
      onLogin(result.user);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <ThemeSwitch />
      <section className="login-story">
        <div className="brand">
          <span className="brand-icon">
            <MailIcon size={23} />
          </span>
          postlane<span className="brand-dot">.</span>
        </div>
        <div>
          <div className="eyebrow">YOUR PERSONAL EMAIL WORKSPACE</div>
          <h1>
            Less inbox.
            <br />
            More possibilities.
          </h1>
          <p>
            Your applications, opportunities and updates.
            <br />
            Organized in one thoughtful workspace.
          </p>
          <div className="story-cards">
            <div>
              <Check size={16} /> Find the opportunities that matter
            </div>
            <div>
              <Check size={16} /> Reply without switching tabs
            </div>
            <div>
              <ShieldCheck size={16} /> Your inbox, under your control
            </div>
          </div>
        </div>
        <small>Postlane · Local edition</small>
      </section>
      <section className="login-form">
        <form onSubmit={login}>
          <span className="pill">WELCOME BACK</span>
          <h2>Your workday starts here.</h2>
          <p className="muted">Sign in to your Postlane workspace.</p>
          <label>
            Login name
            <input
              autoComplete="username"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Your login name"
            />
          </label>
          <label>
            Password
            <input
              autoComplete="current-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <button className="primary" disabled={busy}>
            {busy ? "Signing in…" : "Sign in to workspace"}
            <ArrowUpRight size={18} />
          </button>
          <div className="secure-note">
            <ShieldCheck size={16} /> Your private inbox.
          </div>
          <p className="login-help">
            Need a login? Open Postlane Login Setup on your desktop.
          </p>
        </form>
      </section>
    </div>
  );
}

function App() {
  const [composing, setComposing] = useState(false);
  const [period, setPeriod] = useState("today");
  const [system, setSystem] = useState(false);
  const [user, setUser] = useState<User | null>(null),
    [boot, setBoot] = useState(true),
    [overview, setOverview] = useState<Overview | null>(null),
    [page, setPage] = useState<MailPage | null>(null);
  const [view, setView] = useState("all"),
    [category, setCategory] = useState<number | null>(null),
    [query, setQuery] = useState(""),
    [search, setSearch] = useState(""),
    [pageNo, setPageNo] = useState(1);
  const [selected, setSelected] = useState<number | null>(null),
    [detail, setDetail] = useState<Detail | null>(null),
    [settings, setSettings] = useState(false),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState(""),
    [error, setError] = useState(""),
    [refresh, setRefresh] = useState(0);
  const [reply, setReply] = useState(""),
    [requestKey, setRequestKey] = useState(() => crypto.randomUUID()),
    [sendConfirm, setSendConfirm] = useState(false),
    [newName, setNewName] = useState(""),
    [description, setDescription] = useState(""),
    [fields, setFields] = useState("");
  useEffect(() => {
    if (!user) {
      setComposing(false);
      setSystem(false);
      setView("all");
      setCategory(null);
      setSelected(null);
      setSettings(false);
      setQuery("");
      setSearch("");
      setPageNo(1);
      setPeriod("today");
      setOverview(null);
      setPage(null);
      setDetail(null);
      setReply("");
      setNotice("");
    }
  }, [user]);
  useEffect(() => {
    const expire = () => {
      setUser(null);
      setOverview(null);
      setPage(null);
      setDetail(null);
      sessionStorage.removeItem("csrf");
    };
    window.addEventListener("session-expired", expire);
    api<User>("/auth/me")
      .then((current) => {
        if (sessionStorage.getItem("csrf")) setUser(current);
      })
      .catch(() => {})
      .finally(() => setBoot(false));
    return () => window.removeEventListener("session-expired", expire);
  }, []);
  useEffect(() => {
    const id = setTimeout(() => {
      setSearch(query);
      setPageNo(1);
    }, 250);
    return () => clearTimeout(id);
  }, [query]);
  useEffect(() => {
    if (!user) return;
    let active = true;
    setPage(null);
    const params = new URLSearchParams({
      q: search,
      page: String(pageNo),
      view,
      period,
      utc_offset_minutes: String(-new Date().getTimezoneOffset()),
    });
    if (category) params.set("category_id", String(category));
    api<{ overview: Overview; mail: MailPage }>(
      "/dashboard/workspace?" + params,
    )
      .then((v) => {
        if (active) {
          setOverview(v.overview);
          setPage(v.mail);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [user, view, category, search, pageNo, refresh, period]);
  useEffect(() => {
    setDetail(null);
    setReply("");
    setSendConfirm(false);
    setRequestKey(crypto.randomUUID());
    if (!selected || !user) return;
    let active = true;
    api<Detail>("/dashboard/emails/" + selected)
      .then(async (v) => {
        if (!active) return;
        setDetail(v);
        if (v.email.is_unread) {
          try {
            await api(`/dashboard/emails/${selected}/read`, {method:"POST"});
            if (active) setDetail(current => current ? {...current,email:{...current.email,is_unread:false}} : current);
            setPage(current => current ? {...current,items:current.items.map(m=>m.id===selected?{...m,is_unread:false}:m)} : current);
          } catch (e) {
            if (active) setError((e as Error).message);
          }
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [selected, user, refresh]);
  function navigate(nextView = "all", nextCategory: number | null = null) {
    setSystem(false);
    setView(nextView);
    setCategory(nextCategory);
    setSelected(null);
    setSettings(false);
    setPageNo(1);
    setError("");
  }
  async function action(work: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
      setNotice(success);
      setRefresh((v) => v + 1);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function sendReply() {
    if (!detail) return;
    const ok = await action(
      () =>
        api<{ status: string }>(`/dashboard/emails/${detail.email.id}/reply`, {
          method: "POST",
          body: JSON.stringify({ body: reply, request_key: requestKey }),
        }).then((r) => {
          if (r.status === "unknown" || r.status === "sending")
            throw new Error(
              "Delivery is unconfirmed. Check Gmail Sent before trying again.",
            );
        }),
      overview?.reply_mode === "simulation"
        ? "Reply saved as a simulation. No email was sent."
        : "Reply sent through the connected Gmail account.",
    );
    if (ok) {
      setReply("");
      setSendConfirm(false);
      setRequestKey(crypto.randomUUID());
    }
  }
  if (boot)
    return (
      <div className="boot">
        <MailIcon /> Opening your workspace…
      </div>
    );
  if (!user)
    return (
      <Login
        onLogin={(u) => {
          setError("");
          setUser(u);
        }}
      />
    );
  const title = system ? "Mailbox settings" : settings
    ? "Workspace settings"
    : category
      ? overview?.categories.find((c) => c.id === category)?.name
      : view === "review"
        ? "Needs review"
        : view === "pending"
          ? "Not analyzed yet"
          : "All messages";
  const activeCategories=(overview?.categories||[]).filter(c=>!c.archived_at);
  const previousCategories=(overview?.categories||[]).filter(c=>c.archived_at);
  const categoryButton=(item:Category,index:number)=>(
    <button key={item.id} onClick={()=>navigate('all',item.id)} className={category===item.id&&!settings&&!system?'active':''}>
      <span className={'category-dot dot-'+index%5}/><span className="category-name">{item.name}</span><span>{item.count}</span>
    </button>
  );
  return (
    <div className="shell">
      {composing && <ComposeMessage key={user.id} onClose={() => setComposing(false)} />}
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-icon">
            <MailIcon size={22} />
          </span>
          postlane<span className="brand-dot">.</span>
        </div>
        <div className="workspace">
          <span className="workspace-avatar">
            {overview ? initials(overview.company.name) : "AI"}
          </span>
          <div>
            <strong>{overview?.company.name || "Your workspace"}</strong>
            <small>Personal inbox</small>
          </div>
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav>
          <button onClick={() => setComposing(true)}>
            <Send size={18} /> Send a Message
          </button>
          <button
            className={view === "all" && !category && !settings && !system ? "active" : ""}
            onClick={() => navigate()}
          >
            <Inbox size={18} />
            All messages<span>{overview?.counts.total || 0}</span>
          </button>
          <button
            className={view === "review" && !settings && !system ? "active" : ""}
            onClick={() => navigate("review")}
          >
            <CircleHelp size={18} />
            Needs review
            <span className="amber-count">
              {overview?.counts.needs_review || 0}
            </span>
          </button>
          <button
            className={view === "pending" && !settings && !system ? "active" : ""}
            onClick={() => navigate("pending")}
          >
            <Sparkles size={18} />
            Not analyzed yet<span>{overview?.counts.pending || 0}</span>
          </button>
        </nav>
        <div className="nav-label category-label">
          CATEGORIES
          <button
            title="Manage categories"
            onClick={() => {
              setSettings(true);
              setSystem(false);
              setSelected(null);
            }}
          >
            <Plus size={16} />
          </button>
        </div>
        <nav className="category-nav">
          {[...activeCategories.filter(c=>c.system_role!=='spam'),...activeCategories.filter(c=>c.system_role==='spam')].map(categoryButton)}
        </nav>
        {previousCategories.length>0&&<details className="previous-categories"><summary>Previous categories</summary>
          <nav className="category-nav">{previousCategories.map(categoryButton)}</nav>
        </details>}
        <div className="sidebar-bottom">
          {["owner","admin"].includes(user.role) && <button className={"settings-link"+(system?" active":"")} onClick={()=>{setSystem(true);setSettings(false);setSelected(null);}}><ShieldCheck size={18}/>Mailbox settings</button>}
          <div className="private-card">
            <ShieldCheck size={19} />
            <div>
              <strong>Private by design</strong>
              <small>Your email stays private</small>
            </div>
          </div>
          <button
            className={"settings-link"+(settings?" active":"")}
            onClick={() => {
              setSettings(true);
              setSystem(false);
              setSelected(null);
            }}
          >
            <Settings size={18} />
            Workspace settings
          </button>
          <div className="profile">
            <span className="user-avatar">{initials(user.name)}</span>
            <div>
              <strong>{user.name}</strong>
              <small>{user.role}</small>
            </div>
            <button
              title="Sign out"
              aria-label="Sign out"
              onClick={async () => {
                if (
                  await action(
                    () => api("/auth/logout", { method: "POST" }),
                    "Signed out",
                  )
                ) {
                  sessionStorage.removeItem("csrf");
                  setUser(null);
                  setSelected(null);
                }
              }}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <ThemeSwitch />
          <span>
            Workspace <ChevronRight size={14} /> <strong>{title}</strong>
          </span>
          <div>
            {overview?.demo && <span className="local-badge">Demo workspace</span>}
          </div>
        </header>
        <div className="content">
          <div className="page-heading">
            <div>
              <h1>{title}</h1>
            </div>
            <button
              className="secondary"
              onClick={() => {
                setRefresh((v) => v + 1);
                setNotice("");
              }}
            >
              <RefreshCw size={16} />
              Refresh
            </button>
          </div>
          {error && (
            <div className="error banner" role="alert">
              {error}
              <button aria-label="Dismiss error" onClick={() => setError("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div className="success banner" role="status">
              {notice}
              <button
                aria-label="Dismiss notification"
                onClick={() => setNotice("")}
              >
                <X size={16} />
              </button>
            </div>
          )}
          {system ? <SystemSettings key={refresh}/> : settings ? (
            <div className="settings-grid">
              <section className="panel">
                <h2>Your categories</h2>
                {activeCategories.map((c) => (
                  <CategoryEditor
                    key={c.id}
                    category={c}
                    admin={["owner", "admin"].includes(user.role)}
                    onChange={() => setRefresh((v) => v + 1)}
                  />
                ))}
                {previousCategories.length>0&&<details className="archived-rules"><summary>Archived categories</summary>
                  {previousCategories.map(c=><CategoryEditor key={c.id} category={c} admin={["owner","admin"].includes(user.role)} onChange={()=>setRefresh(v=>v+1)}/>)}
                </details>}
              </section>
              <div>
                <section className="panel">
                  <h2>Add a category</h2>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (
                        await action(
                          () =>
                            api("/dashboard/categories", {
                              method: "POST",
                              body: JSON.stringify({
                                name: newName,
                                description,
                                extraction_fields: fields
                                  .split(",")
                                  .map((v) => v.trim())
                                  .filter(Boolean),
                              }),
                            }),
                          "Category added.",
                        )
                      ) {
                        setNewName("");
                        setDescription("");
                        setFields("");
                      }
                    }}
                  >
                    <label>
                      Name
                      <input
                        required
                        maxLength={100}
                        value={newName}
                        onChange={(e) => setNewName(e.target.value)}
                        placeholder="e.g. Interview invitations"
                      />
                    </label>
                    <label>
                      How should AI recognize it?
                      <textarea
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                        placeholder="Describe what belongs in this category."
                      />
                    </label>
                    <label>
                      Fields to extract
                      <input
                        value={fields}
                        onChange={(e) => setFields(e.target.value)}
                        placeholder="job_title, company, location"
                      />
                    </label>
                    <button
                      className="primary"
                      disabled={busy || !["owner", "admin"].includes(user.role)}
                    >
                      <Plus size={16} />
                      Add category
                    </button>
                  </form>
                </section>
              </div>
            </div>
          ) : (
            <>
              <div className="stats">
                <div>
                  <div className="stats-header">
                    <span>Total messages</span>
                    <select id="mail-period" aria-label="Messages from" value={period} onChange={e=>{setPeriod(e.target.value);setPageNo(1);setSelected(null);}}>
                      <option value="today">Today</option>
                      <option value="week">This week</option>
                      <option value="month">This month</option>
                      <option value="lifetime">Lifetime</option>
                    </select>
                  </div>
                  <strong>{overview?.counts.total || 0}</strong>
                </div>
                <div>
                  <div className="stats-header"><span>Organized</span></div>
                  <strong>
                    {overview?.counts.categorized || 0}
                    <span className="mini-icon">
                      <Check size={19} />
                    </span>
                  </strong>
                </div>
                <div>
                  <div className="stats-header"><span>Needs your attention</span></div>
                  <strong>
                    {overview?.counts.needs_review || 0}
                    <span className="mini-icon amber">
                      <CircleHelp size={19} />
                    </span>
                  </strong>
                </div>
              </div>
              <div className={"mail-layout " + (selected ? "with-reader" : "")}>
                <section className="mail-panel">
                  <div className="mail-tools">
                    <div className="search">
                      <Search size={18} />
                      <input
                        aria-label="Search emails"
                        placeholder="Search sender, subject or email content…"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                      />
                      {query && (
                        <button
                          aria-label="Clear search"
                          onClick={() => setQuery("")}
                        >
                          <X size={15} />
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="list-caption">
                    <span>{page?.total ?? "…"} messages</span>
                    <span>Newest first</span>
                  </div>
                  {!page ? (
                    <div className="empty">Loading your messages…</div>
                  ) : page.items.length === 0 ? (
                    <div className="empty">
                      <Inbox size={36} />
                      <h3>No messages here yet</h3>
                      <p>Try another category or clear your search.</p>
                    </div>
                  ) : (
                    page.items.map((m) => (
                      <button
                        className={
                          "mail-row " + (selected === m.id ? "selected " : "") + (m.is_unread ? "unread" : "")
                        }
                        key={m.id}
                        aria-label={`${m.is_unread ? 'Unread: ' : ''}${m.subject}`}
                        onClick={() => setSelected(m.id)}
                      >
                        <span className={"sender-avatar color-" + (m.id % 4)}>
                          {initials(m.sender)}
                        </span>
                        <div className="mail-copy">
                          <div className="mail-meta">
                            <strong>{senderName(m.sender)}</strong>
                            <time>{date(m.received_at)}</time>
                          </div>
                          <h3>{m.subject || "(No subject)"}</h3>
                          <p>{m.preview.replace(/<[^>]*>/g, " ")}</p>
                          <div className="mail-tags">
                            <span className="tag">
                              {m.is_sample ? "Sample email" : "Gmail email"}
                            </span>
                            <span
                              className={
                                "tag " +
                                (m.classification_status === "needs_review"
                                  ? "tag-amber"
                                  : "")
                              }
                            >
                              {m.category ||
                                (m.classification_status === "needs_review"
                                  ? "Needs review"
                                  : "Uncategorized")}
                            </span>
                            {m.classification_status === "classified" && (
                              <span className="ai-label">
                                <Sparkles size={11} />
                                {m.is_sample
                                  ? "Sample classification"
                                  : "AI organized"}
                              </span>
                            )}
                            {m.classification_status === "reviewed" && (
                              <span className="ai-label">
                                <Check size={11} />
                                Reviewed
                              </span>
                            )}
                            {m.provider_spam && <span className="ai-label">Provider Spam</span>}
                            {m.is_unread && <span className="unread-label">Unread</span>}
                          </div>
                        </div>
                        <ChevronRight className="row-chevron" size={15} />
                      </button>
                    ))
                  )}
                  <div className="pagination">
                    <span>
                      Page {pageNo} of{" "}
                      {Math.max(1, Math.ceil((page?.total || 0) / 20))}
                    </span>
                    <div>
                      <button
                        aria-label="Previous page"
                        disabled={pageNo === 1}
                        onClick={() => setPageNo((v) => v - 1)}
                      >
                        <ChevronLeft size={17} />
                      </button>
                      <button
                        aria-label="Next page"
                        disabled={!page || pageNo * 20 >= page.total}
                        onClick={() => setPageNo((v) => v + 1)}
                      >
                        <ChevronRight size={17} />
                      </button>
                    </div>
                  </div>
                </section>
                {selected && (
                  <section className="reader">
                    <div className="reader-toolbar">
                      <button onClick={() => setSelected(null)}>
                        <ArrowLeft size={17} />
                        Back to inbox
                      </button>
                      <span>
                        <ShieldCheck size={14} /> Company private
                      </span>
                    </div>
                    {!detail ? (
                      <div className="empty">Opening email…</div>
                    ) : (
                      <>
                        <div className="reader-heading">
                          <span className="eyebrow">EMAIL DETAILS</span>
                          <h2>{detail.email.subject || "(No subject)"}</h2>
                          <div className="from">
                            <span className="sender-avatar">
                              {initials(detail.email.sender)}
                            </span>
                            <div>
                              <strong>{detail.email.sender}</strong>
                              <small>
                                To {detail.email.account_address} ·{" "}
                                {time(detail.email.received_at)}
                              </small>
                            </div>
                          </div>
                        </div>
                        <div className="interpretation">
                          {detail.email.provider_spam && <p className="provider-note">Marked as Spam in Gmail.</p>}
                          <div className="interpretation-top">
                            <strong>
                              <Sparkles size={16} />
                              Email intelligence
                            </strong>
                            <button
                              disabled={
                                busy || !overview?.classification_connected || detail.email.provider_spam
                              }
                              title={
                                overview?.classification_connected
                                  ? "Analyze this email again using its conversation"
                                  : "AI connection unavailable"
                              }
                              onClick={() => {
                                if (!confirm("Analyze this email once? This uses Anthropic API credits, including when analyzing an older email again.")) return;
                                action(
                                  () =>
                                    api(
                                      `/dashboard/emails/${selected}/classify`,
                                      { method: "POST" },
                                    ),
                                  "Analysis completed.",
                                );
                              }}
                            >
                              {busy ? "Working…" : "Analyze again"}
                              <ArrowUpRight size={13} />
                            </button>
                          </div>
                          <p>
                            {detail.interpretation
                              ? `Suggested: ${detail.interpretation.category} · ${detail.interpretation.classification_status.replace("_", " ")}`
                              : "This email has not been analyzed yet."}
                          </p>
                          {detail.interpretation && (
                            <dl>
                              {Object.entries(
                                detail.interpretation.extracted_data,
                              ).map(([key, value]) => (
                                <div key={key}>
                                  <dt>{key.replaceAll("_", " ")}</dt>
                                  <dd>
                                    {value === null || value === ""
                                      ? "Not provided"
                                      : typeof value === "object"
                                        ? JSON.stringify(value)
                                        : String(value)}
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          )}
                          {busy && <p role="status">Working — please wait…</p>}
                          {detail.email.category_id && (
                            <p>
                              Reviewed
                            </p>
                          )}
                          {detail.interpretation &&
                            !detail.email.category_id && !detail.email.provider_spam &&
                            overview?.categories.some(
                              (c) =>
                                c.id === detail.interpretation?.category_id &&
                                !c.archived_at && c.system_role !== 'spam',
                            ) && (
                              <button
                                className="primary"
                                disabled={busy}
                                onClick={() =>
                                  action(
                                    () =>
                                      api(
                                        `/dashboard/emails/${selected}/category`,
                                        {
                                          method: "POST",
                                          body: JSON.stringify({
                                            category_id:
                                              detail.interpretation!
                                                .category_id,
                                          }),
                                        },
                                      ),
                                    "Suggested category confirmed.",
                                  )
                                }
                              >
                                Confirm suggested category
                              </button>
                            )}
                          <div className="assign">
                            <label htmlFor="assign-category">
                              Confirm or change category
                            </label>
                            <select
                              id="assign-category"
                              value={detail.email.category_id || ""}
                              onChange={(e) => {
                                if (e.target.value)
                                  action(
                                    () =>
                                      api(
                                        `/dashboard/emails/${selected}/category`,
                                        {
                                          method: "POST",
                                          body: JSON.stringify({
                                            category_id: Number(e.target.value),
                                          }),
                                        },
                                      ),
                                    "Category updated.",
                                  );
                              }}
                              disabled={busy || detail.email.provider_spam}
                            >
                              <option value="">Choose category…</option>
                              {overview?.categories
                                .filter((c) => !c.archived_at && c.system_role !== 'spam')
                                .map((c) => (
                                  <option key={c.id} value={c.id}>
                                    {c.name}
                                  </option>
                                ))}
                            </select>
                          </div>
                        </div>
                        {detail.email.gmail_message_id.startsWith("demo-") && (
                          <p className="sample-note">
                            Sample email — replies disabled.
                          </p>
                        )}
                        <article className="email-body">
                          {detail.email.recipients?.cc?.length ? <p className="recipient-meta">CC: {detail.email.recipients.cc.join(', ')}</p> : null}
                          <EmailBody key={detail.email.id} emailId={detail.email.id} text={detail.email.body} html={detail.email.body_html}/>
                        </article>
                        {!!detail.attachments?.length && <section className="attachment-list"><h3>Attachments</h3>{detail.attachments.map((a,i)=><div key={i}><strong>{a.filename}</strong><span>{Math.ceil(a.size/1024)} KB · {a.mime_type}</span></div>)}<small>Files remain in Gmail. Open the original email to download them.</small></section>}
                        {detail.thread.length > 1 && (
                          <details className="conversation">
                            <summary>
                              Conversation · {detail.thread.length} messages
                            </summary>
                            {detail.thread
                              .filter((t) => t.id !== detail.email.id)
                              .map((t) => (
                                <article key={t.id}>
                                  <strong>{t.sender}</strong>
                                  <small>{time(t.received_at)}</small>
                                  <pre><ReadableBody text={t.body}/></pre>
                                </article>
                              ))}
                          </details>
                        )}
                        {detail.replies.map((r) => (
                          <div key={r.id} className="reply-history">
                            <div>
                              <strong>You → {r.recipient}</strong>
                              <span className="tag">
                                {r.status === "simulated"
                                  ? "SIMULATION"
                                  : r.status}
                              </span>
                            </div>
                            <p>{r.body}</p>
                            <small>{time(r.created_at)}</small>
                          </div>
                        ))}
                        <div className="compose">
                          <h3>
                            <Send size={16} />
                            Reply to {senderName(detail.email.sender)}
                          </h3>
                          <textarea
                            aria-label="Reply message"
                            placeholder="Write your reply…"
                            value={reply}
                            onChange={(e) => {
                              setReply(e.target.value);
                              setSendConfirm(false);
                              setRequestKey(crypto.randomUUID());
                            }}
                          />
                          <div className="compose-footer">
                            <small>
                              {overview?.reply_mode === "simulation"
                                ? "Demo simulation — no email will be sent."
                                : overview?.reply_mode === "n8n"
                                  ? "Sends through your connected Gmail account."
                                  : "Connect the Gmail reply workflow to enable sending."}
                            </small>
                            <button
                              className="primary"
                              disabled={
                                busy ||
                                !detail.can_reply ||
                                !reply.trim() ||
                                !["n8n", "simulation"].includes(
                                  overview?.reply_mode || "",
                                )
                              }
                              onClick={() => setSendConfirm(true)}
                            >
                              <Send size={15} />{" "}
                              {overview?.reply_mode === "simulation"
                                ? "Simulate reply"
                                : "Send reply"}
                            </button>
                          </div>
                          {sendConfirm && (
                            <div className="send-confirm">
                              <p>
                                {overview?.reply_mode === "simulation"
                                  ? "Save this simulated reply?"
                                  : `Send this reply to ${detail.email.sender}?`}
                              </p>
                              <button
                                className="secondary"
                                onClick={() => setSendConfirm(false)}
                              >
                                Cancel
                              </button>
                              <button
                                className="primary"
                                disabled={busy}
                                onClick={sendReply}
                              >
                                {busy ? "Sending…" : "Confirm"}
                              </button>
                            </div>
                          )}
                        </div>
                      </>
                    )}
                  </section>
                )}
              </div>
            </>
          )}
          <footer className="footer">
            <span>Postlane</span>
            <span>
              <ShieldCheck size={13} />
              Your inbox. Your conversations.
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
