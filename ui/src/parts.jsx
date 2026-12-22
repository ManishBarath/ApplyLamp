import * as Dialog from "@radix-ui/react-dialog";
import {CaretDown, CheckCircle, X} from "@phosphor-icons/react";
import {AnimatePresence, motion} from "motion/react";
import {useId, useState} from "react";
import {toast} from "sonner";

export const spring = {type: "spring", duration: .5, bounce: .12};

export function Button({run, kind = "", icon, children, ...rest}) {
  const [busy, setBusy] = useState(false);
  const click = run && (async () => {
    setBusy(true);
    try { await run(); } catch (e) { if (!e.told) toast.error(e.message); } finally { setBusy(false); }
  });
  return <button type="button" className={"btn " + kind} disabled={busy} aria-busy={busy || undefined} onClick={click} {...rest}>{icon}<span>{children}</span></button>;
}
export const Out = ({href, children, kind = "quiet", icon}) => href ? <a className={"btn " + kind} href={href} target="_blank" rel="noreferrer">{icon}<span>{children}</span></a> : null;

// One hue per company, so that a list can be scanned by colour as well as by name.
const HUES = [[24, 62], [200, 40], [160, 34], [350, 42], [44, 58], [218, 38], [182, 36], [8, 50], [96, 28]];
export function Mark({name, big}) {
  const text = (name || "?").replace(/[^\p{L}\p{N} ]/gu, "").trim() || "?";
  const [h, s] = HUES[[...text].reduce((n, c) => n + c.charCodeAt(0), 0) % HUES.length];
  return <span className={"mark" + (big ? " big" : "")} style={{"--h": h, "--s": s + "%"}} aria-hidden="true">{text[0].toUpperCase()}</span>;
}
export const Match = ({n}) => <span className={"match " + (n >= 75 ? "high" : n >= 50 ? "mid" : "low")} title={`Match ${n} of 100`}><i style={{"--n": n / 100}} /><b>{n}</b></span>;
export const Tag = ({tone = "", children}) => <span className={"tag " + tone}>{children}</span>;

export function Choice({options, value, set, label, name}) {
  const id = useId();
  return <div className="choice" role="radiogroup" aria-label={label}>{options.map(o => {
    const [v, text] = [o].flat().length > 1 ? o : [o, o];
    return <label key={v} className={v === value ? "on" : ""}><input type="radio" name={name || id} value={v} checked={v === value} onChange={() => set(v)} />{text}</label>;
  })}</div>;
}
// A sliding choice between a few views.
export function Tabs({options, value, set, label}) {
  const id = useId();
  return <div className="tabs" role="radiogroup" aria-label={label}>{options.map(([v, text, count]) =>
    <label key={v} className={v === value ? "on" : ""}><input type="radio" name={id} checked={v === value} onChange={() => set(v)} />
      {v === value && <motion.i layoutId={id} transition={spring} />}<span>{text}{count !== undefined && <small>{count}</small>}</span></label>)}</div>;
}
export const Select = ({options, value, set, label}) => <span className="select"><select aria-label={label} value={value} onChange={e => set(e.target.value)}>
  {options.map(o => { const [v, t] = [o].flat(); return <option key={v} value={v}>{t || v}</option>; })}</select><CaretDown size={14} weight="bold" /></span>;
export const Field = ({label, hint, children}) => <label className="field"><b>{label}</b>{hint && <small>{hint}</small>}{children}</label>;
export const Switch = ({label, hint, on, set}) => <label className="switch"><span><b>{label}</b><small>{hint}</small></span><input type="checkbox" role="switch" aria-label={label} checked={on} onChange={e => set(e.target.checked)} /><i /></label>;

export function Empty({title, children, action}) {
  return <div className="empty"><CheckCircle size={34} weight="light" /><h3>{title}</h3><p>{children}</p>{action}</div>;
}

export function Panel({open, close, title, children}) {
  return <Dialog.Root open={open} onOpenChange={o => !o && close()}><AnimatePresence>{open && <Dialog.Portal forceMount>
    <Dialog.Overlay asChild forceMount><motion.div className="veil" initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}} transition={{duration: .2}} /></Dialog.Overlay>
    <Dialog.Content asChild forceMount aria-describedby={undefined}><motion.section className="panel" initial={{x: "102%"}} animate={{x: 0}} exit={{x: "102%"}} transition={{type: "spring", duration: .45, bounce: 0}}>
      <header><Dialog.Title>{title}</Dialog.Title><Dialog.Close className="round" aria-label="Close"><X size={18} weight="bold" /></Dialog.Close></header>
      <div className="inside">{children}</div></motion.section></Dialog.Content>
  </Dialog.Portal>}</AnimatePresence></Dialog.Root>;
}
export function Ask({ask, close}) {
  const [text, setText] = useState("");
  const done = value => { close(value); setText(""); };
  return <Dialog.Root open={!!ask} onOpenChange={o => !o && done(false)}><AnimatePresence>{ask && <Dialog.Portal forceMount>
    <Dialog.Overlay asChild forceMount><motion.div className="veil top" initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}} transition={{duration: .15}} /></Dialog.Overlay>
    <Dialog.Content asChild forceMount aria-describedby={undefined}><motion.form className="ask" initial={{opacity: 0, scale: .96, x: "-50%", y: "-48%"}} animate={{opacity: 1, scale: 1, x: "-50%", y: "-50%"}} exit={{opacity: 0, scale: .98, x: "-50%", y: "-50%"}} transition={{type: "spring", duration: .3, bounce: 0}}
      onSubmit={e => { e.preventDefault(); done(ask.input ? text.trim() || false : true); }}>
      <Dialog.Title>{ask.title}</Dialog.Title>{ask.text && <p>{ask.text}</p>}
      {ask.input && <Field label={ask.input}><input required autoFocus value={text} onChange={e => setText(e.target.value)} /></Field>}
      <div className="acts"><button className="btn main"><span>{ask.action}</span></button><Button onClick={() => done(false)}>Cancel</Button></div></motion.form></Dialog.Content>
  </Dialog.Portal>}</AnimatePresence></Dialog.Root>;
}

// Profession, job types and level: the same questions at first run and under Rules.
const TYPES = ["internship", "contract", "part-time", "full-time"];
export const Work = ({v, set}) => <>
  <Field label="Your profession" hint="Such as nurse, graphic designer, accountant or web developer"><input value={v.profession} onChange={e => set({profession: e.target.value})} /></Field>
  <div className="field"><b>Job types</b><small>None ticked means internship, contract and part-time</small><div>{TYPES.map(t => <label key={t} className="tick" style={{marginRight: 16}}><input type="checkbox" checked={v.job_types.includes(t)} onChange={e => set({job_types: e.target.checked ? [...v.job_types, t] : v.job_types.filter(x => x !== t)})} />{t[0].toUpperCase() + t.slice(1)}</label>)}</div></div>
  <div className="split-line"><b>Experience level</b><Select label="Experience level" options={[["", "Entry (default)"], ["entry", "Entry"], ["mid", "Mid"], ["senior", "Senior"]]} value={v.level} set={level => set({level})} /></div>
</>;
