import {createContext, useContext} from "react";
import {toast} from "sonner";
import {answer} from "./demo.js";

// The public demo has no server: demo.js answers in the browser, with fictional data.
export const DEMO = import.meta.env.MODE === "demo";
const TOKEN = document.querySelector('meta[name="api-token"]')?.content;
export const Store = createContext(null);
export const useStore = () => useContext(Store);

export async function api(path, body) {
  if (DEMO) return answer(path, body).catch(e => { toast.error(e.message); throw Object.assign(e, {told: true}); });
  let res, json;
  try {
    res = await fetch("/api/" + path, {method: body ? "POST" : "GET", headers: {"X-Token": TOKEN}, body: body && JSON.stringify(body)});
    json = await res.json();
  } catch {
    json = {error: "The dashboard server did not answer. Start it again with ./run.sh web, then reload this page."};
  }
  if (!res?.ok) { toast.error(json.error, {duration: 9000}); throw Object.assign(new Error(json.error), {told: true}); }
  return json;
}
export const fileUrl = (which, url) => `/doc?which=${which}&token=${TOKEN}&url=${encodeURIComponent(url)}`;
export const safe = url => !DEMO && /^https?:\/\//i.test(url || "") ? url : undefined;
export const copy = async text => { await navigator.clipboard.writeText(text); toast("Copied"); };

export const REPLIED = ["offer", "interview", "assessment", "replied", "rejected"];
export const FLOWS = {careers: "Company sites", boards: "Job boards", startups: "Startups"};
export const score = i => i.ai ?? i.score;
export const plural = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
export const cap = s => String(s || "").replace(/^./, c => c.toUpperCase());
export const place = i => [i.company || "Company not listed", i.location].filter(Boolean).join(", ");
const LIMIT = 250; // the server sends at most this many openings per source
export const counted = list => list.length.toLocaleString() + (list.length >= LIMIT ? "+" : "");
export const duration = m => m < 60 ? `${m} min` : m < 2880 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} d`;
export const ago = m => m < 2 ? "just now" : m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
export const day = (iso, today = "") => {
  const d = new Date(iso + "T00:00");
  return isNaN(d) ? iso : iso === today ? "Today" : d.toLocaleDateString(undefined, {day: "numeric", month: "short", ...(today && iso.slice(0, 4) !== today.slice(0, 4) ? {year: "numeric"} : {})});
};

const ended = q => ["submitted", "unsure", "submitting"].includes(q.status);
export const missing = q => [...new Map(q.plan.filter(f => f.missing).map(f => [f.label, f])).values()];

// Everything the screens need, worked out once per load.
export function derive(data) {
  const {settings: s, planner, queue, runs} = data.agent;
  const doubt = "The planner asks: ";
  const stuck = queue.filter(q => q.status === "needs_you").sort((a, b) => missing(a).length - missing(b).length || b.ai - a.ai);
  const tasks = [
    ...data.mail_review.map(m => ({kind: "mail", id: "mail:" + m.id, title: m.company, sub: m.role, item: m})),
    ...stuck.filter(q => missing(q).length).map(q => ({kind: "ask", id: q.url, title: q.title, sub: q.company, item: q})),
    ...stuck.filter(q => !missing(q).length && q.detail.startsWith(doubt)).map(q => ({kind: "doubt", id: q.url, title: q.title, sub: q.company, item: q, text: q.detail.replace(doubt, "")})),
    ...queue.filter(q => ["unsure", "submitting"].includes(q.status)).map(q => ({kind: "receipt", id: q.url, title: q.title, sub: q.company, item: q})),
    ...(s.submit ? [] : queue.filter(q => q.status === "ready").map(q => ({kind: "ready", id: q.url, title: q.title, sub: q.company, item: q}))),
    ...data.applied.filter(a => a.channel === "email" && a.email && !a.followed && !a.replied && !a.bounced && a.age >= data.followup_days).map(a => ({kind: "follow", id: "mail-" + a.key, title: a.company, sub: a.role, item: a})),
    ...data.contacts.filter(c => c.status === "contacted" && c.age >= data.nudge_days).map(c => ({kind: "nudge", id: "person:" + c.url, title: c.name, sub: c.company, item: c})),
    ...stuck.filter(q => !missing(q).length && !q.detail.startsWith(doubt)).map(q => ({kind: "finish", id: q.url, title: q.title, sub: q.company, item: q, text: q.detail})),
  ];
  const verdict = new Map(planner.decisions.map(d => [d.url, d])), queued = new Set(queue.map(q => q.url)), sentUrls = new Set(data.applied.map(a => a.url));
  const going = [
    ...queue.filter(q => ["ready", "review"].includes(q.status) && !(s.planner_control && verdict.get(q.url)?.action === "skip"))
      .map(q => ({...q, reason: verdict.get(q.url)?.reason || (q.status === "review" ? "You answered its questions. The form is checked again next." : "The form is prepared.")})),
    ...(s.planner_control ? planner.decisions.filter(d => d.action === "apply" && !queued.has(d.url) && !sentUrls.has(d.url)).map(d => ({...d, ai: d.score})) : []),
  ].sort((a, b) => b.ai - a.ai);
  const gone = new Set([...sentUrls, ...queue.filter(q => ended(q) || q.status === "needs_you").map(q => q.url)]);
  const last = Math.min(...runs.map(r => r.minutes));
  const today = queue.filter(q => ended(q) && q.updated.startsWith(data.today)).length;
  return {
    ...data, settings: s, planner, tasks, going, today, today_date: data.today, left: Math.max(0, s.daily_cap - today),
    turned: planner.decisions.filter(d => d.action !== "apply" && !gone.has(d.url) && d.score >= s.min_score),
    replied: data.applied.filter(a => REPLIED.includes(a.status)),
    found: Object.values(data.flows).flat(), more: Object.values(data.flows).some(f => f.length >= LIMIT),
    last: Number.isFinite(last) ? last : null,
  };
}
