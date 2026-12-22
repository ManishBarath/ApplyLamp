

const REPO = import.meta.env.VITE_REPO_URL;
const STEPS = [["Finds", "It reads public job boards of thousands of companies on a schedule, and scores each opening against your resume."], ["Decides", "An AI planner reads the whole posting with tools and records apply, ask or skip, with its reason. You can overrule it."],
  ["Prepares", "It tailors a resume and letter. Code compares every number, tool and claim with your real resume and rejects what is not there."], ["Applies", "A browser fills in the employer's form. It never guesses: a question it cannot answer from your facts comes to you."], ["Learns", "It compares reply rates and gives advice only when the difference is statistically clear."]];
export function About() {
  return <div className="about"><p className="lead">Job Hunter is an open-source agent that looks for work while you are away. This is a demo: every company and person is made up, and nothing you do here is sent or stored.</p>
    <ol>{STEPS.map(([name, text]) => <li key={name}><b>{name}</b><p>{text}</p></li>)}</ol>
    <h3>What the AI may not do</h3><p>The model has no tool that can submit a form or send an email. Sending, the daily limit, duplicate checks and fact checks are plain code, so a posting with hidden instructions cannot make it send anything.</p>
    <h3>Built with</h3><p>Python, SQLite, Playwright and LLM tool calling. The interface is React, Motion and a hand-written WebGL scene, in which each application is one lantern.</p>
    {REPO && <div className="acts"><a className="btn main" href={REPO} target="_blank" rel="noreferrer"><span>See the code</span></a></div>}</div>;
}
