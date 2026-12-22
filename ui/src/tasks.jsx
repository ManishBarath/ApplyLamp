import {useState} from "react";
import {toast} from "sonner";
import {missing, plural, safe, day, copy, api, useStore} from "./lib.js";
import {Button, Choice, Field, Mark, Match, Out, Select} from "./parts.jsx";

export const KINDS = {mail: "A reply came in", ask: "Questions to answer", doubt: "The agent is unsure", receipt: "Check it was sent", ready: "Ready to submit", follow: "Follow up", nudge: "Nudge someone", finish: "Finish the form"};
const drafts = new Map(); // half-written answers survive going elsewhere

function Top({q, title, sub, name = sub}) {
  return <div className="who"><Mark name={name} big /><div><h2>{title}</h2><p>{sub}{q?.location ? `, ${q.location}` : ""}</p></div>{q && <Match n={q.ai} />}</div>;
}
function Tools({q}) {
  const {documents, people} = useStore();
  return <div className="links"><Out href={safe(q.url)}>Read the posting</Out><Button kind="quiet" run={() => documents(q)}>Resume and letter</Button><Button kind="quiet" run={() => people(q.company, q.title, q.url)}>Find people</Button></div>;
}
function ByHand({q, done}) {
  const {applied_by_hand, review, act} = useStore();
  return <><Button run={() => review(q)}>Review and send</Button>
    <Button run={async () => { if (await applied_by_hand(q)) done("sent"); }}>I applied</Button>
    <Button kind="quiet" run={async () => { await act("skip", {url: q.url}, "Skipped"); done(); }}>Skip</Button></>;
}
const Given = ({q}) => {
  const list = q.plan.filter(f => !f.missing && f.value);
  return list.length ? <details><summary>What the agent will answer ({list.length})</summary><dl>{list.map((f, i) => <div key={i}><dt>{f.label}</dt><dd>{/\.pdf$/.test(f.value) ? String(f.value).split("/").pop() : String(f.value)}</dd></div>)}</dl></details> : null;
};

function Questions({q, done}) {
  const {load} = useStore();
  const [kept, setKept] = useState(() => drafts.get(q.url) || {});
  const [bad, setBad] = useState([]);
  const asks = missing(q);
  const put = (label, part) => setKept(k => { const next = {...k, [label]: {value: "", reuse: false, ...k[label], ...part}}; drafts.set(q.url, next); return next; });
  const save = async () => {
    const empty = asks.filter(f => !kept[f.label]?.value.trim()).map(f => f.label);
    setBad(empty);
    if (empty.length) return requestAnimationFrame(() => document.querySelector(".question.bad :is(textarea, input, select)")?.focus());
    await api("resume", {url: q.url, answers: asks.map(f => ({label: f.label, value: kept[f.label].value, reuse: kept[f.label].reuse && f.reusable !== false}))});
    drafts.delete(q.url);
    done("saved");
    toast.success("Saved. The agent checks the form again on its next round.");
    await load();
  };
  return <><Top q={q} title={q.title} sub={q.company} /><div className="body">
    {asks.map(f => { const k = kept[f.label] || {value: "", reuse: false}, set = value => { put(f.label, {value}); setBad(b => b.filter(l => l !== f.label)); }, wrong = bad.includes(f.label), name = f.label.replace(/\s*[*✱]\s*$/, ""), options = f.choices || [];
      return <fieldset key={f.label} className={"question" + (wrong ? " bad" : "")}><legend>{name}</legend>
        {!options.length ? <textarea aria-label={name} rows={2} maxLength={5000} value={k.value} placeholder="Your answer" onChange={e => set(e.target.value)} />
          : options.length <= 4 && options.every(o => o.length < 40) ? <Choice label={name} options={options} value={k.value} set={set} />
          : <Select label={name} options={[["", "Choose an answer"], ...options.map(o => [o, o])]} value={k.value} set={set} />}
        {wrong && <p className="wrong" role="alert">This one needs an answer.</p>}
        {f.reusable !== false && <label className="tick"><input type="checkbox" checked={k.reuse} onChange={e => put(f.label, {reuse: e.target.checked})} />Remember this answer for other jobs</label>}</fieldset>; })}
    <Tools q={q} /><Given q={q} /></div>
    <footer><Button kind="main" run={save}>{asks.length > 1 ? `Save ${asks.length} answers` : "Save answer"}</Button><ByHand q={q} done={done} /></footer></>;
}
function Receipt({q, done}) {
  const {act} = useStore(), [text, setText] = useState("");
  return <><Top q={q} title={q.title} sub={q.company} /><div className="body"><h3>Did this one go through?</h3><p>The agent pressed Submit but saw no confirmation. It will not try again, so the employer never gets it twice. Look for a confirmation email.</p>
    <Field label="What confirmation did you get?"><input value={text} placeholder="Such as an email from the employer" onChange={e => setText(e.target.value)} /></Field><Tools q={q} />
    {q.detail && <details><summary>What the agent saw</summary><p>{q.detail}</p></details>}</div>
    <footer><Button kind="main" run={async () => { if (!text.trim()) throw new Error("Say what confirmed it, such as an email."); await act("confirm", {url: q.url, evidence: text.trim()}, "Recorded as sent"); done("sent"); }}>It was sent</Button>
      <Button kind="quiet" run={async () => { await act("skip", {url: q.url}, "Skipped"); done(); }}>Skip job</Button></footer></>;
}
function Follow({a, done}) {
  const {sendFollowUp} = useStore(), key = "f:" + a.key, [body, setBody] = useState(() => drafts.get(key) || a.draft);
  return <><Top title={a.company} sub={a.role || "Startup email"} name={a.company} /><div className="body"><p>You emailed {a.email} on {day(a.day)}, {plural(a.age, "day")} ago, and heard nothing yet.</p>
    <Field label="Follow-up"><textarea rows={8} value={body} onChange={e => { setBody(e.target.value); drafts.set(key, e.target.value); }} /></Field></div>
    <footer><Button kind="main" run={async () => { if (await sendFollowUp(a, body)) done("sent"); }}>Send follow-up</Button></footer></>;
}

