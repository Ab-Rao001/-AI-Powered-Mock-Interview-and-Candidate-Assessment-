// Text of the public landing page (pages/LandingPage.jsx), also used for its structured data at build time.
// Every statement must describe what the app really does: no invented numbers, reviews or prices. The example
// questions are from the app's own question bank (backend/app/data/question_bank.py), and the follow-up and report
// wording is the app's own (backend/app/services/questions.py, reports.py).
// Photos are from Pexels (free licence). They show the kind of person who prepares here, never "our users":
// the licence does not allow implying that the people in them endorse the app.

export const BRAND = 'InterviewAI'
export const PAGE_TITLE = 'Mock Interviews for CSS, PMS, FPSC & PPSC | InterviewAI'  // also in index.html

export const HERO = {
  eyebrow: 'Interview practice for Pakistan',
  title: 'Rehearse your CSS, PMS or job interview before the real one.',
  lead: 'Answer panel-style questions by typing or speaking. When an answer is thin, you get the follow-up a panel would ask next. After every session you see what landed, what you missed and how a stronger answer would go.',
}

export const PHOTOS = {
  hero: { src: 'practice-at-desk', width: 1100, height: 804, alt: 'A candidate at her desk, practising interview answers on a laptop' },
  government: { src: 'pakistan-monument', width: 1100, height: 825, alt: 'The Pakistan Monument in Islamabad under a cloudy sky' },
  tech: { src: 'tech-candidate', width: 1100, height: 763, alt: 'A man in an embroidered kurta typing an answer on his laptop' },
  study: { src: 'reading-notes', width: 1100, height: 863, alt: 'A woman reading through printed notes at her desk' },
}
export const PHOTO_CREDITS = [
  ['Cedric Fauntleroy', 'https://www.pexels.com/@cedric-fauntleroy/'],
  ['Husnain Malik', 'https://www.pexels.com/photo/iconic-pakistan-monument-in-islamabad-34430707/'],
  ['RDNE Stock project', 'https://www.pexels.com/@rdne/'],
]

export const REPORT_POINTS = [
  ['Six scores, each with a reason', 'Relevance, accuracy, completeness, subject knowledge, clarity and communication, with a line on why each one came out the way it did.'],
  ['What you left out', 'The points a good answer would have covered, and an outline of a stronger one to compare with yours.'],
  ['Something to do next', 'A PDF you can keep, and a practice plan that brings your weak answers back until they are not weak any more.'],
]

// Civil service and government: half of what the app is for, so it leads the page.
export const GOVERNMENT_ROLES = [
  ['Civil Services (CSS / PMS)', 'Pakistan Affairs, general knowledge, current affairs and situational judgement, the way the commission panel asks them.'],
  ['FPSC / PPSC recruitment', 'Interviews for BPS posts: Pakistan Affairs, general knowledge, current affairs and the subject of the post itself.'],
  ['Government Officer', 'Departmental interviews for field and secretariat roles: rules and procedures, ethics and dealing with the public.'],
  ['Public Administration', 'Governance, carrying out policy on the ground, and delivering services in the public sector.'],
]

export const GOVERNMENT_TOPICS = [
  ['Constitution and Pakistan Affairs', 'What is the significance of the Objectives Resolution of 1949 in Pakistan\'s constitutional history?'],
  ['Federation and institutions', 'What is the Council of Common Interests and why is it important for inter-provincial harmony?'],
  ['Economy and public finance', 'Why do foreign exchange reserves and the balance of payments matter for Pakistan\'s economic stability?'],
  ['Current affairs', 'Pick one recent economic development in Pakistan you have followed. What happened, why does it matter, and what would you recommend?'],
  ['Integrity and situational judgement', 'A senior colleague asks you to speed up a file for a relative, bypassing the queue. How do you respond?'],
  ['Crisis and field administration', 'As an assistant commissioner, flooding cuts off several villages overnight. What are your first 24 hours of actions?'],
]

export const GOVERNMENT_PRACTICE = [
  ['It pushes back', 'Give a vague answer and the next question asks for the provision, the institution or the Pakistani example behind it.'],
  ['Integrity and crisis scenarios', 'Conflicts of interest, political pressure against written rules, and emergencies in the field.'],
  ['Your own syllabus', 'Upload your CSS or PMS syllabus or your notes, pick the topics, and get questions drawn from them.'],
  ['Sources you can check', 'Background notes from official bodies such as the National Assembly, the State Bank of Pakistan and FPSC are listed with each session, marked as background rather than news.'],
]

