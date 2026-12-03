"""Local question bank used when an LLM is unavailable, and as a relevance filter fallback."""

BANK = [
    # Technical / engineering
    {
        "roles": ["Frontend Developer", "Software Engineer"],
        "category": "Technical",
        "difficulty": "Beginner",
        "topic": "Web fundamentals",
        "question": "Explain the difference between HTML, CSS, and JavaScript, and how they work together in a web page.",
        "points": "structure vs presentation vs behavior; DOM; separation of concerns",
    },
    {
        "roles": ["Frontend Developer", "Software Engineer"],
        "category": "Technical",
        "difficulty": "Intermediate",
        "topic": "React",
        "question": "Explain the difference between state and props, and when you would lift state up.",
        "points": "props are inputs; state is local mutable data; lift state when siblings need the same data",
    },
    {
        "roles": ["Frontend Developer"],
        "category": "Technical",
        "difficulty": "Intermediate",
        "topic": "Performance",
        "question": "How would you improve the performance of a web page that loads slowly?",
        "points": "measure first; images; caching; code splitting; render blocking; network waterfall",
    },
    {
        "roles": ["Backend Developer", "Software Engineer"],
        "category": "Technical",
        "difficulty": "Intermediate",
        "topic": "APIs",
        "question": "How would you diagnose a slow API endpoint?",
        "points": "logs; timing; database queries; indexes; N+1; payload size; caching",
    },
    {
        "roles": ["Backend Developer", "Software Engineer"],
        "category": "Technical",
        "difficulty": "Intermediate",
        "topic": "Databases",
        "question": "When would you choose SQL over NoSQL, and what trade-offs matter?",
        "points": "relations and transactions vs flexible schema; consistency; query patterns",
    },
    {
        "roles": ["Software Engineer", "Backend Developer"],
        "category": "Technical",
        "difficulty": "Beginner",
        "topic": "Operating systems",
        "question": "Explain the difference between a process and a thread.",
        "points": "process isolation; shared memory in threads; context switch cost",
    },
    {
        "roles": ["Software Engineer", "Frontend Developer", "Backend Developer"],
        "category": "System design",
        "difficulty": "Advanced",
        "topic": "Architecture",
        "question": "Design a URL shortener. What are the main components and failure modes?",
        "points": "API; id generation; database; redirect; cache; collision; analytics",
    },
    {
        "roles": ["Software Engineer", "Backend Developer"],
        "category": "System design",
        "difficulty": "Advanced",
        "topic": "Architecture",
        "question": "How would you design a notification service for a large number of users?",
        "points": "queue; workers; channels; retries; idempotency; user preferences",
    },
    {
        "roles": ["Frontend Developer", "Backend Developer", "Software Engineer"],
        "category": "Coding challenge",
        "difficulty": "Intermediate",
        "topic": "Strings",
        "coding": True,
        "example": "'aabcc' → 'b', 'aabb' → null",
        "question": "Write a function that returns the first non-repeating character in a string, or null if there is none.",
        "points": "frequency count then second pass; O(n) time",
    },
    {
        "roles": ["Frontend Developer", "Backend Developer", "Software Engineer"],
        "category": "Coding challenge",
        "difficulty": "Intermediate",
        "topic": "Stacks",
        "coding": True,
        "example": "'([]{})' → true, '(]' → false",
        "question": "Write a function that checks whether a string of brackets ()[]{} is balanced.",
        "points": "stack; matching pairs; empty stack at the end",
    },
    {
        "roles": ["Data Analyst"],
        "category": "Role knowledge",
        "difficulty": "Intermediate",
        "topic": "SQL",
        "question": "How would you find the top three products by revenue in the last quarter using SQL?",
        "points": "filter dates; SUM; GROUP BY; ORDER BY; LIMIT",
    },
    {
        "roles": ["Data Analyst"],
        "category": "Case study",
        "difficulty": "Intermediate",
        "topic": "Metrics",
        "question": "Sign-ups dropped 20 percent last month. How do you investigate?",
        "points": "segment by channel; check tracking; compare cohorts; look for external events",
    },
    {
        "roles": ["Product Manager"],
        "category": "Role knowledge",
        "difficulty": "Intermediate",
        "topic": "Prioritization",
        "question": "Walk me through how you prioritize a busy week when several stakeholders want different features.",
        "points": "goals; impact vs effort; data; communication; saying no",
    },
    {
        "roles": ["Product Manager", "Customer Success"],
        "category": "Case study",
        "difficulty": "Intermediate",
        "topic": "Customers",
        "question": "A key customer is about to leave. What do you do in the first week?",
        "points": "listen; root cause; short-term save; internal owners; follow-up",
    },
    {
        "roles": ["Customer Success"],
        "category": "Role knowledge",
        "difficulty": "Beginner",
        "topic": "Communication",
        "question": "How do you explain a product limitation to a frustrated customer without overpromising?",
        "points": "acknowledge; facts; workaround; timeline only if known; follow-up",
    },
    # Behavioral shared
    {
        "roles": ["*"],
        "category": "Behavioral",
        "difficulty": "Beginner",
        "topic": "Learning",
        "question": "Tell me about a project where you had to learn a new technology quickly. What was your approach?",
        "points": "situation; action; result; what you would repeat",
    },
    {
        "roles": ["*"],
        "category": "Behavioral",
        "difficulty": "Intermediate",
        "topic": "Teamwork",
        "question": "Describe a disagreement with a teammate and how you resolved it.",
        "points": "specific example; listening; compromise; outcome",
    },
    {
        "roles": ["*"],
        "category": "Behavioral",
        "difficulty": "Intermediate",
        "topic": "Delivery",
        "question": "Tell me about a time you missed a deadline. What happened next?",
        "points": "ownership; communication; recovery; lesson",
    },
    {
        "roles": ["*"],
        "category": "HR / General",
        "difficulty": "Beginner",
        "topic": "Introduction",
        "question": "Tell me about yourself, focusing on the experience that is relevant to this role.",
        "points": "present; past; future; relevance to the role",
    },
    {
        "roles": ["*"],
        "category": "HR / General",
        "difficulty": "Beginner",
        "topic": "Motivation",
        "question": "Why do you want this role, and where do you want to grow in the next two years?",
        "points": "specific reasons; skills to build; realistic plan",
    },
    # Government / Pakistan
    {
        "roles": ["Civil Services (CSS/PMS)", "Government Officer", "Public Administration"],
        "category": "Government",
        "difficulty": "Intermediate",
        "topic": "Pakistan affairs",
        "question": "What are the main features of the 1973 Constitution of Pakistan, and why does parliamentary democracy matter in it?",
        "points": "federal parliamentary system; fundamental rights; Islamic provisions; provincial autonomy",
        "source_title": "Constitution of the Islamic Republic of Pakistan",
        "source_url": "https://na.gov.pk/uploads/documents/1333523681_951.pdf",
    },
    {
        "roles": ["Civil Services (CSS/PMS)", "Government Officer"],
        "category": "Government",
        "difficulty": "Intermediate",
        "topic": "Pakistan affairs",
        "question": "Explain the role of the 18th Amendment in the relationship between the federation and the provinces.",
        "points": "devolution; concurrent list; provincial subjects; NFC context",
        "source_title": "National Assembly of Pakistan",
        "source_url": "https://na.gov.pk/",
    },
    {
        "roles": ["Civil Services (CSS/PMS)", "Public Administration"],
        "category": "Government",
        "difficulty": "Beginner",
        "topic": "General knowledge",
        "question": "Name the major organs of the state in Pakistan and describe one function of each.",
        "points": "legislature; executive; judiciary; separation of functions",
    },
    {
        "roles": ["Civil Services (CSS/PMS)", "Government Officer", "Public Administration"],
        "category": "Government",
        "difficulty": "Intermediate",
        "topic": "Current affairs",
        "question": "Why do foreign exchange reserves and the balance of payments matter for Pakistan's economic stability?",
        "points": "imports; debt servicing; currency; IMF programs; exports",
        "source_title": "State Bank of Pakistan",
        "source_url": "https://www.sbp.org.pk/",
    },
    {
        "roles": ["Civil Services (CSS/PMS)", "Government Officer"],
        "category": "Government",
        "difficulty": "Advanced",
        "topic": "Situational",
        "question": "You are posted as an assistant commissioner and a flood warning reaches your tehsil at night. What are your first actions?",
        "points": "alert chain; vulnerable areas; evacuation; coordination with rescue and health; communication",
    },
    {
        "roles": ["Public Administration", "Government Officer"],
        "category": "Government",
        "difficulty": "Intermediate",
        "topic": "Subject knowledge",
        "question": "How should a public servant handle a conflict between a political instruction and a written rule?",
        "points": "rule of law; written record; escalate; refuse unlawful orders; accountability",
    },
    {
        "roles": ["Civil Services (CSS/PMS)"],
        "category": "Government",
        "difficulty": "Advanced",
        "topic": "Pakistan affairs",
        "question": "Discuss one structural challenge in Pakistan's education system and a practical reform you would prioritize.",
        "points": "access vs quality; learning outcomes; teacher training; governance; measurable target",
    },
]

DIFFICULTY_RANK = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}


def matches(item: dict, role_name: str, category: str, difficulty: str) -> bool:
    roles = item["roles"]
    if "*" not in roles and role_name not in roles:
        return False
    if category == "Mixed":
        ok_cat = True
    elif category == "Technical" and item["category"] in {"Technical", "Role knowledge"}:
        ok_cat = True
    else:
        ok_cat = item["category"] == category
    if not ok_cat:
        return False
    return DIFFICULTY_RANK.get(item["difficulty"], 2) <= DIFFICULTY_RANK.get(difficulty, 2) + 0
