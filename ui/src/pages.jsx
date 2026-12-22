import {ArrowUpRight, Check, MagnifyingGlass, Plus} from "@phosphor-icons/react";
import {AnimatePresence, motion} from "motion/react";
import {useEffect, useMemo, useRef, useState} from "react";
import {toast} from "sonner";
import {ago, api, cap, copy, counted, day, FLOWS, place, plural, REPLIED, safe, score, useStore} from "./lib.js";
import {Button, Empty, Field, Mark, Match, Out, Select, Switch, Tabs, Tag, Work} from "./parts.jsx";

export function Page({title, about, action, children}) {
  return <><motion.header className="title" initial={{opacity: 0, y: 14}} animate={{opacity: 1, y: 0}} transition={{duration: .45, ease: [.2, .8, .2, 1]}}><div><h1>{title}</h1><p>{about}</p></div>{action && <div className="acts">{action}</div>}</motion.header>
    <motion.div className="sheet" initial={{opacity: 0, y: 46}} animate={{opacity: 1, y: 0}} transition={{type: "spring", duration: .6, bounce: .08}}>{children}</motion.div></>;
}
const Find = ({value, set, hint}) => <label className="find"><MagnifyingGlass size={17} weight="bold" /><input type="search" id="filter" aria-label={hint} placeholder={hint} value={value} onChange={e => set(e.target.value)} /></label>;
const More = ({left, more}) => left > 0 ? <Button run={async () => more()}>Show {Math.min(40, left)} more</Button> : null;

/* ---------- Openings ---------- */