export const TECH_ROLES = ['Software Engineer', 'Frontend Developer', 'Backend Developer', 'Web Developer', 'Programmer', 'Data Analyst', 'Database Administrator', 'Product Manager', 'Customer Success', 'Computer Science graduates']
export const TECH_STYLES = ['Technical', 'Behavioural', 'HR and general', 'System design', 'Coding in JavaScript, Python, Java or C++']

export const STEPS = [
  ['Pick what you are preparing for', 'The commission, post or job, your experience, and 15, 25 or 40 minutes. Add your CV or syllabus if you want the questions built around them.'],
  ['Answer as you would in the room', 'Type, or speak and let it write down what you said. If an answer is thin, the next question digs into it.'],
  ['Read the report, then go again', 'Scores on six criteria, what you missed and a stronger outline. Weak answers come back in your practice plan.'],
]

export const FEATURES = [
  ['Voice answers', 'Speak your answer and it is written down on our server. The recording itself is not kept.'],
  ['CV check', 'Upload your CV and see which requirements of a role it shows evidence for, and which it does not yet.'],
  ['Progress over time', 'Your score trend, the topics to revisit, and a suggestion for what to practise next.'],
  ['Phone or laptop', 'Works in the browser, and installs like an app on your phone or computer.'],
]

export const TRUST = [
  'Each score says how it was worked out: by an AI model, a trained model or rule-based estimates.',
  'Only what you said is judged. Never your personality, your emotions or how you look.',
  'It is practice feedback, not a hiring or selection decision.',
  'You can download all your data or delete your account whenever you like.',
]

export const FAQ = [
  ['Does it help with CSS, PMS, FPSC and PPSC interviews?', 'Yes. There are tracks for Civil Services (CSS/PMS), FPSC and PPSC recruitment, government officers and public administration, with questions on Pakistan Affairs, the Constitution, general knowledge, current affairs and situational judgement, and follow-ups that ask for the provision, institution or Pakistani example behind your point.'],
  ['Does it know the latest current affairs?', 'Current affairs questions ask about developments you have followed and how you would respond to them. The reference notes shown with a session are background, not live news, so keep reading the news yourself.'],
  ['Who else is it for?', 'Job seekers and fresh graduates preparing for software, data, product and customer roles: technical, behavioural, HR and system design interviews, and coding challenges.'],
  ['How are my answers scored?', 'On six criteria: relevance, accuracy, completeness, subject knowledge, clarity and communication. Each report says whether an answer was scored by an AI language model, a trained answer model or rule-based estimates. An answer that does not address the question asked is marked down, however well written it is.'],
  ['Is the score a hiring decision?', 'No. It is practice feedback to help you improve. It judges only what you said, never your personality, emotions or appearance.'],
  ['What language are the interviews in?', 'Questions and feedback are in English.'],
  ['Can I answer by voice?', 'Yes. Allow microphone use in Settings, then choose voice answers when you set up a session. Recordings are transcribed on our server and not stored.'],
  ['What happens to my data?', 'Your CV, study material and answers are used to run your practice. You can download everything we hold about you, or delete your account, at any time from Settings. The Privacy Policy explains the details.'],
]

// The example report. Scores are illustrative; the follow-up and the next step are the app's own wording.
export const EXAMPLES = {
  government: {
    tab: 'Civil service',
    type: 'Pakistan Affairs · CSS / PMS',
    question: 'How did the 18th Amendment change the relationship between the federation and the provinces?',
    scores: [['Relevance', 88], ['Accuracy', 76], ['Completeness', 62], ['Subject knowledge', 71], ['Clarity', 80], ['Communication', 77]],
    followUp: 'Can you expand on that with the specific provision, institution, or a Pakistani example that supports your point?',
    tip: 'Name an institution, constitutional article or recent development you can cite a source for.',
  },
  tech: {
    tab: 'Tech job',
    type: 'Technical · Software Engineer',
    question: 'How do you make sure your code stays reliable as a project grows?',
    scores: [['Relevance', 85], ['Accuracy', 80], ['Completeness', 68], ['Subject knowledge', 74], ['Clarity', 82], ['Communication', 78]],
    followUp: 'What trade-off or measurable result would you mention if the panel asked you to be more specific?',
    tip: 'Add a measurable result: include a number, trade-off or constraint.',
  },
}
