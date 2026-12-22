# Security

## Reporting a problem

Please use **Report a vulnerability** on the Security page of this repository. Do not open a public issue, and never include your own
`.env`, `profile.json`, `jobs.db`, resume or screenshots of applications.

## What this program holds

Everything stays on your computer. These files are private, ignored by Git, and give access to your accounts:

| File | Holds |
|---|---|
| `.env` | Model keys, your Gmail app password, and the password it makes for Workday accounts |
| `profile.json`, `resume.yaml`, `resume.pdf` | Your details |
| `jobs.db`, `documents/`, `drafts/` | Every opening, application and letter |
| `addons/` | Your own code, and any login it saves |

A Gmail app password can read and send all your mail. Use a separate Gmail account for job hunting if you can, and remove the app
password at myaccount.google.com/apppasswords when you stop.

## What leaves your computer

- **To Google (Gemini), and to Groq if you set its key:** skills, work history, confirmed facts, job texts, and roles, dates and statuses of earlier
  applications. Your name, email, phone and links are removed. Google may use free-tier content to improve its products.
- **To Firecrawl, if you set its key:** search words such as a company name, your country and your school.
- **To employers:** your application, only when you send it or have turned sending on.

## How it protects you

- The dashboard listens on this computer only. It checks the address asked for, needs a secret that changes at every start, and forbids scripts from anywhere else.
  Do not put it on the internet or behind a public proxy: it has no accounts or login.
- Postings are treated as hostile. They are shown as plain text, only `https` forms on the board's own site are filled in, and
  instructions hidden in a posting cannot send anything: no tool the model has can submit a form.
- **Review and send** names the host before it types your details. A host it does not know needs your yes, and if the page
  moves to another host, nothing is typed. The agent's own rounds also stop if a form redirects off its service. For boards
  that may live on an employer's own domain (such as Recruitee), any `https` host counts as the board's.
- Sending is off until you turn it on. The daily cap, duplicate check and resume fact check are plain code.
- In Docker the port is published to `127.0.0.1` only, and the containers run without root rights.

## Known limits

- Anyone who can use your computer account can open these files. Encrypt your disk.
- A model can still misjudge a job or word an answer badly. Read what is sent in your name.
- An add-on runs with all your rights.
