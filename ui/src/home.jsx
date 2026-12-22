import {CaretLeft, CaretRight, ListBullets} from "@phosphor-icons/react";
import {AnimatePresence, motion, useReducedMotion} from "motion/react";
import {useEffect, useRef, useState} from "react";
import {ago, day, duration, plural, useStore} from "./lib.js";
import {Button, Mark, Panel, spring} from "./parts.jsx";
import {KINDS, Task} from "./tasks.jsx";

const hello = () => { const h = new Date().getHours(); return h < 5 ? "Still up?" : h < 12 ? "Good morning." : h < 17 ? "Good afternoon." : "Good evening."; };

function Deck() {
  const {tasks, launch, going, left, settings, go} = useStore();
  const [at, setAt] = useState(tasks[0]?.id), [way, setWay] = useState(1), [list, setList] = useState(false);
  const spot = useRef(0), calm = useReducedMotion();
  let n = tasks.findIndex(t => t.id === at);
  if (n < 0) n = Math.min(spot.current, tasks.length - 1);
  useEffect(() => { spot.current = Math.max(0, n); if (tasks[n] && tasks[n].id !== at) setAt(tasks[n].id); });
  const move = by => { setWay(by); setAt(tasks[(n + by + tasks.length) % tasks.length].id); };
  const done = kind => { setWay(kind ? "up" : 1); if (kind) launch(); const next = tasks[n + 1] || tasks[0]; if (next && next.id !== tasks[n]?.id) setAt(next.id); };
  useEffect(() => {
    const key = e => { if (e.target.closest("input, textarea, select, [role=dialog]") || e.metaKey || e.ctrlKey || !tasks.length) return; if (e.key === "ArrowRight") move(1); if (e.key === "ArrowLeft") move(-1); };
    addEventListener("keydown", key); return () => removeEventListener("keydown", key);
  });
  const task = tasks[n];
  if (!task) return <div className="deck"><section className="card calm"><h2>Nothing needs you</h2><p>{settings.paused ? "The agent is paused." : left ? `The agent carries on. ${plural(going.length, "application")} ${going.length === 1 ? "is" : "are"} lined up to go out.` : "Today's limit is reached. The agent goes on tomorrow."}</p><div className="acts"><Button kind="main" run={async () => go("decisions")}>See what goes out next</Button></div></section></div>;
  const fly = calm ? {opacity: 0, transition: {duration: .08}} : null;
  const moves = {
    enter: w => fly || (w === "up" ? {opacity: 0, scale: .94, y: 26} : {opacity: 0, x: 46 * w}),
    rest: {opacity: 1, x: 0, y: 0, scale: 1},
    leave: w => fly || (w === "up" ? {opacity: 0, y: -330, scale: .22, transition: {duration: .55, ease: [.4, 0, .2, 1]}} : {opacity: 0, x: -46 * w, transition: {duration: .16}}),
  };
  return <div className="deck">
    <div className="count"><p><b>{plural(tasks.length, "thing needs", "things need")} you</b><span>{KINDS[task.kind]}</span></p>
      <div><button className="round" aria-label="See the whole list" onClick={() => setList(true)}><ListBullets size={18} weight="bold" /></button><button className="round" aria-label="Previous" onClick={() => move(-1)}><CaretLeft size={16} weight="bold" /></button><button className="round" aria-label="Next" onClick={() => move(1)}><CaretRight size={16} weight="bold" /></button></div></div>
    <div className="stack" data-more={Math.min(2, tasks.length - 1)}><AnimatePresence mode="popLayout" custom={way} initial={false}>
      <motion.section key={task.id} className="card" data-kind={task.kind} aria-label={KINDS[task.kind]} custom={way} variants={moves} initial="enter" animate="rest" exit="leave" transition={spring}><Task task={task} done={done} /></motion.section></AnimatePresence></div>
    <Panel open={list} close={() => setList(false)} title={plural(tasks.length, "thing needs", "things need") + " you"}><ul className="lines">{tasks.map((t, i) => <li key={t.id}>
      {tasks[i - 1]?.kind !== t.kind && <h3>{KINDS[t.kind]}<small>{tasks.filter(x => x.kind === t.kind).length}</small></h3>}
      <button className="line" onClick={() => { setWay(1); setAt(t.id); setList(false); }}><Mark name={["mail", "follow", "nudge"].includes(t.kind) ? t.title : t.sub} /><span><b>{t.title}</b><small>{t.sub}</small></span></button></li>)}</ul></Panel>
  </div>;
}

export function Home() {
  const s = useStore(), total = s.applied.length, talks = s.replied.filter(a => ["interview", "offer"].includes(a.status)).length;
  const line = !total ? "Each application the agent sends becomes a lantern over the lake."
    : `Each lantern is one of them. ${s.replied.length ? `${plural(s.replied.length, "has", "have")} a reply${talks ? `, and ${plural(talks, "is an interview", "are interviews")}` : ""}, and those burn brighter.` : "They burn brighter when an employer writes back."}`;
  return <div className="home">
    <motion.div className="hello" initial={{opacity: 0, y: 18}} animate={{opacity: 1, y: 0}} transition={{duration: .7, ease: [.2, .8, .2, 1]}}>
      <h1>{hello()}<br />{total ? <>{total.toLocaleString()} applications are out there.</> : <>The lake is quiet.</>}</h1>
      <p>{line}</p>
      <dl><div><dt>Sent today</dt><dd>{s.today}</dd></div><div><dt>Going out next</dt><dd>{s.going.length}</dd></div>{s.speed?.spotted.n >= 3 && <div><dt>Posted to spotted</dt><dd>{duration(s.speed.spotted.minutes)}</dd></div>}<div><dt>Openings found</dt><dd>{s.found.length.toLocaleString()}{s.more ? "+" : ""}</dd></div></dl>
    </motion.div>
    <Deck />
  </div>;
}

// The name on a lantern, when you point at it.
export function Lantern({spot, today}) {
  return <AnimatePresence>{spot && <motion.div key={spot.id} className="spot" style={{left: spot.x, top: spot.y}} initial={{opacity: 0, y: 6}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} transition={{duration: .16}}><b>{spot.company}</b><span>{spot.role || "Application"}</span><small>{spot.status}, {day(spot.day, today)}</small></motion.div>}</AnimatePresence>;
}