const memory = {flow: "careers", words: "", sort: "match", fresh: false, paid: false, kind: "all"};
export function Openings() {
  const s = useStore(), [v, setV] = useState(memory), [shown, setShown] = useState(40), [pick, setPick] = useState(null), [busy, setBusy] = useState(false), [open, setOpen] = useState(false), list = useRef(null);
  const set = part => { Object.assign(memory, part); setV({...memory}); setShown(40); };
  const {flow, words, sort, fresh, paid, kind} = v, startups = flow === "startups";
  const items = useMemo(() => s.flows[flow].filter(i => `${i.company} ${i.title} ${i.platform} ${i.location}`.toLowerCase().includes(words.toLowerCase()) && (!paid || i.pay) && (!fresh || i.first_seen === s.today_date)
    && (!startups || kind === "all" || (kind === "recent" ? /20(2[5-9])/.test(i.batch) : kind === "established" ? i.team >= 50 : !!i.email)))
    .sort({match: (a, b) => score(b) - score(a), newest: (a, b) => String(b.first_seen).localeCompare(String(a.first_seen)) || score(b) - score(a), company: (a, b) => String(a.company || "~").localeCompare(String(b.company || "~"))}[sort]), [s.flows, v]);
  const now = items.find(i => i.url === pick) || items[0];
  const search = async () => { setBusy(true); const id = toast.loading("Searching. This can take a few minutes."); try { const r = await api("search", {flow}); toast.success(r.log || "Search finished", {id, duration: 9000}); await s.load(); } catch { toast.dismiss(id); } finally { setBusy(false); } };
  const keys = e => { if (!["ArrowDown", "ArrowUp"].includes(e.key)) return; e.preventDefault(); const n = items.indexOf(now) + (e.key === "ArrowDown" ? 1 : -1); if (items[n]) { setPick(items[n].url); if (n >= shown) setShown(shown + 40); requestAnimationFrame(() => list.current?.querySelector("[aria-current]")?.focus()); } };
  return <Page title="Openings" about={{careers: "Read straight from company career pages.", boards: "From Himalayas, Jobicy, LinkedIn and others.", startups: "Recently funded and established startups, reached by email."}[flow]}
    action={<>{startups && <Button icon={<Plus size={16} weight="bold" />} run={async () => s.form("company")}>Add a company</Button>}<Button kind="main" disabled={busy} run={search}>{busy ? "Searching" : "Search now"}</Button></>}>
    <div className="bar"><Tabs label="Source" options={Object.entries(FLOWS).map(([k, n]) => [k, n, counted(s.flows[k])])} value={flow} set={flow => { set({flow}); setPick(null); setOpen(false); }} /><Find value={words} set={words => set({words})} hint="Company, role or place" />
      {startups && <Select label="Kind of startup" options={[["all", "All startups"], ["recent", "Recently funded"], ["established", "Established"], ["email", "Has an email"]]} value={kind} set={kind => set({kind})} />}
      <Select label="Order" options={[["match", "Best match"], ["newest", "Newest"], ["company", "Company A to Z"]]} value={sort} set={sort => set({sort})} />
      <button className="chip" aria-pressed={fresh} onClick={() => set({fresh: !fresh})}>{fresh && <Check size={13} weight="bold" />}New today</button><button className="chip" aria-pressed={paid} onClick={() => set({paid: !paid})}>{paid && <Check size={13} weight="bold" />}Pay stated</button></div>
    {!items.length ? <Empty title={s.flows[flow].length ? "Nothing matches" : "No openings here yet"} action={s.flows[flow].length ? <Button run={async () => set({words: "", fresh: false, paid: false, kind: "all"})}>Clear filters</Button> : null}>{s.flows[flow].length ? "Try other words or another source." : "The agent searches on a schedule. You can also search now."}</Empty>
      : <div className={"split" + (open ? " open" : "")}><div className="rows" ref={list} onKeyDown={keys}>{items.slice(0, shown).map(i => <button key={i.url} className="line" aria-current={i === now || undefined} onClick={() => { setPick(i.url); setOpen(true); }}>
        <Mark name={i.company} /><span><b>{startups ? i.company : i.title}</b><small>{startups ? i.title : place(i)}</small></span><span className="end"><Match n={score(i)} /><small>{i.pay}</small></span></button>)}<More left={items.length - shown} more={() => setShown(shown + 40)} /></div>
        <Opening i={now} back={() => setOpen(false)} /></div>}
  </Page>;
}
function Opening({i, back}) {
  const s = useStore(), startup = i.flow === "startups", [opened, setOpened] = useState(false);
  const apply = async () => {
    if (startup) return s.compose(i);
    if (i.flow === "careers") await s.review(i);
    else if (safe(i.url)) window.open(i.url, "_blank", "noopener,noreferrer");
    setOpened(i.url);
  };
  return <section className="detail" aria-label="Details"><Button kind="quiet back" onClick={back}>Back to the list</Button>
    <div className="who"><Mark name={i.company} big /><div><h2>{startup ? i.company : i.title}</h2><p>{startup ? i.title : place(i)}</p></div></div>
    <dl className="facts"><div><dt>Match</dt><dd>{score(i)}<small> of 100</small></dd></div><div><dt>Pay</dt><dd>{i.pay || "Not stated"}</dd></div><div><dt>Found on</dt><dd>{i.platform}</dd></div><div><dt>First seen</dt><dd>{day(i.first_seen || "", s.today_date) || "Unknown"}</dd></div></dl>
    <h3>Why it scored {score(i)}</h3>{i.ai_why && <p className="lead">{i.ai_why}</p>}<ul className="why">{i.why.map((w, n) => <li key={n}>{w}</li>)}</ul>{i.email && <p>Published address: {i.email}</p>}
    <div className="links"><Out href={safe(i.url)}>{startup ? "Open their page" : "Read the posting"}</Out>{!startup && s.gemini && <><Button kind="quiet" run={() => s.documents(i)}>Resume and letter</Button><Button kind="quiet" run={() => s.why(i)}>Why this company</Button></>}{i.flow === "boards" && <Button kind="quiet" run={() => s.review(i)}>Review and send</Button>}<Button kind="quiet" run={() => s.people(i.company, i.title, i.url)}>Find people</Button></div>
    <footer><Button kind="main" run={apply}>{startup ? "Draft an email" : "Apply"}</Button>{!startup && <Button kind={opened === i.url ? "main" : ""} run={() => s.applied_by_hand(i)}>I applied</Button>}<Button kind="quiet" run={() => s.act("hide", {url: i.url}, "Hidden")}>Hide</Button></footer></section>;
}

/* ---------- Decisions ---------- */

