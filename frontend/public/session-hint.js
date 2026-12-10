// Runs before the page is drawn. A visitor with a saved session is shown the app, so the landing page that is built
// into index.html for search engines stays hidden instead of flashing up first. (A separate file because the site's
// Content-Security-Policy does not allow inline scripts.)
try { if (localStorage.getItem('interviewai.token')) document.documentElement.classList.add('has-session') } catch { /* storage blocked */ }
