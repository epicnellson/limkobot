"""Seed the knowledge base with the university website, fee and admissions content.

Idempotent: documents are matched by title. Existing rows are updated in place
and re-chunked, so re-running after a content update never duplicates entries.

Usage (from the repo root):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\seed_university_knowledge.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\seed_university_knowledge.py --dry-run
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import SessionLocal  # noqa: E402
from app.models import Document  # noqa: E402
from app.services import ingest_service  # noqa: E402

WEBSITE = "https://luct-sl.vercel.app"

DOCUMENTS: list[dict] = [
    {
        "title": "Public Notice: 2026/2027 Admission Applications",
        "category": "Admissions",
        "source_type": "manual",
        "source_url": "https://www.limkokwing.edu.sl",
        "content": """
PUBLIC NOTICE
The Limkokwing University of Creative Technology hereby informs prospective
candidates and the general public that application forms for admission into the
Faculty of Creative Technology for the 2026/2027 academic year are now
available at a fee of NLE 250.

Applicants who wish to apply are advised to visit our website,
www.limkokwing.edu.sl for entry requirements into all the Degree and Diploma
programmes of Limkokwing University, or our campus at 51 Regent Road, Freetown.

The deadline for submitting applications is October 31, 2026.

Be the best. Be a proud Limkokwing Graduate with innovative Degree and Diploma
programmes.

Available Courses:

1. Department of Information Communication and Technology
   I. BSc (Hons) in Business Information Technology
   II. BSc (Hons) in Information Technology
   III. BSc (Hons) in Software Engineering with Multimedia
   IV. BSc (Hons) in Information and Communication Technology
   V. Diploma in Information Technology
   VI. Certificate in Information Technology

2. Department of Business Management and Globalization
   I. BSc (Hons) in Accounting
   II. BSc (Hons) in Banking and Finance
   III. B Bus (Hons) in International Business
   IV. B Bus (Hons) in Business Administration
   V. B Bus (Hons) in Entrepreneurship
   VI. BA (Hons) in Tourism Management
   VII. Diploma in International Business
   VIII. Diploma in Banking and Finance

3. Department of Architecture and Design Innovation
   I. BA (Hons) in Interior Architecture
   II. Diploma in Architecture Technology
   III. Diploma in Graphic Design Technology
   IV. Diploma in Sound and Music Technology
   V. Diploma in Digital Photography

4. Department of Communications, Media and Broadcasting
   I. B Comm. (Hons) in Digital Media
   II. BA (Hons) in Broadcasting and Journalism
   III. BA (Hons) in Professional Communication
   IV. Diploma in Multimedia, Advertising & Broadcasting

For further enquiries, contact the Marketing and Registry Department or call on:
+23279301395 / +23299200919
""".strip(),
    },
    {
        "title": "Activate Your Student Portal",
        "category": "Student Portal",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/student-register",
        "content": """
How to activate your Limkokwing University Sierra Leone student portal
For students who need to activate their student portal access.

Activation page: https://luct-sl.vercel.app/student-register
Sign in after approval: https://luct-sl.vercel.app/student-login

Steps
1. Scan and open. Open your phone camera, scan the QR code and tap the registration link. You can also visit https://luct-sl.vercel.app/student-register directly.
2. Enter your details. Enter your Student ID and full name exactly as recorded by the university.
3. Add your email. Use an email address you can access. Phone number is optional.
4. Create a password. Choose at least 8 characters. Enter the same password again to confirm.
5. Submit and save. Select Submit registration. Save your confirmation reference number.
6. Wait for approval. The Registrar verifies your details before your account is activated.

After approval
Sign in with your email and chosen password at https://luct-sl.vercel.app/student-login

Need help?
Contact the Registrar: registrysl@limkokwing.edu.sl
This process is for account activation only. It is not an application for admission.
""".strip(),
    },
    {
        "title": "2026/2027 Admissions Now Open",
        "category": "Admissions",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/apply",
        "content": """
2026/2027 Academic Year: Admissions Now Open
Limkokwing University of Creative Technology Sierra Leone invites prospective candidates to apply. Online application forms are now available.