export function Decisions() {
  const s = useStore(), {settings: c, planner} = s;
  const when = c.paused ? "The agent is paused, so nothing goes out." : !c.submit ? "Sending is off. You submit these yourself." : s.left ? `Up to ${s.left} more can go out today.` : "Today's limit is reached, so these wait until tomorrow.";
  const Row = ({d, children}) => <motion.li layout exit={{opacity: 0, x: 40}} className="verdict"><Mark name={d.company} /><div><h3>{safe(d.url) ? <a href={d.url} target="_blank" rel="noreferrer">{d.title}<ArrowUpRight size={14} weight="bold" /></a> : d.title}</h3><small>{d.company}{d.pay ? `, ${d.pay}` : ""}</small>{d.reason && <p>{d.reason}</p>}<div className="links">{children}</div></div><Match n={d.ai ?? d.score} /></motion.li>;
  return <Page title="Decisions" about={c.planner_control ? "The agent reads every opening that passes your rules, then decides. You have the last word." : planner.total ? `The AI planner is only being compared: ${planner.agree} of ${planner.total} choices match your score rule.` : "Openings above your minimum match go out."} action={c.planner_control ? null : <Button run={async () => s.go("rules")}>Let the planner decide</Button>}>
    <div className="pair"><section><h2>Going out<small>{s.going.length}</small></h2><p className="note">{when}</p><ul><AnimatePresence initial={false}>{s.going.map(d => <Row key={d.url} d={d}><Button kind="quiet" run={() => s.documents(d)}>Resume and letter</Button><Button kind="quiet" run={() => s.act("skip", {url: d.url}, "Stopped. It will not be sent.")}>Stop this one</Button></Row>)}</AnimatePresence></ul>
      {!s.going.length && <p className="none">Nothing is waiting. New approvals appear after the next round.</p>}</section>
      <section><h2>Turned down<small>{s.turned.length}</small></h2><p className="note">With the reason, so you can disagree.</p><ul><AnimatePresence initial={false}>{s.turned.map(d => <Row key={d.url} d={d}>{c.planner_control && <Button kind="quiet" run={() => s.act("approve", {url: d.url}, "Approved. Your limits still apply.")}>Approve anyway</Button>}</Row>)}</AnimatePresence></ul>
        {!s.turned.length && <p className="none">Nothing you could overrule right now.</p>}</section></div></Page>;
}

/* ---------- Applications ---------- */

