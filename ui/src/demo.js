// Stands in for web.py in the public demo. Everything happens in this tab: nothing is stored, sent or requested.
import saved from "./demo-data.json";

const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
let state;
// The data was saved on one day. Move every date so that it looks like today.
function fresh() {
  const shift = Math.round((new Date(iso(new Date()) + "T12:00") - new Date(saved.today + "T12:00")) / 864e5);
  return JSON.parse(JSON.stringify(saved).replace(/\b\d{4}-\d{2}-\d{2}\b/g, d => { const t = new Date(d + "T12:00"); t.setDate(t.getDate() + shift); return iso(t); }));
}
const wait = ms => new Promise(done => setTimeout(done, ms));
const queued = url => state.agent.queue.find(q => q.url === url);
const every = () => Object.values(state.flows).flat();
const unqueue = url => { state.agent.queue = state.agent.queue.filter(q => q.url !== url); };
const forgetOpening = url => { for (const k in state.flows) state.flows[k] = state.flows[k].filter(i => i.url !== url); };
const record = (company, role, url, channel) => state.applied.unshift({key: company + url, company, role, url, day: state.today, channel, status: "applied", events: [], draft: ""});
const application = key => state.applied.find(a => a.key === key);
const letter = i => `Dear ${i.company || "hiring"} team,\n\nI would like to join you as ${/^[aeiou]/i.test(i.title) ? "an" : "a"} ${i.title}. I built a booking app for college labs with Next.js, Node.js and MongoDB that 200 students use, and a Python service that answers questions about course notes with an LLM API.\n\nIn my last internship I wrote React components and REST APIs in TypeScript. I can start now and work full time for six months.\n\nThank you for reading.`;

const actions = {
  settings: d => { Object.assign(state.agent.settings, d); },
  resume: d => { const q = queued(d.url); q.plan = q.plan.map(f => { const a = d.answers.find(x => x.label === f.label); return a ? {...f, value: a.value, missing: false} : f; }); q.status = "review"; q.detail = "Answers saved for review"; state.saved_answers.push(...d.answers.filter(a => a.reuse).map(({label, value}) => ({label, value}))); },
  approve: d => { const p = state.agent.planner.decisions.find(x => x.url === d.url); if (p) Object.assign(p, {action: "apply", reason: "You approved it."}); const q = queued(d.url); if (q) q.status = "review"; },
  skip: d => { unqueue(d.url); forgetOpening(d.url); state.agent.planner.decisions = state.agent.planner.decisions.filter(p => p.url !== d.url); },
  hide: d => forgetOpening(d.url),
  confirm: d => { queued(d.url).status = "submitted"; const q = queued(d.url); record(q.company, q.title, q.url, "agent"); },
  mark: d => { const i = queued(d.url) || every().find(x => x.url === d.url); unqueue(d.url); forgetOpening(d.url); record(d.company, i?.title || "", d.url, "you"); },
  status: d => { application(d.key).status = d.status; },
  review_mail: d => { const m = state.mail_review.find(x => x.id === d.id); state.mail_review = state.mail_review.filter(x => x !== m); if (d.accept) application(m.application).status = m.stage; },
  contact_status: d => { Object.assign(state.contacts.find(c => c.url === d.url), {status: d.status, age: 0, updated: state.today}); },
  followup: d => { application(d.key).followed = state.today; },
  forget_answer: d => { state.saved_answers = state.saved_answers.filter(a => a.label !== d.label); },
  preferences: d => { const {goal, ...rest} = d; state.goal = goal; Object.assign(state.preferences, rest); state.currency = d.currency; },
  company: d => { state.flows.startups.unshift({url: "https://example.com/" + d.company, flow: "startups", platform: "Added by you", company: d.company, title: "", location: "", score: 50, ai: null, why: ["Added by you, not scored"], website: d.website, first_seen: state.today}); },
  application: d => record(d.company, d.role, d.url, "you"),
  destination: d => ({host: new URL(d.url).hostname, known: true}),
  review: () => { throw new Error("In the real app, Chrome opens here with the form filled in."); },
  save: () => {}, send: d => { record(d.key, "Startup email", "", "email"); state.sent_today++; },
  replies: async () => { await wait(900); return {log: "No new replies"}; },
  search: async () => { await wait(1400); return {log: "Search finished. The demo has no live openings."}; },
  documents: async d => { await wait(1300); return {letter_text: letter(queued(d.url) || every().find(i => i.url === d.url)), missing: ["Kubernetes"], model: "the demo"}; },
  why: async () => { await wait(900); return {why: "I like small teams that ship every week, and this role uses the stack I already build with.", model: "the demo"}; },
  tailor: async () => { await wait(900); return {body: "I build web apps with React and Node.js, and I would like to help your team this season. Would a short call be useful?"}; },
  compose: async d => { await wait(500); const i = every().find(x => x.url === d.url); return {key: i.company, company: i.company, to: "hello@example.com", options: ["hello@example.com"], subject: `Internship at ${i.company}`, body: `Hi ${i.company} team,\n\nI saw what you are building and would like to help. I work with React, Node.js and Python.\n\nWould a short call be useful?`, source: "", website: ""}; },
  people: async d => { await wait(1100); const key = d.company.toLowerCase(), people = [["Mira Sample", "Engineering lead", "engineer"], ["Jon Placeholder", "Talent partner", "recruiter"]].map(([name, role, kind]) => ({url: `https://example.com/${key}/${name}`, key, company: d.company, name, headline: `${role} at ${d.company}`, kind, role: d.role, job_url: "", status: "to contact", updated: state.today, age: 0, note: `Hi ${name.split(" ")[0]}, I'm applying for ${d.role || "a role"} at ${d.company}. Would you be open to referring me?`, message: `Hi ${name.split(" ")[0]},\n\nI'm applying for ${d.role || "a role"} at ${d.company} and would value your view of the team.`}));
    const had = state.contacts.filter(c => c.key === key); if (!had.length) state.contacts.push(...people); return {people: had.length ? had : people}; },
};

export async function answer(path, body) {
  state ??= fresh();
  await wait(120);
  if (path === "state") return structuredClone(state);
  const act = actions[path];
  if (!act) throw new Error("The demo cannot do this.");
  return structuredClone(await act(body || {}) || {});
}
