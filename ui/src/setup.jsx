import {ArrowLeft, CheckCircle, FilePdf, WarningCircle} from "@phosphor-icons/react";
import {AnimatePresence, motion} from "motion/react";
import {useState} from "react";
import {toast} from "sonner";
import {api, useStore} from "./lib.js";
import {Button, Field, Select, spring, Work} from "./parts.jsx";

const STEPS = ["You", "The work you want", "Your resume", "Keys"];
const encode = file => new Promise((done, fail) => { const r = new FileReader(); r.onload = () => done(String(r.result).split(",")[1]); r.onerror = fail; r.readAsDataURL(file); });

// The first page a new user sees. Everything stays on their computer.
export function Setup() {
  const s = useStore(), [step, setStep] = useState(0), [way, setWay] = useState(1);
  const [v, setV] = useState({first_name: "", last_name: "", email: "", phone: "", location: "", country: "", authorized: "", linkedin: "", github: "", school: "", degree: "", graduation: "", start_date: "", background: "", availability: "", goal: "", profession: "", job_types: [], level: "", cities: "", skills: "", remote: true, currency: ""});
  const [pay, setPay] = useState({}), [keys, setKeys] = useState({}), [pdf, setPdf] = useState(null), [resume, setResume] = useState(null);
  const set = part => setV(old => ({...old, ...part}));
  const text = (key, label, hint, more = {}) => <Field label={label} hint={hint}><input value={v[key]} onChange={e => set({[key]: e.target.value})} {...more} /></Field>;
  const move = to => { setWay(to > step ? 1 : -1); setStep(to); scrollTo(0, 0); };
  const next = () => { const need = {0: [["first_name", "first name"], ["last_name", "last name"], ["email", "email"], ["location", "city"], ["country", "country"], ["background", "sentence about you"]], 1: [["profession", "profession"]]}[step]?.find(([k]) => !v[k].trim()); if (need) throw new Error(`Add your ${need[1]}.`); if (step === 0 && (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.email.trim()) || /@example\.com$/i.test(v.email.trim()))) throw new Error("Check your email address."); move(step + 1); };
  const places = [...(v.remote ? ["remote"] : []), ...v.cities.split(",").map(c => c.trim()).filter(Boolean)];
  const money = v.currency || s.paid_in[v.country.trim().toLowerCase()] || s.currency;
  const read = async file => { if (!file) return; const id = toast.loading("Reading your resume"); try { const data = await encode(file); setPdf({name: file.name, data}); if (keys.GEMINI_API_KEY) await api("keys", {keys: {GEMINI_API_KEY: keys.GEMINI_API_KEY}}); const r = await api("read_resume", {pdf: data, first_name: v.first_name, last_name: v.last_name}); setResume(r); toast.success("Read. Check it below.", {id}); } catch { toast.dismiss(id); } };
  const finish = async () => {
    const r = await api("setup", {profile: {...v, currency: money}, sections: resume?.sections, pdf: pdf?.data, keys, minimum_by_place: Object.fromEntries(places.filter(p => Number(pay[p]) > 0).map(p => [p, Math.round(Number(pay[p]))]))});
    if (r.note) toast(r.note, {duration: 12000});
    toast.success("You are set up. Nothing is sent until you turn that on under Rules.", {duration: 9000}); await s.load(); s.go("home");
  };
  const lines = e => [[e.position, e.company, e.name, e.degree, e.area, e.institution].filter(Boolean).join(", "), [e.start_date, e.end_date, e.date].filter(Boolean).join(" to ")].filter(Boolean).join(" · ");
  const pages = [
    <><div className="two">{text("first_name", "First name", null, {autoFocus: true})}{text("last_name", "Last name")}{text("email", "Email", null, {type: "email"})}{text("phone", "Phone", "With the country code")}{text("location", "City")}
      <Field label="Country"><input list="countries" value={v.country} onChange={e => set({country: e.target.value})} /></Field><datalist id="countries">{s.countries.map(c => <option key={c} value={c} />)}</datalist></div>
      {text("authorized", "Countries you may work in", "Separate with commas. Empty means your own country. This answers visa questions, so be exact")}
      <Field label="About you, in a sentence or two" hint="The agent quotes this, so state only facts"><textarea rows={3} value={v.background} onChange={e => set({background: e.target.value})} /></Field>
      <div className="two">{text("linkedin", "LinkedIn", null, {placeholder: "https://linkedin.com/in/you"})}{text("github", "GitHub or website", null, {placeholder: "https://github.com/you"})}{text("school", "School or university")}{text("degree", "Degree")}{text("graduation", "Graduation year")}{text("start_date", "Earliest start date")}</div></>,
    <><Work v={v} set={set} /><Field label="Your goal" hint="In your own words. The agent reads this before every decision"><textarea rows={3} placeholder="What kind of work you want, where, and from when" value={v.goal} onChange={e => set({goal: e.target.value})} /></Field>
      {text("cities", "Cities you would work in", "Separate with commas. Leave empty for remote only")}<label className="tick"><input type="checkbox" checked={v.remote} onChange={e => set({remote: e.target.checked})} />Remote work too</label>
      {!!places.length && <div className="field"><div className="split-line"><b>Least pay a month</b><Select label="Currency" options={Object.entries(s.currencies).map(([c, sign]) => [c, `${c} (${sign.trim()})`])} value={money} set={currency => set({currency})} /></div><small>Leave empty for no limit</small>{places.map(p => <label key={p} className="pay"><span>{p}</span><input type="number" min={0} aria-label={`Least pay in ${p}`} value={pay[p] || ""} onChange={e => setPay({...pay, [p]: e.target.value})} /></label>)}</div>}
      {text("skills", "Your main skills", "Separate with commas, such as patient care, Figma or Excel")}{text("availability", "When and how much you can work", "Such as: I can start in June, full time")}</>,
    <>{!s.gemini && !keys.saved && <div className="field"><b>Gemini key</b><small>Google's model reads the resume. Your name and contact details are removed first. The key is free at aistudio.google.com/api-keys.</small><input type="password" autoComplete="off" aria-label="Gemini key" value={keys.GEMINI_API_KEY || ""} onChange={e => setKeys({...keys, GEMINI_API_KEY: e.target.value.trim()})} /></div>}
      <label className="drop"><FilePdf size={30} weight="light" /><b>{pdf ? pdf.name : "Choose your resume"}</b><small>PDF, up to 8 MB</small><input type="file" accept="application/pdf" onChange={e => read(e.target.files[0])} /></label>
      {resume && <div className="read"><h3>What the agent will use</h3><p>It never claims anything beyond this. Change details later in resume.yaml.</p>{["experience", "projects", "education"].map(k => resume.sections[k].map((e, i) => <article key={k + i}><b>{lines(e)}</b><ul>{e.highlights.map((h, n) => <li key={n}>{h}<button type="button" onClick={() => { const next = structuredClone(resume); next.sections[k][i].highlights.splice(n, 1); setResume(next); }}>Remove</button></li>)}</ul></article>))}
        {resume.sections.technical_skills.map((x, i) => <p key={i}><b>{x.label}:</b> {x.details}</p>)}{!!resume.dropped.length && <details><summary>Left out, because it did not match your PDF ({resume.dropped.length})</summary><ul>{resume.dropped.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}</div>}
      {!resume && <p>You can go on without this. Jobs are still found and scored, but documents cannot be tailored until resume.yaml is filled in.</p>}</>,
    <><p>All optional. They are saved in a private file on this computer and can be added later.</p>
      <Field label="Gmail address" hint="To find replies and email startups"><input type="email" value={keys.GMAIL_ADDRESS || ""} onChange={e => setKeys({...keys, GMAIL_ADDRESS: e.target.value.trim()})} /></Field><Field label="Gmail app password" hint="16 letters from myaccount.google.com/apppasswords. Never your normal password"><input type="password" autoComplete="off" value={keys.GMAIL_APP_PASSWORD || ""} onChange={e => setKeys({...keys, GMAIL_APP_PASSWORD: e.target.value.trim()})} /></Field>
      <Field label="Firecrawl key" hint="To search LinkedIn, Indeed and Wellfound, and to find people"><input type="password" autoComplete="off" value={keys.FIRECRAWL_API_KEY || ""} onChange={e => setKeys({...keys, FIRECRAWL_API_KEY: e.target.value.trim()})} /></Field>
      <ul className="checks">{s.checks.filter(c => c.needed && !/details/.test(c.name)).map(c => <li key={c.name}>{c.ok ? <CheckCircle size={20} weight="fill" className="yes" /> : <WarningCircle size={20} weight="fill" className="no" />}<span>{c.name}{c.help && <small>{c.help}</small>}</span></li>)}</ul></>,
  ];
  return <div className="setup"><header><h1>{step ? STEPS[step] : "Welcome. Let's set up your agent."}</h1><p>{step ? `Step ${step + 1} of ${STEPS.length}` : "It takes about five minutes, and everything stays on this computer. Nothing is sent to an employer until you allow it."}</p></header>
    <section className="card"><AnimatePresence mode="popLayout" custom={way} initial={false}><motion.div key={step} className="body" custom={way} initial={{opacity: 0, x: 40 * way}} animate={{opacity: 1, x: 0}} exit={{opacity: 0, transition: {duration: .08}}} transition={spring}>{pages[step]}</motion.div></AnimatePresence>
      <footer>{step < STEPS.length - 1 ? <Button kind="main" run={async () => next()}>Continue</Button> : <Button kind="main" run={finish}>Finish</Button>}{step > 0 && <Button icon={<ArrowLeft size={16} weight="bold" />} onClick={() => move(step - 1)}>Back</Button>}</footer></section></div>;
}
