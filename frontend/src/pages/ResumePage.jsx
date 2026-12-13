import { useState } from 'react'
import { downloadFile, fmtDate, request } from '../lib/api'
import { Field, PageTitle, Empty } from '../components/ui'
import { UploadSimple, Trash } from '../components/icons'

export default function ResumePage({ track, resumes, roles, onRefresh, onError, notify }) {
  const [file, setFile] = useState(null)
  const [roleId, setRoleId] = useState('')
  const [busy, setBusy] = useState(false)
  const [analysis, setAnalysis] = useState(null)
  const shown = analysis || resumes.find(r => r.is_active)?.analysis
  const upload = async e => { e.preventDefault(); if (!file) return; setBusy(true); onError(''); try { const data = new FormData(); data.append('file', file); await request('/resumes', { method: 'POST', body: data }); setFile(null); e.target.reset(); await onRefresh(); notify('CV uploaded and processed.') } catch (err) { onError(err.message) } finally { setBusy(false) } }
  const analyze = async id => { if (!roleId) return; setBusy(true); onError(''); try { const data = new FormData(); data.append('job_role_id', roleId); const out = await track('Analysing your CV', progressId => request(`/resumes/${id}/analyze`, { method: 'POST', body: data, progressId })); setAnalysis(out.analysis); await onRefresh(); notify('CV analysis complete.') } catch (e) { onError(e.message) } finally { setBusy(false) } }
  const remove = async id => { if (!window.confirm('Delete this CV and its saved analysis? Past interview reports are kept.')) return; try { await request(`/resumes/${id}`, { method: 'DELETE' }); setAnalysis(null); await onRefresh(); notify('CV deleted.') } catch (e) { onError(e.message) } }
  const download = r => downloadFile(`/resumes/${r.id}/file`, r.file_name).catch(e => onError(e.message))
  return <><PageTitle eyebrow="YOUR EXPERIENCE, IN CONTEXT" title="CV analyzer" description="Review how your CV aligns with a role and find clear ways to strengthen it."/>
    <div className="resource-grid">
      <section className="panel"><div className="panel-heading"><div><h2>Upload a CV</h2><p>PDF or DOCX, up to 10 MB. Text based documents only.</p></div></div><form onSubmit={upload} className="upload-form"><label className="dropzone"><input type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" required onChange={e => setFile(e.target.files?.[0] || null)}/><UploadSimple className="upload-icon" size={26} aria-hidden="true"/><b>{file?.name || 'Choose a CV to upload'}</b><small>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB` : 'Click to browse · PDF or DOCX'}</small></label><button className="button primary full" disabled={busy || !file}>{busy ? 'Processing…' : 'Upload CV'}</button></form></section>
      <section className="panel"><div className="panel-heading"><div><h2>Match to a role</h2><p>Compare your experience with role requirements.</p></div></div><Field label="Target role"><select value={roleId} onChange={e => setRoleId(e.target.value)}><option value="">Choose a role</option>{roles.map(r => <option value={r.id} key={r.id}>{r.role_name}</option>)}</select></Field><p className="help-copy">Choose a role, then press Analyze on a CV below. The match score is the share of the role’s listed requirements your CV shows. Findings only use what is written in your CV.</p></section>
    </div>
    <section className="panel resource-list"><div className="panel-heading"><div><h2>Your CV versions</h2><p>{resumes.length} uploaded document{resumes.length === 1 ? '' : 's'}. Uploading a new CV makes it the current version.</p></div></div>
      {resumes.length ? resumes.map(r => <div className="resource-row" key={r.id}><span className="file-icon">{r.file_name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'DOC'}</span><div className="resource-info"><b>{r.file_name}</b><small>Uploaded {fmtDate(r.uploaded_at)} · {r.status}{r.skills?.length ? ` · ${r.skills.length} skills detected` : ''}</small></div><span className={`status ${r.is_active ? 'status-ready' : ''}`}>{r.is_active ? 'Current' : 'Previous version'}</span><button className="button secondary small-button" disabled={busy || !roleId} title={roleId ? 'Analyze against the selected role' : 'Choose a target role first'} onClick={() => analyze(r.id)}>{busy ? 'Analysing… (up to 2 min)' : 'Analyze'}</button><button className="button quiet small-button" onClick={() => download(r)} title="Download the original file">Download</button><button className="icon-button danger" aria-label={`Delete ${r.file_name}`} title="Delete CV" onClick={() => remove(r.id)}><Trash size={17} aria-hidden="true"/></button></div>) : <Empty title="No CV uploaded yet" text="Upload a PDF or DOCX to see role specific feedback."/>}
    </section>
    {shown && <AnalysisCard analysis={shown}/>}
  </>
}