Direct Entry Requirement (Unchanged)
- Degree: 5 credits including Mathematics and English Language.
- Diploma: 4 credits including Mathematics or English Language.

Provisional Entry Pathways
- Category A: Applicants with 5 credits and above, excluding Mathematics or English Language, may be granted a provisional offer into the four (4) year Bachelor's Degree programme.
- Category B: Applicants with 4 credits, excluding Mathematics and English Language, may be granted a provisional offer into the three (3) year Diploma programme.

Conditions of Provisional Admission
- University Readiness Programme: candidates must successfully complete a mandatory three (3) month University Readiness Programme.
- Submission of Requirements: candidates must meet the complete direct entry requirement by the end of Semester 4.

Failure to Comply
- Category A: withdrawal from the Degree programme; however, the candidate may exit with a Diploma after completing Semester 6.
- Category B: withdrawal from the programme.

How to Apply
1. Submit your WASSCE results for verification.
2. Pay tuition fees or the University Readiness fees.
3. Successful candidates will receive an offer letter.

Apply online: https://luct-sl.vercel.app/apply
Further enquiries: +23279301395 or +23299200919 (Marketing and Registry Department).
""".strip(),
    },
    {
        "title": "How to Apply for Admission",
        "category": "Admissions",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/admissions",
        "content": """
How to apply for admission at Limkokwing University Sierra Leone, Freetown Campus

Start an application: https://luct-sl.vercel.app/apply
Track an application: https://luct-sl.vercel.app/apply/track

Steps
1. Choose your programme. Explore the programme directory and confirm entry requirements, intake availability and the deadline with the Registrar.
2. Arrange your access code. Follow the payment instructions on the application page. Pay the NLE 250 application form fee at Commerce and Mortgage Bank (11 Charlotte Street) or the in-house Limkokwing University of Creative Technology branch, 10:00am to 3:00pm Monday to Friday, using the account details below. Take your deposit slip to the Finance Office; they verify it and give you an access code (also emailed to you).
3. Open the application form. Enter your access code and the matching email address, then select Continue.
4. Complete your details. Fill in your personal and qualification details, choose your programme, and upload the requested documents and passport photograph.
5. Review and submit. Check your information carefully before submitting. Keep the application reference number for future enquiries.
6. Track your progress. Use Track application with your reference number and email address. Check your email for updates and requests for further information.

Before you begin
- An email address you can access.
- Your verified application access code.
- Personal, contact and guardian details.
- Qualification details and supporting documents.
- A recent passport photograph.
- Your preferred programme.

Application payment account
Account Name: Limkokwing University of Creative Technology, Sierra Leone
Bank: Commerce and Mortgage Bank
Account No (SLE): 002-112300-1367
Branches: Commerce and Mortgage Bank, 11 Charlotte Street, or the in-house Limkokwing branch. Payments accepted 10:00am to 3:00pm, Monday to Friday.

Common questions
- Do I need a student account to apply? No. New applicants use an application access code and matching email address. The student login is a separate portal.
- Where do I get an access code? Finance issues an access code after verifying your application payment.
- What if my access code does not work? Check the code and email address carefully. If the issue continues, contact Finance to confirm your access details.
- Can I transfer from another university? Contact the Registrar with your previous study details to ask about eligibility and any credit-transfer requirements.
- When will I receive a decision? Review times depend on your application. Use the tracking page and check your email; contact the Registrar for advice about your intake.
""".strip(),
    },
    {
        "title": "Tuition Fees 2024/2025 (Degree & Diploma)",
        "category": "Fees",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/fees",
        "content": """
Limkokwing University of Creative Technology Sierra Leone Campus
Tuition fees 2024/2025 (Degree and Diploma)

Application form fee: NLE 250, available on campus. Pay at the Finance Office, Commerce and Mortgage Bank (11 Charlotte Street), or the in-house Limkokwing branch, 10:00am to 3:00pm Monday to Friday.
Verification of results: NLE 50.

Degree Tuition Fees
- Per semester: NLE 11,520, paid in two installments of NLE 5,760.
- Per year (two semesters): NLE 23,040.
- Each year (Years One to Four) follows the same pattern: two semesters at NLE 11,520 each, totalling NLE 23,040 per year.

