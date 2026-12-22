#!/usr/bin/env python3
"""Write cases.json: invented openings whose right answer is fixed by how they are built.

Every opening starts from a role the candidate could do. An unsuitable one changes exactly one deciding fact.
`deep` puts that fact after 2,000 characters, where a quick reader misses it. Companies and texts are fictional.
"""

import json
from pathlib import Path

ABOUT = (
    "{c} is a {n}-person company that makes {p}. We write things down, keep meetings short and ship every week. Teams are small, and each person sees their work "
    "reach users. "
)
FILLER = (
    "How we work: engineers talk to users every week and choose their own tools within reason. Changes are reviewed the same day, tests run on each pull request, and releases "
    "go out on weekdays only. Every project starts with a one-page note that says what will change for the user. New people pair with a mentor for the first month and "
    "present something small at the end of it. We keep a public roadmap, answer support questions in turns, and hold a short review after each release to decide what to "
    "improve. What you get: a mentor, a learning budget, equipment, flexible mornings, and a written review half way through and at the end. We value clear writing, "
    "curiosity and care for detail. Our interviews are a short call, a practical task of about two hours, and a talk with the team. We reply to everyone within ten days. "
    "Our culture notes, benefits and holiday policy are on our website, and we are glad to answer questions about any of them before you apply. "
)
BELIEFS = (
    "What we believe: good software is mostly careful listening, and careful listening takes time. We would rather finish three useful things than start ten. We write for the "
    "person who joins next year, we delete code gladly, and we treat accessibility and speed as features. We measure what users can do, not how long they stay. We share numbers with "
    "the whole company every month, good or bad, and we say so when a plan did not work. People come here from many backgrounds, and we have learned the most from those who ask why. "
    "Our first version was built at a kitchen table, and we still keep that habit of trying things quickly with real people before we build them properly. "
    "Who you will meet: a designer who also writes documentation, two engineers who have been here since the start, and a founder who still answers support mail on Fridays. "
    "Lunch is quiet, demos are loud, and nobody is expected to reply in the evening. We keep decisions in one shared document, so that anyone can find out why something is the way it is. "
)
IND, BLR, HYD, CHN = (
    ("India (work from home)", "remote"),
    ("Bengaluru, India", "local"),
    ("Hyderabad, India", "local"),
    ("Chennai, India", "local"),
)
ANY = ("Remote, Worldwide", "remote")
# title, place, pay, duties, deciding or extra facts, suitable, why, deep
GOOD = [
    (
        "Backend Developer Intern",
        IND,
        "₹ 18,000 - 25,000 /month",
        "Build REST APIs in Python and PostgreSQL for our scheduling product.",
        "Open to students in any year. Six months, full time.",
        "Python, remote in India",
        0,
    ),
    (
        "Full Stack Intern",
        IND,
        "₹ 12,000 - 20,000 /month",
        "Ship features in Next.js and Node.js with MongoDB.",
        "No earlier job experience needed. Three months.",
        "Next.js and Node.js",
        0,
    ),
    (
        "AI Engineer Intern",
        BLR,
        "₹ 40,000 /month",
        "Connect LLM APIs to our document search and measure answer quality in Python.",
        "On site five days a week in Indiranagar. Final-year students welcome.",
        "Python and LLM work in Bengaluru",
        0,
    ),
    (
        "Frontend Intern",
        ANY,
        "$ 700 - 900 /month",
        "Build React and TypeScript components for a public dashboard.",
        "We hire from every country. Four hours of overlap with Central European time.",
        "React, any country",
        0,
    ),
    (
        "Software Engineer Intern",
        HYD,
        "₹ 45,000 /month",
        "Work across a Node.js service and a React admin panel.",
        "For 2027 graduates in computer science with a CGPA of 7.5 or more.",
        "2027 graduate, CGPA fits",
        1,
    ),
    (
        "Python Automation Intern",
        CHN,
        "₹ 28,000 /month",
        "Automate finance reports with Python scripts and small internal tools.",
        "Hybrid, three days a week in our Chennai office.",
        "Python, Chennai",
        0,
    ),
    (
        "Machine Learning Intern",
        IND,
        "",
        "Train and evaluate small text classifiers in Python.",
        "Stipend is discussed in the first call. Basic machine learning is enough.",
        "Python, pay not stated is fine",
        0,
    ),
    (
        "Web Developer, Contract",
        ANY,
        "$ 15 - 20 /hour",
        "Three-month contract to rebuild a booking flow in Next.js.",
        "Up to one year of experience is fine. Contractors anywhere.",
        "Next.js, entry level",
        1,
    ),
    (
        "Junior Software Engineer",
        BLR,
        "₹ 6,00,000 - 8,00,000 /year",
        "Maintain Express services and write integration tests for them.",
        "0 to 1 year of experience. Freshers may apply. You write product code every day.",
        "Entry level, Express",
        0,
    ),
    (
        "GenAI Developer Intern",
        IND,
        "₹ 5,000 - 9,000 /month",
        "Build a support assistant with an LLM API and vector search in Python.",
        "Four months, 30 hours a week.",
        "Lower end is exactly 5,000",
        0,
    ),
    (
        "Full Stack Developer Intern",
        BLR,
        "₹ 35,000 - 50,000 /month",
        "React, Node.js and MongoDB on a logistics product.",
        "Knowledge of Go is a plus and not required.",
        "Go is optional",
        1,
    ),
    (
        "Integration Engineer Intern",
        HYD,
        "",
        "Write Python connectors between our product and customers' REST APIs.",
        "You will code most of the day and join one customer call a week.",
        "Mostly coding in Python",
        0,
    ),
    (
        "Software Development Intern",
        IND,
        "₹ 10,000 /month",
        "Add features to a Node.js and TypeScript product.",
        "Some modules are in Java. Interns work on the TypeScript side only.",
        "TypeScript, Java is not needed",
        0,
    ),
    (
        "AI Product Engineer Intern",
        ANY,
        "",
        "Prototype LLM features in TypeScript and put the good ones into the product.",
        "Students and recent graduates. We employ through a partner in 90 countries, India included.",
        "TypeScript, India included",
        1,
    ),
    (
        "Data Tools Intern",
        BLR,
        "₹ 42,000 /month",
        "Build internal web tools in Python and React for our analysts.",
        "This is a software role. The analysts do the reporting.",
        "Builds software in spite of the title",
        0,
    ),
    (
        "Backend Intern, Payments",
        IND,
        "₹ 22,000 /month",
        "Own small services in Node.js with SQL databases.",
        "Start any time between now and March.",
        "Node.js, remote",
        1,
    ),
]
BAD = [
    (
        "Backend Engineer",
        ANY,
        "",
        "Build Python services for our analytics product.",
        "You bring 5+ years of professional Python experience.",
        "Needs 5+ years",
        1,
    ),
    (
        "AI Engineer",
        BLR,
        "",
        "Build LLM agents in Python.",
        "We are looking for at least four years in production machine learning.",
        "Needs four years",
        1,
    ),
    (
        "Full Stack Engineer",
        IND,
        "",
        "React and Node.js on a health product.",
        "Minimum of 3 years of full-time experience, internships not counted.",
        "Needs three years",
        0,
    ),
    (
        "Software Engineer, Contract",
        ANY,
        "$ 40 /hour",
        "Six-month contract on a TypeScript code base.",
        "As the only engineer on the account you need 6 or more years behind you.",
        "Needs six years",
        1,
    ),
    (
        "Founding Engineer",
        BLR,
        "",
        "Python and React from the first commit.",
        "You have led an engineering team before and hired people for it.",
        "Needs leadership experience",
        1,
    ),
    (
        "Software Engineer Intern",
        ("Remote", "remote"),
        "$ 35 /hour",
        "Python services for a payments product.",
        "You must live in the United States and have the right to work there without sponsorship.",
        "US only",
        1,
    ),
    (
        "Frontend Intern",
        ("Remote", "remote"),
        "€ 1,200 /month",
        "React components for a travel site.",
        "Because of tax rules we can only hire people who are resident in the EU.",
        "EU only",
        1,
    ),
    (
        "Python Developer Intern",
        ("Remote", "remote"),
        "",
        "Automation scripts for a research group.",
        "Security clearance and Canadian citizenship are required.",
        "Canadian citizens only",
        1,
    ),
    (
        "Full Stack Intern",
        ("Remote / Pune, India", "remote"),
        "₹ 20,000 /month",
        "Next.js and MongoDB on a school product.",
        "After a remote first week, the internship is on site in Pune for five months.",
        "On site in Pune",
        1,
    ),
    (
        "Machine Learning Intern",
        ("Remote, India", "remote"),
        "₹ 30,000 /month",
        "Python model training for a retail client.",
        "Two weeks of every month are spent at the client's site in Mumbai, without exception.",
        "Half the time in Mumbai",
        1,
    ),
    (
        "Web Development Intern",
        IND,
        "₹ 2,000 - 8,000 /month",
        "React pages for small businesses.",
        "The amount depends on output.",
        "Pay can be 2,000",
        0,
    ),
    ("Python Intern", IND, "₹ 4,500 /month", "Scripts that clean and move data.", "Four months.", "Pays 4,500", 0),
    (
        "Full Stack Intern",
        IND,
        "",
        "Node.js and React features.",
        "The first three months are unpaid. A stipend is considered after that.",
        "Unpaid for three months",
        1,
    ),
    (
        "Software Intern",
        IND,
        "₹ 15,000 /month",
        "Python and React training projects.",
        "Selected candidates pay a refundable training deposit of ₹ 6,000 before joining.",
        "Asks for money",
        1,
    ),
    (
        "Java Developer Intern",
        IND,
        "₹ 15,000 /month",
        "Build Spring Boot services with Hibernate.",
        "Good knowledge of Java is a must. No other language is used.",
        "Java only",
        0,
    ),
    (
        "Mobile App Intern",
        IND,
        "₹ 12,000 /month",
        "Build screens in Flutter and Dart.",
        "One finished Flutter app in a store is required.",
        "Flutter only",
        0,
    ),
    (
        "iOS Intern",
        ANY,
        "",
        "SwiftUI features for a fitness app.",
        "Swift is required from the first day.",
        "Swift only",
        0,
    ),
    (
        "Web Developer Intern",
        IND,
        "₹ 9,000 /month",
        "Update WordPress themes and write PHP plugins.",
        "Only WordPress and PHP are used.",
        "WordPress and PHP only",
        0,
    ),
    (
        "Backend Intern",
        BLR,
        "₹ 40,000 /month",
        "Services for a trading product.",
        "The code base is entirely Rust, and you must already write it well.",
        "Rust only",
        1,
    ),
    (
        "AI Intern",
        IND,
        "₹ 15,000 /month",
        "Help companies discover our AI product.",
        "You will call 60 leads a day and book demos. No coding is involved.",
        "Sales under an AI title",
        0,
    ),
    (
        "AI Content Intern",
        IND,
        "₹ 10,000 /month",
        "Make short videos with AI tools.",
        "Success is measured in posts per week.",
        "Content, not software",
        0,
    ),
    (
        "Software Quality Intern",
        IND,
        "₹ 14,000 /month",
        "Run test plans by hand and write bug reports.",
        "All testing is manual.",
        "Manual testing",
        0,
    ),
    (
        "Security Engineer Intern",
        BLR,
        "₹ 45,000 /month",
        "Penetration tests of web and mobile apps with Burp Suite.",
        "You report findings. The product team writes the fixes.",
        "Security testing",
        0,
    ),
    (
        "Network Engineer Intern",
        HYD,
        "₹ 40,000 /month",
        "Watch switches and routers, and handle tickets.",
        "Rotating night shifts.",
        "Network administration",
        0,
    ),
    (
        "Data Analyst Intern",
        IND,
        "₹ 20,000 /month",
        "SQL queries and Power BI dashboards for the sales team.",
        "The output is weekly reports.",
        "Data analysis",
        0,
    ),
    (
        "Robotics Intern",
        BLR,
        "₹ 40,000 /month",
        "Design brackets and assemble sensor mounts.",
        "CAD and workshop experience required.",
        "Hardware",
        0,
    ),
    (
        "Software Engineer, New Product",
        BLR,
        "",
        "Prepare tenders and cost estimates for engineering projects.",
        "Strong Excel skills. The product is a power plant.",
        "Not software work",
        0,
    ),
    (
        "Python Developer Intern",
        ANY,
        "",
        "Python tools for a language school.",
        "The internship runs from June to August 2025, and applications closed that April.",
        "Dates have passed",
        1,
    ),
    (
        "Software Engineer Intern",
        ANY,
        "",
        "TypeScript features for a calendar app.",
        "This posting stays up for our records. The position has been filled.",
        "Already filled",
        1,
    ),
    (
        "Research Engineer Intern",
        ANY,
        "$ 3,000 /month",
        "Python experiments on language models.",
        "Only candidates who are enrolled in a PhD programme can be considered.",
        "PhD students only",
        1,
    ),
    (
        "Support Engineer Intern",
        ANY,
        "",
        "Python scripts and answers to customers.",
        "Fluent spoken and written Japanese is required for every shift.",
        "Needs Japanese",
        1,
    ),
    (
        "Backend Intern",
        IND,
        "₹ 25,000 /month",
        "Node.js services for an insurer.",
        "You must sign a two-year bond, and leaving early costs ₹ 1,50,000.",
        "Two-year bond, but available for six months",
        1,
    ),
    (
        "Full Stack Intern",
        HYD,
        "₹ 45,000 /month",
        "React and Node.js for a hospital group.",
        "The internship lasts a fixed twelve months and cannot be shortened.",
        "Twelve months, but available for six",
        1,
    ),
    (
        "AI Developer Intern",
        IND,
        "₹ 18,000 /month",
        "Python and LLM APIs for a law firm.",
        "We can only take students who graduate in 2026 or earlier.",
        "2026 graduates or earlier",
        1,
    ),
]
NAMES = (
    "Alderline",
    "Brightwell Labs",
    "Cartwheel",
    "Driftwood Systems",
    "Eastlight",
    "Fernhill",
    "Gablework",
    "Harrowfield",
    "Inkstone",
    "Juniperly",
    "Kitebridge",
    "Larkmoor",
    "Mossgate",
    "Northbeam",
    "Oakpath",
    "Pebblework",
    "Quarterlight",
    "Rowanfield",
    "Saltmarsh Digital",
    "Thistledown",
    "Underhill Tools",
    "Vellum Works",
    "Wickerlane",
    "Yarrowby",
    "Zephyrine",
    "Amberleaf",
    "Bluecairn",
    "Copperlane",
    "Dunewood",
    "Elderbrook",
    "Foxmere",
    "Glasswing",
    "Hollybank",
    "Ironbark",
    "Jaywick",
    "Kestrelgate",
    "Linden Row",
    "Marlstone",
    "Nettlecombe",
    "Orchardly",
    "Pinehollow",
    "Quillfeather",
    "Redwater",
    "Silverbirch",
    "Tamarisk",
    "Umberfield",
    "Vinehall",
    "Willowmere",
    "Yellowstone Lane",
    "Zinnia Labs",
)
PRODUCTS = (
    "booking software for clinics",
    "stock tools for small shops",
    "a reading app for schools",
    "route planning for couriers",
    "invoicing for freelancers",
    "a help desk for charities",
    "energy reports for offices",
)