const GROUPS = [['qualification', 'Qualifications'], ['skill', 'Skills shown'], ['experience', 'Experience'], ['strength', 'Role strengths']]

function AnalysisCard({ analysis }) {
  // Older analyses stored plain strings; newer ones store {text, evidence, category}.
  const findings = (analysis.strengths || []).map(item => typeof item === 'string' ? { text: item, evidence: '', category: 'strength' } : item)
  const grouped = GROUPS.map(([key, title]) => [title, findings.filter(f => (f.category || 'strength') === key)]).filter(([, list]) => list.length)
  const isAi = analysis.method === 'ai'
  const methodText = { ai: 'AI analysis: each finding quotes your CV', model: 'Trained model: requirements matched by meaning, with the CV line as evidence' }[analysis.method] || 'Rule-based analysis (keyword matching)'
  const fit = analysis.role_fit || {}
  return <section className="panel analysis-panel">
    <div className="panel-heading"><div><div className="eyebrow">ROLE MATCH · {fmtDate(analysis.created_at)}</div><h2>{analysis.role_name} · {analysis.match_score}% of requirements shown</h2><p><span className={`chip ${isAi || analysis.method === 'model' ? '' : 'muted-chip'}`}>{methodText}</span></p></div><span className="score-ring" aria-label={`Match score ${analysis.match_score} percent`}>{analysis.match_score}</span></div>
    {fit.categories?.length > 0 && <div className="role-fit">
      <h3>Closest job categories</h3>
      <p className="muted">Predicted by a classifier trained on 13,000 labelled CVs (ResumeAtlas). It shows which fields your CV reads like, not how good it is.</p>
      <ul className="fit-list">{fit.categories.map(c => <li key={c.category}><span>{c.category}</span><span className="fit-bar"><i style={{ width: `${Math.round(c.probability * 100)}%` }}/></span><b>{Math.round(c.probability * 100)}%</b></li>)}</ul>
      {fit.fit === null || fit.fit === undefined ? <p className="muted">This role has no matching category in the training data, so no role-fit estimate is given.</p> : <p>Fit with {analysis.role_name} categories ({fit.role_categories.join(', ')}): <b>{Math.round(fit.fit * 100)}%</b></p>}
    </div>}
    <div className="analysis-columns">
      {grouped.map(([title, list]) => <div key={title}><h3>{title}</h3><ul>{list.map((f, i) => <li key={i}>{f.text}{f.evidence && <q className="evidence">{f.evidence}</q>}</li>)}</ul></div>)}
      <div><h3>Missing or not yet shown</h3>{analysis.missing_skills?.length ? <ul>{analysis.missing_skills.map(s => <li key={s}>{s}</li>)}</ul> : <p className="muted">Every listed requirement appears in your CV.</p>}</div>
      <div><h3>Areas to improve</h3><ul>{(analysis.improvement_areas || []).map((item, i) => <li key={i}>{item}</li>)}</ul></div>
      <div><h3>Suggestions</h3><ul>{(analysis.suggestions || []).map((item, i) => <li key={i}>{item}</li>)}</ul></div>
      {analysis.profile_findings?.length > 0 && <div><h3>Profile consistency</h3><ul>{analysis.profile_findings.map((item, i) => <li key={i}>{item}</li>)}</ul></div>}
    </div>
    <div className="privacy-note">This review describes how your CV document presents your experience for one role. It is not a judgment of your ability or employability.</div>
  </section>
}