Diploma Tuition Fees
- Per semester: NLE 9,600, paid in two installments of NLE 4,800.
- Per year (two semesters): NLE 19,200.
- Each year (Years One to Three) follows the same pattern: two semesters at NLE 9,600 each, totalling NLE 19,200 per year.

Fee notes
1. Students will not be able to enroll unless outstanding fees from previous semesters are settled in full.
2. Fees for the current semester must be paid in full within 4 weeks of the enrollment date.
3. Repeats and additional modules, if any, are charged separately.
4. E and OE (errors and omissions excepted).

Bursary and fee queries
Phone: +23279087942
Email: augustine.brima@limkokwing.edu.sl, financesl@limkokwing.edu.sl, marketingsl@limkokwing.edu.sl

Payment details
Account Name: Limkokwing University of Creative Technology Sierra Leone
Bank Name: Commerce and Mortgage Bank
Account No: 002-1123001367 (USD 002-112200-2013)
Bank Address: 30 Liverpool Street, Freetown
""".strip(),
    },
    {
        "title": "Programme Tuition (2026 Directory)",
        "category": "Fees",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/fees",
        "content": """
Programme tuition, Limkokwing University Sierra Leone (current programme directory)
Amounts are in Sierra Leone leones (NLE). Annual and semester figures are separate listings, not amounts to add together. Confirm the applicable intake, payment schedule and additional charges with Finance before paying.

Undergraduate and certificate programmes: NLE 11,520 per semester, NLE 23,040 per year
- BA (Hons) Broadcasting and Journalism
- BA (Hons) Professional Communication
- Bachelor of Art (Hons) in Interior Architecture
- Bachelor of Art (Hons) in Tourism Management
- Bachelor of Business (Hons) in Accounting and Finance
- Bachelor of Business (Hons) in Business Administration
- Bachelor of Business (Hons) in Entrepreneurship
- Bachelor of Business (Hons) in International Business
- Bachelor of Communication (Hons) in Digital Media
- Bachelor of Design (Hons) in Professional Design (Visual Communication)
- BSc (Hons) Business Information Technology
- BSc (Hons) Information and Communication Technology
- BSc (Hons) Information Technology
- BSc (Hons) Software Engineering with Multimedia
- Certificate in Information Technology

Diploma programmes: NLE 9,600 per semester, NLE 19,200 per year
- Diploma in Architectural Technology
- Diploma in Business Administration
- Diploma in Digital Photography
- Diploma in Graphic Design Technology
- Diploma in Information Technology
- Diploma in Interior Design
- Diploma in International Business
- Diploma in Multimedia, Advertising and Broadcasting
- Diploma in Sound and Music Technology

Application payments
The application form fee is NLE 250 and verification of results is NLE 50. Pay at the Finance Office, Commerce and Mortgage Bank (11 Charlotte Street), or the in-house Limkokwing branch, 10:00am to 3:00pm Monday to Friday. Have your deposit slip verified by Finance to receive an application access code.

Scholarships and financial support
Ask the university whether scholarships, sponsorships or payment arrangements are available for your programme and intake. Confirm eligibility, deadlines and required documents directly; funding is not guaranteed.
""".strip(),
    },
    {
        "title": "Academic Programmes (24)",
        "category": "Programmes",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/programs",
        "content": """
Limkokwing University Sierra Leone academic programmes
24 programmes across three study levels: undergraduate, certificate and diploma.