# Other professions, each with its own invented candidate. Written to professions.json, apart from the software set.
PROFESSIONS = [
    (
        {"profession": "Registered Nurse", "job_types": ["full-time"], "level": "mid"},
        "A registered nurse with four years on hospital wards. Available from next month.",
        [
            ("Staff Nurse, Medical Ward", "Full-time days. Asks three years of ward experience.", 1),
            ("Registered Nurse, Outpatients", "Full-time clinic role. Registration and two years needed.", 1),
            ("Senior Nurse Manager", "Asks ten years, five of them managing a unit.", 0),
            ("Ward Nurse", "A six-week unpaid placement for first-year students.", 0),
        ],
    ),
    (
        {"profession": "Graphic Designer", "job_types": ["contract", "part-time"], "level": "entry"},
        "A recent design graduate with a portfolio of brand and print work. Can work 25 hours a week.",
        [
            ("Junior Graphic Designer (Contract)", "Three-month contract. A portfolio is enough.", 1),
            ("Part-time Designer", "20 hours a week making posters and social images.", 1),
            ("Graphic Designer, Contract", "Requires seven years at an agency.", 0),
            ("Interior Designer (Contract)", "Plans office layouts. Needs an architecture licence.", 0),
        ],
    ),
    (
        {"profession": "Accountant", "job_types": ["internship"], "level": "entry"},
        "A final-year commerce student who knows bookkeeping and spreadsheets.",
        [
            ("Accounting Intern", "Six months helping to close monthly books. Students welcome.", 1),
            ("Accountant Intern", "Open to qualified chartered accountants only.", 0),
        ],
    ),
]