export function Task({task, done}) {
  const {act, contact} = useStore(), q = task.item;
  switch (task.kind) {
    case "ask": return <Questions q={q} done={done} />;
    case "receipt": return <Receipt q={q} done={done} />;
    case "follow": return <Follow a={q} done={done} />;
    case "mail": return <><Top title={q.company} sub={q.role} name={q.company} /><div className="body"><h3>This looks like: {q.stage}</h3><blockquote>{q.subject}</blockquote><p>The match comes from the subject line only, so check it first.</p></div>
      <footer><Button kind="main" run={async () => { await act("review_mail", {id: q.id, accept: true}, "Recorded"); done("reply"); }}>Record {q.stage}</Button><Button run={async () => { await act("review_mail", {id: q.id, accept: false}, "Dismissed"); done(); }}>Not this job</Button></footer></>;
    case "nudge": return <><Top title={q.name} sub={q.company} name={q.name} /><div className="body"><p>{q.headline}</p><p>You wrote about {q.role || "a role"} {plural(q.age, "day")} ago. Nothing is recorded since.</p><Field label="Message"><textarea readOnly rows={7} value={q.message} /></Field></div>
      <footer><Button kind="main" run={() => copy(q.message)}>Copy message</Button><Out kind="" href={safe(q.url)}>Open profile</Out>{contact(q)}</footer></>;
    default: { const words = {doubt: ["The agent is not sure about this one", task.text], ready: ["Everything is filled in", "Sending is off, so open the form, check it and press Submit."], finish: ["The agent could not finish this form", task.text || "Open the form and complete it yourself."]}[task.kind];
      return <><Top q={q} title={q.title} sub={q.company} /><div className="body"><h3>{words[0]}</h3><p>{words[1]}</p><Tools q={q} /><Given q={q} /></div>
        <footer>{task.kind === "doubt" && <Button kind="main" run={async () => { await act("approve", {url: q.url}, "Approved. Your limits still apply."); done("saved"); }}>Go ahead and apply</Button>}<ByHand q={q} done={done} /></footer></>; }
  }
}