Undergraduate programmes (48 months)
1. BA (Hons) Broadcasting and Journalism. A practical broadcast-journalism degree covering news writing, investigative reporting, documentary production, and camera and broadcast operations for radio, TV and digital platforms. Prepares graduates for roles such as broadcast journalist or field producer. Department of Communication, Media, Broadcasting and Public Relations.
2. BA (Hons) Professional Communication. Blends writing, advertising, public relations and marketing skills for professional and organisational contexts, covering business communication, media law and strategic advertising. Prepares graduates for roles such as communications manager or PR officer. Department of Communication, Media, Broadcasting and Public Relations.
3. Bachelor of Art (Hons) in Interior Architecture. Trains students to design and manage interior spaces within the broader building industry, blending architectural technical skills with human needs, style and function, from foundational design through interior architecture studios, materials and a design thesis, culminating in a professional internship. Department of Architecture and Design Innovation.
4. Bachelor of Art (Hons) in Tourism Management. Prepares students for careers in tourism and hospitality, covering hotel operations, event planning, adventure and cultural tourism, ticketing and tourism policy alongside business fundamentals. Department of Business Management and Globalization.
5. Bachelor of Business (Hons) in Accounting and Finance. A comprehensive accounting-focused degree covering financial reporting, auditing, taxation and corporate finance, aimed at technical accounting and finance careers such as auditor, tax consultant or financial analyst. Department of Business Management and Globalization.
6. Bachelor of Business (Hons) in Business Administration. A broad-based BBA covering leadership, strategy, corporate finance and organizational management, designed to build well-rounded managers for corporations, startups and entrepreneurial ventures. Department of Business Management and Globalization.
7. Bachelor of Business (Hons) in Entrepreneurship.
8. Bachelor of Business (Hons) in International Business.
9. Bachelor of Communication (Hons) in Digital Media.
10. Bachelor of Design (Hons) in Professional Design (Visual Communication).
11. BSc (Hons) Business Information Technology.
12. BSc (Hons) Information and Communication Technology.
13. BSc (Hons) Information Technology.
14. BSc (Hons) Software Engineering with Multimedia.

Certificate
15. Certificate in Information Technology.

Diploma programmes
16. Diploma in Architectural Technology.
17. Diploma in Digital Photography.
18. Diploma in Graphic Design Technology.
19. Diploma in Information Technology.
20. Diploma in Interior Design.
21. Diploma in International Business.
22. Diploma in Multimedia, Advertising and Broadcasting.
23. Diploma in Sound and Music Technology.
24. Diploma in Business Administration.

Apply for a programme: https://luct-sl.vercel.app/apply
Confirm entry requirements and intake availability with the Registrar.
""".strip(),
    },
    {
        "title": "About Limkokwing Sierra Leone",
        "category": "University",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/about",
        "content": """
About Limkokwing University of Creative Technology Sierra Leone
Freetown Campus, Sierra Leone.

Limkokwing University of Creative Technology Sierra Leone is a creative-technology university in Freetown for people who want to turn imagination into practical, meaningful work. It offers a global creative-technology education for original thinkers, ambitious makers and the people shaping what comes next, with 24 active programmes.

Learning philosophy
The university brings creative thinking, technology, communication and enterprise into the same learning environment so graduates can adapt, collaborate and contribute wherever change is happening.
- Creativity with purpose: ideas become stronger when they answer real needs. Students learn to communicate, design and make with intention.
- Technology in practice: digital fluency is built through active problem-solving, experimentation and work that connects theory to application.
- Enterprise mindset: every discipline is strengthened by initiative, collaboration, leadership and the confidence to create opportunity.

Learning focus areas
- Creative technology: digital fluency through computing, software, multimedia and practical problem-solving.
- Design and communication: giving ideas a clear voice through design, architecture, media and visual storytelling.
- Business and enterprise: building confidence to lead, collaborate and turn new thinking into opportunity.

Values
- Original thinking: value questions that open new paths, not only answers that repeat familiar ones.
- Connected learning: different disciplines meet so technology, design, media and business strengthen one another.
- Learning by making: skills become durable when students use them to shape, test, present and improve real work.
- Shared momentum: ambition grows through feedback, teamwork, mentorship and a community moving forward together.

Contact: Office of the Registrar, Freetown Campus, Sierra Leone.
""".strip(),
    },
    {
        "title": "Campus Portals and Student Services",
        "category": "University",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/#portals",
        "content": """
Limkokwing University Sierra Leone campus portals
Secure, role-specific access to the services used every day. Choose the portal for your role.

Student portal: https://luct-sl.vercel.app/student-login
- Registration and semester fees
- Academic calendar and documents
- Student services and feedback
- Manage semester payments and request academic documents

