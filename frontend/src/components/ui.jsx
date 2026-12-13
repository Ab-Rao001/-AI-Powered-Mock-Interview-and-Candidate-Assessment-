export function Field({ label, children, hint }) { return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label> }

export function PageTitle({ eyebrow, title, description, action }) { return <div className="page-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</div> }

export function Empty({ icon: Icon, title, text, action }) { return <div className="empty">{Icon && <Icon className="empty-icon" size={28} aria-hidden="true"/>}<h3>{title}</h3><p>{text}</p>{action}</div> }

export function Toggle({ label, description, checked, onChange }) { return <label className="toggle-row"><span><b>{label}</b><small>{description}</small></span><input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)}/><i/></label> }