function Days() {
  const s = useStore(), [hot, setHot] = useState(null);
  const days = useMemo(() => { const end = new Date(s.today_date + "T12:00"); return Array.from({length: 21}, (_, n) => { const d = new Date(end); d.setDate(d.getDate() - 20 + n); const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; return {iso, n: s.applied.filter(a => a.day === iso).length}; }); }, [s.applied]);
  const top = Math.max(1, ...days.map(d => d.n)), now = hot ?? days.at(-1);
  return <figure className="days"><figcaption><b>{now.n}</b> sent in all {now.iso === s.today_date ? "today" : `on ${day(now.iso)}`}</figcaption><div onPointerLeave={() => setHot(null)} role="img" aria-label={`Applications sent on each of the last 21 days, at most ${top} in a day`}>
    {days.map(d => <span key={d.iso} className={d === now ? "on" : ""} onPointerEnter={() => setHot(d)}><i style={{height: d.n ? `${Math.max(6, 100 * d.n / top)}%` : 3}} /></span>)}</div><p><span>{day(days[0].iso)}</span><span>Today</span></p></figure>;
}
const TONE = {offer: "good", interview: "good", assessment: "good", replied: "good", rejected: "bad", bounced: "bad", pending: "warn"};
export function Applications() {
  const s = useStore(), [view, setView] = useState("all"), [words, setWords] = useState(""), [shown, setShown] = useState(40);
  const all = s.applied, by = {all: () => true, replied: a => REPLIED.includes(a.status), form: a => a.channel !== "email", email: a => a.channel === "email"};
  const items = all.filter(by[view]).filter(a => `${a.company} ${a.role}`.toLowerCase().includes(words.toLowerCase()));
  if (view === "replied") items.sort((a, b) => REPLIED.indexOf(a.status) - REPLIED.indexOf(b.status));
  const check = async () => { const id = toast.loading("Checking Gmail"); try { const r = await api("replies", {}); await s.load(); toast.success(r.log || "No new replies", {id}); } catch { toast.dismiss(id); } };
  return <Page title="Applications" about={`${s.today} sent by the agent today, with a limit of ${s.settings.daily_cap} a day. Startup emails today: ${s.sent_today} of ${s.cap}.`} action={<><Button icon={<Plus size={16} weight="bold" />} run={async () => s.form("application")}>Add one</Button><Button kind="main" run={check}>Check replies</Button></>}>
    {!!all.length && <div className="learn"><Days /><section><h2>What is working</h2>{s.learned.advice.map(t => <p key={t} className="lead">{t}</p>)}{!!s.stats.length && <details><summary>See the numbers</summary><table><thead><tr><th>Group</th><th>Sent</th><th>Answered</th><th>Interviews</th></tr></thead><tbody>{s.stats.map(r => <tr key={r.by + r.name}><td>{cap(r.name)}</td><td>{r.sent}</td><td>{r.replies} ({Math.round(100 * r.replies / r.sent)}%)</td><td>{r.interviews}</td></tr>)}</tbody></table></details>}</section></div>}
    <div className="bar"><Tabs label="Show" options={[["all", "All", all.length], ["replied", "Replied", s.replied.length], ["form", "By form"], ["email", "By email"]]} value={view} set={v => { setView(v); setShown(40); }} /><Find value={words} set={w => { setWords(w); setShown(40); }} hint="Company or role" /></div>
    {!items.length ? <Empty title={!all.length ? "Nothing sent yet" : view === "replied" && !words ? "No reply is recorded yet" : "Nothing matches"}>{!all.length ? "Applications appear here once the agent sends one." : view === "replied" && !words ? (s.settings.sync_inbox ? "The agent watches Gmail for replies. If it misses one, set the stage on that application." : "The agent is not watching your inbox. You can turn that on under Rules.") : "Try another company or role."}</Empty>
      : <ul className="apps">{items.slice(0, shown).map(a => <Application key={a.key} a={a} />)}</ul>}<More left={items.length - shown} more={() => setShown(shown + 40)} /></Page>;
}
function Application({a}) {
  const s = useStore(), known = s.contacts.filter(c => c.key === a.key.split("|")[0] && c.status !== "to contact").length, mail = a.channel === "email" && a.email;
  const stages = a.status === "pending" ? ["pending", ...s.statuses] : s.statuses;
  return <li><Mark name={a.company} /><div className="what"><h3>{safe(a.url) ? <a href={a.url} target="_blank" rel="noreferrer">{a.company}<ArrowUpRight size={14} weight="bold" /></a> : a.company}</h3><small>{a.role || "Role not recorded"}</small></div>
    <div className="when"><span>{day(a.day, s.today_date)}</span><small>{a.channel === "agent" ? "by the agent" : a.channel === "email" ? "by your email" : `by you, ${cap(a.channel)}`}</small></div>
    <div className={"stage " + (TONE[a.status] || "")}><Select label={`Stage at ${a.company}`} options={stages.map(x => [x, cap(x)])} value={a.status || "applied"} set={status => s.act("status", {key: a.key, status}, "Saved").catch(() => {})} /></div>
    <div className="links">{mail && !a.replied && !a.followed && !a.bounced && <Button kind="quiet" run={async () => s.follow(a)}>Follow up</Button>}{mail && a.bounced && <Tag tone="bad">Bounced</Tag>}{mail && a.followed && !a.replied && <small>Followed up {day(a.followed)}</small>}{a.status === "interview" && <Button kind="quiet" run={async () => s.reply(a)}>Draft a reply</Button>}<Button kind="quiet" run={() => s.people(a.company, a.role, a.url)}>{known ? plural(known, "person", "people") : "Find people"}</Button></div></li>;
}

/* ---------- People ---------- */

