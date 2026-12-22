import {Briefcase, House, MagnifyingGlass, Moon, PaperPlaneTilt, Pause, Play, Scales, SlidersHorizontal, Sun, UsersThree} from "@phosphor-icons/react";
import {Command} from "cmdk";
import {MotionConfig, motion} from "motion/react";
import {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {Toaster, toast} from "sonner";
import "@fontsource-variable/mona-sans/wdth.css";
import "./styles.css";
import {Home, Lantern} from "./home.jsx";
import {ago, api, copy, day, DEMO, derive, fileUrl, place, plural, safe, score, Store} from "./lib.js";
import {Applications, Decisions, Openings, People, PersonRow, Rules} from "./pages.jsx";
import {Ask, Button, Field, Out, Panel, Select, spring} from "./parts.jsx";
import {About} from "./about.jsx";
import {createScene} from "./scene.js";
import {Setup} from "./setup.jsx";

const PAGES = [["home", "Home", House, Home], ["openings", "Openings", Briefcase, Openings], ["decisions", "Decisions", Scales, Decisions], ["applications", "Applications", PaperPlaneTilt, Applications], ["people", "People", UsersThree, People], ["rules", "Rules", SlidersHorizontal, Rules]];
const here = () => { const h = location.hash.slice(1); return PAGES.some(p => p[0] === h) ? h : "home"; };
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const evening = () => { const h = new Date().getHours(); return h < 7 || h >= 17; };

function Sky({data, night, page, scene, go}) {
  const canvas = useRef(null), [spot, setSpot] = useState(null);
  useEffect(() => { try { scene.current = createScene(canvas.current, {still: calm}); } catch (e) { console.warn("The scene could not start.", e); } return () => scene.current?.stop(); }, []);
  useEffect(() => scene.current?.night(night), [night]);
  useEffect(() => scene.current?.clear(page !== "home"), [page]);
  useEffect(() => { if (data) scene.current?.set(data.applied.map(a => ({id: a.key, status: a.status, company: a.company, role: a.role, day: a.day, url: a.url}))); }, [data?.applied]);
  useEffect(() => {
    let wait = 0;
    const move = e => { if (e.pointerType === "touch") return; scene.current?.lean((e.clientX / innerWidth - .5) * -2); if (wait) return;
      wait = requestAnimationFrame(() => { wait = 0; const free = page === "home" && !e.target.closest?.(".deck, nav, .top, [role=dialog], .veil"); const hit = free ? scene.current?.find(e.clientX, e.clientY) : null;
        document.body.style.cursor = hit ? "pointer" : ""; setSpot(hit ? {...hit, x: Math.min(innerWidth - 150, Math.max(150, hit.spot[0])), y: hit.spot[1]} : null); }); };
    addEventListener("pointermove", move); return () => { removeEventListener("pointermove", move); document.body.style.cursor = ""; setSpot(null); };
  }, [page]);
  useEffect(() => { const click = e => { if (spot && safe(spot.url) && !e.target.closest("a, button, .deck")) window.open(spot.url, "_blank", "noopener,noreferrer"); }; addEventListener("click", click); return () => removeEventListener("click", click); }, [spot]);
  return <><canvas ref={canvas} className="sky" aria-hidden="true" /><Lantern spot={spot} today={data?.today} /></>;
}

function Palette({open, setOpen, s}) {
  const [words, setWords] = useState("");
  const run = fn => () => { setOpen(false); setWords(""); fn(); };
  const rank = (value, search) => value.toLowerCase().includes(search.toLowerCase()) ? 1 : 0;
  return <Command.Dialog open={open} onOpenChange={o => { setOpen(o); if (!o) setWords(""); }} label="Find anything" filter={rank} overlayClassName="veil" contentClassName="palette">
    <div className="ask-bar"><MagnifyingGlass size={19} weight="bold" /><Command.Input value={words} onValueChange={setWords} placeholder="Find a company, a role or a page" /></div>
    <Command.List><Command.Empty>Nothing found. Try a shorter word.</Command.Empty>
      <Command.Group heading="Go to">{PAGES.map(([k, n, Icon]) => <Command.Item key={k} value={"go " + n} onSelect={run(() => s.go(k))}><Icon size={18} />{n}</Command.Item>)}</Command.Group>
      <Command.Group heading="Do"><Command.Item value="pause resume the agent" onSelect={run(s.pause)}>{s.settings.paused ? <Play size={18} /> : <Pause size={18} />}{s.settings.paused ? "Resume the agent" : "Pause the agent"}</Command.Item><Command.Item value="day night dark light" onSelect={run(s.flip)}><Moon size={18} />Switch day and night</Command.Item></Command.Group>
      {words.length > 1 && <><Command.Group heading="Applications">{s.applied.filter(a => rank(`${a.company} ${a.role}`, words)).slice(0, 6).map(a => <Command.Item key={a.key} value={`${a.company} ${a.role} ${a.key}`} onSelect={run(() => safe(a.url) ? window.open(a.url, "_blank", "noopener,noreferrer") : s.go("applications"))}><b>{a.company}</b><span>{a.role}</span><small>{a.status}</small></Command.Item>)}</Command.Group>
        <Command.Group heading="Openings">{s.found.filter(i => rank(`${i.company} ${i.title}`, words)).slice(0, 8).map(i => <Command.Item key={i.url} value={`${i.company} ${i.title} ${i.url}`} onSelect={run(() => safe(i.url) && window.open(i.url, "_blank", "noopener,noreferrer"))}><b>{i.title}</b><span>{place(i)}</span><small>{score(i)}</small></Command.Item>)}</Command.Group></>}
    </Command.List></Command.Dialog>;
}

function Compose({d, item, s, close}) {
  const [v, setV] = useState({to: d.to, subject: d.subject, body: d.body}), set = part => setV({...v, ...part}), all = {key: d.key, ...v};
  return <>{!d.to && <p className="wrong">No published address was found. Look on their website. Do not guess.</p>}<div className="links"><Out href={safe(d.source)}>Where it was found</Out><Out href={safe(d.website)}>Website</Out></div>
    <Field label="To"><input type="email" list="emails" value={v.to} onChange={e => set({to: e.target.value})} /></Field><datalist id="emails">{d.options.map(o => <option key={o} value={o} />)}</datalist><Field label="Subject"><input value={v.subject} onChange={e => set({subject: e.target.value})} /></Field><Field label="Message" hint="Your resume is attached"><textarea rows={12} value={v.body} onChange={e => set({body: e.target.value})} /></Field>
    <div className="acts"><Button kind="main" run={async () => { if (!v.to.trim()) throw new Error("Add an address first."); if (!await s.ask({title: `Send this to ${d.company}?`, text: `It goes to ${v.to} from your Gmail account.`, action: "Send"})) return; await api("send", all); close(); s.launch(); toast.success("Sent"); await s.load(); }}>Send</Button>
      {s.gemini && <Button run={async () => { set({body: (await api("tailor", {url: item.url})).body}); toast("Rewritten. Check every claim before sending."); }}>Rewrite with AI</Button>}<Button kind="quiet" run={async () => { await api("save", all); toast.success("Draft saved"); }}>Save draft</Button></div></>;
}
function Letter({start, action, run, note}) {
  const [body, setBody] = useState(start);
  return <>{note && <p>{note}</p>}<Field label="Message"><textarea rows={12} value={body} onChange={e => setBody(e.target.value)} /></Field><div className="acts"><Button kind="main" run={() => run(body)}>{action}</Button></div></>;
}
function Form({kind, s, close}) {
  const fields = kind === "company" ? [["company", "Company"], ["website", "Website"]] : [["company", "Company"], ["role", "Role"], ["url", "Link to the posting"]], [v, setV] = useState({company: "", website: "", role: "", url: ""});
  return <form onSubmit={async e => { e.preventDefault(); try { await s.act(kind, v, "Added"); close(); } catch {} }}>{kind === "application" && <p>Record one you sent yourself, so the agent never applies there twice.</p>}{fields.map(([k, label]) => <Field key={k} label={label}><input required={k === "company" || k === "website"} value={v[k]} onChange={e => setV({...v, [k]: e.target.value})} /></Field>)}<div className="acts"><button className="btn main"><span>Add</span></button></div></form>;
}

function App() {
  const [raw, setRaw] = useState(null), [failed, setFailed] = useState(false), [page, setPage] = useState(here), [panel, setPanel] = useState(null), [asking, setAsking] = useState(null), [find, setFind] = useState(false);
  const [night, setNight] = useState(() => localStorage.sky ? localStorage.sky === "night" : DEMO || evening());
  const scene = useRef(null), at = useRef(0);
  const load = useCallback(async () => { const d = await api("state"); at.current = Date.now(); setRaw(d); }, []);
  const go = useCallback(next => { history.replaceState(null, "", "#" + next); setPage(next); scrollTo(0, 0); }, []);
  useEffect(() => { load().catch(() => setFailed(true)); }, []);
  useEffect(() => { document.documentElement.dataset.sky = night ? "night" : "day"; }, [night]);
  const data = useMemo(() => raw && derive(raw), [raw]);
  useEffect(() => { if (data) document.title = (data.tasks.length ? `(${data.tasks.length}) ` : "") + "Job Hunter"; }, [data]);
  useEffect(() => {
    const hash = () => setPage(here());
    // Coming back to the tab shows what happened meanwhile, unless you are in the middle of something.
    const back = () => { if (!document.hidden && Date.now() - at.current > 60000 && !document.querySelector("[role=dialog]") && !document.activeElement?.matches("input, textarea, select") && here() !== "rules") load().catch(() => {}); };
    const key = e => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") { e.preventDefault(); return setFind(o => !o); }
      if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest?.("input, textarea, select") || document.querySelector("[role=dialog]")) return;
      if (e.key === "/") { e.preventDefault(); const box = document.getElementById("filter"); box ? box.focus() : setFind(true); }
      else if (PAGES[e.key - 1]) go(PAGES[e.key - 1][0]);
    };
    addEventListener("hashchange", hash); addEventListener("keydown", key); document.addEventListener("visibilitychange", back);
    return () => { removeEventListener("hashchange", hash); removeEventListener("keydown", key); document.removeEventListener("visibilitychange", back); };
  }, []);

  const s = useMemo(() => {
    if (!data) return null;
    const act = async (path, body, said) => { const r = await api(path, body); await load(); if (said) toast.success(said); return r; };
    const ask = q => new Promise(done => setAsking({...q, done}));
    const close = () => setPanel(null), show = (title, body) => setPanel({title, body, key: Date.now()});
    const wait = async (title, text, call, view) => { const key = Date.now(); setPanel({title, key, body: <p className="wait">{text}</p>}); let d; try { d = await call(); } catch (e) { close(); throw e; } setPanel(p => p?.key === key ? {title, key, body: view(d)} : p); };
    const documents = (i, again = false) => wait(`Resume and letter`, "Writing from your own resume. This can take a minute or two.", () => api("documents", {url: i.url, again}), d => <>{!DEMO && <div className="acts"><a className="btn main" target="_blank" href={fileUrl("resume", i.url)}><span>Open resume</span></a><a className="btn" target="_blank" href={fileUrl("letter", i.url)}><span>Open letter</span></a></div>}<p className="paper">{d.letter_text}</p>{!!d.missing.length && <><h3>Asked for, but not on your resume</h3><p>{d.missing.join("; ")}</p></>}<p><small>Written by {d.model}. Every number and tool was checked against your resume. Read it once for tone.</small></p><div className="acts"><Button run={() => copy(d.letter_text)}>Copy letter</Button><Button run={() => documents(i, true)}>Write again</Button></div></>);
    const why = (i, again = false) => wait(`Why ${i.company || i.title}?`, "Writing an answer.", () => api("why", {url: i.url, again}), d => <><p className="paper">{d.why}</p><p><small>Written by {d.model}. Read it once for tone and accuracy.</small></p><div className="acts"><Button kind="main" run={() => copy(d.why)}>Copy</Button><Button run={() => why(i, true)}>Write again</Button></div></>);
    const people = async (company, role, url, again = false) => { company ||= await ask({title: "Which company is this?", input: "Company name", action: "Find people"}); if (!company) return;
      await wait(`People at ${company}`, "Looking for alumni, recruiters and people in your field.", async () => { const r = await api("people", {company, role, url, again}); await load(); return r; }, d => <><p>Ask before you apply. Check on each profile that they still work there.</p>{d.people.length ? <ul className="apps narrow">{d.people.map(c => <PersonRow key={c.url} c={c} />)}</ul> : <p>Nobody could be confirmed as working there.</p>}<div className="acts"><Out kind="" href={DEMO ? undefined : `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(company)}`}>Search on LinkedIn</Out><Button kind="quiet" run={() => people(company, role, url, true)}>Search again</Button></div></>); };
    const review = async i => {
      const {host, known} = await api("destination", {url: i.url});
      if (!known && !await ask({title: `Type your details on ${host}?`, text: "The agent does not know this site. Your name, contact details and resume would be typed into its form. Check that the address belongs to the employer or a service it uses.", action: "Type them there"})) return;
      await wait("Review and send", `Filling the form on ${host} and opening it in Chrome. This can take a few minutes.`, () => api("review", {url: i.url, host}), d => d.link
      ? <><p>There is no screen to open a window on here. The form is on <b>{host}</b>. Open it, copy these answers, then press I applied.</p><div className="acts"><Out kind="main" href={safe(d.link)}>Open the form</Out></div><dl>{d.answers.map(a => <div key={a.label}><dt>{a.label}</dt><dd>{a.value} <Button kind="quiet" run={() => copy(a.value)}>Copy</Button></dd></div>)}</dl></>
      : <><p>The form is on <b>{d.host}</b>.</p><p>{d.note || `${plural(d.filled, "field")} filled.`} Check the Chrome window. Only you press Submit.</p>{!!d.unfilled.length && <><h3>Left for you</h3><ul>{d.unfilled.map(l => <li key={l}>{l}</li>)}</ul></>}<p><small>It is recorded when a confirmation appears. If it does not, press I applied. Close the window when you are done: the agent waits for it.</small></p></>);
    };
    const applied_by_hand = async i => { const company = i.company || await ask({title: "Which company is this?", text: "It is needed so that you never apply twice.", input: "Company name", action: "Save"}); if (!company) return false; await act("mark", {url: i.url, company}, "Recorded as sent"); scene.current?.launch(); return true; };
    const sendFollowUp = async (a, body) => { if (!await ask({title: `Send this to ${a.company}?`, text: `It goes to ${a.email} from your Gmail account.`, action: "Send"})) return false; await act("followup", {key: a.key, body}, "Follow-up sent"); return true; };
    const self = {
      ...data, applied: data.applied, today_date: data.today_date, load, go, act, ask, documents, why, people, review, applied_by_hand, sendFollowUp,
      launch: () => scene.current?.launch(innerWidth > 900 ? .74 : .5),
      contact: c => <Select label={`Status of ${c.name}`} options={data.referral_statuses.map(x => [x, x.replace(/^./, l => l.toUpperCase())])} value={c.status} set={status => act("contact_status", {url: c.url, status}, "Saved").catch(() => {})} />,
      compose: i => wait(`Email ${i.company}`, "Preparing the email and looking for a published address.", () => api("compose", {url: i.url}), d => <Compose d={d} item={i} s={self} close={close} />),
      follow: a => show(`Follow up with ${a.company}`, <Letter start={a.draft} action="Send follow-up" note={`To ${a.email}. Your first email went out ${day(a.day)}.${a.age < data.followup_days ? ` That is less than ${data.followup_days} days ago, so consider waiting.` : ""}`} run={async body => { if (await sendFollowUp(a, body)) close(); }} />),
      reply: a => show("Reply to the invitation", <Letter action="Copy reply" note="Copy this into the employer's email thread." run={copy} start={`Hello,\n\nThank you for inviting me to interview for ${a.role || "the role"} at ${a.company}. Could you share the format and available time slots?\n\nThank you`} />),
      form: kind => show(kind === "company" ? "Add a company" : "Add an application", <Form kind={kind} s={self} close={close} />),
      pause: () => act("settings", {paused: !data.settings.paused}, data.settings.paused ? "The agent is working again" : "Paused. Nothing will be sent.").catch(() => {}),
      flip: () => setNight(n => { localStorage.sky = n ? "day" : "night"; return !n; }),
    };
    return self;
  }, [data]);

  const View = PAGES.find(p => p[0] === page)[3], paused = s?.settings.paused;
  return <MotionConfig reducedMotion="user"><Store.Provider value={s}><div className={"app on-" + page}>
    <Sky data={raw} night={night} page={page} scene={scene} go={go} />
    <header className="top"><div className="left"><button className="brand" onClick={() => go("home")}>Job Hunter</button>{DEMO && <button className="demo-tag" onClick={() => setPanel({title: "How it works", body: <About />, key: 1})}>Demo<span>: how it works</span></button>}</div>
      <nav aria-label="Main">{s && !s.configured ? null : PAGES.map(([k, n, Icon]) => <button key={k} aria-current={k === page ? "page" : undefined} onClick={() => go(k)}>{k === page && <motion.i layoutId="here" transition={spring} />}<Icon size={18} weight={k === page ? "fill" : "regular"} /><span>{n}</span></button>)}</nav>
      <div className="side">{s?.configured && <button className={"state" + (paused ? " off" : "")} onClick={s.pause} aria-label={paused ? "Resume the agent" : "Pause the agent"}>{paused ? <Play size={14} weight="fill" /> : <i />}<span>{paused ? "Paused" : s.last === null ? "Working" : `Working, ${ago(s.last)}`}</span>{!paused && <Pause size={14} weight="fill" />}</button>}
        <button className="round" aria-label="Find anything" title="Find anything (Ctrl K)" onClick={() => setFind(true)}><MagnifyingGlass size={18} weight="bold" /></button><button className="round" aria-label={night ? "Switch to day" : "Switch to night"} onClick={() => setNight(n => { localStorage.sky = n ? "day" : "night"; return !n; })}>{night ? <Sun size={18} weight="bold" /> : <Moon size={18} weight="bold" />}</button></div></header>
    <main>{failed ? <div className="lost"><h1>The dashboard could not load</h1><p>Start it again with ./run.sh web, then reload this page.</p></div> : !s ? null : !s.configured ? <Setup /> : <View key={page} />}</main>
    {s && <Palette open={find} setOpen={setFind} s={s} />}
    <Panel open={!!panel} close={() => setPanel(null)} title={panel?.title}>{panel?.body}</Panel><Ask ask={asking} close={v => { asking?.done(v); setAsking(null); }} />
    <Toaster position="bottom-center" theme={night ? "dark" : "light"} toastOptions={{className: "toast"}} />
  </div></Store.Provider></MotionConfig>;
}
createRoot(document.getElementById("app")).render(<App />);
