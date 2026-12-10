// Panel interviews (backend: app/services/panel.py). The server decides the panel and its questions; these are the
// short descriptions shown while choosing, and each member's initials for their avatar.
export const PANELS = {
  government: [
    { key: 'chair', title: 'Chairman', text: 'Opens and closes: your background, why public service, why this post' },
    { key: 'expert', title: 'Subject specialist', text: 'The laws, rules and knowledge the post needs' },
    { key: 'affairs', title: 'Pakistan & current affairs member', text: "Constitution, economy, foreign policy and today's news" },
    { key: 'psychologist', title: 'Psychologist', text: 'Dilemmas, ethics and how you hold up under pressure' },
  ],
  technical: [
    { key: 'manager', title: 'Hiring manager', text: 'Your projects, ownership and fit for the role' },
    { key: 'lead', title: 'Technical lead', text: 'Fundamentals, design, debugging and trade-offs' },
    { key: 'hr', title: 'HR partner', text: 'Teamwork, conflict, learning and goals' },
  ],
}
export const INITIALS = { chair: 'CH', expert: 'SS', affairs: 'PA', psychologist: 'PS', manager: 'HM', lead: 'TL', hr: 'HR' }
// Main questions by length; a panel adds cross-questions on top.
export const SINGLE_QUESTIONS = { 15: 4, 25: 5, 40: 7 }
export const PANEL_QUESTIONS = { 15: 10, 25: 16, 40: 25 }