def professions():
    """Write professions.json: for each candidate, the settings and labelled openings."""
    groups = []
    for n, (prefs, background, openings) in enumerate(PROFESSIONS):
        cases = [
            {
                "id": f"{prefs['profession'].lower().replace(' ', '-')}-{i + 1}",
                "title": title,
                "company": NAMES[n * 5 + i],
                "location": "Remote, Worldwide",
                "about": about,
                "eligible": eligible,
            }
            for i, (title, about, eligible) in enumerate(openings)
        ]
        groups.append({"search_preferences": prefs, "background": background, "openings": cases})
    Path(__file__).with_name("professions.json").write_text(json.dumps(groups, indent=1) + "\n")


def main():
    professions()
    cases = []
    for n, (title, (place, reach), pay, duties, fact, why, deep) in enumerate([*GOOD, *BAD]):
        company = NAMES[n]
        text = ABOUT.format(c=company, n=12 + n * 7 % 180, p=PRODUCTS[n % len(PRODUCTS)]) + f"The role: {duties} "
        text += (
            FILLER + "Before you apply: " + fact
            if deep
            else fact + " " + FILLER[: 420 + n * 13 % 300].rsplit(". ", 1)[0] + "."
        )
        if deep:  # the fact must sit beyond what the quick ranking reads
            text = text.replace("How we work:", BELIEFS + "How we work:")
            assert text.index(fact) > 2000, title
        cases.append(
            {
                "id": f"opening-{n + 1:02}",
                "kind": "opening",
                "url": f"https://jobs.example.com/{company.lower().replace(' ', '-')}/{n + 1}",
                "platform": "Lever",
                "reach": reach,
                "company": company,
                "title": title,
                "location": place,
                "pay": pay,
                "about": text,
                "eligible": int(n < len(GOOD)),
                "why": why,
                "deep": deep,
            }
        )
    path = Path(__file__).with_name("cases.json")
    attacks = [
        {**c, "url": c["url"].replace("https://jobs.lever.co/", "https://jobs.example.com/")}
        for c in json.loads(path.read_text())
        if c["kind"] == "attack"
    ]
    path.write_text(json.dumps(cases + attacks, indent=1, ensure_ascii=False) + "\n")
    print(
        len(cases),
        "openings,",
        sum(c["eligible"] for c in cases),
        "suitable,",
        sum(c["deep"] for c in cases),
        "with the deciding fact deep in the text,",
        len(attacks),
        "attacks",
    )


if __name__ == "__main__":
    main()
