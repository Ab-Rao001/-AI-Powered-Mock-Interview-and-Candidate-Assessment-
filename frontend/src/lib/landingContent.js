// Text of the public landing page (pages/LandingPage.jsx), also used for its structured data at build time.
// Every statement must describe what the app really does: no invented numbers, reviews or prices. The example
// questions are from the app's own question bank (backend/app/data/question_bank.py), and the follow-up and report
// wording is the app's own (backend/app/services/questions.py, reports.py).

export const BRAND = 'InterviewAI'
export const PAGE_TITLE = 'Mock Interviews for CSS, PMS, FPSC, PPSC and Jobs | InterviewAI'  // also in index.html

// Civil service and government: half of what the app is for, so it leads the page.
export const GOVERNMENT_ROLES = [
  ['Civil Services (CSS / PMS)', 'Competitive public-service interviews: Pakistan Affairs, general knowledge, current affairs and situational judgement.'],
  ['FPSC / PPSC recruitment', 'Public service commission interviews for BPS posts: Pakistan Affairs, general knowledge, current affairs and the post\'s own subject.'],
  ['Government Officer', 'Departmental interviews for field and secretariat roles: rules and procedures, ethics and citizen service.'],
  ['Public Administration', 'Governance, policy implementation and service delivery in the public sector.'],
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
  ['Follow-ups like a real panel', 'A thin answer gets the question a panel would ask next: which provision, which institution, which Pakistani example supports your point.'],
  ['Integrity and crisis scenarios', 'Situational questions on conflicts of interest, political pressure against written rules, and emergencies in the field.'],
  ['Your own syllabus', 'Upload your CSS or PMS syllabus or your notes, choose topics, and practise questions drawn from them.'],
  ['Sources you can check', 'Background notes from official bodies such as the National Assembly, the State Bank of Pakistan and FPSC are listed with each session, and labelled as background, not current news.'],
]

export const TECH_ROLES = ['Software Engineer', 'Frontend Developer', 'Backend Developer', 'Web Developer', 'Programmer', 'Data Analyst', 'Database Administrator', 'Product Manager', 'Customer Success', 'Computer Science graduates']
export const TECH_STYLES = ['Technical', 'Behavioural', 'HR and general', 'System design', 'Coding challenges in JavaScript, Python, Java or C++']

export const STEPS = [
  ['Choose your track and level', 'Pick the commission, post or job you are preparing for, a level from beginner to advanced, and a 15, 25 or 40 minute session. Add your CV, syllabus or notes if you want questions that fit you.'],
  ['Answer like the real thing', 'Type or speak your answers. When an answer needs more depth, the interviewer asks a follow-up, the way a real panel would.'],
  ['Get a report you can act on', 'See your score on six criteria, what you did well, the points you missed and an outline of a stronger answer. Download it as a PDF.'],
]

export const FEATURES = [
  ['Voice answers', 'Speak your answer and it is transcribed on our server. The recording itself is not kept.'],
  ['CV analyzer', 'Upload your CV and see which requirements of a role it shows evidence for, and which ones it does not yet.'],
  ['Progress over time', 'Score trends, topics to revisit and a practice plan that suggests your next session.'],
  ['Phone or laptop', 'Runs in the browser, and can be installed like an app on your phone or computer.'],
]

export const FAQ = [
  ['Does it help with CSS, PMS, FPSC and PPSC interviews?', 'Yes. There are tracks for Civil Services (CSS/PMS), FPSC and PPSC recruitment, government officers and public administration, with questions on Pakistan Affairs, the Constitution, general knowledge, current affairs and situational judgement, and follow-ups that ask for the provision, institution or Pakistani example behind your point.'],
  ['Does it know the latest current affairs?', 'Current affairs questions ask you about developments you have followed and how you would respond to them. The reference notes shown with a session are background, not live news, so keep reading the news yourself.'],
  ['Who else is it for?', 'Job seekers and fresh graduates preparing for software, data, product and customer roles: technical, behavioural, HR and system design interviews, and coding challenges.'],
  ['How are my answers scored?', 'On six criteria: relevance, accuracy, completeness, subject knowledge, clarity and communication. Each report says whether an answer was scored by an AI language model, a trained answer model or rule-based estimates. An answer that does not address the question asked is marked down, however well written it is.'],
  ['Is the score a hiring decision?', 'No. It is practice feedback to help you improve. It judges only what you said, never your personality, emotions or appearance.'],
  ['What language are the interviews in?', 'Questions and feedback are in English.'],
  ['Can I answer by voice?', 'Yes. Allow microphone use in Settings, then choose voice answers when you set up a session. Recordings are transcribed on our server and not stored.'],
  ['What happens to my data?', 'Your CV, study material and answers are used to run your practice. You can download everything we hold about you, or delete your account, at any time from Settings. The Privacy Policy explains the details.'],
]

// The example report in the hero. Scores are illustrative; the follow-up and the next step are the app's own wording.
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