export function PersonRow({c}) {
  const s = useStore();
  return <li><Mark name={c.name} /><div className="what"><h3>{safe(c.url) ? <a href={c.url} target="_blank" rel="noreferrer">{c.name}<ArrowUpRight size={14} weight="bold" /></a> : c.name}</h3><small>{c.headline}</small></div>
    <div className="when"><span>{c.company}</span><small>{c.kind === "engineer" && s.preferences.profession ? "Same field" : cap(c.kind)}{c.status === "contacted" && c.age >= s.nudge_days ? `, quiet for ${c.age} days` : ""}</small></div>{s.contact(c)}
    <div className="links"><Button kind="quiet" run={() => copy(c.note)}>Copy short note</Button><Button kind="quiet" run={() => copy(c.message)}>Copy message</Button></div></li>;
}
export function People() {
  const s = useStore(), [stage, setStage] = useState("active");
  const tests = {active: c => c.status !== "to contact", nudge: c => c.status === "contacted" && c.age >= s.nudge_days, ...Object.fromEntries(s.referral_statuses.map(x => [x, c => c.status === x]))}, items = s.contacts.filter(tests[stage]);
  return <Page title="People" about="Someone inside is worth more than ten forms. Nothing is ever sent for you here.">
    <div className="bar"><Select label="Which people" options={Object.keys(tests).map(k => [k, `${{active: "Everyone contacted", nudge: "Time to nudge"}[k] || cap(k)} (${s.contacts.filter(tests[k]).length})`])} value={stage} set={setStage} /></div>
    {items.length ? <ul className="apps">{items.map(c => <PersonRow key={c.url} c={c} />)}</ul> : <Empty title="Nobody here yet" action={<Button kind="main" run={async () => s.go("openings")}>Browse openings</Button>}>Press Find people on any opening. The agent looks for alumni, recruiters and people in your field at that company.</Empty>}</Page>;
}

/* ---------- Rules ---------- */

