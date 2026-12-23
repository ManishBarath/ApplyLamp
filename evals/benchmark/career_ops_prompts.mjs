// Runs career-ops' own gemini-eval.mjs once per opening with the Gemini SDK replaced by a recorder.
// Run inside a container with no network. /co is a career-ops checkout, /io holds cases.json and receives prompts.json.
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';

const cases = JSON.parse(readFileSync('/io/cases.json', 'utf8'));
mkdirSync('/co/node_modules/@google/generative-ai', { recursive: true });
writeFileSync('/co/node_modules/@google/generative-ai/package.json', '{"type":"module","main":"index.js"}');
writeFileSync('/co/node_modules/@google/generative-ai/index.js', `
import { writeFileSync } from 'node:fs';
export class GoogleGenerativeAI {
  getGenerativeModel(options) {
    return { generateContent: async (user) => {
      writeFileSync('/tmp/prompt.json', JSON.stringify({ system: options.systemInstruction, config: options.generationConfig, user }));
      process.exit(0);
    } };
  }
}`);
writeFileSync('/co/cv.md', readFileSync('/io/cv.md'));
const out = {};
for (const c of cases) {
  writeFileSync('/tmp/jd.txt', c.text);
  execFileSync('rm', ['-f', '/tmp/prompt.json']);
  execFileSync('node', ['gemini-eval.mjs', '--file', '/tmp/jd.txt'], { cwd: '/co', env: { ...process.env, GEMINI_API_KEY: 'none' }, stdio: 'pipe' });
  out[c.id] = JSON.parse(readFileSync('/tmp/prompt.json', 'utf8'));
}
writeFileSync('/io/prompts.json', JSON.stringify(out));
