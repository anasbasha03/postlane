import { useEffect, useState } from 'react';
import { Mail, Sparkles } from 'lucide-react';
import { api } from './api';

type Status = {backend:string;database:string;n8n:string;anthropic_configured:boolean;ai_processing_paused?:boolean;worker:null|{alive:boolean;heartbeat:string};n8n_editor:string;
 automatic_ai_since?:string|null;automatic_ai_pending?:number;ai_pause_reason?:string|null;
 accounts:{id:number;email_address:string;enabled:boolean;initial_since:string;last_success_at:string|null;connection_status:string|null;last_error:string|null}[];
 jobs:{kind:string;status:string;count:number}[];failures:{id:number;kind:string;status:string;attempts:number;last_error:string;automatic_eligible?:boolean}[]};

const taskName=(kind:string)=>kind==='classify'?'Email analysis':kind==='ingest'?'Mailbox import':'Processing';
const jobLabels:Record<string,string>={done:'Completed',pending:'Queued',running:'Processing',failed:'Failed'};
const connectionLabels:Record<string,string>={connected:'Connected',reconnect_needed:'Needs reconnection',connecting:'Connecting'};
const statusName=(status:string)=>jobLabels[status]||status;
const connectionName=(status:string|null)=>connectionLabels[status||'']||'Pending';