const LISTS = {role_keywords: ["Roles you want", "Empty means any role in your field"], cities: ["Cities for on-site work", ""], remote_regions: ["Regions for remote work", "Besides your own country, such as Europe"], skills: ["Your skills", "Such as patient care, Figma or Excel"], title_terms: ["Words that make a job title yours", "Empty means suggest them from your profession"], exclude_titles: ["Never apply to titles with", ""]};
export function Rules() {
  const s = useStore(), c = s.settings, prefs = s.preferences;
  const [goal, setGoal] = useState(s.goal), [currency, setCurrency] = useState(s.currency), [remote, setRemote] = useState(prefs.remote !== false), [lists, setLists] = useState(() => Object.fromEntries(Object.keys(LISTS).map(k => [k, (prefs[k] || []).join(", ")])));
  const [work, setWork] = useState({profession: prefs.profession || "", job_types: prefs.job_types || [], level: prefs.level || ""});
  const suggested = (prefs.title_terms || []).join(", ");
  useEffect(() => setLists(old => ({...old, title_terms: suggested})), [suggested]); // the server may suggest new ones
  const [pay, setPay] = useState(() => Object.entries(prefs.minimum_by_place || {}).map(([name, amount], id) => ({id, name, amount})));
  const change = (key, value) => s.act("settings", {[key]: value}, "Saved").catch(() => {});
  const toggle = (key, label, hint, warn) => <Switch label={label} hint={hint} on={c[key]} set={async on => { if (on && warn && !await s.ask({title: label + "?", text: warn, action: "Turn on"})) return; change(key, on); }} />;
  const number = (key, label, hint) => <label className="switch"><span><b>{label}</b><small>{hint}</small></span><input key={c[key]} type="number" min={0} max={1000} defaultValue={c[key]} aria-label={label} onBlur={e => Number(e.target.value) !== c[key] && change(key, Number(e.target.value))} onKeyDown={e => e.key === "Enter" && e.target.blur()} /></label>;
  const save = () => s.act("preferences", {...Object.fromEntries(Object.entries(lists).map(([k, v]) => [k, v.split(",")])), ...work, remote, goal, currency, minimum_monthly: prefs.minimum_monthly ?? prefs.minimum_monthly_inr ?? 0,
    minimum_by_place: Object.fromEntries(pay.filter(p => p.name.trim()).map(p => [p.name.trim(), Math.round(Number(p.amount) || 0)]))}, "Saved. The agent judges openings again with the new rules.");
  const edit = (id, part) => setPay(list => list.map(p => p.id === id ? {...p, ...part} : p));
  return <Page title="Rules" about="Tell the agent what you want, and how far it may go." action={<Button kind="main" run={save}>Save what you want</Button>}>
    <div className="pair rules"><section><h2>What you want</h2><Work v={work} set={part => setWork(old => ({...old, ...part}))} /><Field label="Your goal" hint="The agent reads this before every decision"><textarea rows={4} maxLength={1000} value={goal} onChange={e => setGoal(e.target.value)} /></Field>
      <div className="field"><div className="split-line"><b>Least pay a month</b><Select label="Currency" options={Object.entries(s.currencies).map(([c, sign]) => [c, `${c} (${sign.trim()})`])} value={currency} set={setCurrency} /></div><small>The lower end of a range counts, and hourly pay is counted at 40 hours a week. Openings that state no pay in this currency are let through.</small>{pay.map(p => <div key={p.id} className="pay"><input aria-label="Place" placeholder="City, or remote" value={p.name} onChange={e => edit(p.id, {name: e.target.value})} /><input type="number" min={0} step="any" aria-label={`Least pay in ${p.name || "this place"}`} value={p.amount} onChange={e => edit(p.id, {amount: e.target.value})} /><Button kind="quiet" onClick={() => setPay(pay.filter(x => x !== p))}>Remove</Button></div>)}<div><Button icon={<Plus size={15} weight="bold" />} onClick={() => setPay([...pay, {id: Date.now(), name: "", amount: ""}])}>Add a place</Button></div></div>
      {Object.entries(LISTS).map(([k, [label, hint]]) => <Field key={k} label={label} hint={hint || "Separate with commas"}><input value={lists[k]} onChange={e => setLists({...lists, [k]: e.target.value})} /></Field>)}<label className="tick"><input type="checkbox" checked={remote} onChange={e => setRemote(e.target.checked)} />Include remote work</label></section>
      <section><h2>What it may do</h2>{toggle("submit", "Send applications for me", "Off: it prepares each one and you press Submit", "The agent will send real applications in your name. They cannot be taken back.")}{toggle("planner_control", "Let the AI planner decide", "Only openings it has read and approved go out", "Only openings the planner approves will be prepared and sent.")}{!c.planner_control && toggle("planner", "Compare with the AI planner", "It records its choices and changes nothing")}{toggle("consent", "Accept required privacy notices", "Ticks the boxes a form insists on", "The agent will accept employers' privacy policies and statements for you.")}{toggle("sync_inbox", "Watch Gmail for replies", "Reads subject lines only, and you confirm each match")}{toggle("email_me", "Email me updates", "When something is sent or needs you")}
        <h2>Limits</h2>{number("daily_cap", "Applications a day", "At most this many are sent")}{number("min_score", "Lowest match", "Out of 100. Anything below is left alone")}{number("cooldown_days", "Days between two at one company", "0 means no wait")}
        {!!s.saved_answers.length && <><h2>Answers it remembers</h2>{s.saved_answers.map(a => <div key={a.label} className="switch"><span><b>{a.label}</b><small>{a.value}</small></span><Button kind="quiet" run={() => s.act("forget_answer", {label: a.label}, "Forgotten")}>Forget</Button></div>)}</>}</section></div>
    <details className="log"><summary>Agent log and sources</summary><p>Watching {s.agent.boards.total.toLocaleString()} company sites. {s.agent.boards.day.toLocaleString()} were read in the last 24 hours.</p><table><thead><tr><th>Job</th><th>Last ran</th><th>Result</th></tr></thead><tbody>{s.agent.runs.map(r => <tr key={r.task}><td>{cap(r.task)}</td><td>{ago(r.minutes)}</td><td>{r.note}</td></tr>)}</tbody></table>
      {!!s.agent.coverage.length && <table><thead><tr><th>Source</th><th>Found</th><th>Good match</th><th>Sent</th><th>Needs you</th><th>Unclear</th></tr></thead><tbody>{s.agent.coverage.map(r => <tr key={r.platform}><td>{r.platform}</td><td>{r.found}</td><td>{r.eligible || 0}</td><td>{r.submitted}</td><td>{r.blocked}</td><td>{r.uncertain}</td></tr>)}</tbody></table>}</details></Page>;
}