Activate a student account (if registered without a portal login): https://luct-sl.vercel.app/student-register

Other portals
- Lecturer portal: https://luct-sl.vercel.app/lecturer-login (course advising, module results, academic appraisals)
- Staff portal: https://luct-sl.vercel.app/login (correspondence and approvals, admissions administration, university reports)
- Department portal: https://luct-sl.vercel.app/department-login (departmental services and requests, semester plans, reviews and approvals)
- Institution portal: https://luct-sl.vercel.app/institution-login (institutional correspondence, shared responses, partner engagements)
- Alumni portal: https://luct-sl.vercel.app/alumni-login (graduate profile, career opportunities, alumni community)
- Learner portal for short courses: https://luct-sl.vercel.app/learner-login

Academic planning: keep track of the academic calendar and semester registration.
Fees and records: manage semester payments and request academic documents.
Student support: connect with student services and share campus feedback.
""".strip(),
    },
    {
        "title": "Contact and Campus Enquiries",
        "category": "University",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/contact",
        "content": """
Contact Limkokwing University of Creative Technology Sierra Leone
Office of the Registrar, 51 Regent Road, Freetown Campus, Sierra Leone.

Admissions and marketing
Phone: +23279301395 or +23299200919 (Marketing and Registry Department)

Bursary and fees
Phone: +23279087942
Email: augustine.brima@limkokwing.edu.sl, financesl@limkokwing.edu.sl, marketingsl@limkokwing.edu.sl

Student portal activation help
Registrar email: registrysl@limkokwing.edu.sl

Online services
- Admissions guidance: https://luct-sl.vercel.app/admissions
- Application updates (track with reference number and email): https://luct-sl.vercel.app/apply/track
- Contact and campus enquiry form: https://luct-sl.vercel.app/contact
- Partnerships and institutional enquiries: https://luct-sl.vercel.app/partner-register

Campus enquiry topics: admissions, programs, student services, institutional partnership, other.
Campus enquiries are reviewed by the relevant office. Provide an email or phone number so the team can follow up.
""".strip(),
    },
    {
        "title": "Professional Short Courses",
        "category": "Programmes",
        "source_type": "manual",
        "source_url": f"{WEBSITE}/short-courses",
        "content": """
Professional short courses at Limkokwing University Sierra Leone
Short, practical courses from the Professional Enhancement Unit, for working professionals. Many run online, so participants can join from anywhere.

Current status: no cohorts are open for enrolment right now. Check back soon, or contact the university to be notified.

Already enrolled? Sign in to the learner portal to see sessions, materials and payment status: https://luct-sl.vercel.app/learner-login

Enquiries: https://luct-sl.vercel.app/contact
""".strip(),
    },
]


def seed(dry_run: bool = False) -> None:
    if dry_run:
        for entry in DOCUMENTS:
            print(f"[dry-run] {entry['category']}: {entry['title']}")
        print(f"[dry-run] {len(DOCUMENTS)} documents would be seeded")
        return

    if SessionLocal is None:
        raise SystemExit("DATABASE_URL is not configured")

    db = SessionLocal()
    created = updated = 0
    try:
        for entry in DOCUMENTS:
            existing = (
                db.query(Document).filter(Document.title == entry["title"]).one_or_none()
            )
            if existing is None:
                document = Document(
                    title=entry["title"],
                    source_type=entry["source_type"],
                    source_url=entry.get("source_url"),
                    category=entry["category"],
                    content=entry["content"],
                    chunked=False,
                )
                db.add(document)
                db.commit()
                db.refresh(document)
                created += 1
                marker = "+"
            else:
                existing.source_type = entry["source_type"]
                existing.source_url = entry.get("source_url")
                existing.category = entry["category"]
                existing.content = entry["content"]
                existing.chunked = False
                db.commit()
                db.refresh(existing)
                document = existing
                updated += 1
                marker = "~"

            chunks = ingest_service.rechunk_document(db, document)
            print(f"{marker} {entry['category']}: {entry['title']} ({chunks} chunks)")

        print(f"Done: {created} created, {updated} updated")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List the documents without touching the database",
    )
    args = parser.parse_args()
    seed(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
