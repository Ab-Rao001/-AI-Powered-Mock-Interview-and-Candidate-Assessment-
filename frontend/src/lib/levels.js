// Experience levels (backend/app/services/levels.py): the level shapes the questions, opening and closing.
export const LEVELS = [
  { value: 'Student', label: 'Student', difficulty: 'Beginner' },
  { value: 'Fresh graduate', label: 'Fresh graduate', difficulty: 'Beginner' },
  { value: 'Entry level', label: 'Entry level (up to 2 years)', difficulty: 'Intermediate' },
  { value: 'Experienced', label: 'Experienced (3–7 years)', difficulty: 'Intermediate' },
  { value: 'Senior', label: 'Senior (8+ years)', difficulty: 'Advanced' },
]
export const levelLabel = value => LEVELS.find(l => l.value === value)?.label || value
export const difficultyFor = value => LEVELS.find(l => l.value === value)?.difficulty || 'Intermediate'
// The topic of the last turn of a job interview, where the candidate asks their own questions (not scored).
export const ASK_TOPIC = 'Your questions for the interviewer'
