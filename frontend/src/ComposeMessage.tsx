import { useEffect, useRef, useState } from 'react';
import { Send, X } from 'lucide-react';
import { api, ApiError } from './api';

type Delivery = { status: 'sending' | 'sent' | 'unknown' };
export default function ComposeMessage({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [account, setAccount] = useState<{ available: boolean; sender: string | null } | null>(null);
  const [to, setTo] = useState(''), [cc, setCc] = useState(''), [bcc, setBcc] = useState('');
  const [subject, setSubject] = useState(''), [body, setBody] = useState('');
  const [confirm, setConfirm] = useState(false), [busy, setBusy] = useState(false);
  const [locked, setLocked] = useState(false), [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  const requestKey = useRef(crypto.randomUUID());
  const inFlight = useRef(false);
  const addresses = (text: string) => text.split(',').map(x => x.trim()).filter(Boolean);
  useEffect(() => {
    dialog.current?.showModal();
    api<{ available: boolean; sender: string | null }>('/dashboard/compose')
      .then(setAccount).catch(e => setError(e.message));
  }, []);
  function receipt(result: Delivery) {
    if (result.status === 'sent') { setSent(true); setError(''); }
    else setError('Sending is unconfirmed. Check Gmail Sent before composing this message again.');
  }
  async function send() {
    if (inFlight.current || locked) return;
    inFlight.current = true; setBusy(true); setLocked(true); setError('');
    try {
      receipt(await api<Delivery>('/dashboard/messages', { method: 'POST', body: JSON.stringify({
        request_key: requestKey.current, to: addresses(to), cc: addresses(cc), bcc: addresses(bcc), subject, body,
      }) }));
    } catch (e) {
      if (e instanceof ApiError && [422, 403].includes(e.status)) {
        setLocked(false); setConfirm(false); setError(e.message);
      } else {
        setError('Sending could not be confirmed. Check send status or Gmail Sent before composing it again.');
      }
    } finally { inFlight.current = false; setBusy(false); }
  }
  async function checkStatus() {
    setBusy(true);
    try { receipt(await api<Delivery>(`/dashboard/messages/${requestKey.current}`)); }
    catch { setError('No confirmed send receipt is available. Check Gmail Sent before composing it again.'); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="new-message panel" aria-labelledby="compose-title"
    onCancel={e => { if (busy) e.preventDefault(); }} onClose={onClose}>
    <div className="compose-heading"><h2 id="compose-title">Send a Message</h2>
      <button type="button" aria-label="Close composer" disabled={busy} onClick={onClose}><X size={20} /></button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {sent ? <div className="success" role="status">Message sent through {account?.sender}. You can find it in Gmail Sent.</div> : <>
      <p className="muted">{account?.available ? `From: ${account.sender}` : account ? 'This company has no connected sending mailbox.' : 'Loading sending mailbox…'}</p>
      <form onSubmit={e => { e.preventDefault(); setConfirm(true); setError(''); }}>
        <fieldset disabled={busy || locked || !account?.available}>
          <label>To<input type="email" multiple required value={to} onChange={e => { setTo(e.target.value); setConfirm(false); }} placeholder="recipient@example.com" /></label>
          <div className="compose-recipients">
            <label>CC<input type="email" multiple value={cc} onChange={e => { setCc(e.target.value); setConfirm(false); }} /></label>
            <label>BCC<input type="email" multiple value={bcc} onChange={e => { setBcc(e.target.value); setConfirm(false); }} /></label>
          </div>
          <small className="muted">Separate addresses with commas. BCC recipients are hidden from other recipients.</small>
          <label>Subject<input required maxLength={300} value={subject} onChange={e => { setSubject(e.target.value); setConfirm(false); }} /></label>
          <label>Body<textarea required maxLength={20000} rows={8} value={body} onChange={e => { setBody(e.target.value); setConfirm(false); }} /></label>
        </fieldset>
        {confirm && !locked && <div className="send-confirm" role="region" aria-label="Review recipients">
          <p>Send this email from {account?.sender}?</p>
          <p>To: {to}</p>{cc && <p>CC: {cc}</p>}{bcc && <p>BCC: {bcc}</p>}
          <button type="button" className="primary" onClick={send}>Confirm and send</button>
          <button type="button" className="secondary" onClick={() => setConfirm(false)}>Keep editing</button>
        </div>}
        {!confirm && !locked && <button className="primary" disabled={!account?.available || !subject.trim() || !body.trim()}><Send size={16} /> Review and send</button>}
        {busy && <p role="status">Checking delivery…</p>}
        {locked && !busy && <button type="button" className="secondary" onClick={checkStatus}>Check send status</button>}
      </form>
    </>}
  </dialog>;
}