export default function SystemSettings(){
 const [state,setState]=useState<Status|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
 const [address,setAddress]=useState(''),[mode,setMode]=useState('new'),[days,setDays]=useState(7),[since,setSince]=useState('');
 async function load(){try{setState(await api<Status>('/dashboard/system'));setError('');}catch(e){setError((e as Error).message);}}
 useEffect(()=>{load();const timer=setInterval(load,30000);return()=>clearInterval(timer);},[]);
 async function action(path:string,payload?:unknown,success='Saved.'){
  setBusy(true);setError('');setNotice('');
  try{await api(path,{method:'POST',body:payload?JSON.stringify(payload):undefined});setNotice(success);await load();}
  catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 const payload=(mailbox=address)=>({email_address:mailbox,mode,days,since:mode==='since'&&since?new Date(since).toISOString():null});
 // Completed/cleared jobs retain audit history but are not current failures.
 const failures=state?.failures.filter(job=>job.status!=='done')||[];
 const currentFailures=failures.filter(job=>job.automatic_eligible!==false);
 const historicalFailures=failures.filter(job=>job.automatic_eligible===false);

 return <div className="operations">
  {error&&<p role="alert" className="error">{error}</p>}
  {notice&&<p role="status" className="success">{notice}</p>}
  {!state?<div className="skeleton" aria-label="Loading mailbox settings"/>:<>
   {(state.backend!=='online'||state.database!=='online'||state.n8n!=='online'||!state.worker?.alive)&&
    <p role="alert" className="error">Mailbox services need attention. Check Advanced settings.</p>}
   <div className="settings-grid">
    <section className="panel mailbox-settings"><h2><Mail size={20}/> Connected mailbox</h2>
     {state.accounts.length===0&&<p className="muted">No mailbox connected.</p>}
     {state.accounts.map(account=><div className="mailbox-card" key={account.id}>
      <div className="mailbox-heading"><strong>{account.email_address}</strong><span className="tag">{account.enabled?connectionName(account.connection_status):'Inactive'}</span></div>
      <p className="muted">Last synced: {account.last_success_at?new Date(account.last_success_at).toLocaleString():'Not yet synced'}</p>
      {account.last_error&&<p role="alert" className="error">{account.last_error}</p>}
      <button className="secondary" disabled={busy||!account.enabled} onClick={()=>action(`/dashboard/mailbox/${account.id}/sync`,undefined,'Sync requested.')}>Sync now</button>
     </div>)}
     <details className="mailbox-setup" open={state.accounts.length===0?true:undefined}>
      <summary>{state.accounts.length?'Connection settings':'Connect Gmail'}</summary>
      <form onSubmit={e=>{e.preventDefault();action('/dashboard/mailbox/connect',payload(),'Mailbox connected.');}}>
       <label>Gmail address<input type="email" required value={address} onChange={e=>setAddress(e.target.value)}/></label>
       <button className="primary" disabled={busy}>Verify and connect Gmail</button>
      </form>
      <details className="setup-help"><summary>Gmail authorization</summary>
       <p>Authorize Gmail in the connection settings, then verify the same address here.</p>
       <a href={state.n8n_editor} target="_blank" rel="noopener noreferrer">Open connection settings</a>
      </details>
     </details>
    </section>
    <section className="panel ai-settings"><h2><Sparkles size={20}/> AI processing</h2>
     <div className="ai-status"><span className="tag">{!state.anthropic_configured?'Setup required':state.ai_processing_paused?'Paused':'Active'}</span>
      <span className="muted">{state.automatic_ai_pending?`${state.automatic_ai_pending} ${state.automatic_ai_pending===1?'email':'emails'} waiting`:'No emails waiting'}</span>
     </div>
     {state.ai_processing_paused&&(state.ai_pause_reason||currentFailures.some(job=>job.kind==='classify'))&&<p role="alert" className="error">AI processing needs attention. Check Advanced settings.</p>}
     <button className="secondary" disabled={busy||(state.ai_processing_paused&&!state.anthropic_configured)}
      onClick={()=>action('/dashboard/ai/processing',{paused:!state.ai_processing_paused},state.ai_processing_paused?'AI processing resumed.':'AI processing paused.')}>
      {state.ai_processing_paused?'Resume AI processing':'Pause AI processing'}
     </button>
    </section>
   </div>
   <details className="panel diagnostics"><summary>Advanced settings</summary>
    <h3>Service status</h3>
    <dl className="service-status">{[['Application',state.backend],['Database',state.database],['Automation',state.n8n],['Mailbox sync',state.worker?.alive?'online':'not running']].map(([name,status])=>
     <div className="service-status-row" key={name}><dt>{name}</dt><dd className={status==='online'?'status-ok':'status-warning'}>{status}</dd></div>)}
    </dl>
    <h3>Email history</h3>
    <div className="history-controls">
     <label>Initial email history<select value={mode} onChange={e=>setMode(e.target.value)}><option value="new">New messages from now</option><option value="days">Last N days</option><option value="since">From a chosen date</option></select></label>
     {mode==='days'&&<label>Days<input type="number" min={1} max={3650} value={days} onChange={e=>setDays(Number(e.target.value))}/></label>}
     {mode==='since'&&<label>Start date<input type="datetime-local" required value={since} onChange={e=>setSince(e.target.value)}/></label>}
    </div>
    {state.accounts.map(account=><div className="history-account" key={account.id}><span>{account.email_address}</span>
     <button className="secondary" disabled={busy||!account.enabled||mode==='since'&&!since} onClick={()=>{
      if(confirm('Rescan this email history? Existing emails will be preserved.'))action(`/dashboard/mailbox/${account.id}/rescan`,payload(account.email_address),'History scan requested.');
     }}>Rescan chosen history</button></div>)}
    <h3>Processing activity</h3>
    <div className="queue-counts">{state.jobs.map(job=><span className="tag" key={job.kind+job.status}>{taskName(job.kind)} · {statusName(job.status)}: {job.count}</span>)}</div>
    {state.automatic_ai_since&&<p className="muted">Automatic analysis from {new Date(state.automatic_ai_since).toLocaleString()}.</p>}
    {state.ai_processing_paused&&state.ai_pause_reason&&<p className="error">{state.ai_pause_reason}</p>}
    {currentFailures.map(job=><div className="job-error" key={job.id}><strong>{taskName(job.kind)} · Attempt {job.attempts}</strong><p>{job.last_error}</p>
     <button className="secondary" disabled={busy||job.status==='running'} onClick={()=>{
      if(job.kind!=='classify'||confirm('Retry this analysis? This is a new paid attempt.'))action(`/dashboard/jobs/${job.id}/retry`,undefined,'Retry requested.');
     }}>Retry processing</button></div>)}
    {historicalFailures.length>0&&<details className="held-jobs"><summary>Earlier processing failures (held)</summary>
     {historicalFailures.map(job=><div className="job-error" key={job.id}><strong>{taskName(job.kind)} · {job.attempts} previous attempts</strong><p>{job.last_error}</p></div>)}
    </details>}
   </details>
  </>}
 </div>;
}
